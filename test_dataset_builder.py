import json
import unittest

import dataset_builder as db


def _sample_item(
    code="300604",
    name="长川科技",
    score=74.0,
    price=20.0,
    net_yi=2.5,
    jg=2,
    lasa=0,
    profit=62.0,
    conc=15.0,
    acc=True,
    risk_notices=None,
    risk_tags=None,
):
    return {
        "code": code,
        "name": name,
        "score": score,
        "action": "积极关注",
        "sources": ["龙虎榜", "热门板块"],
        "quote": {"price": price, "pct": 3.2, "vol_ratio": 1.8, "turnover": 6.5},
        "lhb": {
            "available": True,
            "net_buy_yi": net_yi,
            "jg_count": jg,
            "lasa_count": lasa,
            "famous_count": 1,
        },
        "tech": {
            "trend_label": "多头排列",
            "levels": {"support": 18.8, "resistance": 21.5},
            "chip_distribution": {
                "avg_cost": 18.5,
                "profit_ratio": profit,
                "concentration_90": conc,
            },
        },
        "early_accumulation": {"detected": acc, "level": "强", "detail": "温和放量"},
        "stock_intel": {
            "industry": "半导体",
            "concepts": ["芯片概念"],
            "risk_notices": risk_notices or [],
        },
        "best_strategy": {"strategy": "macd", "win_rate": 75.0, "sharpe": 1.8},
        "trade_plan": {
            "can_buy": True,
            "buy_zone": [19.2, 19.8],
            "take_profit": 21.5,
            "stop_loss": 18.6,
            "sell_triggers": ["跌破18.6止损"],
        },
        "risk_tags": risk_tags or [],
        "reasons": ["机构+游资合力"],
    }


class TestDatasetBuilder(unittest.TestCase):
    def test_main_force_and_chip_classification(self):
        mf, _ = db.classify_main_force({"available": True, "net_buy_yi": 1.2, "jg_count": 2, "famous_count": 1, "lasa_count": 0})
        self.assertEqual(mf, "游资机构共振")
        mf2, _ = db.classify_main_force({"available": True, "net_buy_yi": -1.5, "jg_count": 0, "famous_count": 0, "lasa_count": 3})
        self.assertEqual(mf2, "主力兑现撤离")

        chip1, _ = db.classify_chip_structure({"chip_distribution": {"profit_ratio": 55.0, "concentration_90": 14.0}}, {"detected": True})
        self.assertEqual(chip1, "低位集中吸筹")
        chip2, _ = db.classify_chip_structure({"chip_distribution": {"profit_ratio": 90.0, "concentration_90": 25.0}}, {"detected": False})
        self.assertEqual(chip2, "高位派发警戒")

    def test_three_stage_plan_rally_vs_ebb(self):
        item = _sample_item()
        ds_rally = db.build_decision_dataset({
            "date": "2026-12-13",
            "market": {"phase": "rally", "label": "主升"},
            "list": [item],
        })
        rec = ds_rally["records"][0]
        self.assertEqual(rec["pre_buy"]["gate_status"], "准入关注")
        self.assertGreater(rec["in_buy"]["position_pct"], 0)
        self.assertGreater(rec["post_buy"]["tp2"], rec["post_buy"]["tp1"])
        self.assertLess(rec["post_buy"]["stop_loss"], rec["price"])

        ds_ebb = db.build_decision_dataset({
            "date": "2026-12-13",
            "market": {"phase": "ebb", "label": "退潮"},
            "list": [item],
        })
        rec_ebb = ds_ebb["records"][0]
        self.assertEqual(rec_ebb["pre_buy"]["gate_status"], "仅低吸观察")
        self.assertEqual(rec_ebb["in_buy"]["position_pct"], 0)

    def test_risk_notice_forces_reject_and_exports(self):
        bad = _sample_item(code="000001", name="测试雷股", risk_notices=["股东减持计划"])
        ds = db.build_decision_dataset({
            "date": "2026-12-13",
            "market": {"phase": "rally", "label": "主升"},
            "list": [bad],
        })
        self.assertEqual(ds["records"][0]["pre_buy"]["gate_status"], "剔除回避")

        csv_txt = db.export_dataset_csv(ds)
        self.assertTrue(csv_txt.startswith("\ufeff代码,名称"))
        self.assertIn("测试雷股", csv_txt)

        json_txt = db.export_dataset_json(ds)
        parsed = json.loads(json_txt)
        self.assertEqual(parsed["count"], 1)


if __name__ == "__main__":
    unittest.main()
