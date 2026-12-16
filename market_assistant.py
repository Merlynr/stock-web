"""Trading-day reports for Xiaoman. Database is outside the static web root."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

CST = timezone(timedelta(hours=8))
DB = Path.home() / ".stock-web" / "market-assistant.sqlite3"


def stamp(now):
    return now.astimezone(CST).date().isoformat()


def due(now, holiday):
    now = now.astimezone(CST)
    minute = now.hour * 60 + now.minute
    if now.weekday() >= 5 or holiday(now):
        return None
    if 510 <= minute < 570:
        return "brief_open"
    if minute >= 905:
        return "brief_close"
    return None


def previous_day(now, holiday):
    d = now.astimezone(CST) - timedelta(days=1)
    while d.weekday() >= 5 or holiday(d):
        d -= timedelta(days=1)
    return stamp(d)


@contextmanager
def journal():
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=3)
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS events(
                day TEXT, kind TEXT, k TEXT, data TEXT, PRIMARY KEY(day,kind,k))""")
            yield con
    finally:
        con.close()


def put(con, day, kind, key, obj):
    return con.execute(
        "INSERT OR IGNORE INTO events VALUES (?,?,?,?)",
        (day, kind, key, json.dumps(obj, ensure_ascii=False)),
    ).rowcount


def records(con, day, kind):
    return [
        json.loads(r[0])
        for r in con.execute("SELECT data FROM events WHERE day=? AND kind=? ORDER BY rowid", (day, kind))
    ]


def recent_trades(limit=50):
    with journal() as con:
        rows = con.execute(
            "SELECT data FROM events WHERE kind='trade' ORDER BY day DESC, rowid DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [json.loads(r[0]) for r in rows]


def reports(now):
    today = stamp(now)
    with journal() as con:
        return [
            json.loads(r[0])
            for r in con.execute(
                "SELECT data FROM events WHERE day<=? AND kind IN ('brief_open','brief_close') ORDER BY day DESC,rowid DESC LIMIT 2",
                (today,),
            )
        ]


def optional_number(value, allow_zero=False):
    if value is None or value == "":
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError("成交价和费用须为数字") from None
    if not math.isfinite(n) or n < 0 or (not allow_zero and n == 0):
        raise ValueError("成交价须为正数，费用不能为负数")
    return n


def trade(before, after, payload, now):
    """A position edit is not a second purchase. Record only net quantity changes."""
    delta = (after or {}).get("shares", 0) - (before or {}).get("shares", 0)
    if not delta:
        return
    row = after or before
    day = stamp(now)
    price = (
        payload.get("fill_price")
        if before and after
        else (after["buy_price"] if after else payload.get("sell_price"))
    )
    if not before and row["buy_date"] != day:
        # Importing an older holding must not create a cash outflow today.
        return
    with journal() as con:
        con.execute("BEGIN IMMEDIATE")
        put(
            con,
            day,
            "trade",
            uuid4().hex,
            dict(
                code=row["code"],
                name=row.get("name"),
                qty=delta,
                price=price,
                fee=payload.get("fee"),
                time=now.isoformat(),
            ),
        )
        # Rebuild today's report on the next cycle if a late fill was recorded.
        con.execute("DELETE FROM events WHERE day=? AND kind IN ('snapshot','brief_close')", (day,))


def record_alerts(alerts, now):
    if not alerts:
        return
    with journal() as con:
        init_feed(con)
        for a in alerts:
            key = a.get("alert_id") or f"{a['code']}:{a['kind']}:{a['event_ts']}"
            if put(con, stamp(now), "alert", key, dict(kind=a["kind"], code=a["code"])):
                con.execute(
                    "INSERT INTO alert_feed(day,data) VALUES (?,?)",
                    (stamp(now), json.dumps(a, ensure_ascii=False)),
                )
        con.execute("DELETE FROM alert_feed WHERE day < ?", (stamp(now - timedelta(days=30)),))


def recent_alerts(now):
    with journal() as con:
        init_feed(con)
        return [json.loads(row[0]) for row in con.execute(
            "SELECT data FROM alert_feed WHERE day>=? ORDER BY seq DESC LIMIT 80",
            (stamp(now - timedelta(days=1)),),
        )]


def init_feed(con):
    con.execute(
        "CREATE TABLE IF NOT EXISTS alert_feed(seq INTEGER PRIMARY KEY AUTOINCREMENT,day TEXT,data TEXT)"
    )
    con.execute("CREATE TABLE IF NOT EXISTS feed_meta(id INTEGER PRIMARY KEY,epoch TEXT)")
    if not con.execute("SELECT 1 FROM feed_meta").fetchone():
        con.execute("INSERT OR IGNORE INTO feed_meta VALUES(1,?)", (uuid4().hex,))


def replay(cursor, now):
    """A new epoch distinguishes a reset database from a normal restart."""
    with journal() as con:
        con.execute("BEGIN")
        init_feed(con)
        epoch = con.execute("SELECT epoch FROM feed_meta").fetchone()[0]
        latest = con.execute("SELECT seq FROM sqlite_sequence WHERE name='alert_feed'").fetchone()
        end = latest[0] if latest else 0
        cutoff = stamp(now - timedelta(days=30))
        first = (
            con.execute("SELECT min(seq) FROM alert_feed WHERE day>=?", (cutoff,)).fetchone()[0] or end + 1
        )
        token, _, raw = cursor.partition(".")
        start = int(raw) if raw.isdecimal() and len(raw) <= 19 else -1
        gap = bool(cursor) and (token != epoch or not first - 1 <= start <= end)
        if gap or not cursor:
            start = first - 1
        rows = con.execute(
            "SELECT seq,data FROM alert_feed WHERE seq>? AND day>=? ORDER BY seq LIMIT 101", (start, cutoff)
        ).fetchall()
        batch = [dict(json.loads(data), uid=f"{epoch}.{seq}") for seq, data in rows[:100]]
        return dict(
            cursor=batch[-1]["uid"] if batch else f"{epoch}.{start}",
            items=batch,
            more=len(rows) > 100,
            gap=gap,
        )


def warnings(positions, quotes, industries, sectors, now):
    """One notice per position/threshold/day. Never generate proximity after a hit."""
    day = stamp(now)
    out = []
    if not positions:
        return out
    with journal() as con:
        for p in positions:
            code = p["code"]
            q = quotes.get(code, {})
            price = q.get("price", 0)
            if price <= 0 or q.get("quote_day") != day or p.get("quote_status", "live") != "live":
                continue

            def emit(kind, signal, detail, key, hit=False):
                if put(con, day, "notice", f"{code}:{kind}:{key}", {}) and not hit:
                    out.append(
                        dict(
                            code=code,
                            name=p["name"],
                            price=price,
                            pct=q.get("pct", 0),
                            kind=kind,
                            signal=signal,
                            detail=detail,
                            direction="持仓预警",
                            sources=["我的持仓"],
                            time=now.strftime("%H:%M:%S"),
                            adjusted_levels=p.get("adjusted_levels", {}),
                        )
                    )

            for field, label in (("stop_loss", "止损"), ("tp1", "止盈一"), ("tp2", "止盈二")):
                if p.get("corporate_action_status", "ready") != "ready":
                    break
                target = (p.get("adjusted_levels") or p).get(field) or 0
                if target <= 0:
                    continue
                gap = (price - target if field == "stop_loss" else target - price) / target * 100
                if gap <= 1 + 1e-9:
                    emit(
                        "pos_near_" + field,
                        "接近" + label + "线",
                        f"现价 {price}，距{label}价 {target} 还有 {gap:.2f}%（按目标价计算），尚未触发。",
                        str(target),
                        gap <= 0,
                    )
            industry = industries.get(code)
            pct = sectors.get(industry)
            if pct is not None and pct <= -2:
                emit(
                    "pos_sector_weak",
                    "持仓行业走弱",
                    f"{industry} 日涨跌 {pct:+.2f}%，个股 {q.get('pct', 0):+.2f}%。",
                    industry,
                )
    return out


def dec(n):
    return Decimal(str(n))


def performance(snapshot, previous, fills, dividends=None):
    """Reconcile previous close + net fills against observed end quantities."""
    start = {c: p["shares"] for c, p in previous.items()}
    end = {c: p["shares"] for c, p in snapshot.items()}
    net = Counter()
    bought = sold = fees = Decimal(0)
    notes = []
    for f in fills:
        qty = f["qty"]
        net[f["code"]] += qty
        if not f.get("price"):
            return None, None, ["缺少成交价"]
        if qty > 0:
            bought += qty * dec(f["price"])
        else:
            sold -= qty * dec(f["price"])
        if f.get("fee") is None:
            notes.append("未填费用按零估算")
        fees += dec(f.get("fee") or 0)
    opening = closing = cash_dividends = Decimal(0)
    for code in set(start) | set(end) | set(net):
        current = snapshot.get(code, {})
        count = end.get(code, 0) - net[code]
        if count < 0 or (code in start and count != start[code]):
            return None, None, ["持仓数量与流水不符"]
        if count:
            initial = previous.get(code, {}).get("close")
            if initial:
                cash_dividends += count * dec((dividends or {}).get(code, 0))
            if not initial:
                initial = current.get("prev_close")
                notes.append("缺少上日快照，采用行情昨收估算")
            if not initial:
                return None, None, ["缺少上日收盘价"]
            opening += count * dec(initial)
        if end.get(code):
            if not current.get("close"):
                return None, None, ["缺少当日收盘报价"]
            closing += end[code] * dec(current["close"])
    amount = closing + sold + cash_dividends - opening - bought - fees
    basis = opening + bought
    return (
        float(round(amount, 2)),
        float(round(amount / basis * 100, 2)) if basis else None,
        sorted(set(notes)),
    )


def plans(positions, watch):
    lines = []
    for p in positions:
        lv = p.get("adjusted_levels") or p
        if p.get("corporate_action_status", "ready") == "ready":
            lines.append(f"{p['name']}  止损 {lv['stop_loss']}  止盈 {lv['tp1']} / {lv['tp2']}")
        else:
            lines.append(f"{p['name']} 公司行动数据待核验")
    for w in watch:
        targets = "  ".join(
            f"{label} {w[key]}"
            for key, label in (
                ("buy_low", "下限"),
                ("buy_high", "上限"),
                ("take_profit", "止盈"),
                ("stop_loss", "止损"),
            )
            if w.get(key)
        )
        lines.append(f"{w.get('name') or w['code']}  {targets or '未设目标'}")
    return lines or ["暂无持仓和自选"]


def publish(now, kind, prev_day, positions, watch, quotes, indices, distributions=None):
    day = stamp(now)
    with journal() as con:
        con.execute("BEGIN IMMEDIATE")
        if records(con, day, kind):
            return
        previous = next(iter(records(con, prev_day, "snapshot")), {})
        lines = [f"交易日 {day} · 北京时间 {now:%H:%M}"]
        summary = f"持仓 {len(positions)} 只 · 自选 {len(watch)} 只"
        metrics = {}
        if kind == "brief_open":
            title = "盘前简报"
            lines.append(f"上个交易日 {prev_day} · 持仓 {len(positions)} 只 · 自选 {len(watch)} 只")
            for p in positions:
                price = previous.get(p["code"], {}).get("close")
                if not price:
                    lines.append(p["name"] + " 缺少上日快照")
                    continue
                if p.get("corporate_action_status", "ready") != "ready":
                    continue
                lv = p.get("adjusted_levels") or p
                prior = (distributions or {}).get(p["code"], ())
                cash = sum(e["cash_per_share"] for e in prior if e["ex_date"] == day)
                comparable = price - cash
                if lv["stop_loss"] > 0 and comparable <= lv["stop_loss"] * 1.01:
                    lines.append(f"{p['name']} 昨收 {price}，已接近或低于止损线")
                elif lv["tp1"] > 0 and comparable >= lv["tp1"] * 0.99:
                    lines.append(f"{p['name']} 昨收 {price}，已接近或高于止盈一")
            lines.append("今日关注与计划")
        else:
            title = "收盘日报"
            snapshot = {}
            for p in positions:
                q = quotes.get(p["code"], {})
                valid = q.get("quote_day") == day and q.get("quote_time", "") >= "1500"
                snapshot[p["code"]] = dict(
                    shares=p["shares"],
                    close=q.get("price") if valid else None,
                    prev_close=q.get("prev_close") if valid else None,
                )
            fills = records(con, day, "trade")
            ex_cash = {code: sum(e["cash_per_share"] for e in events if e["ex_date"] == day)
                       for code, events in (distributions or {}).items()}
            amount, pct, notes = performance(snapshot, previous, fills, ex_cash)
            bench = next(
                (
                    q["pct"]
                    for q in indices
                    if q.get("code") == "000001"
                    and q.get("quote_day") == day
                    and q.get("quote_time", "") >= "1500"
                    and q.get("price", 0) > 0
                ),
                None,
            )
            metrics = dict(amount=amount, pct=pct, estimated=bool(notes), benchmark=bench)
            lines.append(f"基准日 {prev_day} · 收盘持仓 {len(positions)} 只 · 交易 {len(fills)} 笔")
            lines.append(
                "今日盈亏缺失"
                if amount is None
                else f"今日盈亏{'（估算）' if notes else ''} {amount:+,.2f} 元"
            )
            lines.extend(notes)
            if pct is not None:
                lines.append(f"持仓收益率 {pct:+.2f}%（按期初市值加当日买入额）")
            lines.append("上证指数缺少收盘报价" if bench is None else f"上证指数 {bench:+.2f}%")
            if bench is not None and pct is not None:
                lines.append(f"相对上证 {pct - bench:+.2f} 个百分点")
            for f in fills:
                fee = f["fee"] if f["fee"] is not None else "未填"
                lines.append(f"{f['name']} {f['qty']:+d} 股 × {f['price'] or '缺失'}，费用 {fee}")
            alerts = records(con, day, "alert")
            warns = sum(a["kind"].startswith("pos_near_") or a["kind"] == "pos_sector_weak" for a in alerts)
            summary += f" · 交易 {len(fills)} 笔 · 当日提醒 {len(alerts)} 条"
            lines.extend([f"当日服务端记录提醒 {len(alerts)} 条，其中预警 {warns} 条", "下个交易日关注"])
            put(con, day, "snapshot", "close", snapshot)
        lines.extend(plans(positions, watch))
        event = dict(
            kind=kind,
            signal=title,
            name=day,
            code="",
            sources=["行情助手"],
            event_ts=now.timestamp(),
            detail="\n".join(lines),
            summary=summary,
            metrics=metrics,
            report_day=day,
        )
        put(con, day, kind, "report", event)
        con.execute("DELETE FROM events WHERE day<?", (stamp(now - timedelta(days=45)),))
