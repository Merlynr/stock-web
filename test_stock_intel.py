"""Unit tests for web/stock_intel.py."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import stock_intel


class TestStockIntelParsing(unittest.TestCase):
    def test_normalize_stock_code_and_secid(self) -> None:
        self.assertEqual(stock_intel.normalize_stock_code("600519"), "600519")
        self.assertEqual(stock_intel.normalize_stock_code("sh600519"), "600519")
        self.assertEqual(stock_intel.normalize_stock_code("000001.SZ"), "000001")
        self.assertEqual(stock_intel.normalize_stock_code("bad"), "")
        self.assertEqual(stock_intel.normalize_stock_code(None), "")
        self.assertEqual(stock_intel.code_to_secid("600519"), "1.600519")
        self.assertEqual(stock_intel.code_to_secid("000001"), "0.000001")
        self.assertEqual(stock_intel.code_to_secid("300750"), "0.300750")

    def test_parse_stock_info_outer_and_inner(self) -> None:
        outer = {
            "rc": 0,
            "data": {
                "f57": "600519",
                "f58": "贵州茅台",
                "f127": "白酒Ⅱ",
                "f129": "酿酒概念,央国企改革,白酒,酿酒概念, - ",
            },
        }
        parsed = stock_intel.parse_stock_info(outer)
        self.assertEqual(parsed["industry"], "白酒Ⅱ")
        self.assertEqual(parsed["concepts"], ["酿酒概念", "央国企改革", "白酒"])

        inner = {"f127": "-", "f129": "AI算力，光模块"}
        parsed_inner = stock_intel.parse_stock_info(inner)
        self.assertEqual(parsed_inner["industry"], "")
        self.assertEqual(parsed_inner["concepts"], ["AI算力", "光模块"])

        self.assertEqual(stock_intel.parse_stock_info(None), {"industry": "", "concepts": []})

    def test_parse_notices_risk_and_positive_flags(self) -> None:
        raw_items = [
            {
                "title": "关于控股股东减持股份计划的公告",
                "notice_date": "2026-11-28 00:00:00",
                "columns": [{"column_name": "减持公告"}],
            },
            {
                "title": "关于收到证监会立案调查通知书的公告",
                "notice_date": "2026-11-27 00:00:00",
                "columns": [{"column_name": "风险提示"}],
            },
            {
                "title": "关于公司项目中标并签约的公告",
                "notice_date": "2026-11-26 00:00:00",
                "columns": [{"column_name": "重大合同"}],
            },
            {
                "title": "常规董事会决议公告",
                "notice_date": "2026-11-25 00:00:00",
                "columns": [{"column_name": "董事会"}],
            },
        ]
        res = stock_intel.parse_notices(raw_items)
        self.assertEqual(len(res["notices"]), 4)
        self.assertEqual(
            res["notices"][0],
            {"title": "关于控股股东减持股份计划的公告", "date": "2026-11-28", "kind": "减持公告"},
        )
        self.assertEqual(len(res["risk_notices"]), 2)
        self.assertEqual(len(res["positive_notices"]), 1)
        # -3 (减持) - 5 (立案/调查) + 2 (中标/签约) = -6
        self.assertEqual(res["intel_score_delta"], -6)

    def test_parse_notices_all_keywords_and_clamping(self) -> None:
        many_risks = [
            {"title": f"公司{kw}风险公告", "notice_date": "2026-11-20"}
            for kw in ("减持", "预亏", "亏损", "解禁", "立案", "调查", "处罚", "警示函", "问询函", "退市")
        ]
        risk_res = stock_intel.parse_notices(many_risks)
        self.assertEqual(len(risk_res["risk_notices"]), 10)
        self.assertEqual(risk_res["intel_score_delta"], -12)

        many_pos = [
            {"title": f"公司{kw}利好公告", "notice_date": "2026-11-20"}
            for kw in ("增持", "回购", "中标", "预增", "扭亏", "签约")
        ]
        pos_res = stock_intel.parse_notices(many_pos)
        self.assertEqual(len(pos_res["positive_notices"]), 6)
        self.assertEqual(pos_res["intel_score_delta"], 6)

        self.assertEqual(
            stock_intel.parse_notices(None),
            {"notices": [], "risk_notices": [], "positive_notices": [], "intel_score_delta": 0},
        )


class TestFetchStockIntel(unittest.TestCase):
    def setUp(self) -> None:
        stock_intel.clear_cache()

    def test_fetch_uses_ttl_cache(self) -> None:
        calls: list[str] = []

        def fake_get(url: str, timeout: float = 5.0) -> dict:
            calls.append(url)
            if "push2.eastmoney.com" in url:
                return {"data": {"f127": "半导体", "f129": "芯片,国产替代"}}
            return {
                "data": {
                    "list": [
                        {
                            "title": "关于回购股份的公告",
                            "notice_date": "2026-11-28 00:00:00",
                            "columns": [{"column_name": "回购"}],
                        }
                    ]
                }
            }

        with patch.object(stock_intel, "_http_get_json", side_effect=fake_get):
            first = stock_intel.fetch_stock_intel("600519")
            second = stock_intel.fetch_stock_intel("sh600519")

        self.assertEqual(len(calls), 2)
        self.assertEqual(first["industry"], "半导体")
        self.assertEqual(first["concepts"], ["芯片", "国产替代"])
        self.assertEqual(first["positive_notices"], ["关于回购股份的公告"])
        self.assertEqual(first["intel_score_delta"], 2)
        self.assertEqual(first, second)

    def test_fetch_graceful_fallback_on_errors(self) -> None:
        with patch.object(stock_intel, "_http_get_json", side_effect=TimeoutError("network down")):
            res = stock_intel.fetch_stock_intel("000001", use_cache=False)

        self.assertEqual(
            res,
            {
                "industry": "",
                "concepts": [],
                "notices": [],
                "risk_notices": [],
                "positive_notices": [],
                "intel_score_delta": 0,
            },
        )

        invalid = stock_intel.fetch_stock_intel("invalid")
        self.assertEqual(invalid["intel_score_delta"], 0)


if __name__ == "__main__":
    unittest.main()
