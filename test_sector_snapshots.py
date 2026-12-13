from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.message import Message
from email.utils import formatdate
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import backend
import sector_snapshots


class TestSectorSnapshots(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "industry.json"
        self.snapshot = sector_snapshots.SectorSnapshot("industry", self.path)
        self.now = datetime(2026, 12, 11, 9, 30, tzinfo=sector_snapshots.MARKET_TZ).timestamp()
        clock = patch.object(sector_snapshots.time, "time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.rows = [{"code": f"BK{index:04}", "name": f"板块{index}"} for index in range(40)]

    def test_limits_and_concurrent_callers_share_one_snapshot(self) -> None:
        started, release = Event(), Event()

        def deliver() -> list[dict[str, str]]:
            started.set()
            self.assertTrue(release.wait(3))
            return self.rows

        fetch = Mock(side_effect=deliver)
        with patch.dict(backend._SECTOR_SNAPSHOTS, industry=self.snapshot), \
             patch.object(backend, "fetch_sector_rows", side_effect=lambda kind: fetch()), \
             ThreadPoolExecutor(max_workers=3) as pool:
            results = [pool.submit(backend.get_sectors, "industry", limit) for limit in (10, 15, 30)]
            try:
                self.assertTrue(started.wait(3))
            finally:
                release.set()
            for limit, request in zip((10, 15, 30), results):
                response = request.result(timeout=3)
                self.assertEqual(response["list"], self.rows[:limit])
                self.assertEqual(response["status"], "fresh")
        fetch.assert_called_once()

    def test_persisted_snapshot_and_cooldown_survive_restart(self) -> None:
        self.snapshot.get(30, Mock(return_value=self.rows))
        self.now += 600
        fail = Mock(side_effect=ConnectionResetError("disconnect"))
        with self.assertLogs("sector_snapshots", level="WARNING") as logs:
            response = self.snapshot.get(15, fail)
        self.assertEqual(response["list"], self.rows[:15])
        self.assertEqual(response["status"], "stale")
        self.assertEqual(response["fetched_at"], "2026-12-11T09:30:00+08:00")
        self.assertEqual(response["retry_after"], 300)
        self.assertIn("ConnectionResetError", logs.output[0])
        self.assertIn("last_success=2026-12-11T09:30:00+08:00", logs.output[0])
        restarted = sector_snapshots.SectorSnapshot("industry", self.path)
        self.assertEqual(restarted.get(15, fail), response)
        fail.assert_called_once()

        self.now += 300
        with self.assertLogs("sector_snapshots", level="WARNING"):
            self.assertEqual(restarted.get(10, fail)["retry_after"], 900)
        self.now += 900
        with self.assertLogs("sector_snapshots", level="WARNING"):
            self.assertEqual(restarted.get(10, fail)["retry_after"], 1800)
        self.now += 1800
        result = restarted.get(10, Mock(return_value=self.rows))
        self.assertEqual(result["status"], "fresh")
        self.assertEqual(result["retry_after"], 0)

    def test_rate_limit_respects_retry_after_date_and_empty_data_keeps_snapshot(self) -> None:
        self.snapshot.get(15, Mock(return_value=self.rows))
        self.now += 600
        headers = Message()
        headers["Retry-After"] = formatdate(self.now + 1200, usegmt=True)
        error = HTTPError("https://example.invalid", 429, "rate limit", headers, None)
        with self.assertLogs("sector_snapshots", level="WARNING") as logs:
            response = self.snapshot.get(30, Mock(side_effect=error))
        self.assertEqual(response["retry_after"], 1200)
        self.assertIn("http=429", logs.output[0])
        self.now += 1200
        with self.assertLogs("sector_snapshots", level="WARNING"):
            response = self.snapshot.get(30, Mock(return_value=[]))
        self.assertEqual(response["list"], self.rows[:30])

    def test_closed_market_does_not_refetch_existing_snapshot(self) -> None:
        self.snapshot.get(30, Mock(return_value=self.rows))
        for date in ("2026-12-11T12:00", "2026-12-11T15:00", "2026-12-12T09:30", "2026-10-05T10:00"):
            with self.subTest(date=date):
                self.now = datetime.fromisoformat(date).replace(tzinfo=sector_snapshots.MARKET_TZ).timestamp()
                fetch = Mock()
                response = self.snapshot.get(15, fetch)
                self.assertEqual(response["status"], "stale")
                self.assertFalse(response["market_open"])
                fetch.assert_not_called()

    def test_first_closed_market_request_can_bootstrap_once(self) -> None:
        self.now += 12 * 60 * 60
        fetch = Mock(side_effect=OSError("offline"))
        with self.assertLogs("sector_snapshots", level="WARNING"):
            self.assertEqual(self.snapshot.get(15, fetch)["status"], "unavailable")
        self.now += 1800
        self.snapshot.get(15, fetch)
        fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
