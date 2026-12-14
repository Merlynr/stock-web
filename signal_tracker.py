"""Recommendation signal persistence and forward-return evaluator.

Zero-dependency (Python 3.10+ stdlib only) module that records top recommended
stocks with atomic JSON persistence (max 300 records) and evaluates 1d/3d/5d
forward returns plus take-profit / stop-loss hit outcomes.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable

import strategy_backtest

_MAX_RECORDS = 300

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent / "signal_history.json"
_CST = timezone(timedelta(hours=8))


def _normalize_date(date_str: Any) -> str:
    """Normalize YYYY-MM-DD or YYYYMMDD strings into YYYY-MM-DD."""
    if not isinstance(date_str, str):
        raise ValueError(f"Invalid date_str: {date_str!r}")
    s = date_str.strip()
    if not s:
        raise ValueError("date_str must not be empty")
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    try:
        dt = datetime.strptime(s, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Invalid date format (expected YYYY-MM-DD): {date_str!r}") from exc
    return dt.strftime("%Y-%m-%d")


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def _normalize_buy_zone(raw_zone: Any) -> list[float]:
    if not isinstance(raw_zone, (list, tuple)) or len(raw_zone) < 2:
        return []
    lo = _safe_float(raw_zone[0], 0.0)
    hi = _safe_float(raw_zone[1], 0.0)
    if lo <= 0 and hi <= 0:
        return []
    if lo > hi and hi > 0:
        lo, hi = hi, lo
    return [round(lo, 2), round(hi, 2)]


def _sanitize_signal(raw: Any, fallback_date: str | None = None) -> dict[str, Any] | None:
    """Normalize a single recommendation signal record; return None if invalid."""
    if not isinstance(raw, dict):
        return None
    code = str(raw.get("code") or "").strip()
    if not code:
        return None

    raw_date = raw.get("date") or fallback_date
    if not raw_date:
        return None
    try:
        norm_date = _normalize_date(str(raw_date))
    except ValueError:
        return None

    quote = raw.get("quote") if isinstance(raw.get("quote"), dict) else {}
    trade_plan = raw.get("trade_plan") if isinstance(raw.get("trade_plan"), dict) else {}

    price_raw = raw.get("price") if raw.get("price") is not None else quote.get("price")
    price = round(_safe_float(price_raw, 0.0), 4)
    if price <= 0:
        return None

    buy_zone_raw = raw.get("buy_zone") if raw.get("buy_zone") is not None else trade_plan.get("buy_zone")
    tp_raw = raw.get("take_profit") if raw.get("take_profit") is not None else trade_plan.get("take_profit")
    sl_raw = raw.get("stop_loss") if raw.get("stop_loss") is not None else trade_plan.get("stop_loss")

    return {
        "code": code,
        "name": str(raw.get("name") or "").strip(),
        "date": norm_date,
        "price": price,
        "score": round(_safe_float(raw.get("score"), 0.0), 2),
        "action": str(raw.get("action") or "").strip(),
        "buy_zone": _normalize_buy_zone(buy_zone_raw),
        "take_profit": round(max(0.0, _safe_float(tp_raw, 0.0)), 4),
        "stop_loss": round(max(0.0, _safe_float(sl_raw, 0.0)), 4),
        "captured_at": str(raw.get("captured_at") or ""),
        "entry_confirmed": raw.get("entry_confirmed", trade_plan.get("can_buy")) is True,
        "quote_day": raw.get("quote_day") or quote.get("quote_day"),
        "quote_time": raw.get("quote_time") or quote.get("quote_time"),
        "entry_reason": str(raw.get("entry_reason") or trade_plan.get("entry_reason") or ""),
    }


def _dedup_sort_and_cap(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate by (date, code), sort ascending by (date, code), cap at _MAX_RECORDS."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        cleaned = _sanitize_signal(rec)
        if cleaned is None:
            continue
        key = cleaned["date"], cleaned["code"]
        existing = by_key.get(key)
        if existing and existing["captured_at"]:
            if not cleaned["captured_at"] or existing["entry_confirmed"] or not cleaned["entry_confirmed"]:
                continue
        by_key[key] = cleaned

    ordered = sorted(by_key.values(), key=lambda r: (r["date"], r["code"]))
    if len(ordered) > _MAX_RECORDS:
        ordered = ordered[-_MAX_RECORDS:]
    return ordered


def load_signals(history_path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Load persisted signal history from JSON, recovering cleanly on corruption."""
    path = Path(history_path) if history_path is not None else DEFAULT_HISTORY_PATH
    if not path.exists():
        return []

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []

    if not text.strip():
        return []

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []

    if not isinstance(data, list):
        return []

    return _dedup_sort_and_cap(data)


def save_signals(
    records: list[dict[str, Any]],
    history_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    """Atomically persist deduplicated, sorted signal records (max 300) to JSON."""
    path = Path(history_path) if history_path is not None else DEFAULT_HISTORY_PATH
    cleaned = _dedup_sort_and_cap(records)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=".tmp_signal_history_",
        suffix=".json",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cleaned, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return cleaned


def record_recommendations(
    date_str: str,
    items: list[dict[str, Any]] | None,
    history_path: str | os.PathLike[str] | None = None,
    *,
    captured_at: str = "",
) -> list[dict[str, Any]]:
    """Record recommended stocks for date_str, deduplicated by (date, code)."""
    norm_date = _normalize_date(date_str)
    if captured_at:
        stamp = datetime.fromisoformat(captured_at)
        if stamp.tzinfo is None or stamp.astimezone(_CST).date().isoformat() != norm_date:
            raise ValueError("signal captured outside the requested trading day")
    existing = load_signals(history_path)
    if not items:
        return existing

    new_records: list[dict[str, Any]] = []
    for item in items:
        cleaned = _sanitize_signal(item, fallback_date=norm_date)
        if cleaned is not None:
            cleaned["date"] = norm_date
            if captured_at:
                cleaned["captured_at"] = captured_at
            new_records.append(cleaned)

    if not new_records:
        return existing

    return save_signals(existing + new_records, history_path)


def _normalize_kline_bars(raw_bars: Any, after_date: str) -> list[dict[str, float | str]]:
    """Normalize trading bars, including the signal day as the next session's reference."""
    if not isinstance(raw_bars, list):
        return []
    bars: list[dict[str, float | str]] = []
    for bar in raw_bars:
        if not isinstance(bar, dict):
            continue
        raw_d = bar.get("date")
        if not raw_d:
            continue
        try:
            norm_d = _normalize_date(str(raw_d))
        except ValueError:
            continue
        if norm_d < after_date:
            continue
        close = _safe_float(bar.get("close"), 0.0)
        if close <= 0:
            continue
        high = _safe_float(bar.get("high"), close)
        low = _safe_float(bar.get("low"), close)
        bars.append(
            {
                "date": norm_d,
                "open": _safe_float(bar.get("open")),
                "close": close,
                "high": high if high > 0 else close,
                "low": low if low > 0 else close,
                "volume": _safe_float(bar.get("volume")) if bar.get("volume") is not None else None,
            }
        )
    bars.sort(key=lambda b: str(b["date"]))
    return bars


def _evaluate_single_signal(rec, bars, events=(), next_session=None):
    """Simulate the next-session opening entry and exits from T+1 onward."""
    out = {**rec, "status": "pending", "hit": "pending", "forward_bars": 0,
           "ret_1d": None, "ret_3d": None, "ret_5d": None, "entry_price": None}
    if not rec.get("captured_at"):
        return {**out, "status": "legacy", "hit": "none"}
    if not rec.get("entry_confirmed"):
        return {**out, "status": "observed", "hit": "none"}
    if events is None:
        return out
    date = rec["date"]
    future = [bar for bar in bars if bar["date"] > date]
    out["forward_bars"] = len(future)
    if not future:
        return out
    first = future[0]
    if next_session is not None and first["date"] != next_session(date):
        return {**out, "status": "unfilled", "hit": "none"}
    if any(event["share_change"] and date < event["ex_date"] <= future[-1]["date"] for event in events):
        return {**out, "status": "unavailable", "hit": "none"}
    stop = rec["stop_loss"]
    target = rec["take_profit"]
    previous = next((bar["close"] for bar in bars if bar["date"] == date), 0.0)
    if previous <= 0 or first["open"] <= 0:
        return out
    def dividend_on(day):
        return sum(event["cash_per_share"] for event in events if event["ex_date"] == day)

    adjustment = dividend_on(first["date"])
    lo, hi = (rec["buy_zone"] or [0, 0])
    simulated_buy = first["open"] * (1 + strategy_backtest.SLIPPAGE)
    if (
        lo <= stop or not lo <= simulated_buy + adjustment <= hi
        or strategy_backtest.blocked_fill(first, previous - adjustment, rec["code"], buy=True)
    ):
        return {**out, "status": "unfilled", "hit": "none"}
    out.update(status="filled", hit="none", entry_price=round(simulated_buy, 4), entry_date=first["date"])
    entry_cost = simulated_buy * (1 + strategy_backtest.COMMISSION_RATE)
    proceeds = None
    pending_stop = False
    previous = first["close"]
    for step, bar in enumerate(future[1:6], 1):
        cash = sum(event["cash_per_share"] for event in events
                   if first["date"] <= event["record_date"] and event["ex_date"] <= bar["date"])
        reference = previous - dividend_on(bar["date"])
        if proceeds is None and bar["volume"] != 0 and bar["open"] > 0:
            fill, hit = strategy_backtest.risk_fill_price(
                bar["open"], bar["high"], bar["low"], max(0.0, stop - adjustment - cash),
                max(0.0, target - adjustment - cash),
            )
            locked = strategy_backtest.blocked_fill(bar, reference, rec["code"], buy=False)
            if locked:
                pending_stop |= hit == "sl"
            elif pending_stop:
                fill, hit = bar["open"], "sl"
            if not locked and fill is not None:
                proceeds = (fill * (1 - strategy_backtest.SLIPPAGE)
                            * (1 - strategy_backtest.COMMISSION_RATE - strategy_backtest.STAMP_TAX_RATE) + cash)
                out.update(hit=hit, exit_date=bar["date"], exit_price=round(fill, 4))
        if step in (1, 3, 5):
            mark = proceeds if proceeds is not None else bar["close"] + cash
            out[f"ret_{step}d"] = round((mark / entry_cost - 1) * 100, 2)
        previous = bar["close"]
    return out


def evaluate_history(
    fetch_kline_fn: Callable[[str], list[dict[str, Any]]],
    max_eval: int = 40,
    history_path: str | os.PathLike[str] | None = None,
    *,
    fetch_distributions=None,
    next_session=None,
) -> dict[str, Any]:
    """Evaluate recorded signals against forward K-line bars and compute aggregate stats."""
    records = load_signals(history_path)
    total_records = len(records)

    if not records or max_eval <= 0:
        return {
            "total_records": total_records,
            "evaluated_count": 0,
            "confirmed_count": 0,
            "unfilled_count": 0,
            "legacy_count": 0,
            "signal_count": 0,
            "win_rate_3d": 0.0,
            "avg_ret_3d": 0.0,
            "win_rate_5d": 0.0,
            "avg_ret_5d": 0.0,
            "tp_hits": 0,
            "sl_hits": 0,
            "recent_records": [],
        }

    target_records = records[-int(max_eval) :]
    since = {}
    for record in target_records:
        if record["captured_at"] and record["entry_confirmed"]:
            since.setdefault(record["code"], record["date"])

    def fetch(code):
        try:
            raw = fetch_kline_fn(code)
        except Exception:
            return code, ([], None)
        try:
            events = fetch_distributions(code, since[code]) if fetch_distributions and raw else []
        except (OSError, ValueError, TypeError, KeyError):
            events = None
        return code, (raw, events)

    results = {}
    if since:
        with ThreadPoolExecutor(max_workers=min(8, len(since))) as executor:
            results = dict(executor.map(fetch, since))
    evaluated_items = []
    for rec in target_records:
        raw, events = results.get(rec["code"], ([], None))
        forward_bars = _normalize_kline_bars(raw, after_date=rec["date"])
        evaluated_items.append(_evaluate_single_signal(rec, forward_bars, events, next_session))

    evaluated_only = [item for item in evaluated_items if item["status"] == "filled"]
    rets_3d = [item["ret_3d"] for item in evaluated_only if item["ret_3d"] is not None]
    rets_5d = [item["ret_5d"] for item in evaluated_only if item["ret_5d"] is not None]

    win_rate_3d = round(sum(1 for r in rets_3d if r > 0) / len(rets_3d) * 100.0, 1) if rets_3d else 0.0
    avg_ret_3d = round(sum(rets_3d) / len(rets_3d), 2) if rets_3d else 0.0
    win_rate_5d = round(sum(1 for r in rets_5d if r > 0) / len(rets_5d) * 100.0, 1) if rets_5d else 0.0
    avg_ret_5d = round(sum(rets_5d) / len(rets_5d), 2) if rets_5d else 0.0

    tp_hits = sum(1 for item in evaluated_only if item["hit"] == "tp")
    sl_hits = sum(1 for item in evaluated_only if item["hit"] == "sl")

    return {
        "total_records": total_records,
        "evaluated_count": len(evaluated_only),
        "signal_count": sum(bool(item["captured_at"]) for item in evaluated_items),
        "confirmed_count": sum(item["entry_confirmed"] and bool(item["captured_at"]) for item in evaluated_items),
        "unfilled_count": sum(item["status"] == "unfilled" for item in evaluated_items),
        "legacy_count": sum(item["status"] == "legacy" for item in evaluated_items),
        "win_rate_3d": win_rate_3d,
        "avg_ret_3d": avg_ret_3d,
        "win_rate_5d": win_rate_5d,
        "avg_ret_5d": avg_ret_5d,
        "tp_hits": tp_hits,
        "sl_hits": sl_hits,
        "recent_records": list(reversed(evaluated_items)),
    }
