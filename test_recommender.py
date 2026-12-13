"""Unit tests for web/recommender.py and backend news relevance fix."""

from __future__ import annotations

import os
import sys
import unittest
from contextlib import ExitStack
from unittest.mock import patch

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import backend
import recommender


def _make_klines(n: int = 80, start_price: float = 10.0, step: float = 0.08) -> list[dict]:
    bars = []
    px = start_price
    for i in range(n):
        # Oscillate slightly so strategies generate >= 3 trades
        osc = (0.35 if (i // 5) % 2 == 0 else -0.25)
        close = max(1.0, round(px + osc + i * step * 0.2, 2))
        bars.append({
            "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
            "open": round(close * 0.99, 2),
            "close": close,
            "high": round(close * 1.03, 2),
            "low": round(close * 0.97, 2),
            "volume": 100000.0 + (i % 7) * 25000.0,
        })
    return bars


class TestRecommender(unittest.TestCase):
    def setUp(self) -> None:
        recommender.clear_cache()
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        mocks.enter_context(patch.object(backend, "_CACHE", {}))
        self.record_signals = mocks.enter_context(patch.object(recommender.signal_tracker, "record_recommendations"))
        mocks.enter_context(patch.object(backend, "fetch_zt_pool", return_value=[]))
        mocks.enter_context(patch.object(recommender.stock_intel, "fetch_stock_intel", return_value={}))

    def test_stale_sector_snapshot_is_reported_and_excluded_from_signals(self) -> None:
        fetched_at = "2026-12-11T14:52:00+08:00"
        with patch.object(backend, "get_market_overview", return_value={}), \
             patch.object(backend, "get_sectors", side_effect=[
                 {"status": "stale", "fetched_at": fetched_at, "list": [{"name": "算力"}]},
                 {"status": "unavailable", "list": []},
             ]), \
             patch.object(backend, "get_news", return_value={"list": []}), \
             patch.object(backend, "build_monitor_pool", return_value=[]), \
             patch.object(backend, "fetch_batch_quotes", return_value={}):
            result = recommender.get_recommendations("2026-12-11")
        self.assertEqual(result["stale_sectors"], {"industry": fetched_at})
        self.assertEqual(result["unavailable_sectors"], ["concept"])
        self.assertEqual(result["top_sectors"][0]["name"], "算力")
        self.record_signals.assert_not_called()

    def test_candidate_pool_filtering_and_priority(self) -> None:
        pool = [
            {"code": "600001", "name": "正常股A", "sources": ["股吧热榜"]},
            {"code": "600002", "name": "ST风险", "sources": ["自选"]},
            {"code": "600003", "name": "*ST退市", "sources": ["龙虎榜"]},
            {"code": "600004", "name": "停牌股", "sources": ["自选"]},
            {"code": "600005", "name": "自选龙头", "sources": ["自选", "龙虎榜"]},
            {"code": "600006", "name": "多源共振", "sources": ["龙虎榜", "股吧热榜", "热门板块"]},
        ]
        quotes = {
            "600001": {"code": "600001", "name": "正常股A", "price": 12.0, "prev_close": 11.5, "pct": 4.35, "vol_ratio": 1.5, "turnover": 4.0, "amount_yi": 3.2},
            "600002": {"code": "600002", "name": "ST风险", "price": 5.0, "prev_close": 5.0, "pct": 0.0, "vol_ratio": 1.0, "turnover": 1.0, "amount_yi": 0.5},
            "600003": {"code": "600003", "name": "*ST退市", "price": 2.0, "prev_close": 2.1, "pct": -4.76, "vol_ratio": 1.0, "turnover": 2.0, "amount_yi": 0.3},
            "600004": {"code": "600004", "name": "停牌股", "price": 0.0, "prev_close": 10.0, "pct": 0.0, "vol_ratio": 0.0, "turnover": 0.0, "amount_yi": 0.0},
            "600005": {"code": "600005", "name": "自选龙头", "price": 20.0, "prev_close": 19.0, "pct": 5.26, "vol_ratio": 2.2, "turnover": 6.0, "amount_yi": 8.0},
            "600006": {"code": "600006", "name": "多源共振", "price": 15.0, "prev_close": 14.2, "pct": 5.63, "vol_ratio": 2.5, "turnover": 7.0, "amount_yi": 9.0},
        }
        selected = recommender.select_top_candidates(pool, quotes, limit=25)
        codes = [c["code"] for c in selected]
        self.assertNotIn("600002", codes)
        self.assertNotIn("600003", codes)
        self.assertNotIn("600004", codes)
        self.assertEqual(codes[0], "600005")  # 自选 + 龙虎榜 highest priority
        self.assertEqual(codes[1], "600006")  # 3-source overlap second

    def test_news_relevance_no_generic_policy_pollution(self) -> None:
        news_items = [
            {"source": "新浪7×24", "time": "09:30", "content": "央行宣布降准0.5个百分点，释放长期流动性", "important": True, "policy": True, "sentiment": "利好"},
            {"source": "同花顺", "time": "10:00", "content": "国务院印发推动大规模设备更新方案", "important": True, "policy": True, "sentiment": "利好"},
            {"source": "新浪7×24", "time": "10:15", "content": "浪潮信息发布新一代AI算力服务器", "important": False, "policy": False, "sentiment": "利好"},
            {"source": "同花顺", "time": "10:20", "content": "半导体板块今日放量走强，国产替代逻辑持续发酵", "important": False, "policy": False, "sentiment": "利好"},
        ]
        macro, matched = recommender.split_macro_and_stock_news(
            news_items, code="000977", name="浪潮信息", sector_name="算力"
        )
        self.assertEqual(len(macro), 2)
        self.assertTrue(any("央行" in m["content"] for m in macro))
        # Only stock/sector matched news should appear; generic 央行/国务院 policy news must NOT appear
        self.assertEqual(len(matched), 1)
        self.assertIn("浪潮信息", matched[0])

        # Also verify backend.build_stock_advice no longer injects generic POLICY_WORDS
        with patch.object(backend, "get_market_overview", return_value={"emotion": {"phase": "repair", "label": "修复"}}), \
             patch.object(backend, "get_news", return_value={"list": news_items}), \
             patch.object(backend.tech_analyzer, "analyze_stock", side_effect=RuntimeError("skip")):
            adv = backend.build_stock_advice({"code": "600519", "name": "贵州茅台", "netBuyIn": 0, "seats": []})
            self.assertEqual(adv["matched_news"], [])

    def test_high_position_distribution_guardrail(self) -> None:
        cand = {
            "code": "300750",
            "name": "宁德时代",
            "sources": ["龙虎榜"],
            "quote": {
                "code": "300750",
                "name": "宁德时代",
                "price": 210.0,
                "prev_close": 200.0,
                "high": 222.0,  # +11% intraday high, pullback ~5.4%
                "low": 199.0,
                "pct": 5.0,
                "vol_ratio": 2.3,
                "turnover": 16.0,
                "amount_yi": 45.0,
            },
        }
        deep = {
            "tech": {
                "bar_count": 80,
                "tech_score_delta": 5,
                "trend_label": "多头趋势",
                "indicators": {"ma20": 160.0, "rsi14": 79.0},
                "levels": {"ma20": 160.0, "support": 160.0, "resistance": 222.0},
                "chip_distribution": {"avg_cost": 155.0, "profit_ratio": 92.5, "concentration_90": 12.0},
                "tech_signals": ["RSI超买"],
            },
            "best_strategy": None,
            "data_insufficient": False,
            "sector_name": "电池",
            "lhb": {"available": False, "net_buy_in": 0.0, "seats": []},
        }
        res = recommender.score_candidate(cand, deep, "climax", [], [], [])
        self.assertIn("高位派发风险", res["risk_tags"])
        self.assertEqual(res["factor_breakdown"]["guardrail"], -12.0)
        self.assertTrue(res["high_risk"])

    def test_ebb_regime_chasing_cap(self) -> None:
        cand = {
            "code": "000001",
            "name": "平安银行",
            "sources": ["自选", "龙虎榜"],
            "quote": {
                "code": "000001",
                "name": "平安银行",
                "price": 11.8,
                "prev_close": 10.9,
                "high": 11.85,
                "low": 10.9,
                "pct": 8.26,
                "vol_ratio": 2.8,
                "turnover": 8.0,
                "amount_yi": 12.0,
            },
        }
        deep = {
            "tech": {
                "bar_count": 80,
                "tech_score_delta": 12,
                "trend_label": "多头",
                "indicators": {"ma20": 10.5, "rsi14": 68.0},
                "levels": {"ma20": 10.5, "support": 10.5, "resistance": 11.9},
                "chip_distribution": {"avg_cost": 10.2, "profit_ratio": 75.0, "concentration_90": 10.0},
                "tech_signals": ["均线多头"],
            },
            "best_strategy": {
                "strategy": "volume_breakout",
                "label": "放量突破",
                "win_rate": 70.0,
                "total_return": 18.0,
                "benchmark_return": 5.0,
                "sharpe": 1.4,
                "trades": 5,
                "recent_buy_signal": True,
            },
            "data_insufficient": False,
            "sector_name": "银行",
            "lhb": {"available": True, "net_buy_in": 1.2e8, "seats": ["机构专用"]},
        }
        res = recommender.score_candidate(cand, deep, "ebb", [], [], [])
        self.assertIn("退潮追高风险", res["risk_tags"])
        self.assertNotEqual(res["action"], "积极关注")
        self.assertEqual(res["factor_breakdown"]["multiplier"], 0.65)

    def test_missing_data_neutral_fallback(self) -> None:
        cand = {
            "code": "688001",
            "name": "华兴源创",
            "sources": ["股吧热榜"],
            "quote": {
                "code": "688001",
                "name": "华兴源创",
                "price": 30.0,
                "prev_close": 29.5,
                "high": 30.3,
                "low": 29.3,
                "pct": 1.69,
                "vol_ratio": 1.1,
                "turnover": 2.0,
                "amount_yi": 1.5,
            },
        }
        with patch.object(recommender.strategy_backtest, "fetch_kline", side_effect=RuntimeError("network error")), \
             patch.object(recommender, "fetch_stock_sector_info", return_value=""), \
             patch.object(recommender, "fetch_stock_lhb_info", return_value={"available": False, "net_buy_in": 0.0, "seats": []}):
            deep = recommender.analyze_candidate_deep(cand, "2026-11-29", "repair", [], [])
            self.assertTrue(deep["data_insufficient"])
            self.assertIsNone(deep["best_strategy"])
            scored = recommender.score_candidate(cand, deep, "repair", [], [], [])
            self.assertIn("数据不足", scored["risk_tags"])
            self.assertIn("无近期龙虎榜", scored["risk_tags"])
            self.assertEqual(scored["factor_breakdown"]["tech"], 0.0)
            self.assertEqual(scored["factor_breakdown"]["strategy"], 0.0)
            self.assertEqual(scored["factor_breakdown"]["lhb"], 0.0)

    def test_get_recommendations_end_to_end_and_cache(self) -> None:
        pool = [
            {"code": "600519", "name": "贵州茅台", "sources": ["自选"]},
            {"code": "000977", "name": "浪潮信息", "sources": ["龙虎榜", "热门板块"]},
        ]
        quotes = {
            "600519": {"code": "600519", "name": "贵州茅台", "price": 1500.0, "prev_close": 1480.0, "high": 1510.0, "low": 1475.0, "pct": 1.35, "vol_ratio": 1.2, "turnover": 0.8, "amount_yi": 30.0},
            "000977": {"code": "000977", "name": "浪潮信息", "price": 42.0, "prev_close": 40.0, "high": 42.2, "low": 39.8, "pct": 5.0, "vol_ratio": 2.1, "turnover": 5.5, "amount_yi": 18.0},
        }
        klines = _make_klines(100)

        with patch.object(backend, "get_market_overview", return_value={"emotion": {"phase": "ignite", "label": "启动", "color": "#00e676", "advice": "关注前排", "confirmed_days": 2}, "indices": [], "sh_sz_amount_yi": 9500.0}), \
             patch.object(backend, "get_sectors", return_value={"list": [{"name": "算力", "pct": 3.5, "net_in_yi": 12.0, "lead_name": "浪潮信息", "lead_code": "000977"}]}), \
             patch.object(backend, "get_news", return_value={"list": [{"source": "新浪", "time": "09:30", "content": "央行政策支持算力基建", "important": True, "policy": True, "sentiment": "利好"}]}), \
             patch.object(backend, "build_monitor_pool", return_value=pool), \
             patch.object(backend, "fetch_batch_quotes", return_value=quotes), \
             patch.object(recommender.strategy_backtest, "fetch_kline", return_value=klines) as mock_kline, \
             patch.object(recommender, "fetch_stock_sector_info", return_value="白酒"), \
             patch.object(recommender, "fetch_stock_lhb_info", return_value={"available": True, "net_buy_in": 8e7, "seats": ["机构专用"]}):

            res1 = recommender.get_recommendations("2026-11-29", force=False)
            self.assertEqual(res1["scored_count"], 2)
            # Single K-line fetch per candidate
            self.assertEqual(mock_kline.call_count, 2)
            # Sorted descending by score
            self.assertGreaterEqual(res1["list"][0]["score"], res1["list"][1]["score"])
            self.assertEqual(len(res1["macro_news"]), 1)

            # Cached call should not re-fetch K-lines
            res2 = recommender.get_recommendations("2026-11-29", force=False)
            self.assertEqual(mock_kline.call_count, 2)
            self.assertEqual(res1["generated_ts"], res2["generated_ts"])

            # Forced refresh should re-fetch K-lines
            recommender.get_recommendations("2026-11-29", force=True)
            self.assertEqual(mock_kline.call_count, 4)

    def test_detect_early_accumulation(self) -> None:
        # Build 20 bars: first 15 bars flat ~10.0 with vol=1000, last 5 bars mild up with vol=1500
        bars = []
        for i in range(20):
            if i < 15:
                c = 10.0 + (i % 2) * 0.05
                vol = 1000.0
            else:
                c = 10.1 + (i - 15) * 0.12
                vol = 1500.0
            bars.append({
                "date": f"2026-11-{i + 1:02d}",
                "open": round(c * 0.995, 2),
                "close": round(c, 2),
                "high": round(c * 1.015, 2),
                "low": round(c * 0.985, 2),
                "volume": vol,
            })
        tech = {"indicators": {"ma20": 10.15}}
        lhb_pos = {"available": True, "net_buy_in": 3.5e7, "seats": ["机构专用"]}
        res_strong = recommender.detect_early_accumulation(bars, tech, lhb_pos)
        self.assertTrue(res_strong["detected"])
        self.assertEqual(res_strong["level"], "strong")
        self.assertEqual(res_strong["score_delta"], 6.0)

        res_mod = recommender.detect_early_accumulation(bars, tech, {"available": False, "net_buy_in": 0.0, "seats": []})
        self.assertTrue(res_mod["detected"])
        self.assertEqual(res_mod["level"], "moderate")
        self.assertEqual(res_mod["score_delta"], 4.0)

        # Overextended from MA20 (>15%) should NOT trigger
        res_over = recommender.detect_early_accumulation(bars, {"indicators": {"ma20": 8.0}}, lhb_pos)
        self.assertFalse(res_over["detected"])
        self.assertEqual(res_over["score_delta"], 0.0)

        # Insufficient bars (<15)
        res_short = recommender.detect_early_accumulation(bars[:10], tech, lhb_pos)
        self.assertFalse(res_short["detected"])

    def test_seasonal_info_and_news_sentiment_in_recommendations(self) -> None:
        pool = [{"code": "603099", "name": "长白山", "sources": ["自选", "热门板块"]}]
        quotes = {
            "603099": {"code": "603099", "name": "长白山", "price": 25.0, "prev_close": 24.0, "high": 25.3, "low": 23.8, "pct": 4.17, "vol_ratio": 1.9, "turnover": 5.0, "amount_yi": 6.0},
        }
        klines = _make_klines(80, start_price=22.0)
        news = [
            {"source": "新浪", "time": "09:40", "content": "长白山冰雪旅游订单超预期增长，冬季滑雪热度攀升", "important": False, "policy": False, "sentiment": "利好"},
        ]
        with patch.object(backend, "get_market_overview", return_value={"emotion": {"phase": "rally", "label": "主升", "color": "#ff5252", "advice": "顺势做多", "confirmed_days": 3}, "indices": [], "sh_sz_amount_yi": 11000.0}), \
             patch.object(backend, "get_sectors", return_value={"list": [{"name": "冰雪旅游", "pct": 4.2, "net_in_yi": 8.0, "lead_name": "长白山", "lead_code": "603099"}]}), \
             patch.object(backend, "get_news", return_value={"list": news}), \
             patch.object(backend, "build_monitor_pool", return_value=pool), \
             patch.object(backend, "fetch_batch_quotes", return_value=quotes), \
             patch.object(recommender.strategy_backtest, "fetch_kline", return_value=klines), \
             patch.object(recommender, "fetch_stock_sector_info", return_value="旅游及景区"), \
             patch.object(recommender, "fetch_stock_lhb_info", return_value={"available": True, "net_buy_in": 5e7, "seats": ["炒股养家"]}):
            res = recommender.get_recommendations("2026-11-29", force=True)
            self.assertIn("month_themes", res)
            self.assertIn("冰雪经济", res["month_themes"])
            item = res["list"][0]
            self.assertIn("冰雪经济", item["seasonal_info"]["matched_themes"])
            self.assertGreater(item["factor_breakdown"]["seasonal"], 0.0)
            self.assertGreater(item["factor_breakdown"]["news"], 0.0)

    def test_trade_plan_invariants_and_ebb_ice_gate(self) -> None:
        cand = {
            "code": "000977",
            "name": "浪潮信息",
            "sources": ["自选", "龙虎榜"],
            "quote": {
                "code": "000977",
                "name": "浪潮信息",
                "price": 40.0,
                "prev_close": 38.8,
                "high": 40.5,
                "low": 38.6,
                "pct": 3.09,
                "vol_ratio": 1.8,
                "turnover": 4.5,
                "amount_yi": 20.0,
            },
        }
        deep = {
            "tech": {
                "bar_count": 80,
                "tech_score_delta": 10,
                "trend_label": "多头趋势",
                "indicators": {"ma5": 39.2, "ma10": 38.5, "ma20": 37.5, "rsi14": 62.0},
                "levels": {"ma20": 37.5, "support": 38.2, "resistance": 43.0},
                "chip_distribution": {"avg_cost": 37.8, "profit_ratio": 72.0, "concentration_90": 9.5},
                "tech_signals": ["均线多头"],
            },
            "best_strategy": None,
            "data_insufficient": False,
            "sector_name": "算力",
            "lhb": {"available": True, "net_buy_in": 9e7, "seats": ["机构专用"]},
            "early_accumulation": {"detected": True, "level": "strong", "detail": "温和放量", "score_delta": 6.0},
        }

        # Rally/repair phase: should be buyable and satisfy stop_loss < price < take_profit
        res_rally = recommender.score_candidate(cand, deep, "rally", [], [], [], month=11)
        tp_rally = res_rally["trade_plan"]
        self.assertTrue(tp_rally["can_buy"])
        self.assertLess(tp_rally["stop_loss"], 40.0)
        self.assertLess(40.0, tp_rally["take_profit"])
        self.assertLessEqual(tp_rally["buy_zone"][0], tp_rally["buy_zone"][1])
        self.assertGreater(len(tp_rally["sell_triggers"]), 0)

        # Ebb and Ice phases: can_buy MUST be False, and invariants still hold
        for weak_phase in ("ebb", "ice"):
            res_weak = recommender.score_candidate(cand, deep, weak_phase, [], [], [], month=11)
            tp_weak = res_weak["trade_plan"]
            self.assertFalse(tp_weak["can_buy"])
            self.assertLess(tp_weak["stop_loss"], 40.0)
            self.assertLess(40.0, tp_weak["take_profit"])
            self.assertLessEqual(tp_weak["buy_zone"][0], tp_weak["buy_zone"][1])


if __name__ == "__main__":
    unittest.main()
