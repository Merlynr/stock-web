"""Unit tests for web/signal_tracker.py."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest

try:
    from web import signal_tracker
except ImportError:
    import signal_tracker


class TestSignalTracker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.history_path = Path(self._tmpdir.name) / "signal_history.json"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_record_dedup_nested_and_flat_formats(self) -> None:
        items_day1 = [
            {
                "code": "002242",
                "name": "九阳股份",
                "score": 78.5,
                "action": "积极关注",
                "quote": {"price": 10.0},
                "trade_plan": {
                    "buy_zone": [9.8, 10.1],
                    "take_profit": 11.2,
                    "stop_loss": 9.4,
                },
            },
            {
                "code": "600519",
                "name": "贵州茅台",
                "price": 1500.0,
                "score": 65.0,
                "action": "中性观望",
                "buy_zone": [1480.0, 1510.0],
                "take_profit": 1600.0,
                "stop_loss": 1440.0,
            },
            # Invalid items should be skipped
            {"code": "", "name": "Invalid", "price": 10.0},
            {"code": "000001", "name": "ZeroPrice", "price": 0.0},
        ]

        saved = signal_tracker.record_recommendations("20261120", items_day1, self.history_path)
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0]["date"], "2026-11-20")
        self.assertEqual(saved[0]["code"], "002242")
        self.assertEqual(saved[0]["buy_zone"], [9.8, 10.1])
        self.assertEqual(saved[0]["take_profit"], 11.2)
        self.assertEqual(saved[0]["stop_loss"], 9.4)

        # Re-recording same (date, code) updates instead of duplicating
        updated = [
            {
                "code": "002242",
                "name": "九阳股份",
                "price": 10.2,
                "score": 82.0,
                "action": "积极关注",
                "buy_zone": [9.9, 10.2],
                "take_profit": 11.5,
                "stop_loss": 9.5,
            }
        ]
        saved2 = signal_tracker.record_recommendations("2026-11-20", updated, self.history_path)
        self.assertEqual(len(saved2), 2)
        rec_002242 = [r for r in saved2 if r["code"] == "002242"][0]
        self.assertEqual(rec_002242["price"], 10.2)
        self.assertEqual(rec_002242["score"], 82.0)

    def test_max_300_records_cap(self) -> None:
        start = date(2025, 1, 1)
        all_recs = []
        for i in range(310):
            d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
            all_recs.append(
                {
                    "code": f"{i % 10:06d}",
                    "name": f"Stock{i}",
                    "date": d,
                    "price": 10.0 + (i % 5),
                    "score": 70.0,
                    "action": "积极关注",
                    "buy_zone": [9.8, 10.2],
                    "take_profit": 11.0,
                    "stop_loss": 9.5,
                }
            )
        saved = signal_tracker.save_signals(all_recs, self.history_path)
        self.assertEqual(len(saved), 300)
        self.assertEqual(saved[0]["date"], (start + timedelta(days=10)).strftime("%Y-%m-%d"))
        self.assertEqual(saved[-1]["date"], (start + timedelta(days=309)).strftime("%Y-%m-%d"))

    def test_evaluate_history_returns_and_tp_sl_hits(self) -> None:
        # Both signals fill at the next open. Their exit returns stay fixed afterward.
        signal_tracker.record_recommendations(
            "2026-11-10",
            [
                {
                    "code": "000001",
                    "name": "平安银行",
                    "price": 10.0,
                    "score": 80.0,
                    "action": "积极关注",
                    "buy_zone": [9.8, 10.0],
                    "entry_confirmed": True,
                    "take_profit": 11.0,
                    "stop_loss": 9.4,
                },
                {
                    "code": "000002",
                    "name": "万科A",
                    "price": 10.0,
                    "score": 72.0,
                    "action": "偏多观察",
                    "buy_zone": [9.8, 10.0],
                    "entry_confirmed": True,
                    "take_profit": 11.5,
                    "stop_loss": 9.5,
                },
            ],
            self.history_path,
            captured_at="2026-11-10T14:57:00+08:00",
        )
        signal_tracker.record_recommendations(
            "2026-11-27",
            [
                {
                    "code": "000001",
                    "name": "平安银行",
                    "price": 11.2,
                    "score": 75.0,
                    "action": "积极关注",
                    "buy_zone": [11.0, 11.3],
                    "entry_confirmed": True,
                    "take_profit": 12.2,
                    "stop_loss": 10.5,
                }
            ],
            self.history_path,
            captured_at="2026-11-27T14:57:00+08:00",
        )

        fetch_calls: list[str] = []

        def fake_kline(code: str) -> list[dict]:
            fetch_calls.append(code)
            if code == "000001":
                return [
                    {"date": "2026-11-10", "open": 9.9, "close": 10.0, "high": 10.1, "low": 9.8},
                    {"date": "2026-11-11", "open": 9.9, "close": 10.5, "high": 10.6, "low": 9.8},
                    {"date": "2026-11-12", "open": 10.5, "close": 10.9, "high": 11.1, "low": 10.4},
                    {"date": "2026-11-13", "open": 10.9, "close": 11.0, "high": 11.2, "low": 10.8},
                    {"date": "2026-11-16", "open": 11.0, "close": 11.1, "high": 11.3, "low": 10.9},
                    {"date": "2026-11-17", "open": 11.1, "close": 11.2, "high": 11.4, "low": 11.0},
                    {"date": "2026-11-18", "open": 11.2, "close": 11.4, "high": 11.5, "low": 11.1},
                ]
            if code == "000002":
                return [
                    {"date": "2026-11-10", "open": 9.9, "close": 10, "high": 10.1, "low": 9.8},
                    {"date": "2026-11-11", "open": 9.9, "close": 9.4, "high": 10.0, "low": 9.3},
                    {"date": "2026-11-12", "open": 9.4, "close": 9.3, "high": 9.5, "low": 9.1},
                    {"date": "2026-11-13", "open": 9.3, "close": 9.2, "high": 9.4, "low": 9.1},
                    {"date": "2026-11-16", "open": 9.2, "close": 9.5, "high": 9.6, "low": 9.2},
                    {"date": "2026-11-17", "open": 9.5, "close": 9.6, "high": 9.7, "low": 9.4},
                    {"date": "2026-11-18", "open": 9.6, "close": 9.7, "high": 9.8, "low": 9.5},
                ]
            return []

        stats = signal_tracker.evaluate_history(fake_kline, max_eval=40, history_path=self.history_path)
        # Per-code cache: 000001 appears twice, should be fetched once
        self.assertEqual(sorted(fetch_calls), ["000001", "000002"])

        self.assertEqual(stats["total_records"], 3)
        self.assertEqual(stats["evaluated_count"], 2)
        self.assertEqual(stats["tp_hits"], 1)
        self.assertEqual(stats["sl_hits"], 1)
        self.assertAlmostEqual(stats["win_rate_3d"], 50.0)
        self.assertAlmostEqual(stats["avg_ret_3d"], 2.83, places=2)
        self.assertAlmostEqual(stats["win_rate_5d"], 50.0)
        self.assertEqual(stats["avg_ret_5d"], stats["avg_ret_3d"])

        # recent_records ordered most recent first
        self.assertEqual(len(stats["recent_records"]), 3)
        pending = stats["recent_records"][0]
        self.assertEqual(pending["date"], "2026-11-27")
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["hit"], "pending")
        self.assertIsNone(pending["ret_1d"])

    def test_missing_kline_and_corrupted_json_recovery(self) -> None:
        for bad in ("{not valid", "", "null", '{"not": "a list"}'):
            self.history_path.write_text(bad, encoding="utf-8")
            self.assertEqual(signal_tracker.load_signals(self.history_path), [])
            empty_stats = signal_tracker.evaluate_history(lambda c: [], history_path=self.history_path)
            self.assertEqual(empty_stats["total_records"], 0)
            self.assertEqual(empty_stats["evaluated_count"], 0)

        signal_tracker.record_recommendations(
            "2026-11-20",
            [{"code": "300750", "name": "宁德时代", "price": 200.0, "score": 70.0, "entry_confirmed": True}],
            self.history_path,
            captured_at="2026-11-20T14:57:00+08:00",
        )

        def failing_kline(code: str) -> list[dict]:
            raise RuntimeError("network timeout")

        stats = signal_tracker.evaluate_history(failing_kline, history_path=self.history_path)
        self.assertEqual(stats["total_records"], 1)
        self.assertEqual(stats["evaluated_count"], 0)
        self.assertEqual(stats["recent_records"][0]["status"], "pending")

        leftovers = list(Path(self._tmpdir.name).glob(".tmp_signal_history_*"))
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
