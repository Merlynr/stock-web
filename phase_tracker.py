"""Continuous multi-day market emotion phase tracker for A-share limit-up data.

Zero-dependency (Python 3.10+ stdlib only) implementation inspired by NiuCap's
market_phase.py, with EMA smoothing, 2-day confirmation debounce, atomic JSON
persistence (up to 60 trading days), and resilient boundary handling.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import inspect
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable

_CONFIRM_DAYS = 2
_MAX_HISTORY_DAYS = 60
_EMA_ALPHA = 1.0 / 3.0
_RECENT_TREND_DAYS = 10

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent / "market_phase_history.json"

PHASE_META: dict[str, tuple[str, str, str]] = {
    "climax": (
        "高潮",
        "#ff5252",
        "短线情绪高潮，注意次日分化与高位接力风险，不宜盲目追高后排杂毛。",
    ),
    "rally": (
        "主升",
        "#ff7043",
        "主升周期特征明显，聚焦核心主线龙头及分歧低吸机会。",
    ),
    "ice": (
        "冰点",
        "#448aff",
        "市场情绪处于冰点，防守为主，仅观察抗跌逆势题材或等待放量首阳。",
    ),
    "ignite": (
        "启动",
        "#00e676",
        "情绪有启动回暖迹象，可关注前排首板及新催化题材持续性。",
    ),
    "ebb": (
        "退潮",
        "#ffd740",
        "炸板偏多、连板晋级受阻，警惕退潮杀跌，严格控制仓位。",
    ),
    "repair": (
        "修复",
        "#b0bec5",
        "情绪处于震荡修复期，重个股逻辑与主线聚焦，避免频繁追涨杀跌。",
    ),
}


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


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(0, int(round(num)))


def _safe_float(val: Any, default: float = 0.0, lo: float = 0.0, hi: float = 100.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(lo, min(hi, num))


def _sanitize_record(date_str: str, stats: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a single day's stats dictionary with safe defaults."""
    raw = stats if isinstance(stats, dict) else {}
    zt_count = _safe_int(raw.get("zt_count"), 0)
    first_board = _safe_int(raw.get("first_board"), 0)
    ge2_count = _safe_int(raw.get("ge2_count"), 0)
    max_height = _safe_int(raw.get("max_height"), 0)
    broken_total = _safe_int(raw.get("broken_total"), 0)

    if raw.get("seal_rate") is None:
        total = zt_count + broken_total
        seal_rate = round(zt_count / total * 100.0, 1) if total > 0 else 0.0
    else:
        seal_rate = round(_safe_float(raw.get("seal_rate"), 0.0, 0.0, 100.0), 1)

    industries = raw.get("top_zt_industries")
    if not isinstance(industries, list):
        industries = []

    return {
        "date": date_str,
        "zt_count": zt_count,
        "first_board": first_board,
        "ge2_count": ge2_count,
        "max_height": max_height,
        "broken_total": broken_total,
        "seal_rate": seal_rate,
        "top_zt_industries": industries,
    }


def _trim_and_sort(records: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Sort records ascending by date and keep at most _MAX_HISTORY_DAYS."""
    sorted_dates = sorted(records.keys())
    if len(sorted_dates) > _MAX_HISTORY_DAYS:
        sorted_dates = sorted_dates[-_MAX_HISTORY_DAYS:]
    return {d: records[d] for d in sorted_dates}


def load_history(history_path: str | os.PathLike[str] | None = None) -> dict[str, dict[str, Any]]:
    """Load persisted daily stats from JSON, recovering cleanly on corruption."""
    path = Path(history_path) if history_path is not None else DEFAULT_HISTORY_PATH
    if not path.exists():
        return {}

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}

    if not text.strip():
        return {}

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}

    records: dict[str, dict[str, Any]] = {}
    if isinstance(data, dict):
        items = data.items()
        for key, val in items:
            if not isinstance(val, dict):
                continue
            raw_date = val.get("date") or key
            try:
                norm_date = _normalize_date(str(raw_date))
            except ValueError:
                continue
            records[norm_date] = _sanitize_record(norm_date, val)
    elif isinstance(data, list):
        for val in data:
            if not isinstance(val, dict):
                continue
            raw_date = val.get("date")
            if not raw_date:
                continue
            try:
                norm_date = _normalize_date(str(raw_date))
            except ValueError:
                continue
            records[norm_date] = _sanitize_record(norm_date, val)

    return _trim_and_sort(records)


def save_history(
    history: dict[str, dict[str, Any]],
    history_path: str | os.PathLike[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Atomically persist sorted, deduplicated history (max 60 days) to JSON."""
    path = Path(history_path) if history_path is not None else DEFAULT_HISTORY_PATH
    cleaned = _trim_and_sort(history)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=".tmp_market_phase_",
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


def classify_raw_phase(
    first_board: float,
    ge2_count: float,
    max_height: float,
    seal_rate: float,
) -> str:
    """Classify a single day's (smoothed) metrics into one of 6 emotion phases."""
    if ge2_count >= 50 or first_board >= 220:
        return "climax"
    if max_height >= 7 and ge2_count >= 15:
        return "rally"
    if max_height <= 4 and ge2_count <= 6 and first_board <= 24:
        return "ice"
    if ge2_count >= 8 and seal_rate >= 65.0:
        return "ignite"
    if 0.0 < seal_rate < 57.0 and ge2_count < 12:
        return "ebb"
    return "repair"


def _compute_ema_series(records: list[dict[str, Any]], alpha: float = _EMA_ALPHA) -> list[dict[str, float]]:
    """Compute EMA (alpha=1/3) across the sorted series for key emotion metrics."""
    if not records:
        return []

    ema_list: list[dict[str, float]] = []
    first_rec = records[0]
    ema_fb = float(first_rec["first_board"])
    ema_ge2 = float(first_rec["ge2_count"])
    ema_mh = float(first_rec["max_height"])
    ema_sr = float(first_rec["seal_rate"])

    ema_list.append(
        {
            "first_board": ema_fb,
            "ge2_count": ema_ge2,
            "max_height": ema_mh,
            "seal_rate": ema_sr,
        }
    )

    one_minus_alpha = 1.0 - alpha
    for rec in records[1:]:
        ema_fb = alpha * float(rec["first_board"]) + one_minus_alpha * ema_fb
        ema_ge2 = alpha * float(rec["ge2_count"]) + one_minus_alpha * ema_ge2
        ema_mh = alpha * float(rec["max_height"]) + one_minus_alpha * ema_mh
        ema_sr = alpha * float(rec["seal_rate"]) + one_minus_alpha * ema_sr
        ema_list.append(
            {
                "first_board": ema_fb,
                "ge2_count": ema_ge2,
                "max_height": ema_mh,
                "seal_rate": ema_sr,
            }
        )

    return ema_list


def update_and_classify(
    date_str: str,
    stats: dict[str, Any] | None,
    history_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Update history with date_str stats, save atomically, and classify phase.

    Applies EMA smoothing (alpha=1/3) across the sorted history and a 2-day
    confirmation debounce (_CONFIRM_DAYS=2) to suppress single-day noise.
    """
    norm_date = _normalize_date(date_str)
    history = load_history(history_path)
    current = _sanitize_record(norm_date, stats)
    history[norm_date] = current
    history = save_history(history, history_path)

    ordered = [record for day, record in history.items() if day <= norm_date]
    if not ordered:
        ordered = [current]
    ema_series = _compute_ema_series(ordered, alpha=_EMA_ALPHA)

    confirmed_phase = ""
    confirmed_days = 0
    pending_phase: str | None = None
    pending_count = 0
    last_raw_phase = "repair"
    trend_entries: list[dict[str, Any]] = []

    for rec, ema in zip(ordered, ema_series):
        raw_phase = classify_raw_phase(
            first_board=ema["first_board"],
            ge2_count=ema["ge2_count"],
            max_height=ema["max_height"],
            seal_rate=ema["seal_rate"],
        )
        last_raw_phase = raw_phase

        if not confirmed_phase:
            confirmed_phase = raw_phase
            confirmed_days = 1
            pending_phase = None
            pending_count = 0
        elif raw_phase == confirmed_phase:
            confirmed_days += 1
            pending_phase = None
            pending_count = 0
        else:
            if raw_phase == pending_phase:
                pending_count += 1
            else:
                pending_phase = raw_phase
                pending_count = 1

            if pending_count >= _CONFIRM_DAYS:
                confirmed_phase = raw_phase
                confirmed_days = pending_count
                pending_phase = None
                pending_count = 0
            else:
                confirmed_days += 1

        label, _, _ = PHASE_META[confirmed_phase]
        trend_entries.append(
            {
                "date": rec["date"],
                "label": label,
                "phase": confirmed_phase,
                "zt_count": rec["zt_count"],
                "ge2_count": rec["ge2_count"],
                "max_height": rec["max_height"],
                "seal_rate": rec["seal_rate"],
            }
        )

    final_label, final_color, final_advice = PHASE_META[confirmed_phase]
    return {
        "phase": confirmed_phase,
        "label": final_label,
        "color": final_color,
        "advice": final_advice,
        "raw_phase": last_raw_phase,
        "confirmed_days": confirmed_days,
        "recent_trend": trend_entries[-_RECENT_TREND_DAYS:],
    }


def _invoke_classify_fn(
    classify_fn: Callable[..., dict[str, Any]],
    pool: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Call classify_fn(pool, []) or classify_fn(pool) depending on its arity."""
    try:
        sig = inspect.signature(classify_fn)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if has_varargs or len(positional) >= 2:
            return classify_fn(pool, [])
        return classify_fn(pool)
    except (ValueError, TypeError):
        return classify_fn(pool, [])


def backfill_recent_history(
    fetch_pool_fn: Callable[[str], list[dict[str, Any]]],
    classify_fn: Callable[..., dict[str, Any]],
    target_days: int = 15,
    history_path: str | os.PathLike[str] | None = None,
    *,
    end_date: str | date | None = None,
    max_calendar_days: int = 30,
) -> dict[str, dict[str, Any]]:
    """Backfill up to target_days trading days by walking backwards up to ~30 calendar days.

    Skips dates already present in persisted history and dates where fetch_pool_fn
    returns an empty pool (weekends/holidays) or raises an error.
    """
    history = load_history(history_path)
    if target_days <= 0 or len(history) >= target_days:
        return history

    if end_date is None:
        anchor = date.today()
    elif isinstance(end_date, datetime):
        anchor = end_date.date()
    elif isinstance(end_date, date):
        anchor = end_date
    else:
        anchor = datetime.strptime(_normalize_date(end_date), "%Y-%m-%d").date()

    added = False
    max_days = max(1, int(max_calendar_days))
    for offset in range(max_days):
        if len(history) >= target_days:
            break
        d_str = (anchor - timedelta(days=offset)).strftime("%Y-%m-%d")
        if d_str in history:
            continue
        try:
            pool = fetch_pool_fn(d_str)
        except Exception:
            continue
        if not pool:
            continue
        try:
            stats = _invoke_classify_fn(classify_fn, pool)
        except Exception:
            continue
        if not isinstance(stats, dict):
            continue
        history[d_str] = _sanitize_record(d_str, stats)
        added = True

    if added:
        history = save_history(history, history_path)
    return history
