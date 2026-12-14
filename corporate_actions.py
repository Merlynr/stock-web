"""Read implemented A-share distributions from Eastmoney's dividend table."""

from __future__ import annotations

import math
from datetime import date
from urllib.parse import urlencode


def fetch_distributions(code, get_json, since):
    """Return implemented events in the requested date window, including announced future events."""
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        raise ValueError("invalid security code")
    since = date.fromisoformat(since).isoformat()
    params = {
        "reportName": "RPT_SHAREBONUS_DET",
        "columns": "SECURITY_CODE,EQUITY_RECORD_DATE,EX_DIVIDEND_DATE,PRETAX_BONUS_RMB,BONUS_RATIO,IT_RATIO,ASSIGN_PROGRESS",
        "filter": f'(SECURITY_CODE="{code}")(EX_DIVIDEND_DATE>=\'{since}\')',
        "pageNumber": 1,
        "pageSize": 100,
        "sortColumns": "EX_DIVIDEND_DATE",
        "sortTypes": "-1",
        "source": "WEB",
        "client": "WEB",
    }
    events = {}
    while True:
        url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode(params)
        response = get_json(url, timeout=4)
        if response.get("code") == 9201 and response.get("message") in ("暂无相关数据", "返回数据为空"):
            break
        if not response.get("success") or not isinstance(response.get("result"), dict):
            raise ValueError("dividend data unavailable")
        result = response["result"]
        for row in result["data"]:
            if row.get("SECURITY_CODE") != code or row.get("ASSIGN_PROGRESS") != "实施分配":
                continue
            record = date.fromisoformat(row["EQUITY_RECORD_DATE"][:10]).isoformat()
            ex_date = date.fromisoformat(row["EX_DIVIDEND_DATE"][:10]).isoformat()
            cash = float(row.get("PRETAX_BONUS_RMB") or 0) / 10
            if not math.isfinite(cash) or cash < 0 or record >= ex_date:
                raise ValueError("invalid dividend data")
            share_change = any(float(row.get(key) or 0) > 0 for key in ("BONUS_RATIO", "IT_RATIO"))
            events[record, ex_date] = dict(
                record_date=record, ex_date=ex_date, cash_per_share=round(cash, 8), share_change=share_change,
            )
        if params["pageNumber"] >= result["pages"]:
            break
        params["pageNumber"] += 1
    return sorted(events.values(), key=lambda event: event["ex_date"])
