import os
import tempfile
import unittest

import positions_manager as pm


class TestPositionsManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "positions.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_upsert_edit_and_remove(self):
        items = pm.upsert_position(
            {
                "code": "002242",
                "name": "九阳股份",
                "buy_price": 12.0,
                "buy_date": "2026-12-01",
                "shares": 500,
                "tp1": 12.8,
                "tp2": 13.5,
                "stop_loss": 11.4,
            },
            path=self.path,
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["tp1"], 12.8)

        # 修改止盈止损与买入价
        items2 = pm.upsert_position(
            {"code": "002242", "buy_price": 11.8, "buy_date": "2026-12-02", "tp1": 13.0, "stop_loss": 11.2},
            path=self.path,
        )
        self.assertEqual(len(items2), 1)
        self.assertEqual(items2[0]["buy_price"], 11.8)
        self.assertEqual(items2[0]["tp1"], 13.0)

        left = pm.remove_position("002242", path=self.path)
        self.assertEqual(left, [])

    def test_four_exit_alerts_and_cooldown(self):
        pm.upsert_position(
            {
                "code": "300604",
                "name": "长川科技",
                "buy_price": 20.0,
                "buy_date": "2026-12-01",
                "tp1": 21.2,
                "tp2": 22.5,
                "stop_loss": 19.2,
                "trailing_pct": 3.0,
                "time_stop_days": 5,
            },
            path=self.path,
        )
        cd = {}
        # 1. 止盈1触发
        enriched, alerts1 = pm.evaluate_positions(
            {"300604": {"price": 21.3, "high": 21.4, "pct": 6.5}},
            cd,
            today_str="2026-12-02",
            path=self.path,
        )
        self.assertEqual(enriched[0]["pnl_pct"], 6.5)
        self.assertTrue(any(a["kind"] == "pos_tp1" for a in alerts1))

        # 2. 冷却期内不重复触发，但最高价更新到 22.0，随后回撤至 21.1 (>=3%) 触发移动止盈
        pm.evaluate_positions({"300604": {"price": 22.0, "high": 22.0, "pct": 3.0}}, cd, today_str="2026-12-03", path=self.path)
        _, alerts2 = pm.evaluate_positions({"300604": {"price": 21.1, "high": 21.5, "pct": -4.0}}, cd, today_str="2026-12-04", path=self.path)
        self.assertTrue(any(a["kind"] == "pos_trailing" for a in alerts2))

        # 3. 触及硬止损 + 时间止损到期
        _, alerts3 = pm.evaluate_positions({"300604": {"price": 19.0, "high": 19.5, "pct": -5.0}}, cd, today_str="2026-12-10", path=self.path)
        kinds = {a["kind"] for a in alerts3}
        self.assertIn("pos_sl", kinds)
        self.assertIn("pos_time", kinds)


if __name__ == "__main__":
    unittest.main()
