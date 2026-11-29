"""Unit tests for web/phase_tracker.py."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest

try:
    from web import phase_tracker
except ImportError:
    import phase_tracker


def _ice_stats() -> dict:
    return {
        "zt_count": 18,
        "first_board": 15,
        "ge2_count": 3,
        "max_height": 3,
        "broken_total": 12,
        "seal_rate": 60.0,
        "top_zt_industries": [{"name": "医药", "count": 4}],
    }


def _ignite_stats() -> dict:
    return {
        "zt_count": 65,
        "first_board": 45,
        "ge2_count": 20,
        "max_height": 5,
        "broken_total": 10,
        "seal_rate": 86.7,
        "top_zt_industries": [{"name": "算力", "count": 12}],
    }


def _climax_stats() -> dict:
    return {
        "zt_count": 280,
        "first_board": 220,
        "ge2_count": 60,
        "max_height": 9,
        "broken_total": 30,
        "seal_rate": 90.3,
        "top_zt_industries": [{"name": "机器人", "count": 30}],
    }


class TestPhaseTracker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.history_path = Path(self._tmpdir.name) / "market_phase_history.json"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_empty_and_single_day_history(self) -> None:
        self.assertEqual(phase_tracker.load_history(self.history_path), {})

        res = phase_tracker.update_and_classify("2026-03-02", _ice_stats(), self.history_path)
        self.assertEqual(res["phase"], "ice")
        self.assertEqual(res["raw_phase"], "ice")
        self.assertEqual(res["label"], "冰点")
        self.assertEqual(res["confirmed_days"], 1)
        self.assertEqual(len(res["recent_trend"]), 1)

        trend_item = res["recent_trend"][0]
        self.assertEqual(
            set(trend_item.keys()),
            {"date", "label", "phase", "zt_count", "ge2_count", "max_height", "seal_rate"},
        )
        self.assertEqual(trend_item["date"], "2026-03-02")
        self.assertTrue(self.history_path.exists())

    def test_two_day_debounce_prevents_single_day_flip(self) -> None:
        # Day 1 & Day 2: ice
        phase_tracker.update_and_classify("2026-03-02", _ice_stats(), self.history_path)
        res2 = phase_tracker.update_and_classify("2026-03-03", _ice_stats(), self.history_path)
        self.assertEqual(res2["phase"], "ice")
        self.assertEqual(res2["confirmed_days"], 2)

        # Day 3: strong ignite stats -> raw_phase flips to ignite, confirmed stays ice
        # EMA ge2 = 1/3 * 20 + 2/3 * 3 = 8.67 >= 8; EMA seal_rate = 1/3 * 86.7 + 2/3 * 60 = 68.9 >= 65
        res3 = phase_tracker.update_and_classify("2026-03-04", _ignite_stats(), self.history_path)
        self.assertEqual(res3["raw_phase"], "ignite")
        self.assertEqual(res3["phase"], "ice")
        self.assertEqual(res3["confirmed_days"], 3)

        # Day 4 reverts to ice -> pending resets, phase stays ice
        res4_revert = phase_tracker.update_and_classify("2026-03-05", _ice_stats(), self.history_path)
        self.assertEqual(res4_revert["phase"], "ice")
        self.assertEqual(res4_revert["confirmed_days"], 4)

    def test_two_day_debounce_confirms_on_second_consecutive_day(self) -> None:
        phase_tracker.update_and_classify("2026-03-02", _ice_stats(), self.history_path)
        phase_tracker.update_and_classify("2026-03-03", _ice_stats(), self.history_path)

        res3 = phase_tracker.update_and_classify("2026-03-04", _ignite_stats(), self.history_path)
        self.assertEqual(res3["raw_phase"], "ignite")
        self.assertEqual(res3["phase"], "ice")

        res4 = phase_tracker.update_and_classify("2026-03-05", _ignite_stats(), self.history_path)
        self.assertEqual(res4["raw_phase"], "ignite")
        self.assertEqual(res4["phase"], "ignite")
        self.assertEqual(res4["label"], "启动")
        self.assertEqual(res4["confirmed_days"], 2)

    def test_ema_smoothing_math_and_spike_dampening(self) -> None:
        records = [
            {"first_board": 12, "ge2_count": 3, "max_height": 3, "seal_rate": 60.0},
            {"first_board": 45, "ge2_count": 60, "max_height": 9, "seal_rate": 90.0},
        ]
        ema = phase_tracker._compute_ema_series(records)
        self.assertEqual(len(ema), 2)
        self.assertAlmostEqual(ema[0]["ge2_count"], 3.0)
        # 1/3 * 60 + 2/3 * 3 = 22.0 (dampened below climax threshold of 50)
        self.assertAlmostEqual(ema[1]["ge2_count"], 22.0)
        self.assertAlmostEqual(ema[1]["first_board"], 23.0)
        self.assertAlmostEqual(ema[1]["max_height"], 5.0)
        self.assertAlmostEqual(ema[1]["seal_rate"], 70.0)

        # Single spike from ice should not even trigger raw climax due to EMA
        phase_tracker.update_and_classify("2026-03-02", _ice_stats(), self.history_path)
        res = phase_tracker.update_and_classify("2026-03-03", _climax_stats(), self.history_path)
        self.assertNotEqual(res["raw_phase"], "climax")

    def test_out_of_order_inserts_dedup_and_60_day_cap(self) -> None:
        phase_tracker.update_and_classify("2026-03-05", _ice_stats(), self.history_path)
        phase_tracker.update_and_classify("20260301", _ice_stats(), self.history_path)
        phase_tracker.update_and_classify("2026-03-03", _ice_stats(), self.history_path)
        # Duplicate date update overwrites existing record
        updated = _ignite_stats()
        updated["zt_count"] = 77
        phase_tracker.update_and_classify("2026-03-03", updated, self.history_path)

        data = json.loads(self.history_path.read_text(encoding="utf-8"))
        self.assertEqual(list(data.keys()), ["2026-03-01", "2026-03-03", "2026-03-05"])
        self.assertEqual(data["2026-03-03"]["zt_count"], 77)

        # Exceed 60-day cap
        start = date(2026, 1, 1)
        for i in range(65):
            d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
            res = phase_tracker.update_and_classify(d, _ice_stats(), self.history_path)

        persisted = json.loads(self.history_path.read_text(encoding="utf-8"))
        self.assertEqual(len(persisted), 60)
        self.assertNotIn("2026-01-01", persisted)
        self.assertIn((start + timedelta(days=64)).strftime("%Y-%m-%d"), persisted)
        self.assertEqual(len(res["recent_trend"]), 10)

    def test_corrupted_json_recovery_and_no_temp_leftovers(self) -> None:
        for bad_content in ("{not valid json", "", "12345", "null", '["bad"]'):
            self.history_path.write_text(bad_content, encoding="utf-8")
            self.assertEqual(phase_tracker.load_history(self.history_path), {})

        self.history_path.write_text("{corrupted!!", encoding="utf-8")
        res = phase_tracker.update_and_classify("2026-03-10", _ignite_stats(), self.history_path)
        self.assertEqual(res["phase"], "ignite")

        reloaded = phase_tracker.load_history(self.history_path)
        self.assertEqual(list(reloaded.keys()), ["2026-03-10"])
        leftovers = list(Path(self._tmpdir.name).glob(".tmp_market_phase_*"))
        self.assertEqual(leftovers, [])

    def test_missing_zero_and_invalid_fields(self) -> None:
        # None stats -> all zeros -> ice
        res = phase_tracker.update_and_classify("2026-03-01", None, self.history_path)
        self.assertEqual(res["phase"], "ice")

        # Missing seal_rate auto-computed from zt_count & broken_total
        res2 = phase_tracker.update_and_classify(
            "2026-03-02",
            {"zt_count": 30, "broken_total": 10, "ge2_count": -5, "max_height": float("nan")},
            self.history_path,
        )
        history = phase_tracker.load_history(self.history_path)
        self.assertEqual(history["2026-03-02"]["seal_rate"], 75.0)
        self.assertEqual(history["2026-03-02"]["ge2_count"], 0)
        self.assertEqual(history["2026-03-02"]["max_height"], 0)
        self.assertIn(res2["phase"], phase_tracker.PHASE_META)

        with self.assertRaises(ValueError):
            phase_tracker.update_and_classify("", _ice_stats(), self.history_path)

    def test_all_six_raw_phases(self) -> None:
        self.assertEqual(phase_tracker.classify_raw_phase(220, 10, 5, 70.0), "climax")
        self.assertEqual(phase_tracker.classify_raw_phase(40, 20, 7, 75.0), "rally")
        self.assertEqual(phase_tracker.classify_raw_phase(10, 4, 3, 50.0), "ice")
        self.assertEqual(phase_tracker.classify_raw_phase(35, 10, 5, 68.0), "ignite")
        self.assertEqual(phase_tracker.classify_raw_phase(30, 8, 5, 50.0), "ebb")
        self.assertEqual(phase_tracker.classify_raw_phase(30, 15, 5, 60.0), "repair")

    def test_backfill_skips_existing_and_weekends_and_caps(self) -> None:
        # Pre-seed an existing trading day with custom zt_count=99
        seed = _ignite_stats()
        seed["zt_count"] = 99
        phase_tracker.update_and_classify("2026-11-26", seed, self.history_path)

        called_dates: list[str] = []

        def fake_fetch_pool(d_str: str) -> list[dict]:
            called_dates.append(d_str)
            dt = date.fromisoformat(d_str)
            if dt.weekday() >= 5:
                return []  # weekend -> empty pool
            if d_str == "2026-11-25":
                raise RuntimeError("transient network error")
            return [{"lbc": 1, "zbc": 0, "hybk": "算力"}] * 20

        def fake_classify(pool: list[dict], indices: list[dict]) -> dict:
            return _ignite_stats()

        result = phase_tracker.backfill_recent_history(
            fake_fetch_pool,
            fake_classify,
            target_days=15,
            history_path=self.history_path,
            end_date="2026-11-27",
            max_calendar_days=30,
        )

        # Should skip 2026-11-26 (already in history) and preserve its zt_count=99
        self.assertNotIn("2026-11-26", called_dates)
        self.assertEqual(result["2026-11-26"]["zt_count"], 99)

        # Weekends and error date 2026-11-25 should not be added
        self.assertNotIn("2026-11-25", result)
        for d_str in result:
            self.assertLess(date.fromisoformat(d_str).weekday(), 5)

        # Capped at target_days=15
        self.assertEqual(len(result), 15)

        # Subsequent update_and_classify immediately yields full 10-day recent_trend
        classified = phase_tracker.update_and_classify("2026-11-27", _ignite_stats(), self.history_path)
        self.assertEqual(len(classified["recent_trend"]), 10)

        # Calling backfill again when already >= target_days does not fetch anything
        called_dates.clear()
        phase_tracker.backfill_recent_history(
            fake_fetch_pool,
            fake_classify,
            target_days=15,
            history_path=self.history_path,
            end_date="2026-11-27",
        )
        self.assertEqual(called_dates, [])

    def test_backfill_caps_at_calendar_window(self) -> None:
        def always_empty(d_str: str) -> list[dict]:
            return []

        res = phase_tracker.backfill_recent_history(
            always_empty,
            lambda pool, indices: _ice_stats(),
            target_days=15,
            history_path=self.history_path,
            end_date="2026-11-27",
            max_calendar_days=10,
        )
        self.assertEqual(res, {})


if __name__ == "__main__":
    unittest.main()
