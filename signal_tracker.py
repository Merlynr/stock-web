"""Recommendation signal persistence and forward-return evaluator.

Zero-dependency (Python 3.10+ stdlib only) module that records top recommended
stocks with atomic JSON persistence (max 300 records) and evaluates 1d/3d/5d
forward returns plus take-profit / stop-loss hit outcomes.
"""

from __future__ import annotations

from datetime import datetime
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable

_MAX_RECORDS = 300

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent / "signal_history.json"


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
    }


def _dedup_sort_and_cap(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate by (date, code), sort ascending by (date, code), cap at _MAX_RECORDS."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        cleaned = _sanitize_signal(rec)
        if cleaned is None:
            continue
        by_key[(cleaned["date"], cleaned["code"])] = cleaned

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
) -> list[dict[str, Any]]:
    """Record recommended stocks for date_str, deduplicated by (date, code)."""
    norm_date = _normalize_date(date_str)
    existing = load_signals(history_path)
    if not items:
        return existing

    new_records: list[dict[str, Any]] = []
    for item in items:
        cleaned = _sanitize_signal(item, fallback_date=norm_date)
        if cleaned is not None:
            cleaned["date"] = norm_date
            new_records.append(cleaned)

    if not new_records:
        return existing

    return save_signals(existing + new_records, history_path)


def _normalize_kline_bars(raw_bars: Any, after_date: str) -> list[dict[str, float | str]]:
    """Filter and sort forward K-line bars strictly after after_date."""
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
        if norm_d <= after_date:
            continue
        close = _safe_float(bar.get("close"), 0.0)
        if close <= 0:
            continue
        high = _safe_float(bar.get("high"), close)
        low = _safe_float(bar.get("low"), close)
        bars.append(
            {
                "date": norm_d,
                "close": close,
                "high": high if high > 0 else close,
                "low": low if low > 0 else close,
            }
        )
    bars.sort(key=lambda b: str(b["date"]))
    return bars


def _evaluate_single_signal(
    rec: dict[str, Any],
    forward_bars: list[dict[str, float | str]],
) -> dict[str, Any]:
    """Compute forward returns and TP/SL hit outcome for one recorded signal."""
    entry_price = _safe_float(rec.get("price"), 0.0)
    take_profit = _safe_float(rec.get("take_profit"), 0.0)
    stop_loss = _safe_float(rec.get("stop_loss"), 0.0)

    out = dict(rec)
    out["forward_bars"] = len(forward_bars)

    if not forward_bars or entry_price <= 0:
        out["status"] = "pending"
        out["ret_1d"] = None
        out["ret_3d"] = None
        out["ret_5d"] = None
        out["hit"] = "pending"
        return out

    def _ret_at(idx: int) -> float | None:
        if len(forward_bars) <= idx:
            return None
        c = float(forward_bars[idx]["close"])
        return round((c - entry_price) / entry_price * 100.0, 2)

    hit = "none"
    for bar in forward_bars:
        sl_hit = stop_loss > 0 and float(bar["low"]) <= stop_loss
        tp_hit = take_profit > 0 and float(bar["high"]) >= take_profit
        if sl_hit and tp_hit:
            # Conservative convention when both levels are touched on the same bar
            hit = "sl"
            break
        if sl_hit:
            hit = "sl"
            break
        if tp_hit:
            hit = "tp"
            break

    out["status"] = "evaluated"
    out["ret_1d"] = _ret_at(0)
    out["ret_3d"] = _ret_at(2)
    out["ret_5d"] = _ret_at(4)
    out["hit"] = hit
    return out


def evaluate_history(
    fetch_kline_fn: Callable[[str], list[dict[str, Any]]],
    max_eval: int = 40,
    history_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Evaluate recorded signals against forward K-line bars and compute aggregate stats."""
    records = load_signals(history_path)
    total_records = len(records)

    if not records or max_eval <= 0:
        return {
            "total_records": total_records,
            "evaluated_count": 0,
            "win_rate_3d": 0.0,
            "avg_ret_3d": 0.0,
            "win_rate_5d": 0.0,
            "avg_ret_5d": 0.0,
            "tp_hits": 0,
            "sl_hits": 0,
            "recent_records": [],
        }

    target_records = records[-int(max_eval) :]
    kline_cache: dict[str, list[dict[str, Any]]] = {}
    evaluated_items: list[dict[str, Any]] = []

    for rec in target_records:
        code = rec["code"]
        if code not in kline_cache:
            try:
                raw = fetch_kline_fn(code)
                kline_cache[code] = raw if isinstance(raw, list) else []
            except Exception:
                kline_cache[code] = []

        forward_bars = _normalize_kline_bars(kline_cache[code], after_date=rec["date"])
        evaluated_items.append(_evaluate_single_signal(rec, forward_bars))

    evaluated_only = [item for item in evaluated_items if item["status"] == "evaluated"]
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
        "win_rate_3d": win_rate_3d,
        "avg_ret_3d": avg_ret_3d,
        "win_rate_5d": win_rate_5d,
        "avg_ret_5d": avg_ret_5d,
        "tp_hits": tp_hits,
        "sl_hits": sl_hits,
        "recent_records": list(reversed(evaluated_items)),
    }
