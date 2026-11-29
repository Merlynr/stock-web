"""Zero-dependency single-stock technical & chip distribution analyzer.

Uses only Python 3.10+ standard library modules.
Network I/O (Tencent qfq K-line API) is separated from the pure analysis
function `analyze_klines(klines, current_price=None)`.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from typing import Any, Iterable

TENCENT_FQKLINE_URL = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    "?param={symbol},day,,,{count},qfq"
)
EASTMONEY_KLINE_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56&klt=101&fqt=1&end=20500101&lmt={count}"
)

NUM_CHIP_BINS = 40


def normalize_tencent_symbol(symbol: str) -> str:
    """Convert a stock code or symbol to Tencent format (e.g., sh600519)."""
    raw = str(symbol or "").strip().lower()
    if not raw:
        return ""
    m = re.match(r"^(sh|sz|bj)(\d{6})$", raw)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 6:
        return ""
    code = digits[-6:]
    if code.startswith(("6", "5", "9")):
        return f"sh{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sz{code}"


def _safe_float(val: Any) -> float | None:
    """Parse finite float or return None."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _normalize_klines(klines: Iterable[Any] | None) -> list[dict[str, Any]]:
    """Normalize raw Tencent list rows or dict bars into validated OHLCV dicts."""
    if not klines:
        return []

    normalized: list[dict[str, Any]] = []
    for item in klines:
        date_val = ""
        o = c = h = l = v = None

        if isinstance(item, dict):
            date_val = str(item.get("date") or item.get("day") or "")
            o = _safe_float(item.get("open"))
            c = _safe_float(item.get("close"))
            h = _safe_float(item.get("high"))
            l = _safe_float(item.get("low"))
            v = _safe_float(item.get("volume", item.get("vol", 0.0)))
        elif isinstance(item, (list, tuple)) and len(item) >= 6:
            # Tencent format: [date, open, close, high, low, volume, ...]
            date_val = str(item[0] or "")
            o = _safe_float(item[1])
            c = _safe_float(item[2])
            h = _safe_float(item[3])
            l = _safe_float(item[4])
            v = _safe_float(item[5])
        else:
            continue

        if o is None or c is None or h is None or l is None:
            continue
        if o <= 0 or c <= 0 or h <= 0 or l <= 0:
            continue

        # Ensure high >= max(open, close, low) and low <= min(open, close, high)
        high_val = max(h, o, c, l)
        low_val = min(l, o, c, h)
        vol_val = max(0.0, v if v is not None else 0.0)

        normalized.append(
            {
                "date": date_val,
                "open": o,
                "close": c,
                "high": high_val,
                "low": low_val,
                "volume": vol_val,
            }
        )
    return normalized


def _sma(values: list[float], period: int) -> float | None:
    """Simple moving average of the last `period` values."""
    if period <= 0 or len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / period


def _ema_series(values: list[float], period: int) -> list[float]:
    """Compute EMA series seeded with the first value."""
    if not values:
        return []
    alpha = 2.0 / (period + 1)
    series = [values[0]]
    for val in values[1:]:
        series.append(alpha * val + (1.0 - alpha) * series[-1])
    return series


def _compute_macd(
    closes: list[float],
) -> tuple[dict[str, float | None], dict[str, float | None]]:
    """Compute MACD(12, 26, 9) for the latest bar and previous bar.

    Returns (latest_macd, prev_macd).
    """
    empty = {"dif": None, "dea": None, "macd": None}
    if len(closes) < 2:
        return empty, dict(empty)

    ema12 = _ema_series(closes, 12)
    ema26 = _ema_series(closes, 26)
    dif_series = [a - b for a, b in zip(ema12, ema26)]
    dea_series = _ema_series(dif_series, 9)
    hist_series = [2.0 * (d - e) for d, e in zip(dif_series, dea_series)]

    latest = {
        "dif": round(dif_series[-1], 4),
        "dea": round(dea_series[-1], 4),
        "macd": round(hist_series[-1], 4),
    }
    prev = {
        "dif": round(dif_series[-2], 4),
        "dea": round(dea_series[-2], 4),
        "macd": round(hist_series[-2], 4),
    }
    return latest, prev


def _compute_rsi(closes: list[float], period: int = 14) -> float | None:
    """Compute Wilder's RSI(14)."""
    if len(closes) < period + 1:
        return None

    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(0.0, d) for d in deltas]
    losses = [max(0.0, -d) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0.0:
        if avg_gain == 0.0:
            return 50.0
        return 100.0

    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return round(rsi, 2)


def _compute_boll(
    closes: list[float], period: int = 20, num_std: float = 2.0
) -> dict[str, float | None]:
    """Compute Bollinger Bands BOLL(20, 2)."""
    if len(closes) < period:
        return {"upper": None, "mid": None, "lower": None}

    window = closes[-period:]
    mid = sum(window) / period
    variance = sum((x - mid) ** 2 for x in window) / period
    std = math.sqrt(variance)

    return {
        "upper": round(mid + num_std * std, 4),
        "mid": round(mid, 4),
        "lower": round(mid - num_std * std, 4),
    }


def _compute_chip_distribution(
    bars: list[dict[str, Any]],
    ref_price: float,
    num_bins: int = NUM_CHIP_BINS,
) -> dict[str, Any]:
    """Estimate volume-weighted chip distribution with daily turnover decay."""
    if not bars:
        return {
            "avg_cost": None,
            "profit_ratio": 0.0,
            "concentration_90": 0.0,
            "p5": None,
            "p95": None,
        }

    min_low = min(b["low"] for b in bars)
    max_high = max(b["high"] for b in bars)
    total_vol = sum(b["volume"] for b in bars)

    if total_vol <= 0.0:
        return {
            "avg_cost": round(ref_price, 2),
            "profit_ratio": 0.0,
            "concentration_90": 0.0,
            "p5": round(ref_price, 2),
            "p95": round(ref_price, 2),
        }

    # Flat price across the entire window
    if max_high <= min_low + 1e-9:
        price = round(min_low, 2)
        profit = 100.0 if ref_price >= min_low else 0.0
        return {
            "avg_cost": price,
            "profit_ratio": profit,
            "concentration_90": 0.0,
            "p5": price,
            "p95": price,
        }

    bin_width = (max_high - min_low) / num_bins
    bins = [0.0] * num_bins
    bin_centers = [min_low + (i + 0.5) * bin_width for i in range(num_bins)]

    positive_vols = [b["volume"] for b in bars if b["volume"] > 0.0]
    avg_vol = sum(positive_vols) / len(positive_vols) if positive_vols else 1.0

    for bar in bars:
        vol = bar["volume"]
        if vol <= 0.0:
            continue

        # Adaptive daily turnover decay: high-volume days turn over more chips
        decay = min(0.20, 0.03 * (vol / avg_vol))
        if decay > 0.0:
            keep = 1.0 - decay
            bins = [x * keep for x in bins]

        lo = bar["low"]
        hi = bar["high"]
        typical = (bar["open"] + bar["close"] + hi + lo) / 4.0

        if hi <= lo + 1e-9:
            idx = min(num_bins - 1, max(0, int((typical - min_low) / bin_width)))
            bins[idx] += vol
            continue

        # Triangular weight centered at typical price within [lo, hi]
        start_idx = min(num_bins - 1, max(0, int((lo - min_low) / bin_width)))
        end_idx = min(num_bins - 1, max(0, int((hi - min_low) / bin_width)))

        weights: list[tuple[int, float]] = []
        half_span = max(hi - typical, typical - lo, bin_width * 0.5)
        for idx in range(start_idx, end_idx + 1):
            center = bin_centers[idx]
            dist = abs(center - typical)
            w = max(0.1, 1.0 - (dist / (half_span + 1e-9)) * 0.8)
            weights.append((idx, w))

        w_sum = sum(w for _, w in weights)
        for idx, w in weights:
            bins[idx] += vol * (w / w_sum)

    total_chips = sum(bins)
    if total_chips <= 0.0:
        return {
            "avg_cost": round(ref_price, 2),
            "profit_ratio": 0.0,
            "concentration_90": 0.0,
            "p5": round(ref_price, 2),
            "p95": round(ref_price, 2),
        }

    avg_cost = sum(c * qty for c, qty in zip(bin_centers, bins)) / total_chips

    # Profit ratio: chips below or at ref_price (with linear interpolation in current bin)
    profit_chips = 0.0
    for i, qty in enumerate(bins):
        bin_lo = min_low + i * bin_width
        bin_hi = bin_lo + bin_width
        if ref_price >= bin_hi:
            profit_chips += qty
        elif ref_price > bin_lo:
            frac = (ref_price - bin_lo) / bin_width
            profit_chips += qty * frac
            break
        else:
            break

    profit_ratio = max(0.0, min(100.0, (profit_chips / total_chips) * 100.0))

    def _percentile_price(pct: float) -> float:
        target = total_chips * pct
        cum = 0.0
        for i, qty in enumerate(bins):
            bin_lo = min_low + i * bin_width
            if cum + qty >= target and qty > 0:
                frac = (target - cum) / qty
                return bin_lo + frac * bin_width
            cum += qty
        return max_high

    p5 = _percentile_price(0.05)
    p95 = _percentile_price(0.95)
    conc_90 = ((p95 - p5) / (p95 + p5) * 100.0) if (p95 + p5) > 0 else 0.0

    return {
        "avg_cost": round(avg_cost, 2),
        "profit_ratio": round(profit_ratio, 1),
        "concentration_90": round(max(0.0, conc_90), 1),
        "p5": round(p5, 2),
        "p95": round(p95, 2),
    }


def _classify_trend(
    price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
) -> str:
    """Classify trend into 多头排列 / 空头排列 / 震荡整理."""
    if ma5 is None or ma10 is None or ma20 is None:
        return "震荡整理"
    if price > ma5 > ma10 > ma20:
        return "多头排列"
    if price < ma5 < ma10 < ma20:
        return "空头排列"
    return "震荡整理"


def _build_signals_and_score(
    bars: list[dict[str, Any]],
    ref_price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
    ma60: float | None,
    prev_ma5: float | None,
    prev_ma20: float | None,
    macd_cur: dict[str, float | None],
    macd_prev: dict[str, float | None],
    rsi14: float | None,
    boll: dict[str, float | None],
    recent_20_low: float | None,
    recent_20_high: float | None,
    trend_label: str,
    chip: dict[str, Any],
) -> tuple[list[str], int]:
    """Generate technical signal tags and clamped score delta in [-15, +15]."""
    signals: list[str] = []
    score = 0

    # 1. Trend alignment
    if trend_label == "多头排列":
        signals.append("均线多头排列")
        score += 5
        if ma60 is not None and ma20 is not None and ma20 > ma60:
            score += 2
    elif trend_label == "空头排列":
        signals.append("均线空头排列")
        score -= 5
        if ma60 is not None and ma20 is not None and ma20 < ma60:
            score -= 2

    # 2. MA5 / MA20 cross
    if (
        ma5 is not None
        and ma20 is not None
        and prev_ma5 is not None
        and prev_ma20 is not None
    ):
        if prev_ma5 <= prev_ma20 and ma5 > ma20:
            signals.append("MA5上穿MA20")
            score += 3
        elif prev_ma5 >= prev_ma20 and ma5 < ma20:
            signals.append("MA5下穿MA20")
            score -= 3

    # 3. MACD(12, 26, 9) - only emit cross signals when enough history (>=26 bars)
    dif = macd_cur.get("dif")
    dea = macd_cur.get("dea")
    hist = macd_cur.get("macd")
    p_dif = macd_prev.get("dif")
    p_dea = macd_prev.get("dea")
    p_hist = macd_prev.get("macd")

    if (
        len(bars) >= 26
        and dif is not None
        and dea is not None
        and p_dif is not None
        and p_dea is not None
    ):
        if p_dif <= p_dea and dif > dea:
            signals.append("MACD金叉")
            score += 4
        elif p_dif >= p_dea and dif < dea:
            signals.append("MACD死叉")
            score -= 4
        elif hist is not None and p_hist is not None:
            if hist > 0 and hist > p_hist:
                signals.append("MACD红柱放大")
                score += 2
            elif hist < 0 and hist < p_hist:
                signals.append("MACD绿柱放大")
                score -= 2

    # 4. RSI(14)
    if rsi14 is not None:
        if rsi14 >= 75:
            signals.append("RSI超买")
            score -= 2
        elif rsi14 <= 25:
            signals.append("RSI超卖")
            score += 2

    # 5. BOLL(20, 2)
    upper = boll.get("upper")
    lower = boll.get("lower")
    if upper is not None and lower is not None and upper > lower:
        if ref_price >= upper:
            signals.append("突破BOLL上轨")
        elif ref_price <= lower:
            signals.append("跌破BOLL下轨")

    # 6. 20-day support / resistance
    if recent_20_high is not None and recent_20_high > 0:
        if ref_price > recent_20_high:
            signals.append("突破20日高点")
            score += 2
        elif (recent_20_high - ref_price) / recent_20_high <= 0.02:
            signals.append("接近20日压力位")

    if recent_20_low is not None and recent_20_low > 0:
        if ref_price < recent_20_low:
            signals.append("跌破20日低点")
            score -= 2
        elif (ref_price - recent_20_low) / recent_20_low <= 0.02:
            signals.append("接近20日支撑位")

    # 7. Chip distribution influence
    profit_ratio = chip.get("profit_ratio", 0.0)
    conc = chip.get("concentration_90", 0.0)
    if profit_ratio >= 80.0 and conc <= 15.0:
        signals.append("筹码高度集中且获利盘充沛")
        score += 2
    elif profit_ratio <= 20.0 and len(bars) >= 20:
        signals.append("上方套牢盘较重")
        score -= 2

    # 8. Volume confirmation on latest bar
    if len(bars) >= 6:
        prev5_vols = [b["volume"] for b in bars[-6:-1] if b["volume"] > 0]
        if prev5_vols:
            avg5_vol = sum(prev5_vols) / len(prev5_vols)
            last_bar = bars[-1]
            if last_bar["volume"] > avg5_vol * 1.5 and last_bar["close"] > last_bar["open"]:
                signals.append("放量上涨")
                score += 1

    clamped = max(-15, min(15, int(score)))
    return signals, clamped


def _format_chip_summary(chip: dict[str, Any], bar_count: int) -> str:
    """Format a concise Chinese summary of chip distribution."""
    if bar_count == 0 or chip.get("avg_cost") is None:
        return "暂无有效K线数据，无法计算筹码分布"

    avg_cost = chip["avg_cost"]
    profit = chip["profit_ratio"]
    conc = chip["concentration_90"]

    if conc <= 10.0:
        conc_desc = "筹码高度集中"
    elif conc <= 20.0:
        conc_desc = "筹码较集中"
    else:
        conc_desc = "筹码较分散"

    return (
        f"近{bar_count}日平均成本{avg_cost:.2f}元，"
        f"当前获利盘{profit:.1f}%，"
        f"90%筹码集中度{conc:.1f}%（{conc_desc}）"
    )


def analyze_klines(
    klines: Iterable[Any] | None,
    current_price: float | None = None,
) -> dict[str, Any]:
    """Pure analysis function for daily K-lines (technical indicators + chips).

    Args:
        klines: Sequence of K-line dicts or Tencent raw arrays.
        current_price: Optional live price override; defaults to last close.

    Returns:
        Structured dictionary with indicators, levels, chip_distribution,
        trend_label, tech_signals, chip_summary, and tech_score_delta.
    """
    bars = _normalize_klines(klines)
    bar_count = len(bars)

    if bar_count == 0:
        return {
            "bar_count": 0,
            "current_price": _safe_float(current_price),
            "indicators": {
                "ma5": None,
                "ma10": None,
                "ma20": None,
                "ma60": None,
                "macd": {"dif": None, "dea": None, "macd": None},
                "rsi14": None,
                "boll": {"upper": None, "mid": None, "lower": None},
            },
            "levels": {
                "recent_20_low": None,
                "recent_20_high": None,
                "ma20": None,
                "support": None,
                "resistance": None,
            },
            "chip_distribution": {
                "avg_cost": None,
                "profit_ratio": 0.0,
                "concentration_90": 0.0,
                "p5": None,
                "p95": None,
            },
            "trend_label": "震荡整理",
            "tech_signals": ["K线数据不足"],
            "chip_summary": "暂无有效K线数据，无法计算筹码分布",
            "tech_score_delta": 0,
        }

    closes = [b["close"] for b in bars]
    parsed_price = _safe_float(current_price)
    ref_price = parsed_price if (parsed_price is not None and parsed_price > 0) else closes[-1]

    ma5 = _sma(closes, 5)
    ma10 = _sma(closes, 10)
    ma20 = _sma(closes, 20)
    ma60 = _sma(closes, 60)

    prev_closes = closes[:-1]
    prev_ma5 = _sma(prev_closes, 5)
    prev_ma20 = _sma(prev_closes, 20)

    macd_cur, macd_prev = _compute_macd(closes)
    rsi14 = _compute_rsi(closes, 14)
    boll = _compute_boll(closes, 20, 2.0)

    recent_20 = bars[-20:]
    recent_20_low = round(min(b["low"] for b in recent_20), 4)
    recent_20_high = round(max(b["high"] for b in recent_20), 4)

    chip = _compute_chip_distribution(bars, ref_price)
    trend_label = _classify_trend(ref_price, ma5, ma10, ma20)
    tech_signals, tech_score_delta = _build_signals_and_score(
        bars=bars,
        ref_price=ref_price,
        ma5=ma5,
        ma10=ma10,
        ma20=ma20,
        ma60=ma60,
        prev_ma5=prev_ma5,
        prev_ma20=prev_ma20,
        macd_cur=macd_cur,
        macd_prev=macd_prev,
        rsi14=rsi14,
        boll=boll,
        recent_20_low=recent_20_low,
        recent_20_high=recent_20_high,
        trend_label=trend_label,
        chip=chip,
    )

    if not tech_signals:
        if bar_count < 5:
            tech_signals = ["次新/上市天数较少，均线暂未形成"]
        else:
            tech_signals = ["技术面平稳"]

    support_val = round(ma20, 4) if (ma20 is not None and ma20 < ref_price) else recent_20_low
    resistance_val = recent_20_high

    return {
        "bar_count": bar_count,
        "latest_date": bars[-1]["date"],
        "current_price": round(ref_price, 4),
        "indicators": {
            "ma5": round(ma5, 4) if ma5 is not None else None,
            "ma10": round(ma10, 4) if ma10 is not None else None,
            "ma20": round(ma20, 4) if ma20 is not None else None,
            "ma60": round(ma60, 4) if ma60 is not None else None,
            "macd": macd_cur,
            "rsi14": rsi14,
            "boll": boll,
        },
        "levels": {
            "recent_20_low": recent_20_low,
            "recent_20_high": recent_20_high,
            "ma20": round(ma20, 4) if ma20 is not None else None,
            "support": support_val,
            "resistance": resistance_val,
        },
        "chip_distribution": chip,
        "trend_label": trend_label,
        "tech_signals": tech_signals,
        "chip_summary": _format_chip_summary(chip, bar_count),
        "tech_score_delta": tech_score_delta,
    }


def _to_eastmoney_secid(symbol: str) -> str:
    """Convert a stock code or symbol to Eastmoney secid (e.g., 1.600519)."""
    digits = re.sub(r"\D", "", str(symbol or ""))
    if len(digits) < 6:
        return ""
    code = digits[-6:]
    mkt = "1" if code.startswith(("6", "5", "9")) else "0"
    return f"{mkt}.{code}"


def _http_get_json(url: str, referer: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": referer,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_text = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw_text)


def _fetch_tencent_qfq_klines(ten_sym: str, count: int, timeout: float) -> list[dict[str, Any]]:
    payload = _http_get_json(
        TENCENT_FQKLINE_URL.format(symbol=ten_sym, count=count),
        referer="https://gu.qq.com/",
        timeout=timeout,
    )
    data = payload.get("data") or {}
    sym_data = data.get(ten_sym) or {}
    rows = sym_data.get("qfqday") or sym_data.get("day") or []
    return _normalize_klines(rows)


def _fetch_eastmoney_qfq_klines(secid: str, count: int, timeout: float) -> list[dict[str, Any]]:
    payload = _http_get_json(
        EASTMONEY_KLINE_URL.format(secid=secid, count=count),
        referer="https://quote.eastmoney.com/",
        timeout=timeout,
    )
    data = payload.get("data") or {}
    raw_rows = data.get("klines") or []
    rows = [r.split(",") for r in raw_rows if isinstance(r, str)]
    return _normalize_klines(rows)


def fetch_qfq_klines(
    symbol: str,
    count: int = 120,
    timeout: float = 6.0,
) -> list[dict[str, Any]]:
    """Fetch up to `count` daily forward-adjusted (qfq) K-lines (Tencent primary, Eastmoney fallback)."""
    ten_sym = normalize_tencent_symbol(symbol)
    if not ten_sym:
        raise ValueError(f"Invalid stock symbol: {symbol!r}")

    safe_count = max(1, min(int(count), 320))
    secid = _to_eastmoney_secid(ten_sym)

    last_exc: Exception | None = None
    for fetcher, arg in (
        (_fetch_tencent_qfq_klines, ten_sym),
        (_fetch_eastmoney_qfq_klines, secid),
    ):
        if not arg:
            continue
        try:
            klines = fetcher(arg, safe_count, timeout)
            if klines:
                return klines
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            last_exc = exc

    if last_exc is not None:
        raise RuntimeError(f"Failed to fetch K-lines for {ten_sym}: {last_exc}") from last_exc
    return []


def analyze_stock(
    symbol: str,
    current_price: float | None = None,
    count: int = 120,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Fetch qfq K-lines for `symbol` and run `analyze_klines`."""
    ten_sym = normalize_tencent_symbol(symbol)
    klines = fetch_qfq_klines(ten_sym, count=count, timeout=timeout)
    result = analyze_klines(klines, current_price=current_price)
    result["symbol"] = ten_sym
    return result
