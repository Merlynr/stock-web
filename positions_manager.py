"""真实持仓管理与四重卖出提醒模块（零第三方依赖）。

支持：
1. 持久化存储真实持仓（code, name, buy_price, buy_date, shares, tp1, tp2, stop_loss, trailing_pct, time_stop_days, peak_price）
2. 随实时行情自动更新持仓最高价（peak_price）与浮盈亏
3. 四重卖出信号检测：
   - 硬止损 (price <= stop_loss)
   - 止盈目标1 / 止盈目标2 (price >= tp1 / tp2)
   - 移动止盈 (曾盈利>=3%且从peak_price回撤>=trailing_pct%)
   - 时间止损 (持仓交易日>=time_stop_days且浮盈<3%)
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import market_quotes

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
POSITIONS_FILE = os.path.join(WEB_DIR, "positions.json")
TRADE_REVIEWS_FILE = os.path.join(WEB_DIR, "trade_reviews.json")
_LOCK = threading.RLock()
_CST = timezone(timedelta(hours=8))
_QUOTE_FIELDS = ("price", "high", "pct", "vol_ratio", "turnover", "name", "quote_day", "quote_time", "quote_second")
_RISK_LABELS = {
    "pos_sl": "持仓触及硬止损", "pos_tp1": "持仓达到止盈1", "pos_tp2": "持仓达到止盈2",
    "pos_trailing": "移动止盈触发", "pos_time": "时间止损到期",
}


def _norm_code(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[-6:] if len(digits) >= 6 else ""


def _parse_float(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _parse_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError, OverflowError):
        return default


def count_trading_days_held(
    buy_date_str: str, today_str: str | None = None,
    is_holiday: Callable[[datetime], bool] | None = None,
) -> int:
    """Count sessions after purchase, through the valuation date."""
    try:
        d0 = datetime.strptime(str(buy_date_str)[:10], "%Y-%m-%d").date()
        d1 = (
            datetime.strptime(str(today_str)[:10], "%Y-%m-%d").date()
            if today_str
            else datetime.now(_CST).date()
        )
    except ValueError:
        return 0
    if d1 <= d0:
        return 0
    cnt = 0
    cur = d0 + timedelta(days=1)
    while cur <= d1:
        if cur.weekday() < 5 and not (is_holiday and is_holiday(datetime.combine(cur, datetime.min.time()))):
            cnt += 1
        cur += timedelta(days=1)
    return cnt


def _position_lots(raw: dict[str, Any], buy_date: str, shares: int) -> list[dict[str, Any]]:
    lots = []
    for lot in raw.get("lots") or []:
        if not isinstance(lot, dict):
            continue
        try:
            day = date.fromisoformat(str(lot["date"])).isoformat()
        except (KeyError, ValueError):
            continue
        qty = _parse_int(lot.get("shares"))
        price = _parse_float(lot.get("price"))
        if qty > 0:
            lots.append({"date": day, "shares": qty, "price": price})
    if not lots or sum(lot["shares"] for lot in lots) != shares:
        return [{"date": buy_date, "shares": shares, "price": _parse_float(raw.get("buy_price"))}]
    return sorted(lots, key=lambda lot: lot["date"])


def _resize_lots(existing, shares, buy_date, buy_price, fill_date, fill_price):
    if not existing:
        return [{"date": buy_date, "shares": shares, "price": buy_price}]
    lots = [dict(lot) for lot in existing["lots"]]
    delta = shares - existing["shares"]
    if delta > 0:
        lots.append({"date": fill_date, "shares": delta, "price": fill_price})
    elif delta < 0:
        remaining = -delta
        for lot in lots:
            sold = min(remaining, lot["shares"])
            lot["shares"] -= sold
            remaining -= sold
        lots = [lot for lot in lots if lot["shares"]]
    elif len(lots) == 1:
        lots[0].update(date=buy_date, price=buy_price)
    return lots


def load_positions(path: str = POSITIONS_FILE) -> list[dict[str, Any]]:
    with _LOCK:
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                return []
            out = []
            for it in data:
                if not isinstance(it, dict):
                    continue
                c = _norm_code(it.get("code", ""))
                bp = _parse_float(it.get("buy_price"), 0.0)
                if not c or bp <= 0:
                    continue
                buy_date = str(it.get("buy_date") or datetime.now(_CST).date().isoformat())[:10]
                shares = max(1, _parse_int(it.get("shares"), 100))
                out.append({
                    "code": c,
                    "name": str(it.get("name") or c).strip(),
                    "buy_price": round(bp, 3),
                    "buy_date": buy_date,
                    "shares": shares,
                    "lots": _position_lots(it, buy_date, shares),
                    "tp1": round(_parse_float(it.get("tp1"), bp * 1.06), 2),
                    "tp2": round(_parse_float(it.get("tp2"), bp * 1.12), 2),
                    "stop_loss": round(_parse_float(it.get("stop_loss"), bp * 0.96), 2),
                    "trailing_pct": max(0.0, round(_parse_float(it.get("trailing_pct"), 3.0), 2)),
                    "time_stop_days": max(1, _parse_int(it.get("time_stop_days"), 5)),
                    "peak_price": round(max(bp, _parse_float(it.get("peak_price"), bp)), 3),
                    "peak_day": str(it.get("peak_day") or ""),
                    "position_changed_day": str(it.get("position_changed_day") or buy_date),
                    "alert_state": it.get("alert_state") if isinstance(it.get("alert_state"), dict) else {},
                    "last_quote": it.get("last_quote") if isinstance(it.get("last_quote"), dict) else {},
                })
            return out
        except Exception:
            return []


def save_positions(items: list[dict[str, Any]], path: str = POSITIONS_FILE) -> None:
    with _LOCK:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def upsert_position(
    payload: dict[str, Any], path: str = POSITIONS_FILE, *, fill_date: str | None = None,
) -> list[dict[str, Any]]:
    code = _norm_code(payload.get("code", ""))
    buy_price = _parse_float(payload.get("buy_price"), 0.0)
    if not code or buy_price <= 0:
        raise ValueError("需要有效的6位股票代码和大于0的买入价")

    fill_date = fill_date or datetime.now(_CST).date().isoformat()
    with _LOCK:
        items = load_positions(path)
        existing = next((it for it in items if it["code"] == code), None)
        prior = existing or {}
        buy_date = str(payload.get("buy_date") or prior.get("buy_date") or fill_date)[:10]
        try:
            datetime.strptime(buy_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("买入日期格式需为 YYYY-MM-DD") from exc
        shares = max(1, _parse_int(payload.get("shares"), prior.get("shares", 100)))
        tp1 = _parse_float(payload.get("tp1"), prior.get("tp1", buy_price * 1.06))
        tp2 = _parse_float(payload.get("tp2"), prior.get("tp2", buy_price * 1.12))
        stop_loss = _parse_float(payload.get("stop_loss"), prior.get("stop_loss", buy_price * 0.96))
        trailing_pct = max(0.0, _parse_float(payload.get("trailing_pct"), prior.get("trailing_pct", 3.0)))
        time_stop_days = max(1, _parse_int(payload.get("time_stop_days"), prior.get("time_stop_days", 5)))
        name = str(payload.get("name") or prior.get("name") or code).strip() or code
        prev_peak = prior.get("peak_price", buy_price)
        fill_price = _parse_float(payload.get("fill_price"))
        lots = _resize_lots(existing, shares, buy_date, buy_price, fill_date, fill_price)
        if existing and buy_price == existing["buy_price"]:
            added = shares - existing["shares"]
            if added > 0 and fill_price > 0:
                buy_price = (buy_price * existing["shares"] + fill_price * added) / shares
            elif added < 0 and all(lot["price"] > 0 for lot in existing["lots"]):
                lot_cost = sum(lot["price"] * lot["shares"] for lot in existing["lots"])
                if abs(lot_cost / existing["shares"] - buy_price) < 0.00051:
                    buy_price = sum(lot["price"] * lot["shares"] for lot in lots) / shares
        # The form's cost remains the brokerage cost basis. Lots preserve entitlement and sellability.
        reset_peak = existing and (shares != existing["shares"] or buy_date != existing["buy_date"])
        record = {
            "code": code,
            "name": name,
            "buy_price": round(buy_price, 3),
            "buy_date": lots[0]["date"],
            "shares": shares,
            "lots": lots,
            "tp1": round(tp1, 2),
            "tp2": round(tp2, 2),
            "stop_loss": round(stop_loss, 2),
            "trailing_pct": round(trailing_pct, 2),
            "time_stop_days": time_stop_days,
            "peak_price": round(buy_price if reset_peak else max(buy_price, prev_peak), 3),
            "peak_day": fill_date if reset_peak else prior.get("peak_day", buy_date),
            "position_changed_day": fill_date if reset_peak else prior.get("position_changed_day", buy_date),
            "alert_state": prior.get("alert_state", {}),
            "last_quote": prior.get("last_quote", {}),
        }
        if existing is not None:
            idx = items.index(existing)
            items[idx] = record
        else:
            items.insert(0, record)
        save_positions(items, path)
        return items


_LAST_NOTIFIED_SNAPSHOT: dict[str, dict[str, float]] = {}


def load_trade_reviews(limit: int = 30, path: str = TRADE_REVIEWS_FILE) -> list[dict[str, Any]]:
    with _LOCK:
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data[:limit] if isinstance(data, list) else []
        except Exception:
            return []


def record_trade_review(
    pos: dict[str, Any],
    sell_price: float | None = None,
    reason: str = "",
    path: str = TRADE_REVIEWS_FILE,
    *,
    events=(),
    is_holiday: Callable[[datetime], bool] | None = None,
) -> list[dict[str, Any]]:
    bp = _parse_float(pos.get("buy_price"), 0.0)
    sp = _parse_float(sell_price, 0.0)
    now = datetime.now(_CST)
    today = now.date().isoformat()
    shares = max(1, _parse_int(pos.get("shares"), 1))
    lots = _position_lots(pos, pos["buy_date"], shares) if pos.get("buy_date") else []
    gross_cash = sum(e["cash_per_share"] * e["eligible_shares"] for e in cash_dividends(lots, events, today))
    pnl_pct = round(((sp + gross_cash / shares) / bp - 1.0) * 100.0, 2) if sp > 0 and bp > 0 else None
    pnl_amount = round((sp - bp) * shares + gross_cash, 2) if sp > 0 and bp > 0 else 0.0
    entry = {
        "code": str(pos.get("code") or ""),
        "name": str(pos.get("name") or pos.get("code") or ""),
        "shares": shares,
        "buy_price": bp,
        "buy_date": str(pos.get("buy_date") or ""),
        "sell_price": round(sp, 3) if sp > 0 else None,
        "pnl_pct": pnl_pct,
        "pnl_amount": pnl_amount,
        "held_days": count_trading_days_held(str(pos.get("buy_date") or ""), today, is_holiday),
        "dividend_cash": round(gross_cash, 2),
        "reason": str(reason or "").strip() or "手动平仓",
        "closed_at": now.strftime("%Y-%m-%d %H:%M"),
    }
    with _LOCK:
        reviews = load_trade_reviews(limit=100, path=path)
        reviews.insert(0, entry)
        del reviews[100:]
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(reviews, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return reviews


def remove_position(
    code: str,
    path: str = POSITIONS_FILE,
    sell_price: float | None = None,
    reason: str = "",
    review_path: str = TRADE_REVIEWS_FILE,
    *,
    events=(),
    is_holiday: Callable[[datetime], bool] | None = None,
) -> list[dict[str, Any]]:
    c = _norm_code(code)
    with _LOCK:
        cur_items = load_positions(path)
        removed = next((it for it in cur_items if it["code"] == c), None)
        items = [it for it in cur_items if it["code"] != c]
        save_positions(items, path)
        _LAST_NOTIFIED_SNAPSHOT.pop(c, None)
        if removed is not None:
            record_trade_review(removed, sell_price=sell_price, reason=reason, path=review_path,
                                events=events, is_holiday=is_holiday)
        return items


def cash_dividends(lots, events, day):
    """Return gross entitlements for the shares still represented by these lots."""
    credited = []
    for event in events:
        if event["ex_date"] > day:
            continue
        eligible = sum(lot["shares"] for lot in lots if lot["date"] <= event["record_date"])
        if eligible:
            credited.append({**event, "eligible_shares": eligible})
    return credited


def next_trading_date(day, is_holiday):
    current = date.fromisoformat(day) + timedelta(days=1)
    while current.weekday() >= 5 or (is_holiday and is_holiday(datetime.combine(current, datetime.min.time()))):
        current += timedelta(days=1)
    return current.isoformat()


def _position_quote(quote, retained, now, live):
    """Select a reference price without promoting it to an actionable quote."""
    stamp = market_quotes.quote_stamp(quote)
    last = market_quotes.quote_stamp(retained)
    received = stamp is not None and stamp <= now and _parse_float(quote.get("price")) > 0
    if received and (last is None or stamp >= last):
        if live and market_quotes.is_current(quote, now):
            return quote, "live"
        if not live:
            return quote, "closed"
        return retained or quote, "stale"
    if retained and last is not None and last <= now:
        return retained, "stale" if live else "closed"
    return {}, "missing"


def evaluate_positions(
    quotes: dict[str, dict[str, Any]],
    cooldown_map: dict[str, float],
    today_str: str | None = None,
    path: str = POSITIONS_FILE,
    cooldown_secs: float = 600.0,
    change_state: dict[str, dict[str, float]] | None = None,
    *,
    dividends: dict[str, dict[str, Any]] | None = None,
    is_holiday: Callable[[datetime], bool] | None = None,
    alerts_enabled: bool = True,
    quote_now: datetime | None = None,
    market_live: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """结合实时报价评估全部持仓，更新最高价并返回 (enriched_positions, new_alerts)。"""
    state_map = _LAST_NOTIFIED_SNAPSHOT if change_state is None else change_state
    with _LOCK:
        items = load_positions(path)
        if not items:
            return [], []

        now_ts = time.time()
        now = quote_now or datetime.now(_CST)
        now_str = now.strftime("%H:%M:%S")
        today_iso = today_str or now.date().isoformat()
        dirty = False
        enriched: list[dict[str, Any]] = []
        alerts: list[dict[str, Any]] = []

        for it in items:
            code = it["code"]
            q = quotes.get(code) or {}
            if quote_now is None:
                # Explicit-date evaluations may use historical inputs without tick timestamps.
                status = "live" if _parse_float(q.get("price")) > 0 and q.get("quote_day", today_iso) == today_iso else "missing"
            else:
                q, status = _position_quote(q, it["last_quote"], quote_now, market_live)
                if status in ("live", "closed"):
                    snapshot_quote = {field: q[field] for field in _QUOTE_FIELDS if field in q}
                    if snapshot_quote != it["last_quote"]:
                        it["last_quote"] = snapshot_quote
                        dirty = True
            price = _parse_float(q.get("price"), 0.0)
            high = _parse_float(q.get("high"), 0.0)
            pct = _parse_float(q.get("pct"), 0.0)
            vol_ratio = _parse_float(q.get("vol_ratio"), 0.0)
            turnover = _parse_float(q.get("turnover"), 0.0)
            if q.get("name") and it["name"] == code:
                it["name"] = str(q["name"])
                dirty = True

            bp = it["buy_price"]
            lots = it["lots"]
            held_days = count_trading_days_held(it["buy_date"], today_iso, is_holiday)
            tradable_lots = [lot for lot in lots if lot["date"] < today_iso]
            sellable = sum(lot["shares"] for lot in tradable_lots)
            locked = it["shares"] - sellable
            view_day = min(q.get("quote_day") or today_iso, today_iso)
            fresh_quote = status == "live"
            div_data = (dividends or {}).get(code, {})
            events = div_data.get("events", [])
            corporate_state = div_data.get("status", "ready" if dividends is None else "unavailable")
            prefix = str(q.get("name") or "").upper()[:2]
            if prefix in ("XD", "XR", "DR") and not any(event["ex_date"] == view_day for event in events):
                corporate_state = "unavailable"
            credits = cash_dividends(lots, events, view_day)
            gross_cash = sum(event["cash_per_share"] * event["eligible_shares"] for event in credits)
            cash_per_share = gross_cash / it["shares"]
            unsupported = any(
                event.get("share_change") and event["ex_date"] <= view_day
                and it["buy_date"] <= event["record_date"] for event in events
            )
            if unsupported or prefix in ("XR", "DR"):
                corporate_state = "share_change"
            settled = corporate_state == "ready"
            comparable_price = price + cash_per_share
            peak_credits = cash_dividends(lots, events, it["peak_day"] or "")
            peak_cash = sum(event["cash_per_share"] * event["eligible_shares"] for event in peak_credits) / it["shares"]
            peak = it["peak_price"] + peak_cash
            if fresh_quote and settled:
                # An entire day's high can precede a same-day purchase or position edit.
                use_high = not locked and it["position_changed_day"] != today_iso
                observed = max(price, high) if use_high else price
                if observed + cash_per_share > peak:
                    it["peak_price"] = round(observed, 3)
                    it["peak_day"] = today_iso
                    peak = observed + cash_per_share
                    dirty = True

            pnl_pct = round((comparable_price / bp - 1.0) * 100.0, 2) if price > 0 else 0.0
            pnl_amount = round((comparable_price - bp) * it["shares"], 2) if price > 0 else 0.0
            adjusted = {key: round(max(0.0, it[key] - cash_per_share), 3) for key in ("stop_loss", "tp1", "tp2")}

            row = {
                **it,
                "current_price": price,
                "day_pct": pct,
                "pnl_pct": pnl_pct,
                "pnl_amount": pnl_amount,
                "held_days": held_days,
                "sellable_shares": sellable,
                "locked_shares": locked,
                "next_sell_date": next_trading_date(max(today_iso, it["buy_date"]), is_holiday) if locked else None,
                "dividend_cash": round(gross_cash, 2),
                "dividend_per_share": round(cash_per_share, 6),
                "dividend_events": credits,
                "corporate_action_status": corporate_state,
                "adjusted_levels": adjusted,
                "adjusted_peak_price": round(max(0.0, peak - cash_per_share), 3),
                "quote_day": q.get("quote_day"),
                "quote_time": q.get("quote_time"),
                "quote_second": q.get("quote_second"),
                "quote_status": status,
                "last_confirmed_risk": [_RISK_LABELS[kind] for kind in it["alert_state"] if kind in _RISK_LABELS],
            }
            enriched.append(row)

            if not fresh_quote or not settled:
                continue

            triggered: list[tuple[str, str, str, str]] = []
            if it["stop_loss"] > 0 and comparable_price <= it["stop_loss"] + 1e-9:
                triggered.append((
                    "pos_sl", "持仓卖出/风控", "持仓触及硬止损",
                    f"现价 {price} 触及止损线 {adjusted['stop_loss']:.3f}（含息盈亏 {pnl_pct:+.2f}%）",
                ))
            elif it["tp2"] > 0 and comparable_price >= it["tp2"] - 1e-9:
                triggered.append((
                    "pos_tp2", "持仓止盈", "持仓达到止盈2",
                    f"现价 {price} 达到止盈2 {adjusted['tp2']:.3f}（含息盈亏 {pnl_pct:+.2f}%）",
                ))
            elif it["tp1"] > 0 and comparable_price >= it["tp1"] - 1e-9:
                triggered.append((
                    "pos_tp1", "持仓止盈", "持仓达到止盈1",
                    f"现价 {price} 达到止盈1 {adjusted['tp1']:.3f}（含息盈亏 {pnl_pct:+.2f}%）",
                ))

            # 移动止盈：曾经盈利>=3% 且从最高价回撤>=trailing_pct%
            if it["trailing_pct"] > 0 and peak >= bp * 1.03:
                dd_from_peak = (peak - comparable_price) / peak * 100.0
                if dd_from_peak >= it["trailing_pct"]:
                    triggered.append((
                        "pos_trailing", "持仓止盈", "移动止盈触发",
                        f"从含息最高 {peak:.3f} 回撤 {dd_from_peak:.2f}%（阈值 {it['trailing_pct']}%）",
                    ))

            # 时间止损：持有满 time_stop_days 个交易日且浮盈<3%
            timed_qty = 0
            if held_days >= it["time_stop_days"]:
                for lot in tradable_lots:
                    age = count_trading_days_held(lot["date"], today_iso, is_holiday)
                    lot_cash = sum(event["cash_per_share"] for event in cash_dividends([lot], events, view_day))
                    if age >= it["time_stop_days"] and (price + lot_cash) / (lot["price"] or bp) < 1.03:
                        timed_qty += lot["shares"]
            if timed_qty:
                triggered.append((
                    "pos_time", "持仓卖出/风控", "时间止损到期",
                    f"已持有 {held_days} 个交易日（上限 {it['time_stop_days']} 日），当前浮盈 {pnl_pct:+.2f}% 未走强",
                ))

            # Persist active conditions so a service restart does not resend them.
            active = {kind: timed_qty if kind == "pos_time" else sellable for kind, *_ in triggered}
            row["risk_status"] = [signal for _, _, signal, _ in triggered]
            if not alerts_enabled:
                continue
            previous_active = it["alert_state"]
            if previous_active != active:
                it["alert_state"] = active
                dirty = True

            # 持仓明显变化通知：浮盈亏率相对上次通知变化 >= 2.0% 或持仓最高价突破 >= 1.5%
            snapshot = {"price": price, "pnl_pct": pnl_pct, "peak_price": peak}
            prev_snap = state_map.get(code)
            if prev_snap is None:
                state_map[code] = snapshot
            else:
                pnl_delta = round(pnl_pct - prev_snap.get("pnl_pct", pnl_pct), 2)
                prev_peak = prev_snap.get("peak_price", 0.0)
                if abs(pnl_delta) >= 2.0:
                    sig_name = "持仓浮盈明显走强" if pnl_delta > 0 else "持仓浮盈明显回落"
                    triggered.append((
                        "pos_change", "持仓异动", sig_name,
                        f"浮盈从 {prev_snap['pnl_pct']:+.2f}% 变为 {pnl_pct:+.2f}%（变化 {pnl_delta:+.2f}%），现价 {price}",
                    ))
                    state_map[code] = snapshot
                elif prev_peak > 0 and peak >= prev_peak * 1.015:
                    triggered.append((
                        "pos_new_high", "持仓异动", "持仓创阶段新高",
                        f"含息高点由 {prev_peak:.3f} 抬升至 {peak:.3f}，现价 {price}（盈亏 {pnl_pct:+.2f}%）",
                    ))
                    state_map[code] = snapshot

            for kind, direction, signal, detail in triggered:
                ckey = f"pos:{code}:{kind}"
                available = active.get(kind, sellable)
                if kind in active:
                    if kind in previous_active and previous_active[kind] == available:
                        continue
                    if not available:
                        direction = "T+1 风险提示"
                        signal += "（待可卖）"
                        detail += f"，最早可卖 {row['next_sell_date']}"
                    else:
                        detail += f"，涉及可卖 {available} 股"
                    if credits:
                        detail += f"，已按税前股息 {cash_per_share:.3f} 元/股调整"
                else:
                    if ckey in cooldown_map and now_ts - cooldown_map[ckey] < cooldown_secs:
                        continue
                    cooldown_map[ckey] = now_ts
                alerts.append({
                    "code": code,
                    "name": it["name"],
                    "price": price,
                    "pct": pct,
                    "vol_ratio": vol_ratio,
                    "turnover": turnover,
                    "sources": ["我的持仓"],
                    "time": now_str,
                    "kind": kind,
                    "sellable_shares": available,
                    "adjusted_levels": adjusted,
                    "direction": direction,
                    "signal": signal,
                    "detail": detail,
                })

        if dirty:
            save_positions(items, path)
        return enriched, alerts
