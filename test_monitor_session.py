import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import backend


class TestMonitorSession(unittest.TestCase):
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

        with patch.object(backend, "get_cn_holidays", return_value=set(backend._BUILTIN_CN_HOLIDAYS[2026])):
            with patch.object(backend, "_MONITOR_ENABLED", True), patch.object(backend, "scan_monitor_once") as mock_scan:
                self.assertFalse(backend._run_monitor_cycle(off_hours))
                mock_scan.assert_not_called()

                self.assertTrue(backend._run_monitor_cycle(in_hours))
                mock_scan.assert_called_once_with(force_pool=False)

            with patch.object(backend, "_MONITOR_ENABLED", False), patch.object(backend, "scan_monitor_once") as mock_scan:
                self.assertFalse(backend._run_monitor_cycle(in_hours))
                mock_scan.assert_not_called()


if __name__ == "__main__":
    unittest.main()
