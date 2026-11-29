"""Unit tests for web/tech_analyzer.py."""

import io
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from tech_analyzer import analyze_klines, fetch_qfq_klines, normalize_tencent_symbol


def _make_trend_bars(
    count: int,
    start_price: float,
    step: float,
    volume: float = 100000.0,
) -> list[dict]:
    bars = []
    for i in range(count):
        close = round(start_price + i * step, 4)
        open_p = round(close - step * 0.5, 4)
        high = round(max(open_p, close) * 1.01, 4)
        low = round(min(open_p, close) * 0.99, 4)
        bars.append(
            {
                "date": f"2026-01-{(i % 28) + 1:02d}",
                "open": open_p,
                "close": close,
                "high": high,
                "low": low,
                "volume": volume + i * 500.0,
            }
        )
    return bars


class TestTechAnalyzer(unittest.TestCase):
    def test_symbol_normalization(self):
        self.assertEqual(normalize_tencent_symbol("600519"), "sh600519")
        self.assertEqual(normalize_tencent_symbol("000001"), "sz000001")
        self.assertEqual(normalize_tencent_symbol("300750"), "sz300750")
        self.assertEqual(normalize_tencent_symbol("830001"), "bj830001")
        self.assertEqual(normalize_tencent_symbol("SH600519"), "sh600519")
        self.assertEqual(normalize_tencent_symbol("sz000001"), "sz000001")
        self.assertEqual(normalize_tencent_symbol(""), "")

    def test_uptrend_120_bars(self):
        bars = _make_trend_bars(120, start_price=10.0, step=0.2)
        res = analyze_klines(bars)

        self.assertEqual(res["bar_count"], 120)
        self.assertEqual(res["trend_label"], "多头排列")
        ind = res["indicators"]
        self.assertGreater(ind["ma5"], ind["ma10"])
        self.assertGreater(ind["ma10"], ind["ma20"])
        self.assertGreater(ind["ma20"], ind["ma60"])
        self.assertGreater(ind["macd"]["dif"], 0)
        self.assertGreater(ind["rsi14"], 50)
        self.assertGreater(ind["boll"]["upper"], ind["boll"]["mid"])
        self.assertGreater(ind["boll"]["mid"], ind["boll"]["lower"])

        chip = res["chip_distribution"]
        self.assertLess(chip["avg_cost"], res["current_price"])
        self.assertGreater(chip["profit_ratio"], 70.0)
        self.assertGreaterEqual(chip["concentration_90"], 0.0)
        self.assertGreater(res["tech_score_delta"], 0)
        self.assertLessEqual(res["tech_score_delta"], 15)
        self.assertIsInstance(res["tech_signals"], list)
        self.assertIn("平均成本", res["chip_summary"])

    def test_downtrend_120_bars(self):
        bars = _make_trend_bars(120, start_price=50.0, step=-0.25)
        res = analyze_klines(bars)

        self.assertEqual(res["bar_count"], 120)
        self.assertEqual(res["trend_label"], "空头排列")
        ind = res["indicators"]
        self.assertLess(ind["ma5"], ind["ma10"])
        self.assertLess(ind["ma10"], ind["ma20"])
        self.assertLess(ind["ma20"], ind["ma60"])
        self.assertLess(ind["macd"]["dif"], 0)
        self.assertLess(ind["rsi14"], 50)

        chip = res["chip_distribution"]
        self.assertGreater(chip["avg_cost"], res["current_price"])
        self.assertLess(chip["profit_ratio"], 30.0)
        self.assertLess(res["tech_score_delta"], 0)
        self.assertGreaterEqual(res["tech_score_delta"], -15)

    def test_flat_price(self):
        bars = [
            {
                "date": f"2026-02-{i + 1:02d}",
                "open": 10.0,
                "close": 10.0,
                "high": 10.0,
                "low": 10.0,
                "volume": 50000.0,
            }
            for i in range(30)
        ]
        res = analyze_klines(bars)

        self.assertEqual(res["trend_label"], "震荡整理")
        ind = res["indicators"]
        self.assertEqual(ind["ma5"], 10.0)
        self.assertEqual(ind["ma20"], 10.0)
        self.assertEqual(ind["rsi14"], 50.0)
        self.assertEqual(ind["boll"]["upper"], 10.0)
        self.assertEqual(ind["boll"]["lower"], 10.0)

        chip = res["chip_distribution"]
        self.assertEqual(chip["avg_cost"], 10.0)
        self.assertEqual(chip["concentration_90"], 0.0)
        self.assertEqual(chip["profit_ratio"], 100.0)

    def test_short_series_under_5_bars(self):
        bars = _make_trend_bars(3, start_price=12.0, step=0.3)
        res = analyze_klines(bars)

        self.assertEqual(res["bar_count"], 3)
        self.assertEqual(res["trend_label"], "震荡整理")
        ind = res["indicators"]
        self.assertIsNone(ind["ma5"])
        self.assertIsNone(ind["ma10"])
        self.assertIsNone(ind["ma20"])
        self.assertIsNone(ind["ma60"])
        self.assertIsNone(ind["rsi14"])
        self.assertIsNone(ind["boll"]["mid"])
        self.assertIsNotNone(res["levels"]["recent_20_low"])
        self.assertIsNotNone(res["levels"]["recent_20_high"])
        self.assertGreaterEqual(res["tech_score_delta"], -15)
        self.assertLessEqual(res["tech_score_delta"], 15)

    def test_zero_volume_and_invalid_rows(self):
        bars = [
            ["2026-03-01", "10.0", "10.5", "10.8", "9.9", "0"],
            ["2026-03-02", "bad", "10.6", "10.9", "10.1", "0"],  # invalid open -> skipped
            None,  # skipped
            {"date": "2026-03-03", "open": 10.5, "close": 10.8, "high": 11.0, "low": 10.4, "volume": 0},
        ]
        res = analyze_klines(bars, current_price=10.9)

        self.assertEqual(res["bar_count"], 2)
        self.assertEqual(res["current_price"], 10.9)
        self.assertEqual(res["chip_distribution"]["profit_ratio"], 0.0)
        self.assertEqual(res["chip_distribution"]["concentration_90"], 0.0)

    def test_empty_klines(self):
        res = analyze_klines([])
        self.assertEqual(res["bar_count"], 0)
        self.assertEqual(res["trend_label"], "震荡整理")
        self.assertEqual(res["tech_score_delta"], 0)
        self.assertIsNone(res["indicators"]["ma5"])

    def test_fetch_qfq_klines_falls_back_to_eastmoney_on_501(self):
        em_sample = {
            "rc": 0,
            "data": {
                "code": "300604",
                "klines": [
                    "2026-01-02,40.0,41.5,42.0,39.8,15000",
                    "2026-01-03,41.5,42.8,43.1,41.0,18000",
                ],
            },
        }
        seen_urls: list[str] = []

        def fake_urlopen(req, timeout=6.0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            seen_urls.append(url)
            if "gtimg.cn" in url:
                raise urllib.error.HTTPError(url, 501, "Not Implemented", {}, None)
            cm = MagicMock()
            cm.__enter__.return_value = io.BytesIO(json.dumps(em_sample).encode("utf-8"))
            return cm

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            klines = fetch_qfq_klines("300604", count=2)

        self.assertEqual(len(seen_urls), 2)
        self.assertIn("secid=0.300604", seen_urls[1])
        self.assertEqual(len(klines), 2)
        self.assertEqual(klines[0]["date"], "2026-01-02")
        self.assertEqual(klines[1]["close"], 42.8)


if __name__ == "__main__":
    unittest.main()
