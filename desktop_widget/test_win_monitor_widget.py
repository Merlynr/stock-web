import unittest

try:
    from desktop_widget import win_monitor_widget as wmw
except ImportError:
    import win_monitor_widget as wmw


class TestWinMonitorWidget(unittest.TestCase):
    def test_normalize_base_url(self):
        self.assertEqual(wmw.normalize_base_url("stock.taiche.eu.org/"), "https://stock.taiche.eu.org")
        self.assertEqual(wmw.normalize_base_url("http://127.0.0.1:18888/"), "http://127.0.0.1:18888")
        self.assertEqual(wmw.normalize_base_url(""), wmw.DEFAULT_SERVER_URL)

    def test_extract_new_alerts_dedup(self):
        seen = set()
        a1 = {"code": "000812", "kind": "ignite", "time": "10:00:00", "signal": "急拉"}
        a2 = {"code": "300666", "kind": "dataset_admitted", "time": "10:01:00", "signal": "新晋准入关注"}
        self.assertEqual(len(wmw.extract_new_alerts([a1], seen)), 1)
        self.assertEqual(len(wmw.extract_new_alerts([a1], seen)), 0)
        self.assertEqual(len(wmw.extract_new_alerts([a2, a1], seen)), 1)

    def test_format_lines(self):
        p = {"code": "000812", "name": "陕西金叶", "current_price": 4.07, "pnl_pct": 5.71, "tp1": 4.31, "stop_loss": 3.91}
        self.assertIn("陕西金叶(000812)", wmw.format_position_line(p))
        self.assertIn("+5.71%", wmw.format_position_line(p))

        a = {"time": "10:05:00", "name": "陕西金叶", "code": "000812", "signal": "新晋准入关注", "detail": "评分82"}
        self.assertIn("[10:05:00] 陕西金叶(000812) 新晋准入关注", wmw.format_alert_line(a))


if __name__ == "__main__":
    unittest.main()
