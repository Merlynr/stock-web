"""Zero-dependency single-stock intelligence fetcher (industry, concepts, notices)."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

_TTL_SECONDS = 300.0
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
}

RISK_KEYWORDS: tuple[str, ...] = (
    "减持",
    "预亏",
    "亏损",
    "解禁",
    "立案",
    "调查",
    "处罚",
    "警示函",
    "问询函",
    "退市",
)
_SEVERE_RISK_KEYWORDS: tuple[str, ...] = ("立案", "调查", "处罚", "退市")

POSITIVE_KEYWORDS: tuple[str, ...] = (
    "增持",
    "回购",
    "中标",
    "预增",
    "扭亏",
    "签约",
)


def _empty_intel() -> dict[str, Any]:
    return {
        "industry": "",
        "concepts": [],
        "notices": [],
        "risk_notices": [],
        "positive_notices": [],
        "intel_score_delta": 0,
    }


def normalize_stock_code(code: str | None) -> str:
    """Extract a 6-digit A-share stock code from inputs like '600519', 'sh600519', '000001.SZ'."""
    if not isinstance(code, str):
        return ""
    m = re.search(r"(\d{6})", code.strip())
    return m.group(1) if m else ""


def code_to_secid(code: str) -> str:
    """Convert a 6-digit A-share code to Eastmoney secid ('1.xxxxxx' or '0.xxxxxx')."""
    return f"1.{code}" if code.startswith(("6", "5", "9")) else f"0.{code}"


def _http_get_json(url: str, timeout: float = 5.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def parse_stock_info(raw_data: dict[str, Any] | None) -> dict[str, Any]:
    """Parse Eastmoney push2 stock info response into industry and concepts.

    Accepts either the outer API payload (with 'data' key) or the inner data dict.
    """
    if not isinstance(raw_data, dict):
        return {"industry": "", "concepts": []}

    data = raw_data.get("data") if isinstance(raw_data.get("data"), dict) else raw_data
    if not isinstance(data, dict):
        return {"industry": "", "concepts": []}

    raw_industry = str(data.get("f127") or "").strip()
    industry = "" if raw_industry in ("", "-") else raw_industry

    raw_concepts = str(data.get("f129") or "").strip()
    concepts: list[str] = []
    seen: set[str] = set()
    if raw_concepts and raw_concepts != "-":
        for part in re.split(r"[,，]", raw_concepts):
            c = part.strip()
            if c and c != "-" and c not in seen:
                seen.add(c)
                concepts.append(c)

    return {"industry": industry, "concepts": concepts}


def parse_notices(raw_items: list[dict[str, Any]] | None, max_items: int = 10) -> dict[str, Any]:
    """Parse Eastmoney announcement items and score risk/positive signals.

    Returns dict with keys: notices, risk_notices, positive_notices, intel_score_delta (-12..+6).
    """
    if not isinstance(raw_items, list):
        return {
            "notices": [],
            "risk_notices": [],
            "positive_notices": [],
            "intel_score_delta": 0,
        }

    notices: list[dict[str, str]] = []
    risk_notices: list[str] = []
    positive_notices: list[str] = []
    seen_risk: set[str] = set()
    seen_pos: set[str] = set()
    score = 0

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("title_ch") or "").strip()
        if not title:
            continue

        raw_date = str(item.get("notice_date") or item.get("display_time") or "").strip()
        date_str = raw_date[:10] if len(raw_date) >= 10 else raw_date

        columns = item.get("columns")
        kind_parts: list[str] = []
        if isinstance(columns, list):
            for col in columns:
                if isinstance(col, dict):
                    cname = str(col.get("column_name") or "").strip()
                    if cname and cname not in kind_parts:
                        kind_parts.append(cname)
                elif isinstance(col, str) and col.strip():
                    cname = col.strip()
                    if cname not in kind_parts:
                        kind_parts.append(cname)
        kind = "/".join(kind_parts) if kind_parts else "公告"

        if len(notices) < max_items:
            notices.append({"title": title, "date": date_str, "kind": kind})

        has_severe_risk = any(kw in title for kw in _SEVERE_RISK_KEYWORDS)
        has_risk = has_severe_risk or any(kw in title for kw in RISK_KEYWORDS)
        has_pos = any(kw in title for kw in POSITIVE_KEYWORDS)

        if has_risk:
            if title not in seen_risk:
                seen_risk.add(title)
                risk_notices.append(title)
            score -= 5 if has_severe_risk else 3

        if has_pos:
            if title not in seen_pos:
                seen_pos.add(title)
                positive_notices.append(title)
            score += 2

    intel_score_delta = max(-12, min(6, score))
    return {
        "notices": notices,
        "risk_notices": risk_notices,
        "positive_notices": positive_notices,
        "intel_score_delta": intel_score_delta,
    }


def clear_cache() -> None:
    """Clear the in-memory stock intel TTL cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


def fetch_stock_intel(
    code: str,
    timeout: float = 5.0,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch single-stock industry, concepts, and recent notices from Eastmoney.

    Uses a 300s in-memory TTL cache and degrades gracefully on any network/parse error.
    """
    norm_code = normalize_stock_code(code)
    if not norm_code:
        return _empty_intel()

    now = time.monotonic()
    if use_cache:
        with _CACHE_LOCK:
            cached = _CACHE.get(norm_code)
            if cached is not None:
                ts, payload = cached
                if now - ts < _TTL_SECONDS:
                    return {
                        "industry": payload["industry"],
                        "concepts": list(payload["concepts"]),
                        "notices": [dict(n) for n in payload["notices"]],
                        "risk_notices": list(payload["risk_notices"]),
                        "positive_notices": list(payload["positive_notices"]),
                        "intel_score_delta": payload["intel_score_delta"],
                    }

    secid = code_to_secid(norm_code)
    info_url = (
        f"https://push2.eastmoney.com/api/qt/stock/get"
        f"?secid={secid}&fields=f57,f58,f127,f128,f129"
    )
    ann_url = (
        f"https://np-anotice-stock.eastmoney.com/api/security/ann"
        f"?sr=-1&page_size=10&page_index=1&ann_type=A&client_source=web"
        f"&stock_list={norm_code}&f_node=0&s_node=0"
    )

    info_parsed = {"industry": "", "concepts": []}
    try:
        raw_info = _http_get_json(info_url, timeout=timeout)
        info_parsed = parse_stock_info(raw_info)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass

    notices_parsed = {
        "notices": [],
        "risk_notices": [],
        "positive_notices": [],
        "intel_score_delta": 0,
    }
    try:
        raw_ann = _http_get_json(ann_url, timeout=timeout)
        ann_list = (raw_ann.get("data") or {}).get("list")
        notices_parsed = parse_notices(ann_list)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass

    result: dict[str, Any] = {
        "industry": info_parsed["industry"],
        "concepts": info_parsed["concepts"],
        "notices": notices_parsed["notices"],
        "risk_notices": notices_parsed["risk_notices"],
        "positive_notices": notices_parsed["positive_notices"],
        "intel_score_delta": notices_parsed["intel_score_delta"],
    }

    if use_cache:
        with _CACHE_LOCK:
            _CACHE[norm_code] = (time.monotonic(), result)

    return result
