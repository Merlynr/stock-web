import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import backend


class TestMonitorSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        from pathlib import Path
        db = patch.object(backend.assistant,"DB",Path(tmp.name)/"test.sqlite3")
        db.start()
        self.addCleanup(db.stop)

    def test_is_trading_session_weekday_and_weekend(self):
        cst = timezone(timedelta(hours=8))
        with patch.object(backend, "get_cn_holidays", return_value=set(backend._BUILTIN_CN_HOLIDAYS[2026])):
            # 周一各时段（2026-12-14 是周一）
            self.assertFalse(backend.is_trading_session(datetime(2026, 12, 14, 9, 14, tzinfo=cst)))
            self.assertTrue(backend.is_trading_session(datetime(2026, 12, 14, 9, 15, tzinfo=cst)))
            self.assertTrue(backend.is_trading_session(datetime(2026, 12, 14, 11, 30, tzinfo=cst)))
            self.assertFalse(backend.is_trading_session(datetime(2026, 12, 14, 11, 31, tzinfo=cst)))
            self.assertFalse(backend.is_trading_session(datetime(2026, 12, 14, 12, 30, tzinfo=cst)))
            self.assertTrue(backend.is_trading_session(datetime(2026, 12, 14, 13, 0, tzinfo=cst)))
            self.assertTrue(backend.is_trading_session(datetime(2026, 12, 14, 15, 0, tzinfo=cst)))
            self.assertFalse(backend.is_trading_session(datetime(2026, 12, 14, 15, 1, tzinfo=cst)))
            # 周末（2026-12-13 是周日）
            self.assertFalse(backend.is_trading_session(datetime(2026, 12, 13, 10, 0, tzinfo=cst)))

    def test_holidays_skip_trading_session_and_cycle(self):
        cst = timezone(timedelta(hours=8))
        # 2026-10-01 周四（国庆），2026-02-17 周二（春节），2026-05-01 周五（劳动节）
        with patch.object(backend, "get_cn_holidays", return_value=set(backend._BUILTIN_CN_HOLIDAYS[2026])):
            for dt in (
                datetime(2026, 10, 1, 10, 0, tzinfo=cst),
                datetime(2026, 2, 17, 10, 30, tzinfo=cst),
                datetime(2026, 5, 1, 14, 0, tzinfo=cst),
            ):
                status = backend.get_market_status(dt)
                self.assertFalse(status["trading_session"])
                self.assertTrue(status["holiday_closed"])
                self.assertEqual(status["reason"], "节假日休市")
                with patch.object(backend, "_MONITOR_ENABLED", True), patch.object(backend, "scan_monitor_once") as mock_scan:
                    self.assertFalse(backend._run_monitor_cycle(dt))
                    mock_scan.assert_not_called()

    def test_get_cn_holidays_fallback_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = os.path.join(tmp, "cn_holidays_cache.json")
            backend._CACHE.pop("cn_holidays:2026", None)
            with patch.object(backend, "_HOLIDAY_CACHE_PATH", cache_path), \
                 patch.object(backend, "_fetch_remote_cn_holidays", side_effect=RuntimeError("offline")):
                days = backend.get_cn_holidays(2026)
                self.assertIn("2026-10-01", days)
            backend._CACHE.pop("cn_holidays:2026", None)

    def test_run_monitor_cycle_skips_off_hours(self):
        cst = timezone(timedelta(hours=8))
        off_hours = datetime(2026, 12, 13, 10, 0, tzinfo=cst)
        in_hours = datetime(2026, 12, 14, 10, 0, tzinfo=cst)

        with patch.object(backend, "get_cn_holidays", return_value=set(backend._BUILTIN_CN_HOLIDAYS[2026])), \
             patch.object(backend.recommender, "request_recommendations", return_value={"status": "building"}):
            with patch.object(backend, "_MONITOR_ENABLED", True), patch.object(backend, "scan_monitor_once") as mock_scan:
                self.assertFalse(backend._run_monitor_cycle(off_hours))
                mock_scan.assert_not_called()

                self.assertTrue(backend._run_monitor_cycle(in_hours))
                mock_scan.assert_called_once_with(force_pool=False)

            with patch.object(backend, "_MONITOR_ENABLED", False), patch.object(backend, "scan_monitor_once") as mock_scan:
                self.assertFalse(backend._run_monitor_cycle(in_hours))
                mock_scan.assert_not_called()

    def test_monitor_interval_is_100s_and_admitted_dedup(self):
        self.assertEqual(backend._MONITOR_INTERVAL, 100)
        ds = {
            "date": "2026-12-13",
            "records": [
                {"code": "000812", "name": "陕西金叶", "price": 4.07, "pct": 10.0, "score": 82, "pre_buy": {"gate_status": "准入关注", "main_force_type": "游资主导", "chip_structure": "低位锁仓"}, "in_buy": {"buy_low": 3.85, "buy_high": 3.95}, "post_sell": {"tp1": 4.31, "stop_loss": 3.72}},
                {"code": "300666", "name": "江丰电子", "price": 243.0, "pct": 2.66, "score": 60, "pre_buy": {"gate_status": "仅低吸观察"}},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = os.path.join(tmp, "admitted_notified_cache.json")
            with patch.object(backend, "ADMITTED_NOTIFY_CACHE", cache_path), \
                 patch.object(backend, "dispatch_alert_notifications") as mock_dispatch:
                sent1 = backend.notify_new_admitted_records(ds, "2026-12-13")
                self.assertEqual([a["code"] for a in sent1], ["000812"])
                mock_dispatch.assert_called_once()

                # 第二次传入同一只不重复推送
                sent2 = backend.notify_new_admitted_records(ds, "2026-12-13")
                self.assertEqual(sent2, [])
                mock_dispatch.assert_called_once()

                # 新增一只准入关注，只推送新增的
                ds["records"].append({"code": "600126", "name": "杭钢股份", "price": 5.92, "pct": 10.04, "score": 78, "pre_buy": {"gate_status": "准入关注"}, "in_buy": {}, "post_sell": {}})
                sent3 = backend.notify_new_admitted_records(ds, "2026-12-13")
                self.assertEqual([a["code"] for a in sent3], ["600126"])
                self.assertEqual(mock_dispatch.call_count, 2)

    def test_pet_read_does_not_consume_cooldown(self):
        handler = object.__new__(backend.AppHandler)
        handler.path = "/api/positions"
        handler._send_json = lambda data: None
        with patch.object(backend.positions_manager, "load_positions", return_value=[]), \
             patch.object(backend.positions_manager, "load_trade_reviews", return_value=[]), \
             patch.object(backend.positions_manager, "evaluate_positions", return_value=([], [])) as evaluate:
            handler.do_GET()
            self.assertIsNot(evaluate.call_args.args[1], backend._ALERT_COOLDOWN)
            self.assertEqual(evaluate.call_args.kwargs["change_state"], {})

    def test_pet_admitted_payload(self):
        ds = {"records": [{"code":"600001","main_force_type":"游资","chip_structure":"集中",
              "pre_buy":{"gate_status":"准入关注"}, "in_buy":{"low_buy_zone":[12,13]},
              "post_buy":{"tp1":15,"stop_loss":10}}]}
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(backend, "ADMITTED_NOTIFY_CACHE", os.path.join(tmp,"test.json")), \
             patch.object(backend, "_MONITOR_ALERTS", []), \
             patch.object(backend, "dispatch_alert_notifications"):
            alert = backend.notify_new_admitted_records(ds)[0]
            self.assertGreater(alert["event_ts"], 0)
            self.assertIn("游资/集中", alert["detail"])
            self.assertIn("12~13", alert["detail"])
            self.assertIn("止损 10", alert["detail"])

    def test_tg_insecure_ssl_and_discover_chat_id(self):
        self.assertIsNone(backend._tg_ssl_context({"tg_insecure_ssl": False}))
        self.assertIsNotNone(backend._tg_ssl_context({"tg_insecure_ssl": True}))

        class _FakeResp:
            def __init__(self, payload: bytes):
                self._payload = payload

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        fake_body = b'{"ok": true, "result": [{"message": {"chat": {"id": 987654321}}}]}'
        with patch("urllib.request.urlopen", return_value=_FakeResp(fake_body)):
            cid, err = backend.discover_tg_chat_id({"tg_bot_token": "dummy", "tg_insecure_ssl": True})
            self.assertEqual(cid, "987654321")
            self.assertIsNone(err)

    def test_tg_alert_formatting_and_focus_filter(self):
        title, body = backend.format_alert_notification(
            {"code": "000812", "name": "陕西金叶", "signal": "持仓达到止盈1", "direction": "持仓止盈", "price": 4.32, "pct": 6.14, "vol_ratio": 2.0, "turnover": 10.0, "sources": ["我的持仓"], "kind": "pos_tp1", "detail": "达到止盈1", "time": "10:00:00"},
            pos_info={"buy_price": 4.07, "tp1": 4.31, "stop_loss": 3.91},
        )
        self.assertTrue(title.startswith("💰 [持仓止盈]"))
        self.assertIn("参考位：成本 4.07 | 止盈1 4.31 | 硬止损 3.91", body)

        hot_alert = {"code": "600126", "kind": "ignite", "sources": ["股吧热榜"]}
        admitted_alert = {"code": "600126", "kind": "dataset_admitted", "sources": ["决策集·准入关注"]}
        self.assertFalse(backend.should_send_tg_alert(hot_alert, {"tg_focus_only": True}))
        self.assertTrue(backend.should_send_tg_alert(hot_alert, {"tg_focus_only": False}))
        self.assertTrue(backend.should_send_tg_alert(admitted_alert, {"tg_focus_only": True}))

    def test_search_stocks_tencent_smartbox_parsing(self):
        backend._CACHE.pop("stock_search:建设银行", None)
        fake_hint = 'v_hint="sh~601939~\\u5efa\\u8bbe\\u94f6\\u884c~jsyh~GP-A^hk~00939~\\u5efa\\u8bbe\\u94f6\\u884c~jsyh~GP"'
        with patch.object(backend, "http_get_text", return_value=fake_hint):
            res = backend.search_stocks("建设银行")
            self.assertEqual(res, [{"code": "601939", "name": "建设银行"}])
        backend._CACHE.pop("stock_search:建设银行", None)


if __name__ == "__main__":
    unittest.main()
