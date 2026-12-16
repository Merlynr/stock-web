"""大A游资动向 - 本地轻量后端服务（零第三方依赖）。

提供：
1. 静态文件托管（web/index.html, jquery.min.js）
2. 代理转发（/status, /proxy）
3. 大盘全景与情绪周期（/api/market/overview）
4. 行业/概念板块资金排行（/api/sectors）
5. 双源 7x24 政策与财经快讯（/api/news）
6. 个股综合操作建议：纯本地规则引擎（/api/advice）
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import smtplib
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)
if __name__ == "__main__":
    sys.modules["backend"] = sys.modules[__name__]

import corporate_actions
import dataset_builder
import market_assistant as assistant
import market_quotes
import notification_outbox
import phase_tracker
import positions_manager
import recommender
import sector_snapshots
import signal_tracker
import stock_intel
import strategy_backtest
import tech_analyzer
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

ALLOWED_PROXY_HOSTS = {
    "applhb.longhuvip.com",
    "push2ex.eastmoney.com",
    "datacenter-web.eastmoney.com",
    "searchapi.eastmoney.com",
}

EM_UT_POOL = "7eea3edcaed734bea9cbfc24409ed989"
EM_UT_LIST = "bd1d9ddb04089700cf9c27f6f7426281"
EM_SECTOR_HOST = "82.push2.eastmoney.com"
EM_SECTOR_LIMIT = 80
_SECTOR_SNAPSHOTS = {
    kind: sector_snapshots.SectorSnapshot(kind, Path(WEB_DIR) / "sector_cache" / f"{kind}.json")
    for kind in ("industry", "concept")
}

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, Any]] = {}
_AUTO_BACKFILL_LOCK = threading.Lock()
_AUTO_BACKFILL_DONE = False
MARKET_CACHE_SECONDS = 60
NEWS_CACHE_SECONDS = 60
KLINE_CACHE_SECONDS = 5 * 60
_NEWS_REFRESH_LOCK = threading.Lock()

POSITIVE_WORDS = (
    "利好", "突破", "涨停", "增持", "回购", "中标", "大单", "净流入", "支持",
    "鼓励", "补贴", "降准", "降息", "宽松", "新高", "复苏", "超预期", "规划",
    "推进", "加速", "印发", "批复", "重大进展", "算力", "半导体", "国产替代",
)
NEGATIVE_WORDS = (
    "利空", "跌停", "减持", "预亏", "亏损", "立案", "调查", "处罚", "警示函",
    "退市", "解禁", "暴跌", "跳水", "净流出", "下修", "违约", "诉讼", "终止",
    "暂停", "风险提示", "问询函",
)
POLICY_WORDS = (
    "国务院", "发改委", "央行", "证监会", "工信部", "财政部", "商务部",
    "国常会", "政治局", "政策", "意见", "通知", "方案", "条例", "关税", "补贴",
)


def get_port() -> int:
    try:
        return int(os.environ.get("PORT") or "18888")
    except ValueError:
        return 18888


def cache_get(key: str, ttl: float) -> Any | None:
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and (time.time() - entry[0]) < ttl:
            return entry[1]
    return None


def cache_set(key: str, val: Any) -> Any:
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), val)
    return val


def http_get_text(url: str, encoding: str = "utf-8", timeout: float = 8.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="replace")


def http_get_json(url: str, timeout: float = 8.0) -> Any:
    return json.loads(http_get_text(url, "utf-8", timeout))


def _quote_stamp(raw):
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 12:
        return {}
    return {"quote_day": f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}", "quote_time": digits[8:12],
            "quote_second": digits[12:14] if len(digits) >= 14 else "00"}


def fetch_indices() -> list[dict[str, Any]]:
    """获取四大核心指数实时行情（腾讯接口）。"""
    codes = "sh000001,sz399001,sz399006,sh000688"
    raw = http_get_text(f"https://qt.gtimg.cn/q={codes}", encoding="gbk", timeout=6.0)
    out = []
    for line in raw.strip().splitlines():
        parts = line.split("~")
        if len(parts) <= 37:
            continue
        try:
            amount_wan = float(parts[37] or 0)
        except ValueError:
            amount_wan = 0.0
        out.append({
            "name": parts[1],
            "code": parts[2],
            "price": float(parts[3] or 0),
            **_quote_stamp(parts[30]),
            "pct": float(parts[32] or 0),
            "amount_yi": round(amount_wan / 10000.0, 2),
        })
    return out


def fetch_zt_pool(date_str: str) -> list[dict[str, Any]]:
    d = date_str.replace("-", "")
    url = (
        f"https://push2ex.eastmoney.com/getTopicZTPool?ut={EM_UT_POOL}"
        f"&dpt=wz.ztzt&Pageindex=0&Pagesize=500&sort=fbt:asc&date={d}"
    )
    data = http_get_json(url, timeout=8.0)
    return (data.get("data") or {}).get("pool") or []


def get_market_breadth() -> dict[str, Any]:
    """Count signs in Sina's sorted A-share list without downloading every page."""
    key = "market:breadth"
    cached = cache_get(key, 300)
    if cached is not None:
        return cached
    previous = cache_get(key, float("inf")) or {}
    if cache_get(key + ":retry", 30):
        return {**previous, "stale": True} if previous else {}
    service = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center."
    try:
        count = int(http_get_json(service + "getHQNodeStockCount?node=hs_a", timeout=3))
        if count < 1000:
            raise ValueError("incomplete A-share universe")
        pages = {}

        def value(index):
            page, offset = divmod(index, 100)
            if page not in pages:
                url = service + f"getHQNodeData?node=hs_a&num=100&sort=changepercent&asc=1&page={page + 1}"
                rows = http_get_json(url, timeout=3)
                values = [float(row["changepercent"]) for row in rows]
                if len(values) != min(100, count - page * 100) or values != sorted(values):
                    raise ValueError("incomplete market breadth page")
                pages[page] = values
            return pages[page][offset]

        def boundary(include_zero):
            lo, hi = 0, count
            while lo < hi:
                mid = (lo + hi) // 2
                current = value(mid)
                if current < 0 or (include_zero and current == 0):
                    lo = mid + 1
                else:
                    hi = mid
            return lo

        down = boundary(False)
        up = count - boundary(True)
        if up + down > count or up + down == 0:
            raise ValueError("market breadth is unavailable")
        result = {"up": up, "down": down, "flat_or_inactive": count - up - down,
                  "as_of": datetime.now(_CST).isoformat(timespec="seconds"), "source": "新浪A股行情"}
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        cache_set(key + ":retry", True)
        return {**previous, "stale": True} if previous else {}
    return cache_set(key, result)


def classify_emotion(pool: list[dict[str, Any]], indices: list[dict[str, Any]]) -> dict[str, Any]:
    """根据涨停梯队与指数表现计算 6 阶段情绪周期。"""
    zt_count = len(pool)
    first_board = sum(1 for p in pool if int(p.get("lbc") or 1) == 1)
    ge2 = sum(1 for p in pool if int(p.get("lbc") or 1) >= 2)
    max_height = max((int(p.get("lbc") or 1) for p in pool), default=0)
    broken_total = sum(int(p.get("zbc") or 0) for p in pool)
    seal_rate = round(zt_count / (zt_count + broken_total) * 100, 1) if (zt_count + broken_total) else 0.0

    # 借鉴 NiuCap market_phase 标定阈值做单日情绪定性
    if ge2 >= 50 or first_board >= 220:
        phase, label, color = "climax", "高潮", "#ff5252"
        advice = "短线情绪高潮，注意次日分化与高位接力风险，不宜盲目追高后排杂毛。"
    elif max_height >= 7 and ge2 >= 15:
        phase, label, color = "rally", "主升", "#ff7043"
        advice = "主升周期特征明显，聚焦核心主线龙头及分歧低吸机会。"
    elif max_height <= 4 and ge2 <= 6 and first_board <= 24:
        phase, label, color = "ice", "冰点", "#448aff"
        advice = "市场情绪处于冰点，防守为主，仅观察抗跌逆势题材或等待放量首阳。"
    elif ge2 >= 8 and seal_rate >= 65.0:
        phase, label, color = "ignite", "启动", "#00e676"
        advice = "情绪有启动回暖迹象，可关注前排首板及新催化题材持续性。"
    elif seal_rate > 0 and seal_rate < 57.0 and ge2 < 12:
        phase, label, color = "ebb", "退潮", "#ffd740"
        advice = "炸板偏多、连板晋级受阻，警惕退潮杀跌，严格控制仓位。"
    else:
        phase, label, color = "repair", "修复", "#b0bec5"
        advice = "情绪处于震荡修复期，重个股逻辑与主线聚焦，避免频繁追涨杀跌。"

    # 统计涨停行业分布 Top 8
    hy_counts: dict[str, int] = {}
    for p in pool:
        hy = str(p.get("hybk") or "").strip()
        if hy:
            hy_counts[hy] = hy_counts.get(hy, 0) + 1
    top_hy = sorted(hy_counts.items(), key=lambda x: x[1], reverse=True)[:8]

    sh_pct = indices[0]["pct"] if indices else 0.0
    if sh_pct <= -1.0 and phase not in ("ice", "ebb"):
        advice += "（指数偏弱，注意大盘系统性拖累）"

    return {
        "phase": phase,
        "label": label,
        "color": color,
        "advice": advice,
        "zt_count": zt_count,
        "first_board": first_board,
        "ge2_count": ge2,
        "max_height": max_height,
        "broken_total": broken_total,
        "seal_rate": seal_rate,
        "top_zt_industries": [{"name": k, "count": v} for k, v in top_hy],
    }


def get_market_overview(date_str: str) -> dict[str, Any]:
    global _AUTO_BACKFILL_DONE
    cache_key = f"market:{date_str}"
    cached = cache_get(cache_key, MARKET_CACHE_SECONDS)
    if cached is not None:
        return cached

    if not _AUTO_BACKFILL_DONE:
        with _AUTO_BACKFILL_LOCK:
            if not _AUTO_BACKFILL_DONE:
                _AUTO_BACKFILL_DONE = True
                try:
                    if len(phase_tracker.load_history()) < 5:
                        phase_tracker.backfill_recent_history(
                            fetch_zt_pool, classify_emotion, target_days=15, end_date=date_str
                        )
                except Exception:
                    pass

    with ThreadPoolExecutor(max_workers=2) as executor:
        indices_request = executor.submit(fetch_indices) if date_str == datetime.now(_CST).date().isoformat() else None
        pool_request = executor.submit(fetch_zt_pool, date_str)
        indices = indices_request.result() if indices_request else []
        pool = pool_request.result()
    emotion = classify_emotion(pool, indices) if pool else {}
    try:
        if emotion:
            tracked = phase_tracker.update_and_classify(date_str, emotion)
            emotion.update({key: tracked[key] for key in ("phase", "label", "color", "advice", "raw_phase", "confirmed_days", "recent_trend")})
            if indices and indices[0]["pct"] <= -1.0 and tracked["phase"] not in ("ice", "ebb"):
                emotion["advice"] += "（指数偏弱，注意大盘系统性拖累）"
    except Exception:
        pass
    total_amount = round(sum(i["amount_yi"] for i in indices[:2]), 2)  # 沪深两市成交额
    res = {
        "date": date_str,
        "updated_at": datetime.now(_CST).strftime("%H:%M:%S"),
        "indices": indices,
        "sh_sz_amount_yi": total_amount,
        "emotion": emotion,
    }
    return cache_set(cache_key, res)


def get_sectors(sector_type: str = "industry", limit: int = 30) -> dict[str, Any]:
    return _SECTOR_SNAPSHOTS[sector_type].get(limit, lambda: fetch_sector_rows(sector_type))


def _sector_number(value: Any) -> float:
    if value in (None, "", "-"):
        return 0.0
    if not isinstance(value, (int, float, str)):
        raise ValueError("invalid sector quote number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid sector quote number")
    return number


def fetch_sector_rows(sector_type: str) -> list[dict[str, Any]]:
    fs = "m:90+t:2+f:!50" if sector_type == "industry" else "m:90+t:3+f:!50"
    query = (
        f"pn=1&pz={EM_SECTOR_LIMIT}&po=1&np=1"
        f"&ut={EM_UT_LIST}&fltt=2&invt=2&fid=f3&fs={urllib.parse.quote(fs)}"
        f"&fields=f12,f14,f2,f3,f62,f184,f128,f140,f136"
    )
    data = http_get_json(f"https://{EM_SECTOR_HOST}/api/qt/clist/get?{query}", timeout=8.0)
    if not isinstance(data, dict) or data.get("rc", 0) != 0 or not isinstance(data.get("data"), dict):
        raise ValueError("invalid sector ranking response")
    diff = data["data"].get("diff")
    if not isinstance(diff, list):
        raise ValueError("invalid sector ranking rows")
    rows = []
    for item in diff:
        if not isinstance(item, dict) or not item.get("f12") or not item.get("f14"):
            raise ValueError("invalid sector ranking row")
        rows.append({
            "code": item.get("f12", ""),
            "name": item.get("f14", ""),
            "price": _sector_number(item.get("f2")),
            "pct": _sector_number(item.get("f3")),
            "net_in_yi": round(_sector_number(item.get("f62")) / 1e8, 2),
            "net_in_pct": _sector_number(item.get("f184")),
            "lead_name": item.get("f128", ""),
            "lead_code": item.get("f140", ""),
            "lead_pct": _sector_number(item.get("f136")),
        })
    return rows


def score_news_sentiment(text: str) -> tuple[str, bool]:
    pos = sum(1 for w in POSITIVE_WORDS if w in text)
    neg = sum(1 for w in NEGATIVE_WORDS if w in text)
    is_policy = any(w in text for w in POLICY_WORDS)
    if pos > neg:
        return "利好", is_policy
    if neg > pos:
        return "利空", is_policy
    return "中性", is_policy


def fetch_sina_news() -> list[dict[str, Any]]:
    url = (
        "https://zhibo.sina.com.cn/api/zhibo/feed?callback=cb"
        "&page=1&page_size=25&zhibo_id=152&tag_id=0&dire=f&dpc=1&pagesize=25"
    )
    raw = http_get_text(url, "utf-8", timeout=8.0)
    idx = raw.find("cb(")
    if idx < 0:
        return []
    payload, _ = json.JSONDecoder().raw_decode(raw[idx + 3:].lstrip())
    items = (((payload.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []
    out = []
    for it in items:
        content = re.sub(r"<[^>]+>", "", str(it.get("rich_text") or "")).strip()
        if not content:
            continue
        ctime = str(it.get("create_time") or "")
        tm = ctime[11:16] if len(ctime) >= 16 else ctime
        sent, is_policy = score_news_sentiment(content)
        out.append({
            "source": "新浪7×24",
            "time": tm,
            "ts_key": ctime,
            "content": content,
            "important": is_policy,
            "policy": is_policy,
            "sentiment": sent,
        })
    return out


def fetch_ths_news() -> list[dict[str, Any]]:
    url = "https://news.10jqka.com.cn/tapp/news/push/stock/?page=1&tag=&track=website&pagesize=25"
    data = http_get_json(url, timeout=8.0)
    items = (data.get("data") or {}).get("list") or []
    out = []
    for it in items:
        title = str(it.get("title") or "").strip()
        digest = str(it.get("digest") or "").strip()
        content = f"【{title}】{digest}" if (title and digest and title not in digest) else (digest or title)
        if not content:
            continue
        epoch = int(it.get("ctime") or 0)
        dt_str = datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S") if epoch else ""
        tm = dt_str[11:16] if len(dt_str) >= 16 else ""
        sent, is_policy = score_news_sentiment(content)
        red = str(it.get("color") or "") == "2"
        out.append({
            "source": "同花顺",
            "time": tm,
            "ts_key": dt_str,
            "content": content,
            "important": red or is_policy,
            "policy": is_policy,
            "sentiment": sent,
        })
    return out


def get_news(limit: int = 40) -> dict[str, Any]:
    cached = cache_get("news:latest", NEWS_CACHE_SECONDS)
    if cached is None:
        with _NEWS_REFRESH_LOCK:
            cached = cache_get("news:latest", NEWS_CACHE_SECONDS)
            if cached is None:
                snapshot = _fetch_news_snapshot()
                previous = cache_get("news:latest", float("inf"))
                if not snapshot["list"] and snapshot["errors"] and previous and previous["list"]:
                    snapshot = {**previous, "errors": snapshot["errors"], "stale": True}
                cached = cache_set("news:latest", snapshot)
    return {**cached, "list": cached["list"][:limit]}


def _fetch_news_snapshot() -> dict[str, Any]:
    merged: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = {"sina": executor.submit(fetch_sina_news), "ths": executor.submit(fetch_ths_news)}
        for name, request in requests.items():
            try:
                merged.extend(request.result())
            except Exception as e:
                errors[name] = str(e)

    # 指纹去重并按时间倒序
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    merged.sort(key=lambda x: x.get("ts_key", ""), reverse=True)
    for item in merged:
        fp = hashlib.md5(item["content"][:40].encode("utf-8")).hexdigest()
        if fp in seen:
            continue
        seen.add(fp)
        deduped.append(item)

    return {
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "errors": errors,
        "stale": False,
        "list": deduped,
    }


def get_cached_kline(code: str, days: int = 130, timeout: float = 10.0) -> list[dict[str, Any]]:
    code = strategy_backtest._norm_code(code)
    if not code:
        return []
    key = f"kline:{code}:{days}"
    cached = cache_get(key, KLINE_CACHE_SECONDS)
    if cached is not None:
        return cached
    rows = strategy_backtest.fetch_kline(code, days=days, timeout=timeout)
    if rows:
        with _CACHE_LOCK:
            _CACHE[key] = (time.time(), rows)
            keys = sorted((key for key in _CACHE if key.startswith("kline:")), key=lambda key: _CACHE[key][0])
            for oldest in keys[:-128]:
                del _CACHE[oldest]
    return rows


def build_stock_advice(payload: dict[str, Any]) -> dict[str, Any]:
    code = str(payload.get("code") or "").strip()
    name = str(payload.get("name") or code).strip()
    date_str = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
    net_buy_in = float(payload.get("netBuyIn") or 0)
    seats = payload.get("seats") or []

    market = get_market_overview(date_str)
    news = get_news(20)

    emotion = market.get("emotion", {})
    phase = emotion.get("phase", "repair")

    # 规则评分（满分 100）
    score = 50
    reasons = []
    risks = []

    if phase in ("rally", "ignite"):
        score += 15
        reasons.append(f"大盘处于「{emotion.get('label')}」阶段，短线容错率较高")
    elif phase in ("ebb", "ice"):
        score -= 15
        risks.append(f"大盘处于「{emotion.get('label')}」阶段，需警惕系统性退潮拖累")
    elif phase == "climax":
        score -= 5
        risks.append("市场情绪高潮，次日分歧概率大，追高风险高")

    if net_buy_in > 0:
        score += 12
        reasons.append(f"龙虎榜资金呈净买入（约 {round(net_buy_in / 1e8, 2)} 亿）")
    elif net_buy_in < 0:
        score -= 12
        risks.append(f"龙虎榜资金呈净卖出（约 {round(net_buy_in / 1e8, 2)} 亿）")

    lasa_cnt = sum(1 for s in seats if "拉萨" in str(s))
    jg_cnt = sum(1 for s in seats if "机构" in str(s))
    if jg_cnt > 0:
        score += 8
        reasons.append(f"榜单出现机构专用席位（{jg_cnt} 席次）")
    if lasa_cnt >= 2:
        score -= 10
        risks.append(f"散户席位（拉萨系）出现 {lasa_cnt} 次，筹码接力偏散")

    # 匹配相关快讯（仅匹配个股名称或代码，避免无关政策快讯污染）
    matched_news = [
        n["content"][:90] for n in news.get("list", [])
        if (name and name in n["content"]) or (code and code in n["content"])
    ][:4]

    # 技术面与筹码分布分析（网络或 K 线异常时优雅降级，不影响规则建议）
    tech: dict[str, Any] | None = None
    if code:
        try:
            tech = tech_analyzer.analyze_stock(code)
            score += int(tech.get("tech_score_delta") or 0)
        except Exception:
            tech = None

    # 个股行业、概念与近期公告情报（优雅降级）
    intel: dict[str, Any] = {
        "industry": "",
        "concepts": [],
        "risk_notices": [],
        "positive_notices": [],
        "intel_score_delta": 0,
    }
    if code:
        try:
            fetched_intel = stock_intel.fetch_stock_intel(code)
            if isinstance(fetched_intel, dict):
                intel = fetched_intel
                score += int(intel.get("intel_score_delta") or 0)
        except Exception:
            pass

    risk_notices = list(intel.get("risk_notices") or [])
    positive_notices = list(intel.get("positive_notices") or [])
    if risk_notices:
        risks.append(f"近期公告风险提示（{len(risk_notices)}条）：{str(risk_notices[0])[:40]}")
    if positive_notices:
        reasons.append(f"近期公告利好（{len(positive_notices)}条）：{str(positive_notices[0])[:40]}")

    score = max(10, min(95, score))
    if score >= 70:
        action = "偏多观察 / 逢分歧低吸"
    elif score >= 45:
        action = "中性观望 / 等待确认"
    else:
        action = "谨慎防守 / 逢高减仓"
    now = datetime.now(_CST)
    today = now.date().isoformat()
    cached = recommender.cached_recommendations(today) if date_str == today else {}
    item = next((item for item in cached.get("list", []) if item["code"] == code), {})
    plan = item.get("trade_plan") or {}
    ready = plan.get("can_buy") and recommender._quote_is_current(item.get("quote") or {}, now) and is_trading_session(now)
    if action == "偏多观察 / 逢分歧低吸" and not ready:
        action = "偏多观察 / 等待入场确认"

    return {
        "code": code,
        "name": name,
        "date": date_str,
        "mode": "rule",
        "score": score,
        "action": action,
        "market_label": emotion.get("label"),
        "reasons": reasons,
        "risks": risks,
        "matched_news": matched_news,
        "industry": str(intel.get("industry") or ""),
        "concepts": list(intel.get("concepts") or []),
        "risk_notices": risk_notices,
        "positive_notices": positive_notices,
        "tech_score_delta": tech.get("tech_score_delta", 0) if tech else 0,
        "trend_label": tech.get("trend_label") if tech else None,
        "indicators": tech.get("indicators") if tech else None,
        "levels": tech.get("levels") if tech else None,
        "chip_distribution": tech.get("chip_distribution") if tech else None,
        "chip_summary": tech.get("chip_summary", "") if tech else "",
        "tech_signals": tech.get("tech_signals", []) if tech else [],
    }


# ==================== 自选股、多源监控池与异动提醒 ====================
WATCHLIST_FILE = os.path.join(WEB_DIR, "watchlist.json")
NOTIFY_FILE = os.path.join(WEB_DIR, "notify_config.json")
_MONITOR_LOCK = threading.RLock()
_MONITOR_ENABLED = True
_MONITOR_INTERVAL = 100  # 秒（持仓与异动监控间隔）
ADMITTED_NOTIFY_CACHE = os.path.join(WEB_DIR, "admitted_notified_cache.json")
_ADMITTED_LOCK = threading.Lock()
_LAST_ADMITTED_CHECK_TS = 0.0
_MONITOR_LAST_SCAN = ""
_MONITOR_POOL_ITEMS: list[dict[str, Any]] = []
_MONITOR_ALERTS: list[dict[str, Any]] = []  # 最新在前，最多保留 80 条
_SNAP_HISTORY: dict[str, list[dict[str, float]]] = {}
_ALERT_COOLDOWN: dict[str, float] = {}  # key=(code, kind) -> ts


def _norm_code(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[-6:] if len(digits) >= 6 else ""


def search_stocks(keyword: str, limit: int = 15) -> list[dict[str, str]]:
    """通过腾讯 smartbox + 东财联想 + 本地持仓/自选/监控池检索 A 股股票。"""
    kw = str(keyword or "").strip()
    if not kw:
        return []
    cache_key = f"stock_search:{kw.lower()}"
    cached = cache_get(cache_key, 600.0)
    if cached is not None:
        return list(cached)[:limit]

    results: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(code: str, name: str) -> None:
        c = _norm_code(code)
        n = str(name or "").strip()
        if not c or not n or c in seen:
            return
        if not c.startswith(("0", "3", "6", "4", "8", "9")):
            return
        seen.add(c)
        results.append({"code": c, "name": n})

    # 1. 腾讯 smartbox（支持中文、拼音首字母、代码前缀）
    try:
        u = "https://smartbox.gtimg.cn/s3/?v=2&q=" + urllib.parse.quote(kw) + "&t=all"
        raw = http_get_text(u, "utf-8", timeout=4.0)
        m = re.search(r'v_hint="([^"]*)"', raw)
        if m:
            hint = json.loads('"' + m.group(1).replace('"', '\\"') + '"')
            for seg in hint.split("^"):
                parts = seg.split("~")
                if len(parts) >= 5 and parts[0] in ("sh", "sz", "bj") and "GP" in parts[4]:
                    _add(parts[1], parts[2])
    except Exception:
        pass

    # 2. 东财联想接口兜底
    if len(results) < limit:
        try:
            u = (
                "https://searchapi.eastmoney.com/api/suggest/get?input="
                + urllib.parse.quote(kw)
                + "&type=14&token=D43BF722C8E33BDC906FB84D85E326E8&count=12"
            )
            data = json.loads(http_get_text(u, "utf-8", timeout=4.0))
            for it in ((data.get("QuotationCodeTable") or {}).get("Data") or []):
                cls = str(it.get("Classify") or "")
                if cls and cls not in ("AStock", "BJStock"):
                    continue
                _add(str(it.get("Code") or ""), str(it.get("Name") or ""))
        except Exception:
            pass

    # 3. 本地自选 / 持仓 / 监控池兜底
    kw_low = kw.lower()
    for pool_list in (load_watchlist(), positions_manager.load_positions(), _MONITOR_POOL_ITEMS):
        for it in pool_list:
            c = str(it.get("code") or "")
            n = str(it.get("name") or "")
            if kw_low in c.lower() or kw_low in n.lower():
                _add(c, n)

    out = results[:limit]
    if out:
        cache_set(cache_key, out)
    return out


def _to_tencent_symbol(code: str) -> str:
    c = _norm_code(code)
    if not c:
        return ""
    if c.startswith(("6", "5", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _parse_opt_price(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return round(num, 4) if num > 0 else None


def load_watchlist() -> list[dict[str, Any]]:
    if not os.path.isfile(WATCHLIST_FILE):
        return []
    try:
        with open(WATCHLIST_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            out: list[dict[str, Any]] = []
            for it in data:
                if not isinstance(it, dict):
                    continue
                code = _norm_code(it.get("code", ""))
                if not code:
                    continue
                entry: dict[str, Any] = {"code": code, "name": str(it.get("name", ""))}
                for key in ("buy_low", "buy_high", "take_profit", "stop_loss"):
                    val = _parse_opt_price(it.get(key))
                    if val is not None:
                        entry[key] = val
                out.append(entry)
            return out
    except Exception:
        pass
    return []


def save_watchlist(items: list[dict[str, Any]]) -> None:
    with open(WATCHLIST_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def load_notify_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "smtp_host": os.environ.get("SMTP_HOST", ""),
        "smtp_port": int(os.environ.get("SMTP_PORT") or 465),
        "smtp_user": os.environ.get("SMTP_USER", ""),
        "smtp_pass": os.environ.get("SMTP_PASS", ""),
        "email_to": os.environ.get("NOTIFY_EMAIL_TO", ""),
        "tg_bot_token": os.environ.get("TG_BOT_TOKEN", ""),
        "tg_chat_id": os.environ.get("TG_CHAT_ID", ""),
        "tg_insecure_ssl": os.environ.get("TG_INSECURE_SSL", "").lower() in ("1", "true", "yes"),
        "tg_focus_only": os.environ.get("TG_FOCUS_ONLY", "1").lower() in ("1", "true", "yes"),
    }
    if os.path.isfile(NOTIFY_FILE):
        try:
            with open(NOTIFY_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for k, v in saved.items():
                    if v not in (None, ""):
                        cfg[k] = v
        except Exception:
            pass
    return cfg


def save_notify_config(data: dict[str, Any]) -> None:
    cur = load_notify_config()
    for k in ("smtp_host", "smtp_user", "smtp_pass", "email_to", "tg_bot_token", "tg_chat_id", "zzhuan_url", "zzhuan_token"):
        if k in data:
            val = str(data[k] or "").strip()
            # 脱敏占位符不覆盖原密码/token
            if val and set(val) != {"*"}:
                cur[k] = val
            elif val == "":
                cur[k] = ""
    if "tg_insecure_ssl" in data:
        cur["tg_insecure_ssl"] = bool(data["tg_insecure_ssl"])
    if "tg_focus_only" in data:
        cur["tg_focus_only"] = bool(data["tg_focus_only"])
    if "zzhuan_enabled" in data:
        cur["zzhuan_enabled"] = bool(data["zzhuan_enabled"])
    if "zzhuan_disable_direct_tg" in data:
        cur["zzhuan_disable_direct_tg"] = bool(data["zzhuan_disable_direct_tg"])
    if "smtp_port" in data:
        try:
            cur["smtp_port"] = int(data["smtp_port"] or 465)
        except ValueError:
            cur["smtp_port"] = 465
    with open(NOTIFY_FILE, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)


def masked_notify_config() -> dict[str, Any]:
    cfg = load_notify_config()
    return {
        "smtp_host": cfg.get("smtp_host", ""),
        "smtp_port": cfg.get("smtp_port", 465),
        "smtp_user": cfg.get("smtp_user", ""),
        "smtp_pass": "******" if cfg.get("smtp_pass") else "",
        "email_to": cfg.get("email_to", ""),
        "tg_bot_token": "******" if cfg.get("tg_bot_token") else "",
        "tg_chat_id": cfg.get("tg_chat_id", ""),
        "tg_insecure_ssl": bool(cfg.get("tg_insecure_ssl", False)),
        "tg_focus_only": bool(cfg.get("tg_focus_only", True)),
        "zzhuan_enabled": bool(cfg.get("zzhuan_enabled", False)),
        "zzhuan_url": cfg.get("zzhuan_url", ""),
        "zzhuan_token": "******" if cfg.get("zzhuan_token") else "",
        "zzhuan_disable_direct_tg": bool(cfg.get("zzhuan_disable_direct_tg", True)),
        "zzhuan_ready": bool(cfg.get("zzhuan_enabled") and cfg.get("zzhuan_url") and cfg.get("zzhuan_token")),
        "email_ready": bool(cfg.get("smtp_host") and cfg.get("smtp_user") and cfg.get("smtp_pass") and cfg.get("email_to")),
        "tg_ready": bool(cfg.get("tg_bot_token") and cfg.get("tg_chat_id")),
    }


def _send_email_sync(cfg: dict[str, Any], subject: str, body: str) -> str | None:
    if not (cfg.get("smtp_host") and cfg.get("smtp_user") and cfg.get("smtp_pass") and cfg.get("email_to")):
        return "邮件配置不完整"
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = cfg["smtp_user"]
    msg["To"] = cfg["email_to"]
    port = int(cfg.get("smtp_port") or 465)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=10) as s:
                s.login(cfg["smtp_user"], cfg["smtp_pass"])
                s.sendmail(cfg["smtp_user"], [cfg["email_to"]], msg.as_string())
        else:
            with smtplib.SMTP(cfg["smtp_host"], port, timeout=10) as s:
                s.starttls()
                s.login(cfg["smtp_user"], cfg["smtp_pass"])
                s.sendmail(cfg["smtp_user"], [cfg["email_to"]], msg.as_string())
        return None
    except Exception as e:
        return str(e)


def _tg_ssl_context(cfg: dict[str, Any]) -> ssl.SSLContext | None:
    if cfg.get("tg_insecure_ssl"):
        return ssl._create_unverified_context()
    return None


def discover_tg_chat_id(cfg: dict[str, Any]) -> tuple[str | None, str | None]:
    """从 Telegram Bot getUpdates 自动提取最新对话的 chat_id。"""
    token = cfg.get("tg_bot_token", "")
    if not token:
        return None, "请先填写 Telegram Bot Token"
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=12, context=_tg_ssl_context(cfg)) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            return None, str(res)
        for upd in reversed(res.get("result") or []):
            msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
            chat = msg.get("chat") or {}
            if chat.get("id") is not None:
                return str(chat["id"]), None
        return None, "未找到聊天记录，请先在 Telegram 给机器人发送一条 /start"
    except Exception as e:
        return None, str(e)


def _send_tg_sync(cfg: dict[str, Any], text: str) -> str | None:
    token = cfg.get("tg_bot_token", "")
    chat_id = cfg.get("tg_chat_id", "")
    if not (token and chat_id):
        return "Telegram 配置不完整"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json", "User-Agent": UA},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10, context=_tg_ssl_context(cfg)) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        return None if res.get("ok") else str(res)
    except Exception as e:
        return str(e)


def _alert_prefix(kind: str) -> str:
    if kind in ("pos_sl", "pos_time"):
        return "🚨 [持仓风控]"
    if kind in ("pos_tp1", "pos_tp2", "pos_trailing"):
        return "💰 [持仓止盈]"
    if kind in ("pos_change", "pos_new_high"):
        return "📈 [持仓异动]"
    if kind == "dataset_admitted":
        return "🎯 [准入关注]"
    if kind in ("price_buy", "price_tp", "price_sl"):
        return "📌 [自选到价]"
    return "⚡ [盘中异动]"


def should_send_tg_alert(alert: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """开启 tg_focus_only 时，仅推送持仓、自选到价与准入关注，过滤热榜杂项异动。"""
    if not cfg.get("tg_focus_only", True):
        return True
    kind = str(alert.get("kind") or "")
    sources = [str(s) for s in (alert.get("sources") or [])]
    if kind.startswith(("pos_", "price_")) or kind == "dataset_admitted":
        return True
    return ("我的持仓" in sources) or ("自选" in sources)


def format_alert_notification(alert: dict[str, Any], pos_info: dict[str, Any] | None = None) -> tuple[str, str]:
    kind = str(alert.get("kind") or "")
    prefix = _alert_prefix(kind)
    title = f"{prefix} {alert.get('name', '')}({alert.get('code', '')}) {alert.get('signal', '')}".strip()
    lines = [
        f"标的：{alert.get('name', '')} ({alert.get('code', '')})",
        f"信号：{alert.get('signal', '')}（{alert.get('direction', '')}）",
        f"现价：{alert.get('price', '-')} | 涨幅：{float(alert.get('pct') or 0):+.2f}% | 量比：{float(alert.get('vol_ratio') or 0):.2f} | 换手：{float(alert.get('turnover') or 0):.2f}%",
        f"来源：{', '.join(alert.get('sources') or [])}",
        f"详情：{alert.get('detail', '')}",
    ]
    if kind.startswith("pos_"):
        if pos_info is None:
            code = str(alert.get("code") or "")
            pos_info = next((p for p in positions_manager.load_positions() if p.get("code") == code), None)
        if pos_info:
            levels = alert.get("adjusted_levels") or pos_info
            lines.append(
                f"参考位：成本 {pos_info.get('buy_price', '-')} | 止盈1 {levels.get('tp1', '-')} | 硬止损 {levels.get('stop_loss', '-')}"
            )
        lines.append("建议：核对原买入逻辑是否仍成立，按计划执行。")
    event_ts = alert.get("event_ts")
    triggered = datetime.fromtimestamp(event_ts, _CST).strftime("%Y-%m-%d %H:%M:%S") if event_ts else alert.get("time", "")
    lines.append(f"触发时间：{triggered}")
    return title, "\n".join(lines)


_NOTIFY_WAKE = threading.Event()
_NOTIFY_LOCK = threading.Lock()
_NOTIFY_BUFFER: dict[tuple[str, str], dict[str, Any]] = {}
_NOTIFY_RESULTS: dict[tuple[str, str], tuple[dict[str, Any], str, float]] = {}


def _send_zzhuan_sync(cfg: dict[str, Any], payload_json: str) -> str | None:
    base = str(cfg.get("zzhuan_url") or "").strip().rstrip("/")
    token = str(cfg.get("zzhuan_token") or "").strip()
    if not (base and token):
        return "zZhuan 配置不完整"
    req = urllib.request.Request(
        f"{base}/v1/events",
        data=payload_json.encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": UA,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if 200 <= resp.status < 300:
                return None
            return f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return None  # Conflict / already ingested with different body: do not retry forever
        return f"HTTP {e.code}"
    except Exception as e:
        return str(e)


def _notification_destination(channel, cfg):
    if channel == "email":
        if not all(cfg.get(key) for key in ("smtp_host", "smtp_user", "smtp_pass", "email_to")):
            return None
        route = [cfg["smtp_host"], cfg.get("smtp_port") or 465, cfg["smtp_user"], cfg["email_to"]]
    elif channel == "zzhuan":
        if not (cfg.get("zzhuan_enabled") and cfg.get("zzhuan_url") and cfg.get("zzhuan_token")):
            return None
        route = [cfg["zzhuan_url"].rstrip("/"), hashlib.sha256(cfg["zzhuan_token"].encode()).hexdigest()[:12]]
    else:
        if not (cfg.get("tg_bot_token") and cfg.get("tg_chat_id")):
            return None
        route = [cfg["tg_bot_token"].partition(":")[0], cfg["tg_chat_id"]]
    return hashlib.sha256(json.dumps(route, ensure_ascii=False).encode("utf-8")).hexdigest()


def _build_zzhuan_event_json(alert: dict[str, Any], alert_id: str, title: str, body: str) -> str:
    kind = str(alert.get("kind") or "alert").strip()
    level = "error" if kind in ("pos_sl", "pos_time", "price_sl") else ("warn" if kind.startswith(("pos_tp", "price_")) else "info")
    privacy = "sensitive" if kind.startswith(("pos_", "position_")) else "personal"
    ts = alert.get("event_ts") or time.time()
    occurred = datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    ev = {
        "source": "stock-web",
        "source_event_id": str(alert.get("uid") or alert_id)[:256],
        "event_type": f"stock.{kind}" if not kind.startswith("position_") else kind.replace("_", "."),
        "occurred_at": occurred,
        "summary": (f"{title} {body}".strip() or f"stock-web {kind}")[:2000],
        "level": level,
        "visibility": "shared",
        "privacy_level": privacy,
        "detail": alert,
    }
    return json.dumps(ev, ensure_ascii=False)


def dispatch_alert_notifications(alert: dict[str, Any]) -> None:
    cfg = load_notify_config()
    destinations = {channel: _notification_destination(channel, cfg) for channel in ("email", "tg", "zzhuan")}
    if (cfg.get("zzhuan_enabled") and cfg.get("zzhuan_disable_direct_tg", True)) or not should_send_tg_alert(alert, cfg):
        destinations["tg"] = None
    if alert.get("kind") in ("position_upserted", "position_removed"):
        destinations["email"] = None
        destinations["tg"] = None
    if not any(destinations.values()):
        return
    title, body = format_alert_notification(alert)
    alert_id = alert.setdefault("alert_id", uuid4().hex)
    jobs = [
        dict(
            alert_id=alert_id,
            channel=channel,
            destination=destination,
            title=title,
            body=_build_zzhuan_event_json(alert, alert_id, title, body) if channel == "zzhuan" else body,
            created_at=alert.get("event_ts") or time.time(),
        )
        for channel, destination in destinations.items()
        if destination
    ]
    try:
        notification_outbox.enqueue(jobs)
    except (OSError, sqlite3.Error):
        logging.warning("通知队列暂不可写，等待重试")
        with _NOTIFY_LOCK:
            _NOTIFY_BUFFER.update({(job["alert_id"], job["channel"]): job for job in jobs})
    _NOTIFY_WAKE.set()


def _flush_notifications():
    with _NOTIFY_LOCK:
        jobs = list(_NOTIFY_BUFFER.values())
        results = list(_NOTIFY_RESULTS.values())
    notification_outbox.enqueue(jobs)
    for job, result, at in results:
        notification_outbox.finish(job, result, at)
    with _NOTIFY_LOCK:
        for job in jobs:
            _NOTIFY_BUFFER.pop((job["alert_id"], job["channel"]), None)
        for job, _, _ in results:
            _NOTIFY_RESULTS.pop((job["alert_id"], job["channel"]), None)


def _deliver_notification(job):
    cfg = load_notify_config()
    channel = job["channel"]
    if _notification_destination(channel, cfg) != job["destination"]:
        result = "cancelled"
    else:
        try:
            if channel == "email":
                error = _send_email_sync(cfg, job["title"], job["body"])
            elif channel == "zzhuan":
                error = _send_zzhuan_sync(cfg, job["body"])
            else:
                error = _send_tg_sync(cfg, job["title"] + "\n" + job["body"])
            result = "retry" if error else "sent"
        except Exception:
            result = "retry"
    # Persist the channel outcome before taking any more work, including when the DB is briefly busy.
    with _NOTIFY_LOCK:
        _NOTIFY_RESULTS[(job["alert_id"], channel)] = (job, result, time.time())


def _deliver_notifications_once():
    _flush_notifications()
    jobs = notification_outbox.claim(time.time())
    if jobs:
        with ThreadPoolExecutor(max_workers=len(jobs)) as executor:
            list(executor.map(_deliver_notification, jobs))
        _flush_notifications()


def _notification_loop():
    while True:
        _NOTIFY_WAKE.clear()
        try:
            _deliver_notifications_once()
        except Exception:
            logging.error("通知投递队列暂不可用，稍后重试")
        _NOTIFY_WAKE.wait(5)


def build_monitor_pool(force: bool = False) -> list[dict[str, Any]]:
    """合并 4 大数据源构建去重监控池（自选股 + 近期龙虎榜 + 股吧热榜 + 热门板块领涨股）。"""
    if not force:
        cached = cache_get("monitor:pool_data", 300.0)
        if cached is not None:
            return cached["items"]

    pool_map: dict[str, dict[str, Any]] = {}

    def add_stock(code: str, name: str, source: str) -> None:
        c = _norm_code(code)
        if not c:
            return
        if c not in pool_map:
            pool_map[c] = {"code": c, "name": name or c, "sources": []}
        elif name and pool_map[c]["name"] == c:
            pool_map[c]["name"] = name
        if source not in pool_map[c]["sources"]:
            pool_map[c]["sources"].append(source)

    # 1. 自选股与真实持仓
    for w in load_watchlist():
        add_stock(w["code"], w.get("name", ""), "自选")
    for pos in positions_manager.load_positions():
        add_stock(pos["code"], pos.get("name", ""), "我的持仓")

    # 2. 近期龙虎榜前 25 只
    try:
        lhb_data = http_get_json(
            "https://applhb.longhuvip.com/w1/api/index.php?st=25&a=GetStockList&c=LongHuBang&Index=0&apiv=w34&Type=2",
            timeout=6.0,
        )
        for row in (lhb_data.get("list") or [])[:25]:
            add_stock(row.get("ID", ""), row.get("Name", ""), "龙虎榜")
    except Exception:
        pass

    # 3. 股吧热门排行 Top 25
    try:
        req = urllib.request.Request(
            "https://emappdata.eastmoney.com/stockrank/getAllCurrentList",
            data=json.dumps({
                "appId": "appId01", "globalId": "786e4c21-70dc-435a-93bb-38",
                "marketType": "", "pageNo": 1, "pageSize": 25,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": UA},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=6.0) as r:
            guba = json.loads(r.read().decode("utf-8"))
        for row in guba.get("data") or []:
            add_stock(row.get("sc", ""), "", "股吧热榜")
    except Exception:
        pass

    # 4. 热门板块（行业 + 概念前 10）领涨股
    sector_status: dict[str, dict[str, Any]] = {}
    for stype in ("industry", "concept"):
        try:
            sec = get_sectors(stype, 10)
            sector_status[stype] = {key: value for key, value in sec.items() if key != "list"}
            for row in sec.get("list") or []:
                add_stock(row.get("lead_code", ""), row.get("lead_name", ""), "热门板块")
        except Exception:
            pass

    result = list(pool_map.values())[:80]
    cache_set("monitor:pool_data", {"items": result, "sector_snapshots": sector_status})
    return result


def fetch_batch_quotes(codes: list[str]) -> dict[str, dict[str, Any]]:
    """通过腾讯批量接口拉取实时报价（每批最多 45 只）。"""
    out: dict[str, dict[str, Any]] = {}
    syms = [_to_tencent_symbol(c) for c in codes]
    syms = [s for s in syms if s]
    for i in range(0, len(syms), 45):
        chunk = syms[i:i + 45]
        try:
            raw = http_get_text(f"https://qt.gtimg.cn/q={','.join(chunk)}", encoding="gbk", timeout=6.0)
        except Exception:
            continue
        for line in raw.strip().splitlines():
            p = line.split("~")
            if len(p) < 50:
                continue
            c = _norm_code(p[2])
            if not c:
                continue
            try:
                price = float(p[3] or 0)
                prev_close = float(p[4] or 0)
                open_px = float(p[5] or 0)
                pct = float(p[32] or 0)
                high = float(p[33] or 0)
                low = float(p[34] or 0)
                turnover = float(p[38] or 0)
                vol_ratio = float(p[49] or 0) if len(p) > 49 and p[49] else 0.0
                amount_wan = float(p[37] or 0)
            except ValueError:
                continue
            out[c] = {
                "code": c,
                "name": p[1],
                "price": price,
                "prev_close": prev_close,
                **_quote_stamp(p[30]),
                "open": open_px,
                "high": high,
                "low": low,
                "pct": pct,
                "turnover": turnover,
                "vol_ratio": vol_ratio,
                "amount_yi": round(amount_wan / 10000.0, 2),
            }
    return out


def _detect_stock_anomaly(q: dict[str, Any], sources: list[str]) -> list[dict[str, Any]]:
    """根据分时快照斜率、量比、换手与日内回撤识别游资吸筹/点火/出货异动。"""
    code = q["code"]
    price = q["price"]
    prev_close = q["prev_close"]
    high = q["high"]
    pct = q["pct"]
    turnover = q["turnover"]
    vol_ratio = q["vol_ratio"]
    if price <= 0 or prev_close <= 0:
        return []

    hist = _SNAP_HISTORY.setdefault(code, [])
    hist.append({"ts": time.time(), "pct": pct, "price": price})
    if len(hist) > 12:
        del hist[:-12]

    signals = []
    high_pct = (high - prev_close) / prev_close * 100.0 if high > 0 else pct
    pullback_pct = (high - price) / high * 100.0 if high > 0 else 0.0

    # 1. 短时急拉点火（对比历史快照或日内强势放量拉升）
    delta_pct = pct - hist[0]["pct"] if len(hist) >= 2 else 0.0
    if delta_pct >= 2.0 or (pct >= 4.0 and vol_ratio >= 1.8 and pullback_pct <= 1.2):
        signals.append({
            "kind": "ignite",
            "direction": "拉升/点火",
            "signal": "短时急拉点火" if delta_pct >= 2.0 else "放量强势拉升",
            "detail": f"涨幅 {pct:+.2f}%（短时变化 {delta_pct:+.2f}%），量比 {vol_ratio:.2f}，换手 {turnover:.2f}%",
        })

    # 2. 低位温和放量吸筹/试盘
    elif 1.5 <= pct <= 5.5 and vol_ratio >= 1.6 and turnover >= 3.0 and pullback_pct <= 1.5:
        signals.append({
            "kind": "accumulate",
            "direction": "吸筹/试盘",
            "signal": "温和放量推升",
            "detail": f"稳步走强 {pct:+.2f}%，量比 {vol_ratio:.2f}，换手 {turnover:.2f}%，接近日内高点",
        })

    # 3. 冲高回落 / 拉高出货
    if high_pct >= 4.0 and pullback_pct >= 2.8:
        signals.append({
            "kind": "pullback",
            "direction": "出货/风险",
            "signal": "冲高回落派发",
            "detail": f"日内最高 {high_pct:+.2f}%，当前回落 {pullback_pct:.2f}% 至 {pct:+.2f}%，注意资金出货",
        })

    # 4. 涨停炸板
    limit_pct = 19.5 if code.startswith(("30", "68")) else (29.5 if code.startswith(("4", "8")) else 9.8)
    if high_pct >= limit_pct and pct < high_pct - 0.5:
        signals.append({
            "kind": "broken_limit",
            "direction": "出货/风险",
            "signal": "涨停炸板分歧",
            "detail": f"触及涨停后开板，当前回落至 {pct:+.2f}%，换手 {turnover:.2f}%",
        })

    now_ts = time.time()
    out = []
    for s in signals:
        ckey = f"{code}:{s['kind']}"
        if now_ts - _ALERT_COOLDOWN.get(ckey, 0.0) < 600.0:
            continue
        _ALERT_COOLDOWN[ckey] = now_ts
        out.append({
            "code": code,
            "name": q["name"],
            "price": price,
            "pct": pct,
            "vol_ratio": vol_ratio,
            "turnover": turnover,
            "sources": sources,
            "time": datetime.now().strftime("%H:%M:%S"),
            **s,
        })
    return out


def _check_price_target_alerts(
    q: dict[str, Any], target: dict[str, Any], sources: list[str], *, allow_entry: bool = True,
    sector_pct: float | None = None, position_stop: float = 0.0,
) -> list[dict[str, Any]]:
    """Check current price against optional watchlist buy/take-profit/stop-loss targets."""
    price = float(q.get("price") or 0)
    if price <= 0 or not target:
        return []

    code = q["code"]
    buy_low = _parse_opt_price(target.get("buy_low"))
    buy_high = _parse_opt_price(target.get("buy_high"))
    take_profit = _parse_opt_price(target.get("take_profit"))
    stop_loss = _parse_opt_price(target.get("stop_loss"))

    signals: list[dict[str, str]] = []
    zone = []
    entry_stop = max(stop_loss or 0.0, position_stop)
    if buy_low is not None and buy_high is not None:
        zone = sorted((buy_low, buy_high))
    elif buy_high is not None or buy_low is not None:
        upper = buy_high if buy_high is not None else buy_low
        zone = [round(entry_stop + 0.01, 2), upper]
    if allow_entry and (not take_profit or price < take_profit) and not recommender.entry_blocker(
        q, zone, entry_stop, sector_pct=sector_pct,
    ):
        signals.append({
            "kind": "price_buy", "direction": "低吸条件满足", "signal": "低吸条件满足",
            "detail": f"现价 {price:.2f} 位于参考区间 [{zone[0]:.2f} ~ {zone[1]:.2f}]，盘中已有企稳迹象",
        })

    if take_profit is not None and price >= take_profit:
        signals.append({
            "kind": "price_tp",
            "direction": "到价止盈",
            "signal": "到价止盈",
            "detail": f"现价 {price:.2f} 达到止盈目标 {take_profit:.2f}",
        })

    if stop_loss is not None and price <= stop_loss:
        signals.append({
            "kind": "price_sl",
            "direction": "触及止损",
            "signal": "触及止损",
            "detail": f"现价 {price:.2f} 跌破止损线 {stop_loss:.2f}，注意风控",
        })

    out: list[dict[str, Any]] = []
    active = {s["kind"] for s in signals}
    with _MONITOR_LOCK:
        for kind in ("price_buy", "price_tp", "price_sl"):
            if kind == "price_buy" and not allow_entry and zone and zone[0] <= price <= zone[1]:
                continue
            if kind not in active:
                _ALERT_COOLDOWN.pop(f"{code}:{kind}", None)
        for s in signals:
            ckey = f"{code}:{s['kind']}"
            if ckey in _ALERT_COOLDOWN:
                continue
            _ALERT_COOLDOWN[ckey] = time.time()
            out.append({
                "code": code,
                "name": q.get("name") or target.get("name") or code,
                "price": price,
                "pct": float(q.get("pct") or 0),
                "vol_ratio": float(q.get("vol_ratio") or 0),
                "turnover": float(q.get("turnover") or 0),
                "sources": sources,
                "time": datetime.now(_CST).strftime("%H:%M:%S"),
                **s,
            })
    return out


def scan_monitor_once(force_pool: bool = False) -> dict[str, Any]:
    global _MONITOR_LAST_SCAN, _MONITOR_POOL_ITEMS
    pool = build_monitor_pool(force=force_pool)
    positions = positions_manager.load_positions()
    codes = dict.fromkeys(p["code"] for p in pool + positions)
    quotes = fetch_batch_quotes(list(codes))
    wl_map = {w["code"]: w for w in load_watchlist()}
    dividends = get_position_distributions(positions, datetime.now(_CST))
    now = datetime.now(_CST)
    live = is_trading_session(now)
    enriched_positions, pos_alerts = positions_manager.evaluate_positions(
        quotes, _ALERT_COOLDOWN, now.date().isoformat(),
        dividends=dividends, is_holiday=is_cn_market_holiday,
        alerts_enabled=live, quote_now=now, market_live=live,
    )
    pos_map = {pos["code"]: pos for pos in enriched_positions}
    recs = recommender.cached_recommendations(now.date().isoformat())
    rec_by_code = {item["code"]: item for item in recs.get("list", [])}

    merged_pool = []
    new_alerts = []
    for p in pool:
        q = quotes.get(p["code"], {})
        w_item = wl_map.get(p["code"], {})
        pos_item = pos_map.get(p["code"], {})
        item = {
            "code": p["code"],
            "name": q.get("name") or p["name"],
            "sources": p["sources"],
            "price": q.get("price", 0),
            "pct": q.get("pct", 0),
            "vol_ratio": q.get("vol_ratio", 0),
            "turnover": q.get("turnover", 0),
            "amount_yi": q.get("amount_yi", 0),
            "quote_day": q.get("quote_day"),
            "quote_time": q.get("quote_time"),
            "quote_second": q.get("quote_second"),
        }
        for key in ("buy_low", "buy_high", "take_profit", "stop_loss"):
            if key in w_item:
                item[key] = w_item[key]
        if pos_item:
            item["pos_buy_price"] = pos_item.get("buy_price")
            levels = pos_item["adjusted_levels"]
            item["pos_tp1"] = levels["tp1"]
            item["pos_stop_loss"] = levels["stop_loss"]
            item["pos_corporate_status"] = pos_item["corporate_action_status"]
            item["pos_dividend_per_share"] = pos_item["dividend_per_share"]
            item["pos_quote_status"] = pos_item["quote_status"]
            item["price"] = pos_item["current_price"]
            for field in ("quote_day", "quote_time", "quote_second"):
                item[field] = pos_item[field]
        merged_pool.append(item)
        if live and market_quotes.is_current(q, now):
            alerts = _detect_stock_anomaly(q, p["sources"])
            if w_item:
                plan = rec_by_code.get(p["code"], {})
                trade = plan.get("trade_plan") or {}
                allow_entry = bool(
                    trade.get("entry_eligible") and not recs.get("entry_data_issue")
                    and (not pos_item or pos_item["corporate_action_status"] == "ready")
                )
                alerts.extend(_check_price_target_alerts(
                    q, w_item, p["sources"], allow_entry=allow_entry,
                    sector_pct=(plan.get("sector") or {}).get("pct"),
                    position_stop=(pos_item.get("adjusted_levels") or {}).get("stop_loss", 0.0),
                ))
            new_alerts.extend(alerts)

    if enriched_positions and live:
        try:
            sectors = _SECTOR_SNAPSHOTS["industry"]
            # Read the last completed snapshot without a second upstream request.
            fresh = 0 <= now.timestamp() - sectors.fetched_ts < sector_snapshots.REFRESH_SECONDS
            changes = {r["name"]: r["pct"] for r in sectors.rows} if fresh else {}
            industries = {c: cache_get("pet:industry:" + c, 86400) for c in pos_map}
            new_alerts.extend(assistant.warnings(enriched_positions, quotes, industries, changes, now))
        except Exception:
            logging.exception("持仓预警生成失败")
    if pos_alerts:
        new_alerts.extend(pos_alerts)

    with _MONITOR_LOCK:
        _MONITOR_LAST_SCAN = datetime.now(_CST).strftime("%H:%M:%S")
        cache_set("monitor:pet_scan", {"ts": time.time(), "positions": enriched_positions})
        _MONITOR_POOL_ITEMS = merged_pool
    _publish_alerts(new_alerts)

    return {
        "enabled": _MONITOR_ENABLED,
        "last_scan": _MONITOR_LAST_SCAN,
        "pool_count": len(merged_pool),
        "new_alerts": len(new_alerts),
    }


_CST = timezone(timedelta(hours=8))
_HOLIDAY_CACHE_PATH = os.path.join(WEB_DIR, "cn_holidays_cache.json")
_HOLIDAY_LOCK = threading.Lock()
_BUILTIN_CN_HOLIDAYS: dict[int, set[str]] = {
    2025: {
        "2025-01-01", "2025-01-28", "2025-01-29", "2025-01-30", "2025-01-31",
        "2025-02-03", "2025-02-04", "2025-04-04", "2025-05-01", "2025-05-02",
        "2025-05-05", "2025-06-02", "2025-10-01", "2025-10-02", "2025-10-03",
        "2025-10-06", "2025-10-07", "2025-10-08",
    },
    2026: {
        "2026-01-01", "2026-01-02",
        "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23",
        "2026-04-06",
        "2026-05-01", "2026-05-04", "2026-05-05",
        "2026-06-19",
        "2026-09-25",
        "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    },
}


def _fetch_remote_cn_holidays(year: int) -> set[str]:
    """从公益节假日接口按年拉取法定节假日（失败时返回空集合，不影响主流程）。"""
    url = f"https://timor.tech/api/holiday/year/{year}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    if not isinstance(data, dict) or data.get("code") != 0:
        return set()
    holiday_map = data.get("holiday") or {}
    out: set[str] = set()
    for _, info in holiday_map.items():
        if isinstance(info, dict) and info.get("holiday") is True and info.get("date"):
            out.add(str(info["date"])[:10])
    return out


def get_cn_holidays(year: int) -> set[str]:
    """获取指定年份的中国法定节假日休市日期集合（内置日历 + 本地缓存 + 远程按年同步）。"""
    mem_key = f"cn_holidays:{year}"
    cached = cache_get(mem_key, 86400)
    if cached is not None:
        return set(cached)

    base = set(_BUILTIN_CN_HOLIDAYS.get(year, set()))
    with _HOLIDAY_LOCK:
        file_data: dict[str, list[str]] = {}
        if os.path.exists(_HOLIDAY_CACHE_PATH):
            try:
                with open(_HOLIDAY_CACHE_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    file_data = loaded
            except Exception:
                file_data = {}

        year_key = str(year)
        if year_key in file_data and isinstance(file_data[year_key], list):
            merged = base | {str(d)[:10] for d in file_data[year_key] if d}
            cache_set(mem_key, sorted(merged))
            return merged

        remote: set[str] = set()
        try:
            remote = _fetch_remote_cn_holidays(year)
        except Exception:
            remote = set()

        merged = base | remote
        if remote:
            file_data[year_key] = sorted(merged)
            try:
                with open(_HOLIDAY_CACHE_PATH, "w", encoding="utf-8") as f:
                    json.dump(file_data, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        cache_set(mem_key, sorted(merged))
        return merged


def is_cn_market_holiday(dt: datetime) -> bool:
    """判断北京时间日期是否命中 A 股法定节假日休市日。"""
    return dt.strftime("%Y-%m-%d") in get_cn_holidays(dt.year)


def get_market_status(now: datetime | None = None) -> dict[str, object]:
    """返回当前 A 股市场状态：盘中 / 节假日休市 / 周末休市 / 非交易时段。"""
    dt = datetime.now(_CST) if now is None else (now.astimezone(_CST) if now.tzinfo else now)
    if is_cn_market_holiday(dt):
        return {"trading_session": False, "holiday_closed": True, "reason": "节假日休市"}
    if dt.weekday() >= 5:
        return {"trading_session": False, "holiday_closed": False, "reason": "周末休市"}
    mins = dt.hour * 60 + dt.minute
    in_session = (9 * 60 + 15 <= mins <= 11 * 60 + 30) or (13 * 60 <= mins <= 15 * 60)
    return {
        "trading_session": in_session,
        "holiday_closed": False,
        "reason": "盘中" if in_session else "非交易时段",
    }


def is_trading_session(now: datetime | None = None) -> bool:
    """判断当前是否处于 A 股盘中交易时段（含周末与法定节假日休市过滤）。"""
    return bool(get_market_status(now)["trading_session"])


def get_position_distributions(positions, now):
    def load(position):
        code = position["code"]
        key = f"distributions:{code}:{position['buy_date']}"
        current_day = now.date().isoformat()
        cached = cache_get(key, 6 * 3600) or {}
        if cached.get("day") == current_day:
            return code, {"status": "ready", "events": cached["events"]}
        previous = (cache_get(key, float("inf")) or {}).get("events", [])
        if cache_get(key + ":retry", 300):
            return code, {"status": "unavailable", "events": previous}
        try:
            events = corporate_actions.fetch_distributions(code, http_get_json, position["buy_date"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            cache_set(key + ":retry", True)
            return code, {"status": "unavailable", "events": previous}
        cache_set(key, {"day": current_day, "events": events})
        return code, {"status": "ready", "events": events}

    if not positions:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(positions))) as executor:
        return dict(executor.map(load, positions))


def positions_view(positions, quotes):
    dividends = get_position_distributions(positions, datetime.now(_CST))
    now = datetime.now(_CST)
    enriched, _ = positions_manager.evaluate_positions(
        quotes, {}, now.date().isoformat(), change_state={}, alerts_enabled=False,
        dividends=dividends, is_holiday=is_cn_market_holiday, quote_now=now, market_live=is_trading_session(now),
    )
    return enriched


def completed_daily_bars(bars):
    now = datetime.now(_CST)
    today = now.date().isoformat()
    return [bar for bar in bars if bar["date"] < today or (bar["date"] == today and now.strftime("%H%M") >= "1505")]


def signal_bars(code):
    key = f"signal:kline:{code}"
    rows = cache_get(key, KLINE_CACHE_SECONDS)
    if rows is None:
        rows = strategy_backtest.fetch_kline(code, days=100, timeout=5, adjusted=False)
        cache_set(key, rows)
    return completed_daily_bars(rows)


def notify_new_admitted_records(ds: dict[str, Any], date_str: str = "") -> list[dict[str, Any]]:
    """检查决策集中的『准入关注』股票，仅对当天尚未推送过的新标的发送通知。"""
    records = ds.get("records") or []
    if not records:
        return []
    day = (date_str or ds.get("date") or datetime.now(_CST).strftime("%Y-%m-%d"))[:10]
    admitted = [r for r in records if (r.get("pre_buy") or {}).get("gate_status") == "准入关注" and r.get("code")]
    if not admitted:
        return []

    new_alerts: list[dict[str, Any]] = []
    now_str = datetime.now(_CST).strftime("%H:%M:%S")
    with _ADMITTED_LOCK:
        history: dict[str, list[str]] = {}
        if os.path.exists(ADMITTED_NOTIFY_CACHE):
            try:
                with open(ADMITTED_NOTIFY_CACHE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    history = loaded
            except Exception:
                history = {}
        seen = set(str(c) for c in (history.get(day) or []))
        added_codes: list[str] = []
        for rec in admitted:
            code = _norm_code(rec.get("code", ""))
            if not code or code in seen:
                continue
            seen.add(code)
            added_codes.append(code)
            pre = rec.get("pre_buy") or {}
            in_buy = rec.get("in_buy") or {}
            post_sell = rec.get("post_buy") or rec.get("post_sell") or {}
            zone = in_buy.get("low_buy_zone") or [in_buy.get("buy_low", "-"), in_buy.get("buy_high", "-")]
            score = rec.get("score", 0)
            price = float(rec.get("price") or 0)
            pct = float(rec.get("pct") or 0)
            detail = (
                f"{rec.get('main_force_type', pre.get('main_force_type', '-'))}/{rec.get('chip_structure', pre.get('chip_structure', '-'))}；"
                f"买入区 {zone[0]}~{zone[-1]}，"
                f"止盈1 {post_sell.get('tp1', '-')}，止损 {post_sell.get('stop_loss', '-')}"
            )
            new_alerts.append({
                "code": code,
                "name": rec.get("name") or code,
                "price": price,
                "pct": pct,
                "vol_ratio": float(rec.get("vol_ratio") or 0),
                "turnover": float(rec.get("turnover") or 0),
                "sources": ["决策集·准入关注"],
                "time": now_str,
                "kind": "dataset_admitted",
                "direction": "准入关注(新)",
                "signal": f"新晋准入关注(评分 {score})",
                "detail": detail,
            })
        if added_codes:
            history[day] = sorted(seen)
            # 仅保留最近 7 天记录
            if len(history) > 7:
                for old_k in sorted(history.keys())[:-7]:
                    history.pop(old_k, None)
            try:
                with open(ADMITTED_NOTIFY_CACHE, "w", encoding="utf-8") as f:
                    json.dump(history, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

    _publish_alerts(new_alerts)
    return new_alerts


def _run_monitor_cycle(now: datetime | None = None) -> bool:
    """仅在自动监控开启且处于盘中交易时段时执行一次后台轮询扫描。"""
    global _LAST_ADMITTED_CHECK_TS
    if not (_MONITOR_ENABLED and is_trading_session(now)):
        return False
    scan_monitor_once(force_pool=False)
    now_ts = time.time()
    if now_ts - _LAST_ADMITTED_CHECK_TS >= recommender.RECS_CACHE_TTL:
        _LAST_ADMITTED_CHECK_TS = now_ts
        try:
            recs = recommender.request_recommendations(datetime.now(_CST).date().isoformat())
            if not recs.get("stale") and recs.get("list"):
                ds = dataset_builder.build_decision_dataset(recs)
                notify_new_admitted_records(ds, recs.get("date", ""))
        except Exception:
            logging.exception("后台准入提醒生成失败")
    return True


_TRADE_LOCK = threading.Lock()


def _publish_alerts(alerts):
    if not alerts:
        return
    with _MONITOR_LOCK:
        for alert in alerts:
            alert["event_ts"] = time.time()
            alert["alert_id"] = uuid4().hex
            _MONITOR_ALERTS.insert(0, alert)
        del _MONITOR_ALERTS[80:]
    for alert in alerts:
        dispatch_alert_notifications(alert)
    try:
        assistant.record_alerts(alerts, datetime.now(_CST))
    except Exception:
        logging.exception("提醒统计写入失败")


def _edit_position(payload, remove=False):
    code = _norm_code(payload.get("code", ""))
    payload = dict(payload)
    for field in ("fee", "fill_price", "sell_price"):
        payload[field] = assistant.optional_number(payload.get(field), field == "fee")
    now = datetime.now(_CST)
    with _TRADE_LOCK, positions_manager._LOCK:
        before = next((p for p in positions_manager.load_positions() if p["code"] == code), None)
        if before:
            size = 0 if remove else positions_manager._parse_int(payload.get("shares"), before["shares"])
            sell_price = payload["sell_price"] if remove else payload["fill_price"]
            if sell_price and size < before["shares"]:
                sellable = sum(lot["shares"] for lot in before["lots"] if lot["date"] < now.date().isoformat())
                if before["shares"] - size > sellable:
                    raise ValueError(f"本次卖出超过可卖数量 {sellable} 股（T+1）")
        # Fail before editing holdings when the journal directory is unavailable.
        with assistant.journal():
            pass
        if remove:
            actions = get_position_distributions([before], now).get(code, {}) if before else {}
            items = positions_manager.remove_position(
                code, sell_price=payload["sell_price"], reason=str(payload.get("reason") or "").strip(),
                events=actions.get("events", []), is_holiday=is_cn_market_holiday,
            )
        else:
            items = positions_manager.upsert_position(payload, fill_date=now.date().isoformat())
        after = next((p for p in items if p["code"] == code), None)
        try:
            assistant.trade(before, after, payload, now)
        except Exception:
            # Restore the original quantity if recording the fill fails.
            positions_manager.save_positions(
                ([before] if before else []) + [p for p in items if p["code"] != code]
            )
            raise
        return items


def _daily_cycle(now):
    kind = scheduled = assistant.due(now, is_cn_market_holiday)
    if kind:
        today = assistant.stamp(now)
        with assistant.journal() as con:
            if assistant.records(con, today, kind):
                kind = None
    if kind:
        prev = assistant.previous_day(now, is_cn_market_holiday)
        positions = positions_manager.load_positions()
        quotes, indices = {}, []
        if kind == "brief_close":
            try:
                quotes = fetch_batch_quotes([p["code"] for p in positions])
            except Exception:
                logging.warning("持仓收盘报价获取失败")
            try:
                indices = fetch_indices()
            except Exception:
                logging.warning("指数收盘报价获取失败")
            # Allow delayed closing ticks to arrive before publishing a partial report.
            if now.astimezone(_CST).strftime("%H%M") < "1515":

                def closed(q):
                    return (
                        q.get("quote_day") == today
                        and q.get("quote_time", "") >= "1500"
                        and q.get("price", 0) > 0
                    )

                if not all(closed(quotes.get(p["code"], {})) for p in positions) or not any(
                    q.get("code") == "000001" and closed(q) for q in indices
                ):
                    return
        distribution_positions = list(positions)
        if kind == "brief_close":
            with assistant.journal() as con:
                previous = next(iter(assistant.records(con, prev, "snapshot")), {})
            current_codes = {p["code"] for p in positions}
            distribution_positions.extend({"code": code, "buy_date": prev} for code in previous.keys() - current_codes)
        distributions = get_position_distributions(distribution_positions, now)
        with _TRADE_LOCK:
            current = positions_manager.load_positions()
            if current != positions:
                return
            enriched, _ = positions_manager.evaluate_positions(
                quotes, {}, today, alerts_enabled=False, dividends=distributions, is_holiday=is_cn_market_holiday,
                quote_now=now, market_live=False,
            )
            assistant.publish(now, kind, prev, enriched, load_watchlist(), quotes, indices,
                              distributions={code: data["events"] for code, data in distributions.items()})
    if is_trading_session(now) or scheduled == "brief_open":
        # Resolve industry membership off the scan thread, at most one lookup per cycle.
        for p in positions_manager.load_positions():
            key = "pet:industry:" + p["code"]
            if cache_get(key, 86400) is None and not cache_get(key + ":attempt", 1800):
                cache_set(key + ":attempt", True)
                name = stock_intel.fetch_stock_intel(p["code"], timeout=3).get("industry")
                if name:
                    cache_set(key, name)
                break


def _daily_loop():
    while True:
        try:
            if _MONITOR_ENABLED:
                _daily_cycle(datetime.now(_CST))
        except Exception:
            logging.exception("每日行情助手生成失败")
        time.sleep(60)


def _pet_feed(qs):
    if "cursor" not in qs:
        return {}
    try:
        cursor = qs["cursor"][0]
        return {"feed": assistant.replay("" if cursor == "initial" else cursor, datetime.now(_CST))}
    except Exception:
        logging.exception("消息增量同步失败")
        return {"feed_error": True}


def _pet_reports():
    try:
        return {"reports": assistant.reports(datetime.now(_CST))}
    except Exception:
        logging.exception("行情简报读取失败")
        return {"reports": [], "reports_error": True}


def _monitor_alert_history(in_memory):
    alerts = in_memory
    try:
        if len(alerts) < 80:
            in_memory_keys = {a.get("alert_id") or (a.get("code"), a.get("kind"), a.get("event_ts")) for a in alerts}
            alerts = (alerts + [a for a in assistant.recent_alerts(datetime.now(_CST))
                                if (a.get("alert_id") or (a.get("code"), a.get("kind"), a.get("event_ts"))) not in in_memory_keys])[:80]
        states = notification_outbox.states([a["alert_id"] for a in alerts if a.get("alert_id")])
    except (OSError, sqlite3.Error):
        states = {}
    with _NOTIFY_LOCK:
        for alert_id, channel in _NOTIFY_BUFFER:
            states.setdefault(alert_id, {}).setdefault(channel, {"status": "pending", "attempts": 0})
    return [{**alert, "delivery": states.get(alert.get("alert_id"), {})} for alert in alerts]


def _monitor_loop() -> None:
    if _MONITOR_ENABLED and not _MONITOR_LAST_SCAN:
        try:
            scan_monitor_once(force_pool=True)
        except Exception:
            pass
    while True:
        try:
            _run_monitor_cycle()
        except Exception:
            pass
        time.sleep(_MONITOR_INTERVAL)


class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def log_message(self, format: str, *args) -> None:
        pass

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/status":
            self._send_json({
                "status": "ok",
                "mode": "android-proxy",
                "backend": "niucap-lite",
            })
            return

        if parsed.path == "/api/stock/search":
            kw = (qs.get("q") or [""])[0].strip()
            self._send_json({"list": search_stocks(kw)})
            return

        if parsed.path == "/proxy":
            target = (qs.get("url") or [""])[0]
            host = urllib.parse.urlparse(target).hostname or ""
            if host not in ALLOWED_PROXY_HOSTS:
                self._send_json({"error": "host not allowed"}, 403)
                return
            try:
                cached_body = cache_get(f"proxy:{target}", 20.0)
                if cached_body is None:
                    cached_body = http_get_text(target, "utf-8", timeout=12.0).encode("utf-8")
                    cache_set(f"proxy:{target}", cached_body)
                body = cached_body
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except Exception as e:
                self._send_json({"error": str(e)}, 502)
            return

        if parsed.path == "/api/market/overview":
            date_str = (qs.get("date") or [datetime.now().strftime("%Y-%m-%d")])[0]
            try:
                self._send_json(get_market_overview(date_str))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/sectors":
            stype = (qs.get("type") or ["industry"])[0]
            if stype not in _SECTOR_SNAPSHOTS:
                self._send_json({"error": "无效的板块类型"}, 400)
                return
            try:
                limit = min(int((qs.get("limit") or ["30"])[0]), EM_SECTOR_LIMIT)
                if limit <= 0:
                    raise ValueError
            except ValueError:
                self._send_json({"error": "板块数量应为正整数"}, 400)
                return
            try:
                self._send_json(get_sectors(stype, limit))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/news":
            try:
                limit = int((qs.get("limit") or ["40"])[0])
                if limit <= 0:
                    raise ValueError
            except ValueError:
                self._send_json({"error": "快讯数量应为正整数"}, 400)
                return
            try:
                self._send_json(get_news(min(limit, 60)))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/monitor/state":
            with _MONITOR_LOCK:
                pool_copy = list(_MONITOR_POOL_ITEMS)
                alerts_copy = list(_MONITOR_ALERTS)
                last_scan = _MONITOR_LAST_SCAN
                enabled = _MONITOR_ENABLED
                pet_scan = cache_get("monitor:pet_scan", float("inf")) if qs.get("pet") == ["1"] else None
            now = datetime.now(_CST)
            mkt = get_market_status(now)
            if mkt["trading_session"]:
                pool_copy = [
                    {**item, "pos_quote_status": "stale"} if item.get("pos_buy_price")
                    and item.get("price") and not market_quotes.is_current(item, now) else item
                    for item in pool_copy
                ]
            self._send_json({
                "enabled": enabled,
                "trading_session": mkt["trading_session"],
                "holiday_closed": mkt["holiday_closed"],
                "market_status": mkt["reason"],
                "interval": _MONITOR_INTERVAL,
                "last_scan": last_scan,
                **({"pet_scan": pet_scan} if pet_scan else {}),
                **(_pet_reports() if qs.get("pet")==["1"] else {}),
                **(_pet_feed(qs) if qs.get("pet")==["1"] else {}),
                "pool": pool_copy,
                "alerts": _monitor_alert_history(alerts_copy),
                "sector_snapshots": (cache_get("monitor:pool_data", float("inf")) or {}).get("sector_snapshots", {}),
                "watchlist": load_watchlist(),
                "notify": masked_notify_config(),
            })
            return

        if parsed.path == "/api/watchlist":
            self._send_json({"list": load_watchlist()})
            return

        if parsed.path == "/api/positions":
            pos_list = positions_manager.load_positions()
            quotes = fetch_batch_quotes([p["code"] for p in pos_list]) if pos_list else {}
            enriched = positions_view(pos_list, quotes)
            self._send_json({
                "list": enriched,
                "reviews": positions_manager.load_trade_reviews(20),
                "trades": assistant.recent_trades(50),
            })
            return

        if parsed.path == "/api/positions/reviews":
            self._send_json({
                "list": positions_manager.load_trade_reviews(50),
                "trades": assistant.recent_trades(50),
            })
            return

        if parsed.path == "/api/notify/config":
            self._send_json(masked_notify_config())
            return

        if parsed.path == "/api/backtest":
            code = (qs.get("code") or [""])[0].strip()
            strategy = (qs.get("strategy") or ["ma_cross"])[0].strip() or "ma_cross"
            short_risk = (qs.get("short_risk") or ["0"])[0].strip() in ("1", "true", "yes")
            days_raw = (qs.get("days") or ["130"])[0]
            try:
                days = max(1, min(int(days_raw), 500))
            except ValueError:
                days = 130

            norm_code = strategy_backtest._norm_code(code)
            if not norm_code:
                self._send_json({"error": "无效的股票代码"}, 400)
                return
            if strategy not in strategy_backtest.STRATEGIES:
                self._send_json(
                    {"error": f"不支持的策略: {strategy}，可选: {', '.join(strategy_backtest.STRATEGIES)}"},
                    400,
                )
                return

            try:
                klines = completed_daily_bars(get_cached_kline(norm_code, days=days))
            except Exception as e:
                self._send_json({"error": f"获取K线失败: {e}"}, 502)
                return
            try:
                result = strategy_backtest.run_backtest(
                    klines, strategy_name=strategy, short_risk=short_risk, code=norm_code,
                )
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
                return
            result["code"] = norm_code
            if len(klines) < strategy_backtest.MIN_BARS:
                result["warning"] = (
                    f"有效K线不足 {strategy_backtest.MIN_BARS} 根（当前 {len(klines)} 根），暂无回测交易"
                )
            self._send_json(result)
            return

        if parsed.path == "/api/recommendations":
            date_str = (qs.get("date") or [datetime.now(_CST).date().isoformat()])[0].strip()
            try:
                date_str = datetime.strptime(date_str, "%Y-%m-%d").date().isoformat()
            except ValueError:
                self._send_json({"error": "推荐日期应为有效的 YYYY-MM-DD"}, 400)
                return
            force = (qs.get("force") or ["0"])[0].strip() in ("1", "true", "yes")
            try:
                self._send_json(recommender.request_recommendations(date_str, force=force))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path in ("/api/dataset", "/api/dataset/export"):
            date_str = (qs.get("date") or [datetime.now(_CST).date().isoformat()])[0].strip()
            try:
                date_str = datetime.strptime(date_str, "%Y-%m-%d").date().isoformat()
            except ValueError:
                self._send_json({"error": "日期应为有效的 YYYY-MM-DD"}, 400)
                return
            force = (qs.get("force") or ["0"])[0].strip() in ("1", "true", "yes")
            try:
                recs = recommender.request_recommendations(date_str, force=force)
                if not recs.get("list") and (recs.get("pending") or recs.get("refreshing") or recs.get("retry_after") or recs.get("status") == "building"):
                    if parsed.path == "/api/dataset/export":
                        self._send_json({"error": "数据集合正在后台生成中，请稍后再试"}, 503)
                    else:
                        self._send_json({
                            "status": "building",
                            "pending": bool(recs.get("pending")),
                            "stale": bool(recs.get("stale")),
                            "refreshing": bool(recs.get("refreshing")),
                            "retry_after": int(recs.get("retry_after") or 0),
                            "cache_ttl": recs.get("cache_ttl", 1800),
                            "date": date_str,
                            "records": [],
                            "count": 0,
                        })
                    return
                ds = dataset_builder.build_decision_dataset(recs)
                if not recs.get("historical") and not recs.get("stale"):
                    notify_new_admitted_records(ds, date_str)
                ds["message"] = recs.get("message", "")
                ds["status"] = recs.get("status", "ready")
                ds["pending"] = bool(recs.get("pending"))
                ds["stale"] = bool(recs.get("stale"))
                ds["refreshing"] = bool(recs.get("refreshing"))
                ds["retry_after"] = int(recs.get("retry_after") or 0)
                ds["generated_ts"] = recs.get("generated_ts", 0)
                ds["cache_ttl"] = recs.get("cache_ttl", 1800)
                if parsed.path == "/api/dataset/export":
                    fmt = (qs.get("format") or ["csv"])[0].strip().lower()
                    if fmt == "json":
                        body = dataset_builder.export_dataset_json(ds).encode("utf-8")
                        ctype = "application/json; charset=utf-8"
                        ext = "json"
                    else:
                        body = dataset_builder.export_dataset_csv(ds).encode("utf-8")
                        ctype = "text/csv; charset=utf-8"
                        ext = "csv"
                    try:
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.send_header("Content-Disposition", f'attachment; filename="stock_dataset_{date_str}.{ext}"')
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass
                    return
                self._send_json(ds)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/signals/stats":
            try:
                max_eval = int((qs.get("max_eval") or ["40"])[0])
            except ValueError:
                max_eval = 40
            max_eval = max(1, min(max_eval, 200))
            try:
                stats = signal_tracker.evaluate_history(
                    signal_bars, max_eval=max_eval,
                    fetch_distributions=lambda code, since: corporate_actions.fetch_distributions(code, http_get_json, since),
                    next_session=lambda day: positions_manager.next_trading_date(day, is_cn_market_holiday),
                )
                self._send_json(stats)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        global _MONITOR_ENABLED
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}

        if parsed.path == "/api/market/backfill":
            try:
                target_days = int(payload.get("target_days") or 15)
            except (TypeError, ValueError):
                target_days = 15
            target_days = max(1, min(target_days, 30))
            end_date = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
            try:
                hist = phase_tracker.backfill_recent_history(
                    fetch_zt_pool, classify_emotion, target_days=target_days, end_date=end_date
                )
                with _CACHE_LOCK:
                    for k in [k for k in _CACHE if k.startswith("market:")]:
                        del _CACHE[k]
                self._send_json({"ok": True, "history_days": len(hist), "target_days": target_days})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/advice":
            try:
                self._send_json(build_stock_advice(payload))
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/monitor/scan":
            try:
                res = scan_monitor_once(force_pool=bool(payload.get("force_pool")))
                self._send_json(res)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/monitor/toggle":
            if "enabled" in payload:
                _MONITOR_ENABLED = bool(payload["enabled"])
            else:
                _MONITOR_ENABLED = not _MONITOR_ENABLED
            self._send_json({"enabled": _MONITOR_ENABLED})
            return

        if parsed.path == "/api/watchlist/add":
            code = _norm_code(payload.get("code", ""))
            name = str(payload.get("name") or "").strip()
            if not code:
                self._send_json({"error": "无效的6位股票代码"}, 400)
                return

            targets: dict[str, float] = {}
            buy_zone = payload.get("buy_zone")
            if isinstance(buy_zone, (list, tuple)) and len(buy_zone) >= 2:
                b_lo = _parse_opt_price(buy_zone[0])
                b_hi = _parse_opt_price(buy_zone[1])
                if b_lo is not None:
                    targets["buy_low"] = b_lo
                if b_hi is not None:
                    targets["buy_high"] = b_hi
            for key in ("buy_low", "buy_high", "take_profit", "stop_loss"):
                val = _parse_opt_price(payload.get(key))
                if val is not None:
                    targets[key] = val

            wl = load_watchlist()
            existing = next((it for it in wl if it["code"] == code), None)
            if existing is None:
                if not name:
                    q = fetch_batch_quotes([code]).get(code, {})
                    name = q.get("name") or code
                entry: dict[str, Any] = {"code": code, "name": name, **targets}
                wl.insert(0, entry)
                save_watchlist(wl)
            elif targets or (name and existing.get("name") != name):
                if name:
                    existing["name"] = name
                existing.update(targets)
                save_watchlist(wl)

            scan_monitor_once(force_pool=True)
            self._send_json({"list": wl})
            return

        if parsed.path == "/api/watchlist/remove":
            code = _norm_code(payload.get("code", ""))
            wl = [it for it in load_watchlist() if it["code"] != code]
            save_watchlist(wl)
            scan_monitor_once(force_pool=True)
            self._send_json({"list": wl})
            return

        if parsed.path == "/api/positions/upsert":
            try:
                code = _norm_code(payload.get("code", ""))
                if code and not payload.get("name"):
                    q = fetch_batch_quotes([code]).get(code, {})
                    if q.get("name"):
                        payload["name"] = q["name"]
                items = _edit_position(payload)
                scan_monitor_once(force_pool=True)
                dispatch_alert_notifications({
                    **payload,
                    "alert_id": f"pos-upsert:{code}:{int(time.time() * 1000)}",
                    "kind": "position_upserted",
                    "name": payload.get("name") or code,
                    "signal": f"持仓更新 {code}",
                    "event_ts": time.time(),
                })
                quotes = fetch_batch_quotes([p["code"] for p in items])
                enriched = positions_view(items, quotes)
                self._send_json({"list": enriched})
            except ValueError as e:
                self._send_json({"error": str(e)}, 400)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if parsed.path == "/api/positions/remove":
            try:
                items = _edit_position(payload,remove=True)
            except ValueError as exc:
                self._send_json({"error":str(exc)},400)
                return
            except Exception:
                self._send_json({"error":"平仓记录写入失败"},500)
                return
            scan_monitor_once(force_pool=True)
            dispatch_alert_notifications({
                **payload,
                "alert_id": f"pos-remove:{payload.get('code', '')}:{int(time.time() * 1000)}",
                "kind": "position_removed",
                "name": payload.get("name") or payload.get("code", ""),
                "signal": f"持仓平仓 {payload.get('code', '')}",
                "event_ts": time.time(),
            })
            self._send_json({"list": items, "reviews": positions_manager.load_trade_reviews(20)})
            return

        if parsed.path == "/api/notify/config":
            save_notify_config(payload)
            self._send_json(masked_notify_config())
            return

        if parsed.path == "/api/notify/tg-discover":
            cfg = load_notify_config()
            if payload.get("tg_bot_token") and set(str(payload["tg_bot_token"])) != {"*"}:
                cfg["tg_bot_token"] = str(payload["tg_bot_token"]).strip()
            if "tg_insecure_ssl" in payload:
                cfg["tg_insecure_ssl"] = bool(payload["tg_insecure_ssl"])
            chat_id, err = discover_tg_chat_id(cfg)
            if chat_id:
                save_notify_config({
                    "tg_bot_token": cfg.get("tg_bot_token", ""),
                    "tg_chat_id": chat_id,
                    "tg_insecure_ssl": bool(cfg.get("tg_insecure_ssl", False)),
                })
                self._send_json({"ok": True, "tg_chat_id": chat_id, **masked_notify_config()})
            else:
                self._send_json({"ok": False, "error": err or "获取失败"}, 400)
            return

        if parsed.path == "/api/monitor/test-notify":
            cfg = load_notify_config()
            channel = str(payload.get("channel") or "all")
            results: dict[str, Any] = {}
            if channel in ("all", "email"):
                results["email"] = _send_email_sync(cfg, "[游资动向] 邮件告警测试", "这是一条来自大A游资动向监控系统的测试邮件。") or "ok"
            if channel in ("all", "tg"):
                if cfg.get("tg_bot_token") and not cfg.get("tg_chat_id"):
                    chat_id, _ = discover_tg_chat_id(cfg)
                    if chat_id:
                        save_notify_config({"tg_chat_id": chat_id})
                        cfg["tg_chat_id"] = chat_id
                sample_title, sample_body = format_alert_notification({
                    "code": "000812",
                    "name": "陕西金叶",
                    "signal": "持仓达到止盈1",
                    "direction": "持仓止盈",
                    "price": 4.32,
                    "pct": 6.14,
                    "vol_ratio": 2.45,
                    "turnover": 11.20,
                    "sources": ["我的持仓"],
                    "kind": "pos_tp1",
                    "detail": "现价 4.32 达到止盈1 4.31（测试样例）",
                    "time": datetime.now(_CST).strftime("%H:%M:%S"),
                }, pos_info={"buy_price": 4.07, "tp1": 4.31, "stop_loss": 3.91})
                results["tg"] = _send_tg_sync(cfg, sample_title + "\n" + sample_body) or "ok"
            self._send_json(results)
            return

        self._send_json({"error": "not found"}, 404)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = os.environ.get("HOST") or "127.0.0.1"
    port = get_port()
    server = ThreadingHTTPServer((host, port), AppHandler)
    threading.Thread(target=_monitor_loop, daemon=True).start()
    threading.Thread(target=_daily_loop, daemon=True).start()
    threading.Thread(target=_notification_loop, daemon=True).start()
    print(f"游资动向本地服务已启动: http://{host}:{port}/index.html")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n收到退出信号，正在停止服务...")
    finally:
        server.server_close()
        print("服务已停止。")


if __name__ == "__main__":
    main()
