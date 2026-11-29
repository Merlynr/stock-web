"""Unit tests for web/seasonal_themes.py."""

from __future__ import annotations

import os
import sys
import unittest

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import seasonal_themes


class TestSeasonalThemes(unittest.TestCase):
    def test_all_twelve_months_have_themes(self) -> None:
        for month in range(1, 13):
            res = seasonal_themes.match_seasonal_themes(month, "平安银行", "银行")
            self.assertIsInstance(res["month_themes"], list)
            self.assertGreaterEqual(len(res["month_themes"]), 2, f"month {month} should have themes")
            self.assertIsInstance(res["matched_themes"], list)
            self.assertGreaterEqual(res["score_delta"], 0)
            self.assertLessEqual(res["score_delta"], 6)
            self.assertTrue(res["summary"])

    def test_november_ice_snow_and_commercial_aerospace(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            11,
            "长白山",
            "冰雪旅游",
            ["公司受益东北冬季旅游旺季，同时商业航天火箭发射催化相关概念"],
        )
        self.assertIn("冰雪经济", res["month_themes"])
        self.assertIn("商业航天", res["month_themes"])
        self.assertIn("冰雪经济", res["matched_themes"])
        self.assertIn("商业航天", res["matched_themes"])
        self.assertEqual(res["score_delta"], 5)
        self.assertIn("契合11月主线", res["summary"])
        self.assertIn("冰雪经济", res["summary"])
        self.assertIn("商业航天", res["summary"])

    def test_january_spring_festival_and_zodiac(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            1,
            "贵州茅台",
            "白酒",
            ["春节消费旺季来临，年报业绩预增"],
        )
        self.assertIn("春节消费", res["matched_themes"])
        self.assertIn("年报预增", res["matched_themes"])
        self.assertGreaterEqual(res["score_delta"], 4)

    def test_february_spring_gala_robot_and_no1_doc(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            2,
            "宇树概念股",
            "人形机器人",
            ["春晚机器人惊艳亮相，一号文件聚焦农业种业"],
        )
        self.assertIn("春晚AI/机器人", res["matched_themes"])
        self.assertIn("一号文件(农业/种业)", res["matched_themes"])
        self.assertGreaterEqual(res["score_delta"], 4)

    def test_april_earnings_and_high_dividend(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            4,
            "中国神华",
            "煤炭",
            ["一季报业绩超预期，高股息分红方案落地"],
        )
        self.assertIn("一季报/年报绩优", res["matched_themes"])
        self.assertIn("高股息防御", res["matched_themes"])
        self.assertGreaterEqual(res["score_delta"], 4)

    def test_may_june_summer_power_and_semiconductor(self) -> None:
        for month in (5, 6):
            res = seasonal_themes.match_seasonal_themes(
                month,
                "长江电力",
                "电力",
                ["迎峰度夏用电负荷攀升，消费电子与半导体景气度回暖"],
            )
            self.assertIn("电力/煤炭(迎峰度夏)", res["matched_themes"])
            self.assertIn("消费电子/半导体", res["matched_themes"])

    def test_july_august_military_aerospace_and_water_infra(self) -> None:
        for month in (7, 8):
            res = seasonal_themes.match_seasonal_themes(
                month,
                "中国卫星",
                "军工",
                ["建军节临近，商业航天与水利基建板块活跃"],
            )
            self.assertIn("军工/商业航天", res["matched_themes"])
            self.assertIn("水利基建", res["matched_themes"])

    def test_september_double_festival_and_new_phones(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            9,
            "立讯精密",
            "消费电子",
            ["苹果iPhone与华为Mate新品链备货加速，中秋国庆双节旅游升温"],
        )
        self.assertIn("双节消费(旅游/免税/影视)", res["matched_themes"])
        self.assertIn("消费电子新品链(华为/苹果)", res["matched_themes"])

    def test_october_q3_ecommerce_and_heating(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            10,
            "顺丰控股",
            "物流",
            ["双十一电商快递旺季开启，三季报净利增长"],
        )
        self.assertIn("电商物流", res["matched_themes"])
        self.assertIn("三季报验证", res["matched_themes"])

    def test_cross_month_event_catalysts_and_case_insensitive_ascii(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            10,
            "中际旭创",
            "光模块",
            ["AI算力与CPO需求爆发，eVTOL低空经济持续催化"],
        )
        self.assertIn("AI算力", res["matched_themes"])
        self.assertIn("低空经济", res["matched_themes"])
        self.assertGreaterEqual(res["score_delta"], 2)
        self.assertIn("触发事件催化", res["summary"])

    def test_score_delta_clamped_at_six(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            12,
            "冰雪火箭银发",
            "商业航天 冰雪旅游 养老",
            [
                "冰雪经济滑雪旅游旺季",
                "商业航天火箭发射卫星组网",
                "银发经济养老医疗政策支持",
                "生肖跨年题材与中央经济工作会议化债基建",
                "AI算力与人形机器人共振",
            ],
        )
        self.assertEqual(res["score_delta"], 6)

    def test_no_match_returns_zero_delta(self) -> None:
        res = seasonal_themes.match_seasonal_themes(6, "普通测试股", "未知板块", ["常规公告无特殊题材"])
        self.assertEqual(res["matched_themes"], [])
        self.assertEqual(res["score_delta"], 0)
        self.assertIn("未明显契合6月主线", res["summary"])

    def test_edge_cases_month_clamping_and_empty_inputs(self) -> None:
        low = seasonal_themes.match_seasonal_themes(0, "", "", None)
        neg = seasonal_themes.match_seasonal_themes(-5, "", "", None)
        high = seasonal_themes.match_seasonal_themes(15, "", "", None)
        bad_type = seasonal_themes.match_seasonal_themes(None, "", "", ["", None])  # type: ignore[arg-type]

        self.assertEqual(low["month_themes"], seasonal_themes.match_seasonal_themes(1, "")["month_themes"])
        self.assertEqual(neg["month_themes"], seasonal_themes.match_seasonal_themes(1, "")["month_themes"])
        self.assertEqual(high["month_themes"], seasonal_themes.match_seasonal_themes(12, "")["month_themes"])
        self.assertEqual(bad_type["month_themes"], seasonal_themes.match_seasonal_themes(1, "")["month_themes"])
        self.assertEqual(low["score_delta"], 0)
        self.assertEqual(low["matched_themes"], [])

    def test_extract_dynamic_themes_from_live_market_data(self) -> None:
        zt_pool = [
            {"hybk": "固态电池", "lbc": 3},
            {"hybk": "固态电池", "lbc": 2},
            {"hybk": "固态电池", "lbc": 1},
            {"hybk": "半导体", "lbc": 2},
            {"hybk": "冷门板块", "lbc": 1},
        ]
        concept_sectors = [
            {"name": "昨日涨停", "pct": 5.0, "net_in_yi": 10.0},
            {"name": "AI算力", "pct": 4.2, "net_in_yi": 18.5},
            {"name": "固态电池", "pct": 3.5, "net_in_yi": 12.0},
            {"name": "融资融券", "pct": 1.1, "net_in_yi": 2.0},
        ]
        news_items = [
            {"title": "固态电池产业化提速，多家车企公布量产时间表"},
            {"title": "AI算力需求持续爆发，光模块与CPO景气度高企"},
            {"title": "智算中心建设加码，国产大模型推动算力扩容"},
        ]

        themes = seasonal_themes.extract_dynamic_themes(zt_pool, concept_sectors, news_items)
        self.assertIn("固态电池", themes)
        self.assertIn("AI算力", themes)
        self.assertIn("半导体", themes)
        self.assertNotIn("昨日涨停", themes)
        self.assertNotIn("融资融券", themes)
        self.assertNotIn("冷门板块", themes)
        self.assertEqual(themes[0], "固态电池")

        self.assertEqual(seasonal_themes.extract_dynamic_themes(None, None, None), [])

    def test_match_seasonal_themes_prioritizes_dynamic_themes(self) -> None:
        res = seasonal_themes.match_seasonal_themes(
            month=6,
            stock_name="宁德概念",
            sector_name="固态电池",
            news_texts=["公司固态电池中试线推进顺利"],
            dynamic_themes=["固态电池", "AI算力"],
        )
        self.assertEqual(res["dynamic_themes"], ["固态电池", "AI算力"])
        self.assertEqual(res["matched_themes"][0], "固态电池")
        self.assertGreaterEqual(res["score_delta"], 3)
        self.assertIn("契合当前市场主线：固态电池", res["summary"])


if __name__ == "__main__":
    unittest.main()
