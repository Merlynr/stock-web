"""今日推荐（Today's Recommendations）多因子评分与防陷阱引擎（零第三方依赖）。

整合：
1. 多源监控池（自选 + 龙虎榜 + 股吧热榜 + 热门板块领涨股）+ 腾讯批量实时报价预筛
2. 单次 130 日前复权 K 线拉取 + ThreadPoolExecutor(max_workers=10) 并行分析
3. 技术面/筹码分析（tech_analyzer）+ 7 策略 T+1 回测最优匹配（strategy_backtest）
4. 6 因子评分模型 + 市场情绪周期乘数 + 高位派发/退潮追高防陷阱护栏
5. 宏观政策快讯（macro_news）与个股/板块强相关快讯（matched_news）分离
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from json import JSONDecodeError
from pathlib import Path
from typing import Any

from market_quotes import is_current as _quote_is_current

import seasonal_themes
import signal_tracker
import stock_intel
import strategy_backtest
import tech_analyzer

RECS_CACHE_TTL = 180
DEEP_CACHE_TTL = 300.0
MAX_CANDIDATES = 25
MAX_WORKERS = 10
_CST = timezone(timedelta(hours=8))

STRATEGY_LABELS: dict[str, str] = {
    "ma_cross": "均线金叉",
    "macd": "MACD金叉",
    "rsi": "RSI超卖反弹",
    "volume_breakout": "放量突破",
    "shrink_pullback": "缩量回踩",
    "ma_converge": "均线粘合发散",
    "macd_divergence": "MACD底背离",
}

KNOWN_HOT_SEATS: tuple[str, ...] = (
    "章盟主", "方新侠", "炒股养家", "作手新一", "小鳄鱼", "呼家楼",
    "六一中路", "陈小群", "上塘路", "葛老大", "赵老哥", "湖里大道",
    "北京光华路", "宁波桑田路", "苏州帮", "佛山系",
)

REGIME_CONFIG: dict[str, tuple[float, int]] = {
    "ignite": (1.05, 10),
    "rally": (1.05, 10),
    "repair": (0.95, 2),
    "climax": (0.85, -5),
    "ice": (0.75, -10),
    "ebb": (0.65, -15),
}

_LOCAL_CACHE_LOCK = threading.Lock()
_LOCAL_CACHE: dict[str, tuple[float, Any]] = {}
_RECS_REFRESH_LOCK = threading.Lock()
_RECS_REQUEST_LOCK = threading.Lock()
_RECS_SNAPSHOT_PATH = Path(__file__).with_name("recommendation_snapshot.json")
_RECS_SNAPSHOT_LOADED = False
_RECS_ACTIVE_DATE = None
_RECS_RETRY_AT: dict[str, float] = {}
logger = logging.getLogger(__name__)


def _cache_get(key: str, ttl: float) -> Any | None:
    with _LOCAL_CACHE_LOCK:
        entry = _LOCAL_CACHE.get(key)
        if entry and (time.time() - entry[0]) < ttl:
            return entry[1]
    return None


def _cache_set(key: str, val: Any) -> Any:
    with _LOCAL_CACHE_LOCK:
        _LOCAL_CACHE[key] = (time.time(), val)
    return val


def clear_cache() -> None:
    """Clear local recommender caches (useful for testing or forced refresh)."""
    with _LOCAL_CACHE_LOCK:
        _LOCAL_CACHE.clear()


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def is_valid_candidate(item: dict[str, Any], quote: dict[str, Any] | None) -> bool:
    """Filter out ST/*ST/delisting, suspended, price<=0, or zero-volume stocks."""
    if not quote:
        return False
    name = str(quote.get("name") or item.get("name") or "").strip()
    upper_name = name.upper()
    if "ST" in upper_name or "退" in name:
        return False
    price = float(quote.get("price") or 0)
    prev_close = float(quote.get("prev_close") or 0)
    amount_yi = float(quote.get("amount_yi") or 0)
    turnover = float(quote.get("turnover") or 0)
    if price <= 0 or prev_close <= 0:
        return False
    if amount_yi <= 0 and turnover <= 0:
        return False
    return True


def select_top_candidates(
    pool: list[dict[str, Any]],
    quotes: dict[str, dict[str, Any]],
    limit: int = MAX_CANDIDATES,
) -> list[dict[str, Any]]:
    """Pre-filter and rank pool stocks down to Top `limit` candidates."""
    scored: list[tuple[float, dict[str, Any]]] = []
    for item in pool:
        code = item.get("code", "")
        q = quotes.get(code)
        if not is_valid_candidate(item, q):
            continue
        sources = list(item.get("sources") or [])
        pct = float(q.get("pct") or 0)
        vol_ratio = float(q.get("vol_ratio") or 0)

        priority = 0.0
        if "自选" in sources:
            priority += 12.0
        priority += len(sources) * 20.0
        if "龙虎榜" in sources:
            priority += 8.0
        if 0.0 < pct <= 4.5:
            priority += min(pct, 4.5)
        priority += min(max(vol_ratio, 0.0), 5.0) * 2.0

        merged = {
            "code": code,
            "name": str(q.get("name") or item.get("name") or code),
            "sources": sources,
            "quote": q,
        }
        scored.append((priority, merged))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:limit]]


def split_macro_and_stock_news(
    news_items: list[dict[str, Any]],
    code: str = "",
    name: str = "",
    sector_name: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Separate global macro/policy news from stock-specific matched news."""
    macro: list[dict[str, Any]] = []
    for n in news_items:
        if n.get("important") or n.get("policy"):
            macro.append({
                "source": n.get("source", ""),
                "time": n.get("time", ""),
                "content": str(n.get("content") or "")[:120],
                "sentiment": n.get("sentiment", "中性"),
            })
        if len(macro) >= 3:
            break
    if not macro:
        for n in news_items[:2]:
            macro.append({
                "source": n.get("source", ""),
                "time": n.get("time", ""),
                "content": str(n.get("content") or "")[:120],
                "sentiment": n.get("sentiment", "中性"),
            })

    matched: list[str] = []
    clean_name = name.strip()
    clean_code = code.strip()
    clean_sector = sector_name.strip()
    if clean_name or clean_code or len(clean_sector) >= 2:
        for n in news_items:
            content = str(n.get("content") or "")
            if not content:
                continue
            hit = False
            if clean_name and clean_name in content:
                hit = True
            elif clean_code and clean_code in content:
                hit = True
            elif len(clean_sector) >= 2 and clean_sector in content:
                hit = True
            if hit:
                matched.append(content[:90])
                if len(matched) >= 4:
                    break
    return macro, matched


def fetch_stock_sector_info(code: str) -> str:
    """Fetch stock industry/sector name from Eastmoney quote API (graceful fallback)."""
    import backend

    c = backend._norm_code(code)
    if not c:
        return ""
    secid = f"1.{c}" if c.startswith(("6", "5", "9")) else f"0.{c}"
    url = f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f127,f128"
    try:
        data = backend.http_get_json(url, timeout=4.0)
        d = data.get("data") or {}
        return str(d.get("f127") or d.get("f128") or "").strip()
    except Exception:
        return ""


def fetch_stock_lhb_info(code: str, date_str: str) -> dict[str, Any]:
    """Fetch recent LHB net buy and seat list for `code` (graceful fallback)."""
    import backend

    c = backend._norm_code(code)
    if not c:
        return {"available": False, "net_buy_in": 0.0, "seats": []}

    for d_param in (date_str, ""):
        url = (
            "https://applhb.longhuvip.com/w1/api/index.php"
            f"?apiv=w31&c=Stock&a=GetNewOneStockInfo&Type=0&Time={d_param}&StockID={c}"
        )
        try:
            data = backend.http_get_json(url, timeout=4.0)
        except Exception:
            continue
        lst = data.get("List") or []
        if not lst:
            continue
        seats: list[str] = []
        for item in lst:
            for b in item.get("BuyList") or []:
                sname = str(b.get("Name") or "").strip()
                if sname:
                    seats.append(sname)
            for s in item.get("SellList") or []:
                sname = str(s.get("Name") or "").strip()
                if sname:
                    seats.append(sname)
        net_buy = float(data.get("BuyIn") or 0.0)
        if net_buy == 0.0 and lst:
            first = lst[0]
            net_buy = float(first.get("BuyTotal") or 0.0) - float(first.get("SellTotal") or 0.0)
        return {
            "available": True,
            "net_buy_in": net_buy,
            "seats": seats,
        }
    return {"available": False, "net_buy_in": 0.0, "seats": []}


def _detect_intraday_signal(quote: dict[str, Any]) -> dict[str, Any]:
    """Classify intraday price/volume anomaly without mutating global monitor cooldowns."""
    code = str(quote.get("code") or "")
    price = float(quote.get("price") or 0)
    prev_close = float(quote.get("prev_close") or 0)
    high = float(quote.get("high") or 0)
    pct = float(quote.get("pct") or 0)
    turnover = float(quote.get("turnover") or 0)
    vol_ratio = float(quote.get("vol_ratio") or 0)
    if price <= 0 or prev_close <= 0:
        return {"kind": "none", "label": "平稳"}

    high_pct = (high - prev_close) / prev_close * 100.0 if high > 0 else pct
    pullback_pct = (high - price) / high * 100.0 if high > 0 else 0.0
    limit_pct = 19.5 if code.startswith(("30", "68")) else (29.5 if code.startswith(("4", "8")) else 9.8)

    if high_pct >= limit_pct and pct < high_pct - 0.5:
        return {"kind": "broken_limit", "label": "涨停炸板"}
    if (high_pct >= 4.0 and pullback_pct >= 2.8) or (high_pct >= 1.0 and pct <= -2.0 and pullback_pct >= 3.5):
        return {"kind": "pullback", "label": "冲高回落"}
    if pct >= 4.0 and vol_ratio >= 1.8 and pullback_pct <= 1.2:
        return {"kind": "ignite", "label": "放量拉升"}
    if 1.5 <= pct <= 5.5 and vol_ratio >= 1.6 and turnover >= 3.0 and pullback_pct <= 1.5:
        return {"kind": "accumulate", "label": "温和吸筹"}
    return {"kind": "none", "label": "平稳"}


def entry_blocker(quote, zone, stop_loss, *, sector_pct=None):
    """Shared price/confirmation gate for a pullback entry."""
    price = float(quote.get("price") or 0)
    if len(zone) != 2 or not 0 <= stop_loss < zone[0] <= zone[1]:
        return "买入区间无效或与止损线冲突"
    if not zone[0] <= price <= zone[1]:
        return "等待进入参考买入区间"
    low = float(quote.get("low") or 0)
    pct = float(quote.get("pct") or 0)
    if _detect_intraday_signal(quote)["kind"] in ("pullback", "broken_limit") or not -2.0 <= pct < 4.5:
        return "盘中走势过弱或涨幅过高"
    if sector_pct is not None and (sector_pct <= -2.0 or pct < sector_pct - 2.0):
        return "行业走弱或个股显著跑输行业"
    if low <= 0 or price < low * 1.006 or float(quote.get("prev_close") or 0) <= 0:
        return "等待从盘中低位回升确认"
    return ""


def _pick_best_strategy(klines: list[dict[str, Any]], phase: str, code: str = "") -> dict[str, Any] | None:
    """Run all 7 T+1 strategies on a single K-line series and pick the best match."""
    if len(klines) < strategy_backtest.MIN_BARS:
        return None

    bars = strategy_backtest._normalize_klines(klines)
    split = int(len(bars) * 0.75)
    if split < strategy_backtest.MIN_BARS or len(bars) - split < 10:
        return None

    results: list[dict[str, Any]] = []
    for strat in strategy_backtest.STRATEGIES:
        try:
            res = strategy_backtest.run_backtest(bars[:split], strategy_name=strat, short_risk=True, code=code)
            results.append(res)
        except Exception:
            continue

    if not results:
        return None

    eligible = [r for r in results if int(r.get("trades") or 0) >= 3]
    pool = eligible if eligible else [r for r in results if int(r.get("trades") or 0) >= 1]
    if not pool:
        pool = results

    def composite_rank(r: dict[str, Any]) -> float:
        sharpe = float(r.get("sharpe") or 0.0)
        win_rate = float(r.get("win_rate") or 0.0)
        tot_ret = float(r.get("total_return") or 0.0)
        bench_ret = float(r.get("benchmark_return") or 0.0)
        score = 0.4 * sharpe + 0.35 * (win_rate - 50.0) / 10.0 + 0.25 * (tot_ret - bench_ret) / 10.0
        if int(r.get("trades") or 0) < 3:
            score -= 2.0
        strat = r.get("strategy", "")
        if phase in ("ignite", "rally") and strat in ("volume_breakout", "ma_cross", "ma_converge"):
            score += 0.3
        elif phase in ("ice", "repair") and strat in ("shrink_pullback", "rsi", "macd_divergence"):
            score += 0.3
        return score

    best = max(pool, key=composite_rank)
    strat = best["strategy"]
    validation = strategy_backtest.run_backtest(bars, strategy_name=strat, short_risk=True, code=code, evaluate_from=split)
    signals = strategy_backtest._generate_signals(bars, strat)
    return {**validation, "recent_buy_signal": "buy" in signals[-3:],
            "label": STRATEGY_LABELS.get(strat, strat), "sample": "out_of_sample",
            "training_end_date": best["end_date"]}


POSITIVE_NEWS_WORDS: tuple[str, ...] = (
    "预增", "增长", "扭亏", "超预期", "中标", "签约", "获批", "回购", "增持",
    "突破", "量产", "订单", "合作", "创新高", "利好", "大涨", "涨停", "分红",
)
NEGATIVE_NEWS_WORDS: tuple[str, ...] = (
    "减持", "立案", "调查", "处罚", "预亏", "亏损", "下修", "违约", "诉讼",
    "质押", "问询", "退市", "解禁", "风险", "利空", "跌停", "暴跌", "终止",
)


def detect_early_accumulation(
    klines: list[dict[str, Any]],
    tech: dict[str, Any] | None = None,
    lhb_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Detect 5-15 day mild volume buildup + controlled range + not overextended from MA20 + LHB presence."""
    if not klines or len(klines) < 15:
        return {
            "detected": False,
            "level": "none",
            "detail": "K线不足15日，暂无法识别早期吸筹",
            "score_delta": 0.0,
        }

    bars = klines[-15:]
    prior_10 = bars[:10]
    recent_5 = bars[10:]

    prior_vols = [float(b.get("volume") or 0.0) for b in prior_10 if float(b.get("volume") or 0.0) > 0]
    recent_vols = [float(b.get("volume") or 0.0) for b in recent_5 if float(b.get("volume") or 0.0) > 0]
    if not prior_vols or not recent_vols:
        return {
            "detected": False,
            "level": "none",
            "detail": "成交量数据缺失，未识别到早期吸筹",
            "score_delta": 0.0,
        }

    prior_avg_vol = sum(prior_vols) / len(prior_vols)
    recent_avg_vol = sum(recent_vols) / len(recent_vols)
    vol_ratio_5_10 = recent_avg_vol / prior_avg_vol if prior_avg_vol > 0 else 0.0

    # Up days vs down days in recent 5 bars (and 10 bars)
    up_days_5 = 0
    down_days_5 = 0
    ranges_5: list[float] = []
    for idx, b in enumerate(recent_5):
        o = float(b.get("open") or 0.0)
        c = float(b.get("close") or 0.0)
        h = float(b.get("high") or c)
        l = float(b.get("low") or c)
        prev_c = float(bars[10 + idx - 1].get("close") or o or c)
        if c > prev_c or (c == prev_c and c >= o):
            up_days_5 += 1
        elif c < prev_c:
            down_days_5 += 1
        if prev_c > 0:
            ranges_5.append((h - l) / prev_c * 100.0)

    avg_range_5 = (sum(ranges_5) / len(ranges_5)) if ranges_5 else 0.0
    max_range_5 = max(ranges_5) if ranges_5 else 0.0

    # Check MA20 extension
    tech_ind = (tech or {}).get("indicators") or {}
    ma20 = tech_ind.get("ma20")
    latest_close = float(recent_5[-1].get("close") or 0.0)
    if ma20 is None or float(ma20) <= 0:
        closes_all = [float(b.get("close") or 0.0) for b in klines[-20:] if float(b.get("close") or 0.0) > 0]
        ma20_val = (sum(closes_all) / len(closes_all)) if closes_all else latest_close
    else:
        ma20_val = float(ma20)

    ma20_ext = (latest_close / ma20_val - 1.0) * 100.0 if ma20_val > 0 else 0.0
    not_overextended = (-5.0 <= ma20_ext <= 15.0)

    vol_buildup = vol_ratio_5_10 > 1.25
    more_up_days = up_days_5 > down_days_5
    controlled_range = (avg_range_5 <= 6.0) and (max_range_5 <= 9.5)

    # LHB hot-money or institution presence
    lhb = lhb_info or {}
    lhb_available = bool(lhb.get("available"))
    net_buy_in = float(lhb.get("net_buy_in") or 0.0)
    seats = [str(s) for s in (lhb.get("seats") or [])]
    has_jg = any("机构" in s for s in seats)
    has_hot = any(h in s for s in seats for h in KNOWN_HOT_SEATS)
    lhb_positive = lhb_available and (net_buy_in > 0 or has_jg or has_hot)

    if vol_buildup and more_up_days and controlled_range and not_overextended:
        if lhb_positive:
            level = "strong"
            score_delta = 6.0
            lhb_note = "机构/游资席位净买入共振"
        else:
            level = "moderate"
            score_delta = 4.0
            lhb_note = "量价温和放量堆量"
        detail = (
            f"近5日均量较前10日放大{vol_ratio_5_10:.2f}x，阳多阴少({up_days_5}涨/{down_days_5}跌)，"
            f"日均振幅{avg_range_5:.1f}%，偏离MA20仅{ma20_ext:+.1f}%（{lhb_note}）"
        )
        return {
            "detected": True,
            "level": level,
            "detail": detail,
            "score_delta": score_delta,
        }

    reasons: list[str] = []
    if not vol_buildup:
        reasons.append(f"5日均量比{vol_ratio_5_10:.2f}x<=1.25x")
    if not more_up_days:
        reasons.append(f"近5日涨跌天数({up_days_5}/{down_days_5})未占优")
    if not controlled_range:
        reasons.append(f"振幅偏大(均{avg_range_5:.1f}%)")
    if not not_overextended:
        reasons.append(f"偏离MA20({ma20_ext:+.1f}%)")
    return {
        "detected": False,
        "level": "none",
        "detail": "未触发早期吸筹：" + "，".join(reasons[:2]),
        "score_delta": 0.0,
    }


def compute_news_sentiment_delta(
    matched_news: list[str],
    news_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute stock-specific news sentiment score delta from matched_news."""
    if not matched_news:
        return {"delta": 0.0, "pos_hits": [], "neg_hits": [], "summary": "暂无个股相关快讯"}

    pos_hits: list[str] = []
    neg_hits: list[str] = []
    sentiment_map: dict[str, str] = {}
    for item in (news_items or []):
        c = str(item.get("content") or "")[:90]
        if c:
            sentiment_map[c] = str(item.get("sentiment") or "中性")

    delta = 0.0
    for snippet in matched_news:
        s_pos = [w for w in POSITIVE_NEWS_WORDS if w in snippet]
        s_neg = [w for w in NEGATIVE_NEWS_WORDS if w in snippet]
        for w in s_pos:
            if w not in pos_hits:
                pos_hits.append(w)
        for w in s_neg:
            if w not in neg_hits:
                neg_hits.append(w)

        raw_sent = sentiment_map.get(snippet, "中性")
        if s_neg or raw_sent == "利空":
            delta -= 3.5 if s_neg else 2.0
        elif s_pos or raw_sent == "利好":
            delta += 2.5 if s_pos else 1.5

    delta = round(_clamp(delta, -8.0, 6.0), 1)
    parts: list[str] = []
    if pos_hits:
        parts.append("利好催化:" + "、".join(pos_hits[:3]))
    if neg_hits:
        parts.append("风险提示:" + "、".join(neg_hits[:3]))
    summary = "；".join(parts) if parts else "相关快讯偏中性"
    return {"delta": delta, "pos_hits": pos_hits, "neg_hits": neg_hits, "summary": summary}


def build_trade_plan(
    price: float,
    pct: float,
    phase: str,
    final_score: int,
    high_risk: bool,
    sector_delta: float,
    lhb_delta: float,
    news_sent: dict[str, Any],
    tech: dict[str, Any],
    *,
    quote: dict[str, Any] | None = None,
    sector_pct: float | None = None,
    data_issue: str = "",
    market_weak: bool = False,
) -> dict[str, Any]:
    """Build explicit buy/sell zones, stop-loss, take-profit, and exit triggers."""
    if price <= 0:
        return {
            "can_buy": False,
            "risk_block": True,
            "entry_eligible": False,
            "buy_status": "风险回避",
            "entry_reason": "报价无效或停牌",
            "buy_zone": [],
            "take_profit": 0.0,
            "stop_loss": 0.0,
            "sell_triggers": ["报价无效或停牌，暂不参与"],
        }

    indicators = tech.get("indicators") or {}
    levels = tech.get("levels") or {}
    ma5 = indicators.get("ma5")
    ma10 = indicators.get("ma10")
    support = levels.get("support")
    resistance = levels.get("resistance")

    # 1. Buy zone [low_px, high_px] around MA5 / MA10 / support
    anchors: list[float] = []
    for v in (ma5, ma10, support):
        if v is not None:
            fv = float(v)
            if price * 0.85 <= fv <= price * 1.03:
                anchors.append(fv)

    if anchors:
        raw_low = min(anchors)
        raw_high = max(anchors)
        low_px = round(max(price * 0.90, min(raw_low, price * 0.99)), 2)
        high_px = round(min(price * 1.01, max(raw_high, low_px)), 2)
    else:
        low_px = round(price * 0.96, 2)
        high_px = round(price * 0.99, 2)

    if low_px > high_px:
        low_px, high_px = high_px, low_px
    if low_px <= 0:
        low_px = round(price * 0.96, 2)
    if high_px <= 0:
        high_px = round(price * 0.99, 2)

    # 2. Stop loss: tighter of support*0.985 and price*0.96, strictly < price
    sl_candidates = [price * 0.96]
    if support is not None and float(support) > 0:
        sup_sl = float(support) * 0.985
        if sup_sl < price * 0.995:
            sl_candidates.append(sup_sl)
    # "Tighter" stop loss = closer to current price (higher price)
    raw_sl = max(sl_candidates)
    stop_loss = round(min(raw_sl, price * 0.985), 2)
    if stop_loss >= price:
        stop_loss = round(price * 0.96, 2)
    if stop_loss >= price:
        stop_loss = round(max(0.01, price - 0.01), 2)

    # Prices below the stop cannot be entry candidates. A fully crossed range is invalid.
    low_px = round(max(low_px, stop_loss + 0.01), 2)
    buy_zone = [low_px, high_px] if stop_loss < low_px <= high_px else []

    # 3. Take profit: resistance & +5%~+10% target, tightened in weak market/sector
    weak_env = (phase in ("ebb", "ice", "climax")) or (sector_delta < 0)
    if weak_env:
        target_mult = 1.05
    elif phase in ("ignite", "rally") and (sector_delta >= 4 or lhb_delta >= 5):
        target_mult = 1.10
    else:
        target_mult = 1.08

    target_px = price * target_mult
    if resistance is not None and float(resistance) > price * 1.02:
        res_px = float(resistance)
        # Blend target with resistance when resistance is within reasonable range
        if res_px <= price * 1.15:
            target_px = max(price * 1.04, (target_px + res_px) / 2.0)

    take_profit = round(max(target_px, price * 1.03), 2)
    if take_profit <= price:
        take_profit = round(price * 1.05, 2)
    if take_profit <= price:
        take_profit = round(price + 0.01, 2)

    # 4. can_buy & buy_status
    neg_news_severe = float(news_sent.get("delta") or 0.0) <= -3.5
    risk_block = high_risk or final_score < 45 or neg_news_severe
    eligible = not (risk_block or data_issue or market_weak) and phase in ("ignite", "rally", "repair") and final_score >= 68
    if risk_block:
        reason, buy_status = "个股风险或评分未达底线", "风险回避"
    elif data_issue:
        reason, buy_status = data_issue, "仅观察·行情待核验"
    elif phase not in ("ignite", "rally", "repair") or market_weak:
        reason, buy_status = "市场环境暂未达到开仓条件", "大盘防守·暂缓主动买"
    elif final_score < 68:
        reason, buy_status = "评分未达到开仓门槛", "观望等待确认"
    else:
        reason = entry_blocker(quote or {"price": price, "pct": pct}, buy_zone, stop_loss, sector_pct=sector_pct)
        buy_status = "观望等待确认" if reason else "低吸条件满足"

    # 5. Sell triggers
    sell_triggers: list[str] = [
        f"跌破止损位 {stop_loss:.2f} 元（或有效跌破支撑位）无条件止损",
        f"上冲至 {take_profit:.2f} 元附近滞涨/放量长上影时分批止盈",
    ]
    if ma5 is not None:
        sell_triggers.append(f"收盘跌破5日均线({float(ma5):.2f}元)且次日无法反包则减仓")
    else:
        sell_triggers.append("放量冲高回落超过3%或涨停炸板不能回封时兑现")
    if phase in ("ebb", "ice", "climax"):
        sell_triggers.append("市场情绪处于退潮/冰点/高潮分歧期，次日不板或弱转弱即离场")
    if neg_news_severe:
        sell_triggers.append("存在个股利空消息催化，优先逢高兑现回避风险")

    return {
        "can_buy": not reason,
        "risk_block": risk_block,
        "entry_eligible": eligible,
        "entry_reason": reason or "现价已进区间且从盘中低位回升",
        "buy_status": buy_status,
        "buy_zone": buy_zone,
        "take_profit": take_profit,
        "stop_loss": stop_loss,
        "sell_triggers": sell_triggers,
    }


def analyze_candidate_deep(
    candidate: dict[str, Any],
    date_str: str,
    phase: str,
    industry_sectors: list[dict[str, Any]],
    concept_sectors: list[dict[str, Any]],
    force: bool = False,
) -> dict[str, Any]:
    """Fetch K-lines ONCE (with 300s cache) and run tech + 7-strategy backtest + LHB + sector."""
    import backend

    code = candidate["code"]
    quote = candidate["quote"]
    price = float(quote.get("price") or 0)
    cache_key = f"stock_deep:{code}:{date_str}"

    deep = None if force else _cache_get(cache_key, DEEP_CACHE_TTL)
    if deep is None:
        klines: list[dict[str, Any]] = []
        try:
            fetch = strategy_backtest.fetch_kline if force else backend.get_cached_kline
            klines = fetch(code, days=130, timeout=8.0)
        except Exception:
            klines = []
        now = datetime.now(_CST)
        allow_final = date_str == now.date().isoformat() and now.strftime("%H%M") >= "1505"
        klines = [bar for bar in klines if bar["date"] < date_str or (allow_final and bar["date"] == date_str)]

        if len(klines) >= 20:
            tech = tech_analyzer.analyze_klines(klines, current_price=price)
            best_strat = _pick_best_strategy(klines, phase, code)
            data_insufficient = False
        else:
            tech = tech_analyzer.analyze_klines([], current_price=price)
            best_strat = None
            data_insufficient = True

        intel: dict[str, Any] = {
            "industry": "",
            "concepts": [],
            "notices": [],
            "risk_notices": [],
            "positive_notices": [],
            "intel_score_delta": 0,
        }
        try:
            fetched_intel = stock_intel.fetch_stock_intel(code)
            if isinstance(fetched_intel, dict):
                intel = fetched_intel
        except Exception:
            pass

        # Sector lookup: check lead_code first, then stock_intel industry, then Eastmoney fallback
        sector_name = ""
        for sec in industry_sectors + concept_sectors:
            if sec.get("lead_code") == code:
                sector_name = str(sec.get("name") or "")
                break
        if not sector_name and intel.get("industry"):
            sector_name = str(intel.get("industry") or "")
        if not sector_name:
            sector_name = fetch_stock_sector_info(code)

        lhb_info = fetch_stock_lhb_info(code, date_str)
        early_acc = detect_early_accumulation(klines, tech, lhb_info)
        deep = {
            "tech": tech,
            "best_strategy": best_strat,
            "data_insufficient": data_insufficient,
            "sector_name": sector_name,
            "stock_intel": intel,
            "lhb": lhb_info,
            "early_accumulation": early_acc,
        }
        _cache_set(cache_key, deep)

    return deep


def _parse_month_from_date(date_str: str | None) -> int:
    if date_str:
        try:
            return datetime.strptime(date_str.strip()[:10], "%Y-%m-%d").month
        except ValueError:
            pass
    return datetime.now().month


def score_candidate(
    candidate: dict[str, Any],
    deep: dict[str, Any],
    phase: str,
    industry_sectors: list[dict[str, Any]],
    concept_sectors: list[dict[str, Any]],
    news_items: list[dict[str, Any]],
    month: int | None = None,
    dynamic_themes: list[str] | None = None,
    *,
    data_issue: str = "",
    market_weak: bool = False,
    sector_days: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Apply the 6-factor scoring model, regime multiplier, and anti-trap guardrails."""
    code = candidate["code"]
    name = candidate["name"]
    sources = candidate["sources"]
    quote = candidate["quote"]
    pct = float(quote.get("pct") or 0)
    price = float(quote.get("price") or 0)
    turnover = float(quote.get("turnover") or 0)
    vol_ratio = float(quote.get("vol_ratio") or 0)

    tech = deep["tech"]
    best_strat = deep.get("best_strategy")
    data_insufficient = bool(deep.get("data_insufficient"))
    sector_name = str(deep.get("sector_name") or "")
    lhb = deep.get("lhb") or {"available": False, "net_buy_in": 0.0, "seats": []}

    risk_tags: list[str] = []
    guardrail_reasons: list[str] = []

    # Factor 1: Market Emotion Phase
    multiplier, market_delta = REGIME_CONFIG.get(phase, (0.95, 0))

    # Factor 2: Sector Strength (-8 to +12)
    sector_delta = 0.0
    sector_rank = None
    is_sector_lead = False
    sector_pct = None
    for rank_in_list, sec in [*enumerate(industry_sectors, 1), *enumerate(concept_sectors, 1)]:
        sname = str(sec.get("name") or "")
        if rank_in_list <= 15 and sec.get("lead_code") == code:
            is_sector_lead = True
            if not sector_name:
                sector_name = sname
        if sector_name and (sector_name == sname or sector_name in sname or sname in sector_name):
            if sector_rank is None or rank_in_list < sector_rank:
                sector_rank = rank_in_list
                sector_pct = float(sec.get("pct") or 0)
            if rank_in_list <= 5 and float(sec.get("pct") or 0) > 0:
                sector_delta = max(sector_delta, 8.0)
            elif rank_in_list <= 10 and float(sec.get("pct") or 0) > 0:
                sector_delta = max(sector_delta, 4.0)
            elif float(sec.get("net_in_yi") or 0) < 0 and float(sec.get("pct") or 0) < 0:
                sector_delta = min(sector_delta, -5.0)
    if is_sector_lead:
        sector_delta += 4.0
    persistence = (sector_days or {}).get(sector_name, 0)
    if sector_pct is not None:
        sector_delta += _clamp((pct - sector_pct) * 0.75, -4.0, 4.0)
        sector_delta += min(persistence, 3)
    sector_delta = _clamp(sector_delta, -8.0, 12.0)

    # Factor 3: LHB Net Flow & Seat Quality (-15 to +15)
    lhb_delta = 0.0
    lasa_cnt = 0
    jg_cnt = 0
    hot_hits: list[str] = []
    lhb_available = bool(lhb.get("available"))
    net_buy_in = float(lhb.get("net_buy_in") or 0.0)
    seats = list(lhb.get("seats") or [])
    if not lhb_available:
        risk_tags.append("无近期龙虎榜")
    else:
        if net_buy_in > 0:
            lhb_delta += min(10.0, 6.0 + net_buy_in / 5e7)
        elif net_buy_in < 0:
            lhb_delta -= min(12.0, 6.0 + abs(net_buy_in) / 5e7)

        jg_cnt = sum(1 for s in seats if "机构" in str(s))
        lasa_cnt = sum(1 for s in seats if "拉萨" in str(s))
        hot_hits = [h for h in KNOWN_HOT_SEATS if any(h in str(s) for s in seats)]

        if jg_cnt > 0:
            lhb_delta += min(8.0, jg_cnt * 4.0)
        if hot_hits:
            lhb_delta += 5.0
        if lasa_cnt >= 2:
            lhb_delta -= 8.0
            risk_tags.append("拉萨系扎堆")
            guardrail_reasons.append(f"散户席位(拉萨系)出现{lasa_cnt}次，接力偏散")
        lhb_delta = _clamp(lhb_delta, -15.0, 15.0)

    # Factor 4: Intraday Anomaly Signals (-15 to +12)
    anomaly = _detect_intraday_signal(quote)
    akind = anomaly["kind"]
    anomaly_delta = 0.0
    if akind == "ignite":
        anomaly_delta = 3.0 if phase in ("climax", "ebb") else 8.0
    elif akind == "accumulate":
        anomaly_delta = 10.0
    elif akind == "pullback":
        anomaly_delta = -10.0
    elif akind == "broken_limit":
        anomaly_delta = -12.0
    anomaly_delta = _clamp(anomaly_delta, -15.0, 12.0)

    # Factor 5: Technical & Chip Position (-15 to +15)
    tech_delta = _clamp(float(tech.get("tech_score_delta") or 0.0), -15.0, 15.0)
    if data_insufficient:
        tech_delta = 0.0
        risk_tags.append("数据不足")

    # Factor 6: Best Historical T+1 Strategy Match (-6 to +15)
    strategy_delta = 0.0
    if not data_insufficient and best_strat:
        win_rate = float(best_strat.get("win_rate") or 0.0)
        tot_ret = float(best_strat.get("total_return") or 0.0)
        bench_ret = float(best_strat.get("benchmark_return") or 0.0)
        sharpe = float(best_strat.get("sharpe") or 0.0)
        trades = int(best_strat.get("trades") or 0)
        strat_name = str(best_strat.get("strategy") or "")

        if trades >= 3:
            if win_rate >= 65.0 and sharpe >= 1.0 and tot_ret > bench_ret:
                strategy_delta += 6.0
            elif win_rate >= 55.0 and tot_ret > bench_ret:
                strategy_delta += 4.0
            elif win_rate < 45.0 and tot_ret < 0:
                strategy_delta -= 4.0
        if phase in ("ignite", "rally") and strat_name in ("volume_breakout", "ma_cross", "ma_converge"):
            strategy_delta += 5.0
        elif phase in ("ice", "repair") and strat_name in ("shrink_pullback", "rsi", "macd_divergence"):
            strategy_delta += 5.0
        if best_strat.get("recent_buy_signal"):
            strategy_delta += 4.0
        strategy_delta = _clamp(strategy_delta, -6.0, 15.0)

    # Anti-Trap Guardrails
    guardrail_delta = 0.0
    chip = tech.get("chip_distribution") or {}
    indicators = tech.get("indicators") or {}
    profit_ratio = float(chip.get("profit_ratio") or 0.0)
    rsi14 = indicators.get("rsi14")
    ma20 = indicators.get("ma20")

    high_pos_trigger = (
        akind in ("pullback", "broken_limit")
        or (rsi14 is not None and float(rsi14) > 75.0)
        or (ma20 is not None and float(ma20) > 0 and price > float(ma20) * 1.25 and turnover > 15.0)
    )
    if profit_ratio > 85.0 and high_pos_trigger:
        guardrail_delta -= 12.0
        risk_tags.append("高位派发风险")
        guardrail_reasons.append(f"获利盘{profit_ratio:.1f}%叠加高位放量/回落/超买信号，触发高位派发防护(-12)")

    if phase in ("ebb", "ice") and pct > 7.0:
        guardrail_delta -= 8.0
        risk_tags.append("退潮追高风险")
        guardrail_reasons.append(f"情绪处于{phase}阶段，日内涨幅{pct:+.2f}%过高，触发追高惩罚(-8)")

    _, matched_news = split_macro_and_stock_news(
        news_items, code=code, name=name, sector_name=sector_name
    )
    news_sent = compute_news_sentiment_delta(matched_news, news_items)
    news_delta = float(news_sent["delta"])
    if news_sent["neg_hits"]:
        risk_tags.append("新闻利空提示")
        guardrail_reasons.append(f"个股快讯含风险词({'、'.join(news_sent['neg_hits'][:3])})，新闻情绪扣分({news_delta:+.1f})")

    early_acc = deep.get("early_accumulation") or {
        "detected": False,
        "level": "none",
        "detail": "",
        "score_delta": 0.0,
    }
    early_acc_delta = float(early_acc.get("score_delta") or 0.0)

    target_month = month if month is not None else datetime.now().month
    seasonal_info = seasonal_themes.match_seasonal_themes(
        target_month, name, sector_name, matched_news, dynamic_themes=dynamic_themes
    )
    seasonal_delta = float(seasonal_info.get("score_delta") or 0.0)

    intel = deep.get("stock_intel") or {
        "industry": "",
        "concepts": [],
        "notices": [],
        "risk_notices": [],
        "positive_notices": [],
        "intel_score_delta": 0,
    }
    intel_delta = _clamp(float(intel.get("intel_score_delta") or 0.0), -12.0, 6.0)
    risk_notices = list(intel.get("risk_notices") or [])
    positive_notices = list(intel.get("positive_notices") or [])
    if risk_notices:
        risk_tags.append("公告风险提示")
        guardrail_reasons.append(f"近期公告含风险项({len(risk_notices)}条)：{str(risk_notices[0])[:40]}")

    raw_score = (
        50.0
        + market_delta
        + sector_delta
        + lhb_delta
        + anomaly_delta
        + tech_delta
        + strategy_delta
        + early_acc_delta
        + seasonal_delta
        + intel_delta
        + news_delta
        + guardrail_delta
    )
    base_clamped = _clamp(raw_score, 5.0, 98.0)
    final_score = int(round(_clamp(base_clamped * multiplier, 5.0, 98.0)))

    # Action label with regime cap
    if phase in ("ebb", "ice"):
        if final_score >= 60:
            action = "轻仓试错 / 严控回撤"
        elif final_score >= 45:
            action = "中性观望 / 等待确认"
        else:
            action = "谨慎防守 / 回避追高"
    else:
        if final_score >= 72:
            action = "积极关注"
        elif final_score >= 60:
            action = "偏多观察 / 分歧低吸"
        elif final_score >= 45:
            action = "中性观望 / 等待确认"
        else:
            action = "谨慎防守 / 回避追高"

    high_risk = (
        ("高位派发风险" in risk_tags)
        or ("退潮追高风险" in risk_tags)
        or (akind in ("pullback", "broken_limit"))
        or bool(risk_notices)
    )
    trade_plan = build_trade_plan(
        price=price,
        pct=pct,
        phase=phase,
        final_score=final_score,
        high_risk=high_risk,
        sector_delta=sector_delta,
        lhb_delta=lhb_delta,
        news_sent=news_sent,
        tech=tech,
        quote=quote,
        sector_pct=sector_pct,
        data_issue=data_issue or ("日线数据不足" if data_insufficient else ""),
        market_weak=market_weak,
    )

    return {
        "code": code,
        "name": name,
        "sources": sources,
        "score": final_score,
        "action": trade_plan["buy_status"] if not trade_plan["can_buy"] else action,
        "quote": {
            "price": price,
            "pct": pct,
            "vol_ratio": vol_ratio,
            "turnover": turnover,
            "amount_yi": float(quote.get("amount_yi") or 0),
            "quote_day": quote.get("quote_day"),
            "quote_time": quote.get("quote_time"),
            "quote_second": quote.get("quote_second"),
        },
        "anomaly": anomaly,
        "sector": {
            "name": sector_name or "未知板块",
            "rank": sector_rank,
            "is_lead": is_sector_lead,
            "pct": sector_pct,
            "positive_sessions": persistence,
        },
        "lhb": {
            "available": lhb_available,
            "net_buy_yi": round(net_buy_in / 1e8, 2),
            "jg_count": jg_cnt,
            "lasa_count": lasa_cnt,
            "hot_seats": hot_hits,
            "seats": seats[:10],
        },
        "tech": tech,
        "best_strategy": best_strat,
        "early_accumulation": early_acc,
        "seasonal_info": seasonal_info,
        "stock_intel": intel,
        "news_sentiment": news_sent,
        "trade_plan": trade_plan,
        "matched_news": matched_news,
        "risk_tags": risk_tags,
        "guardrail_reasons": guardrail_reasons,
        "high_risk": high_risk,
        "factor_breakdown": {
            "market_phase": round(market_delta, 1),
            "sector": round(sector_delta, 1),
            "lhb": round(lhb_delta, 1),
            "anomaly": round(anomaly_delta, 1),
            "tech": round(tech_delta, 1),
            "strategy": round(strategy_delta, 1),
            "early_accumulation": round(early_acc_delta, 1),
            "seasonal": round(seasonal_delta, 1),
            "stock_intel": round(intel_delta, 1),
            "news": round(news_delta, 1),
            "guardrail": round(guardrail_delta, 1),
            "multiplier": multiplier,
        },
    }


def get_recommendations(date_str: str | None = None, force: bool = False) -> dict[str, Any]:
    """Compute or return cached Today's Recommendations payload."""
    target_date = (date_str or datetime.now(_CST).date().isoformat()).strip()
    cache_key = f"recs:{target_date}"
    if not force:
        cached = _cache_get(cache_key, RECS_CACHE_TTL)
        if cached is not None:
            return cached

    with _RECS_REFRESH_LOCK:
        if not force:
            cached = _cache_get(cache_key, RECS_CACHE_TTL)
            if cached is not None:
                return cached
        return _cache_set(cache_key, _compute_recommendations(target_date, force))


def request_recommendations(target_date: str, force: bool = False) -> dict[str, Any]:
    """Return the latest result immediately and queue a refresh when due."""
    global _RECS_SNAPSHOT_LOADED, _RECS_ACTIVE_DATE
    if target_date != datetime.now(_CST).date().isoformat():
        historical = _read_daily_snapshot(target_date)
        if historical is not None:
            return {**_observation_snapshot(historical, "历史快照，仅供复盘"),
                    "historical": True, "status": "historical"}
        return {"date": target_date, "list": [], "historical": True, "status": "unavailable",
                "message": "该日期暂无当日留存的推荐快照"}
    key = f"recs:{target_date}"
    with _RECS_REQUEST_LOCK:
        if not _RECS_SNAPSHOT_LOADED:
            _RECS_SNAPSHOT_LOADED = True
            try:
                saved = json.loads(_RECS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
                saved_key = f"recs:{saved['date']}"
                with _LOCAL_CACHE_LOCK:
                    _LOCAL_CACHE.setdefault(saved_key, (float(saved["generated_ts"]), saved))
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, TypeError):
                logger.warning("Unable to load recommendation snapshot", exc_info=True)

        now = time.time()
        with _LOCAL_CACHE_LOCK:
            entry = _LOCAL_CACHE.get(key)
        snapshot = entry[1] if entry else None
        stale = entry is None or now - entry[0] >= RECS_CACHE_TTL
        for date, deadline in list(_RECS_RETRY_AT.items()):
            if deadline <= now:
                del _RECS_RETRY_AT[date]
        retry_at = _RECS_RETRY_AT.get(target_date)
        if (stale or force) and _RECS_ACTIVE_DATE is None and retry_at is None:
            _RECS_ACTIVE_DATE = target_date
            threading.Thread(target=_refresh_recommendations, args=(target_date, force), daemon=True).start()

        if snapshot and (stale or not snapshot.get("captured_live")):
            snapshot = _observation_snapshot(snapshot, "等待本时段行情刷新")
        elif snapshot:
            import backend
            view_time = datetime.now(_CST)
            if not backend.is_trading_session(view_time):
                snapshot = _observation_snapshot(snapshot, "非盘中，仅展示观察计划")
            else:
                snapshot = {**snapshot, "list": [
                    item if _quote_is_current(item["quote"], view_time) else _observation_item(item, "个股行情过期")
                    for item in snapshot.get("list", [])
                ]}

        return {
            **(snapshot or {"date": target_date, "list": [], "cache_ttl": RECS_CACHE_TTL}),
            "pending": snapshot is None,
            "stale": stale,
            "refreshing": (stale or force) and _RECS_ACTIVE_DATE is not None,
            "retry_after": max(1, int(retry_at - now + 1)) if retry_at else 0,
        }


def cached_recommendations(day):
    data = _cache_get(f"recs:{day}", RECS_CACHE_TTL) or {}
    return data if data.get("captured_live") else {}


def _observation_item(item, reason):
    plan = item.get("trade_plan") or {}
    if not plan.get("can_buy"):
        return item
    status = "仅观察"
    return {**item, "action": status,
            "trade_plan": {**plan, "can_buy": False, "buy_status": status, "entry_reason": reason}}


def _observation_snapshot(snapshot, reason):
    return {**snapshot, "entry_data_issue": snapshot.get("entry_data_issue") or reason,
            "list": [_observation_item(item, reason) for item in snapshot.get("list", [])]}


def _archive_dir() -> Path:
    return _RECS_SNAPSHOT_PATH.parent / "recommendation_history"


def _read_daily_snapshot(day):
    try:
        day = datetime.strptime(day, "%Y-%m-%d").date().isoformat()
        snapshot = json.loads((_archive_dir() / f"{day}.json").read_text(encoding="utf-8"))
        if snapshot["date"] == day and datetime.fromtimestamp(snapshot["generated_ts"], _CST).date().isoformat() == day:
            return snapshot
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def _sector_persistence(target_date):
    counts = {}
    present = 0
    for file in sorted(_archive_dir().glob("????-??-??.json"), reverse=True):
        if file.stem >= target_date:
            continue
        archive = _read_daily_snapshot(file.stem) or {}
        changes = archive.get("sector_close_changes") or {}
        if not changes:
            continue
        for name, pct in changes.items():
            if pct > 0:
                counts[name] = counts.get(name, 0) + 1
        present += 1
        if present >= 3:
            break
    return counts


def _save_snapshot(path, snapshot):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp_path = Path(out.name)
            json.dump(snapshot, out, ensure_ascii=False)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _refresh_recommendations(target_date: str, force: bool) -> None:
    global _RECS_ACTIVE_DATE
    try:
        snapshot = get_recommendations(target_date, force=force)
    except Exception:
        logger.exception("Recommendation refresh failed for %s", target_date)
        with _RECS_REQUEST_LOCK:
            _RECS_RETRY_AT[target_date] = time.time() + 60
    else:
        try:
            _save_snapshot(_RECS_SNAPSHOT_PATH, snapshot)
            if snapshot.get("list") and snapshot.get("date") == datetime.fromtimestamp(snapshot["generated_ts"], _CST).date().isoformat():
                _save_snapshot(_archive_dir() / f"{target_date}.json", snapshot)
                for old in sorted(_archive_dir().glob("????-??-??.json"))[:-60]:
                    old.unlink(missing_ok=True)
        except OSError:
            logger.warning("Unable to persist recommendation snapshot", exc_info=True)
    finally:
        with _RECS_REQUEST_LOCK:
            _RECS_ACTIVE_DATE = None


def _compute_recommendations(target_date: str, force: bool) -> dict[str, Any]:
    import backend

    market = backend.get_market_overview(target_date)
    emotion = market.get("emotion") or {}
    phase = str(emotion.get("phase") or "repair")
    now = datetime.now(_CST)
    today = now.date().isoformat()
    indices = market.get("indices") or []
    benchmark = next((index for index in indices if index.get("code") == "000001"), {})
    market_data_ready = bool(emotion and benchmark.get("quote_day") == target_date)
    during_session = target_date == today and backend.is_trading_session(now)
    breadth = backend.get_market_breadth() if during_session and market_data_ready else {}
    movers = (breadth.get("up", 0) + breadth.get("down", 0)) if not breadth.get("stale") else 0
    market_weak = (movers > 0 and breadth["up"] / movers < 0.35) or (
        bool(indices) and sum(index.get("pct", 0) <= -1 for index in indices) >= 2
    )

    unavailable_sectors: list[str] = []
    stale_sectors: dict[str, str] = {}
    sector_lists: list[list[dict[str, Any]]] = []
    for sector_type in ("industry", "concept"):
        try:
            snapshot = backend.get_sectors(sector_type, backend.EM_SECTOR_LIMIT)
        except (OSError, JSONDecodeError):
            snapshot = {"status": "unavailable"}
        if snapshot.get("status") == "unavailable":
            unavailable_sectors.append(sector_type)
        if snapshot.get("status") == "stale":
            stale_sectors[sector_type] = snapshot["fetched_at"]
        sector_lists.append(snapshot.get("list") or [])
    ind_sec, con_sec = sector_lists
    sector_days = _sector_persistence(target_date)
    if unavailable_sectors or stale_sectors:
        data_issue = "行业或概念行情尚未更新"
    elif not market_data_ready:
        data_issue = "指数或涨停池行情待核验"
    elif not during_session:
        data_issue = "非盘中，仅展示观察计划"
    else:
        data_issue = ""
    news_items = backend.get_news(40).get("list") or []
    macro_news, _ = split_macro_and_stock_news(news_items)
    zt_pool: list[dict[str, Any]] = []
    try:
        zt_pool = backend.fetch_zt_pool(target_date)
    except Exception:
        zt_pool = []
    dynamic_themes = seasonal_themes.extract_dynamic_themes(zt_pool, con_sec, news_items)

    pool = backend.build_monitor_pool(force=force)
    quotes = backend.fetch_batch_quotes([p["code"] for p in pool])
    if pool and not quotes:
        raise RuntimeError("暂未取得候选股报价")
    candidates = select_top_candidates(pool, quotes, limit=MAX_CANDIDATES)

    deep_map: dict[str, dict[str, Any]] = {}
    if candidates:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            fut_map = {
                executor.submit(
                    analyze_candidate_deep,
                    cand,
                    target_date,
                    phase,
                    ind_sec,
                    con_sec,
                    force,
                ): cand["code"]
                for cand in candidates
            }
            for fut in as_completed(fut_map):
                c = fut_map[fut]
                try:
                    deep_map[c] = fut.result()
                except Exception:
                    deep_map[c] = {
                        "tech": tech_analyzer.analyze_klines([]),
                        "best_strategy": None,
                        "data_insufficient": True,
                        "sector_name": "",
                        "lhb": {"available": False, "net_buy_in": 0.0, "seats": []},
                    }

    captured = datetime.now(_CST)
    live = during_session and captured.date().isoformat() == target_date and backend.is_trading_session(captured)
    if not live and not data_issue:
        data_issue = "交易时段已结束，仅展示观察计划"
    target_month = _parse_month_from_date(target_date)
    month_themes = seasonal_themes.match_seasonal_themes(
        target_month, "", "", dynamic_themes=dynamic_themes
    ).get("month_themes", [])

    items: list[dict[str, Any]] = []
    for cand in candidates:
        deep = deep_map.get(cand["code"])
        if deep is None:
            continue
        items.append(
            score_candidate(
                candidate=cand,
                deep=deep,
                phase=phase,
                industry_sectors=ind_sec,
                concept_sectors=con_sec,
                news_items=news_items,
                month=target_month,
                dynamic_themes=dynamic_themes,
                data_issue=data_issue or (
                    "个股行情过期" if not _quote_is_current(cand["quote"], captured) else ""
                ),
                market_weak=market_weak,
                sector_days=sector_days,
            )
        )

    items.sort(key=lambda x: (x["score"], x["quote"]["pct"]), reverse=True)
    if not data_issue:
        try:
            signal_tracker.record_recommendations(target_date, items[:10], captured_at=captured.isoformat(timespec="seconds"))
        except Exception:
            pass

    top_sectors = [
        {
            "name": s.get("name", ""),
            "pct": float(s.get("pct") or 0),
            "net_in_yi": float(s.get("net_in_yi") or 0),
            "lead_name": s.get("lead_name", ""),
            "lead_code": s.get("lead_code", ""),
        }
        for s in ind_sec[:3]
    ]

    return {
        "date": target_date,
        "updated_at": captured.strftime("%H:%M:%S"),
        "generated_ts": captured.timestamp(),
        "captured_live": live,
        "cache_ttl": int(RECS_CACHE_TTL),
        "market": {
            "phase": phase,
            "label": emotion.get("label", "修复"),
            "color": emotion.get("color", "#b0bec5"),
            "advice": emotion.get("advice", ""),
            "confirmed_days": emotion.get("confirmed_days", 1),
            "indices": market.get("indices", []),
            "breadth": breadth,
            "weak": market_weak,
            "sh_sz_amount_yi": market.get("sh_sz_amount_yi", 0),
        },
        "top_sectors": top_sectors,
        "unavailable_sectors": unavailable_sectors,
        "stale_sectors": stale_sectors,
        "entry_data_issue": data_issue,
        "sector_close_changes": {
            row["name"]: row["pct"] for row in ind_sec if row.get("name") and row.get("pct") is not None
        } if not unavailable_sectors and not stale_sectors and benchmark.get("quote_time", "") >= "1500" else {},
        "month_themes": month_themes,
        "dynamic_themes": dynamic_themes,
        "macro_news": macro_news,
        "pool_size": len(pool),
        "scored_count": len(items),
        "list": items,
    }
