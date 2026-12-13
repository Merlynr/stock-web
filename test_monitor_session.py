import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import backend


class TestMonitorSession(unittest.TestCase):
    def test_is_trading_session_weekday_and_weekend(self):
        cst = timezone(timedelta(hours=8))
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

    def test_run_monitor_cycle_skips_off_hours(self):
        cst = timezone(timedelta(hours=8))
        off_hours = datetime(2026, 12, 13, 10, 0, tzinfo=cst)
        in_hours = datetime(2026, 12, 14, 10, 0, tzinfo=cst)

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
