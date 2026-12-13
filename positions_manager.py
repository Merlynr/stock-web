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
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
POSITIONS_FILE = os.path.join(WEB_DIR, "positions.json")
TRADE_REVIEWS_FILE = os.path.join(WEB_DIR, "trade_reviews.json")
_LOCK = threading.RLock()


def _norm_code(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[-6:] if len(digits) >= 6 else ""


def _parse_float(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if v == v else default
    except (TypeError, ValueError):
        return default


def _parse_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def count_trading_days_held(buy_date_str: str, today_str: str | None = None) -> int:
    """估算从买入日到今天的持仓交易日天数（按周一至周五统计，不含买入当日）。"""
    try:
        d0 = datetime.strptime(str(buy_date_str)[:10], "%Y-%m-%d").date()
        d1 = (
            datetime.strptime(str(today_str)[:10], "%Y-%m-%d").date()
            if today_str
            else date.today()
        )
    except ValueError:
        return 0
    if d1 <= d0:
        return 0
    cnt = 0
    cur = d0 + timedelta(days=1)
    while cur <= d1:
        if cur.weekday() < 5:
            cnt += 1
        cur += timedelta(days=1)
    return cnt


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
                out.append({
                    "code": c,
                    "name": str(it.get("name") or c).strip(),
                    "buy_price": round(bp, 3),
                    "buy_date": str(it.get("buy_date") or date.today().isoformat())[:10],
                    "shares": max(100, _parse_int(it.get("shares"), 100)),
                    "tp1": round(_parse_float(it.get("tp1"), bp * 1.06), 2),
                    "tp2": round(_parse_float(it.get("tp2"), bp * 1.12), 2),
                    "stop_loss": round(_parse_float(it.get("stop_loss"), bp * 0.96), 2),
                    "trailing_pct": max(0.0, round(_parse_float(it.get("trailing_pct"), 3.0), 2)),
                    "time_stop_days": max(1, _parse_int(it.get("time_stop_days"), 5)),
                    "peak_price": round(max(bp, _parse_float(it.get("peak_price"), bp)), 3),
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


def upsert_position(payload: dict[str, Any], path: str = POSITIONS_FILE) -> list[dict[str, Any]]:
    code = _norm_code(payload.get("code", ""))
    buy_price = _parse_float(payload.get("buy_price"), 0.0)
    if not code or buy_price <= 0:
        raise ValueError("需要有效的6位股票代码和大于0的买入价")

    buy_date = str(payload.get("buy_date") or date.today().isoformat())[:10]
    try:
        datetime.strptime(buy_date, "%Y-%m-%d")
    except ValueError:
        raise ValueError("买入日期格式需为 YYYY-MM-DD")

    shares = max(100, _parse_int(payload.get("shares"), 100))
    tp1 = _parse_float(payload.get("tp1"), round(buy_price * 1.06, 2))
    tp2 = _parse_float(payload.get("tp2"), round(buy_price * 1.12, 2))
    stop_loss = _parse_float(payload.get("stop_loss"), round(buy_price * 0.96, 2))
    trailing_pct = max(0.0, _parse_float(payload.get("trailing_pct"), 3.0))
    time_stop_days = max(1, _parse_int(payload.get("time_stop_days"), 5))

    with _LOCK:
        items = load_positions(path)
        existing = next((it for it in items if it["code"] == code), None)
        name = str(payload.get("name") or (existing["name"] if existing else code)).strip() or code
        prev_peak = existing["peak_price"] if existing else buy_price
        record = {
            "code": code,
            "name": name,
            "buy_price": round(buy_price, 3),
            "buy_date": buy_date,
            "shares": shares,
            "tp1": round(tp1, 2),
            "tp2": round(tp2, 2),
            "stop_loss": round(stop_loss, 2),
            "trailing_pct": round(trailing_pct, 2),
            "time_stop_days": time_stop_days,
            "peak_price": round(max(buy_price, prev_peak), 3),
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
) -> list[dict[str, Any]]:
    bp = _parse_float(pos.get("buy_price"), 0.0)
    sp = _parse_float(sell_price, 0.0)
    pnl_pct = round((sp / bp - 1.0) * 100.0, 2) if sp > 0 and bp > 0 else None
    entry = {
        "code": str(pos.get("code") or ""),
        "name": str(pos.get("name") or pos.get("code") or ""),
        "buy_price": bp,
        "buy_date": str(pos.get("buy_date") or ""),
        "sell_price": round(sp, 3) if sp > 0 else None,
        "pnl_pct": pnl_pct,
        "held_days": count_trading_days_held(str(pos.get("buy_date") or ""), date.today().isoformat()),
        "reason": str(reason or "").strip() or "手动平仓",
        "closed_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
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
) -> list[dict[str, Any]]:
    c = _norm_code(code)
    with _LOCK:
        cur_items = load_positions(path)
        removed = next((it for it in cur_items if it["code"] == c), None)
        items = [it for it in cur_items if it["code"] != c]
        save_positions(items, path)
        _LAST_NOTIFIED_SNAPSHOT.pop(c, None)
        if removed is not None:
            record_trade_review(removed, sell_price=sell_price, reason=reason, path=review_path)
        return items


def evaluate_positions(
    quotes: dict[str, dict[str, Any]],
    cooldown_map: dict[str, float],
    today_str: str | None = None,
    path: str = POSITIONS_FILE,
    cooldown_secs: float = 600.0,
    change_state: dict[str, dict[str, float]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """结合实时报价评估全部持仓，更新最高价并返回 (enriched_positions, new_alerts)。"""
    state_map = _LAST_NOTIFIED_SNAPSHOT if change_state is None else change_state
    with _LOCK:
        items = load_positions(path)
        if not items:
            return [], []

        now_ts = time.time()
        now_str = datetime.now().strftime("%H:%M:%S")
        today_iso = today_str or date.today().isoformat()
        dirty = False
        enriched: list[dict[str, Any]] = []
        alerts: list[dict[str, Any]] = []

        for it in items:
            code = it["code"]
            q = quotes.get(code) or {}
            price = _parse_float(q.get("price"), 0.0)
            high = _parse_float(q.get("high"), 0.0)
            pct = _parse_float(q.get("pct"), 0.0)
            vol_ratio = _parse_float(q.get("vol_ratio"), 0.0)
            turnover = _parse_float(q.get("turnover"), 0.0)
            if q.get("name") and it["name"] == code:
                it["name"] = str(q["name"])
                dirty = True

            if price > 0:
                new_peak = max(it["peak_price"], price, high)
                if new_peak > it["peak_price"]:
                    it["peak_price"] = round(new_peak, 3)
                    dirty = True

            bp = it["buy_price"]
            held_days = count_trading_days_held(it["buy_date"], today_iso)
            pnl_pct = round((price / bp - 1.0) * 100.0, 2) if price > 0 and bp > 0 else 0.0
            pnl_amount = round((price - bp) * it["shares"], 2) if price > 0 else 0.0

            row = {
                **it,
                "current_price": price,
                "day_pct": pct,
                "pnl_pct": pnl_pct,
                "pnl_amount": pnl_amount,
                "held_days": held_days,
            }
            enriched.append(row)

            if price <= 0:
                continue

            triggered: list[tuple[str, str, str, str]] = []
            if it["stop_loss"] > 0 and price <= it["stop_loss"]:
                triggered.append((
                    "pos_sl", "持仓卖出/风控", "持仓触及硬止损",
                    f"现价 {price} 跌破止损线 {it['stop_loss']}（成本 {bp}，浮亏 {pnl_pct:+.2f}%）",
                ))
            elif it["tp2"] > 0 and price >= it["tp2"]:
                triggered.append((
                    "pos_tp2", "持仓止盈", "持仓达到止盈2",
                    f"现价 {price} 突破止盈2 {it['tp2']}（成本 {bp}，浮盈 {pnl_pct:+.2f}%）",
                ))
            elif it["tp1"] > 0 and price >= it["tp1"]:
                triggered.append((
                    "pos_tp1", "持仓止盈", "持仓达到止盈1",
                    f"现价 {price} 达到止盈1 {it['tp1']}（成本 {bp}，浮盈 {pnl_pct:+.2f}%），可分批减仓",
                ))

            # 移动止盈：曾经盈利>=3% 且从最高价回撤>=trailing_pct%
            if it["trailing_pct"] > 0 and it["peak_price"] >= bp * 1.03:
                dd_from_peak = (it["peak_price"] - price) / it["peak_price"] * 100.0
                if dd_from_peak >= it["trailing_pct"]:
                    triggered.append((
                        "pos_trailing", "持仓止盈", "移动止盈触发",
                        f"从持仓最高 {it['peak_price']} 回撤 {dd_from_peak:.2f}%（阈值 {it['trailing_pct']}%），当前浮盈 {pnl_pct:+.2f}%",
                    ))

            # 时间止损：持有满 time_stop_days 个交易日且浮盈<3%
            if held_days >= it["time_stop_days"] and pnl_pct < 3.0:
                triggered.append((
                    "pos_time", "持仓卖出/风控", "时间止损到期",
                    f"已持有 {held_days} 个交易日（上限 {it['time_stop_days']} 日），当前浮盈 {pnl_pct:+.2f}% 未走强",
                ))

            # 持仓明显变化通知：浮盈亏率相对上次通知变化 >= 2.0% 或持仓最高价突破 >= 1.5%
            prev_snap = state_map.get(code)
            if prev_snap is None:
                state_map[code] = {"price": price, "pnl_pct": pnl_pct, "peak_price": it["peak_price"]}
            else:
                pnl_delta = round(pnl_pct - prev_snap.get("pnl_pct", pnl_pct), 2)
                prev_peak = prev_snap.get("peak_price", 0.0)
                if abs(pnl_delta) >= 2.0:
                    sig_name = "持仓浮盈明显走强" if pnl_delta > 0 else "持仓浮盈明显回落"
                    triggered.append((
                        "pos_change", "持仓异动", sig_name,
                        f"浮盈从 {prev_snap['pnl_pct']:+.2f}% 变为 {pnl_pct:+.2f}%（变化 {pnl_delta:+.2f}%），现价 {price}",
                    ))
                    state_map[code] = {"price": price, "pnl_pct": pnl_pct, "peak_price": it["peak_price"]}
                elif prev_peak > 0 and it["peak_price"] >= prev_peak * 1.015:
                    triggered.append((
                        "pos_new_high", "持仓异动", "持仓创阶段新高",
                        f"最高价由 {prev_peak} 抬升至 {it['peak_price']}，当前现价 {price}（浮盈 {pnl_pct:+.2f}%）",
                    ))
                    state_map[code] = {"price": price, "pnl_pct": pnl_pct, "peak_price": it["peak_price"]}

            for kind, direction, signal, detail in triggered:
                ckey = f"pos:{code}:{kind}"
                if now_ts - cooldown_map.get(ckey, 0.0) < cooldown_secs:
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
                    "direction": direction,
                    "signal": signal,
                    "detail": detail,
                })

        if dirty:
            save_positions(items, path)
        return enriched, alerts
