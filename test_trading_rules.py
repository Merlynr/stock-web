import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import backend
import corporate_actions
import dataset_builder
import positions_manager as positions
import recommender
import signal_tracker
import strategy_backtest


class PositionRiskTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "positions.json")
        self.event = {"record_date": "2026-12-11", "ex_date": "2026-12-14",
                      "cash_per_share": 0.201, "share_change": False}
        self.dividends = {"601939": {"status": "ready", "events": [self.event]}}

    def record(self, code="601939", day="2026-12-11", cost=12.44, stop=11.95):
        positions.upsert_position(dict(code=code, buy_date=day, buy_price=cost, stop_loss=stop, shares=100),
                                  self.path, fill_date=day)

    def check(self, code, price, day="2026-12-14", **options):
        quote = {"price": price, "high": max(price, 11.76) if code == "601939" else 14.63, "quote_day": day}
        return positions.evaluate_positions({code: quote}, {}, day, self.path, change_state={}, **options)

    def test_ccb_dividend_stop_and_persistent_reset(self):
        self.record()
        with patch.object(positions.time, "time", return_value=1000):
            rows, alerts = self.check("601939", 11.80, dividends=self.dividends)
            self.assertEqual(alerts, [])  # Between the old and effective stop.
            self.assertEqual(rows[0]["adjusted_levels"]["stop_loss"], 11.749)
            rows, alerts = self.check("601939", 11.62, dividends=self.dividends)
        self.assertEqual(rows[0]["dividend_cash"], 20.1)
        self.assertEqual(rows[0]["pnl_pct"], -4.98)
        self.assertEqual([a["kind"] for a in alerts], ["pos_sl"])
        with patch.object(positions.time, "time", return_value=2200):
            self.assertEqual(self.check("601939", 11.62, dividends=self.dividends)[1], [])
            self.check("601939", 11.80, dividends=self.dividends)
            self.assertEqual([a["kind"] for a in self.check("601939", 11.62, dividends=self.dividends)[1]], ["pos_sl"])

    def test_add_on_ex_date_only_credits_record_date_lot(self):
        self.record()
        positions.upsert_position(dict(code="601939", buy_date="2026-12-11", buy_price=12.44,
                                      stop_loss=11.95, shares=200, fill_price=11.62),
                                  self.path, fill_date="2026-12-14")
        rows, alerts = self.check("601939", 11.62, dividends=self.dividends)
        self.assertEqual((rows[0]["sellable_shares"], rows[0]["locked_shares"]), (100, 100))
        self.assertEqual(rows[0]["dividend_cash"], 20.1)
        self.assertEqual(rows[0]["buy_price"], 12.03)
        self.assertEqual(alerts[0]["sellable_shares"], 100)

    def test_same_day_stop_marks_lock_then_notifies_on_next_session(self):
        self.record("000066", "2026-12-14", 14.0, 13.44)
        rows, alerts = self.check("000066", 13.42)
        self.assertEqual(rows[0]["peak_price"], 14.0)  # The intraday 14.63 may precede entry.
        self.assertEqual(rows[0]["next_sell_date"], "2026-12-15")
        self.assertEqual(alerts[0]["direction"], "T+1 风险提示")
        self.assertEqual(alerts[0]["sellable_shares"], 0)
        _, alerts = self.check("000066", 13.42, "2026-12-15")
        self.assertEqual(alerts[0]["sellable_shares"], 100)

    def test_missing_dividend_feed_surfaces_uncertainty_without_stop(self):
        self.record()
        rows, alerts = self.check("601939", 11.80, dividends={"601939": {"status": "unavailable", "events": []}})
        self.assertEqual(rows[0]["corporate_action_status"], "unavailable")
        self.assertEqual(alerts, [])

    def test_exchange_closures_do_not_accrue_holding_days(self):
        holiday = lambda day: day.date().isoformat() in {"2026-10-01", "2026-10-02"}
        self.assertEqual(positions.count_trading_days_held("2026-09-30", "2026-10-05", holiday), 1)
        self.assertEqual(positions.next_trading_date("2026-09-30", holiday), "2026-10-05")

    def test_distribution_provider_distinguishes_empty_from_failed(self):
        reader = lambda *args, **kwargs: {"code": 9201, "message": "返回数据为空"}
        self.assertEqual(corporate_actions.fetch_distributions("000066", reader, "2026-12-01"), [])
        with self.assertRaises(ValueError):
            corporate_actions.fetch_distributions("000066", lambda *a, **k: {"success": False}, "2026-12-01")


class EntryAndReplayTests(unittest.TestCase):
    def plan(self, quote, ma=None, **context):
        return recommender.build_trade_plan(
            quote["price"], quote["pct"], "repair", 76, False, 0, 0, {},
            {"indicators": {"ma5": ma or quote["price"] + 0.01}}, quote=quote, **context,
        )

    def test_repair_requires_valid_area_recovery_and_live_data(self):
        stock = dict(code="000066", price=13.66, pct=-3.80, prev_close=14.20, high=14.63, low=13.65)
        self.assertEqual(recommender._detect_intraday_signal(stock)["kind"], "pullback")
        self.assertFalse(self.plan(stock)["can_buy"])
        rising = dict(code="000066", price=14, pct=1, prev_close=13.86, high=14.02, low=13.85)
        good = self.plan(rising)
        self.assertTrue(good["can_buy"])
        self.assertLess(good["stop_loss"], good["buy_zone"][0])
        for blocked in (self.plan(rising, data_issue="板块数据过期"), self.plan(rising, market_weak=True),
                        self.plan(rising, ma=13), self.plan(dict(rising, low=13.99))):
            self.assertFalse(blocked["can_buy"])
            item = {"quote": rising, "score": 76, "trade_plan": blocked}
            result = dataset_builder.build_three_stage_plan(item, {"phase": "repair"})
            self.assertNotEqual(result["pre_buy"]["gate_status"], "准入关注")
            self.assertEqual(result["in_buy"]["position_pct"], 0)

    def test_watchlist_cannot_buy_below_stop_and_rearms_after_recovery(self):
        target = {"buy_high": 100, "stop_loss": 95}
        with patch.object(backend, "_ALERT_COOLDOWN", {}):
            quote = {"code": "000001", "price": 90, "low": 89, "pct": -1, "prev_close": 91}
            signals = backend._check_price_target_alerts(quote, target, ["自选"])
            self.assertEqual([s["kind"] for s in signals], ["price_sl"])
            self.assertEqual(backend._check_price_target_alerts(quote, target, ["自选"]), [])
            backend._check_price_target_alerts({**quote, "price": 102}, target, ["自选"])
            self.assertEqual(backend._check_price_target_alerts(quote, target, ["自选"])[0]["kind"], "price_sl")

    def test_daily_archive_never_generates_historical_recommendations(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            recommender, "_RECS_SNAPSHOT_PATH", Path(tmp) / "recommendation_snapshot.json",
        ), patch.object(recommender.threading, "Thread") as worker:
            old = "2026-12-11"
            self.assertEqual(recommender.request_recommendations(old)["status"], "unavailable")
            stamp = datetime.fromisoformat(old + "T14:30:00+08:00").timestamp()
            recommender._save_snapshot(recommender._archive_dir() / (old + ".json"),
                                       {"list": [{"trade_plan": {"can_buy": True}}], "date": old, "generated_ts": stamp})
            data = recommender.request_recommendations(old, force=True)
            self.assertTrue(data["historical"])
            self.assertFalse(data["list"][0]["trade_plan"]["can_buy"])
            worker.assert_not_called()

    def test_next_open_outside_range_is_not_an_executed_signal(self):
        rec = dict(date="2026-12-11", code="000066", captured_at="2026-12-11T14:30:00+08:00",
                   entry_confirmed=True, buy_zone=[13.5, 14.0], stop_loss=13.44, take_profit=14.84)
        bars = [dict(date="2026-12-11", close=14.2),
                dict(date="2026-12-14", open=14.56, low=13.65, high=14.63, close=13.66)]
        result = signal_tracker._evaluate_single_signal(rec, bars)
        self.assertEqual(result["status"], "unfilled")
        self.assertIsNone(result["ret_1d"])

    def test_one_price_limits_are_not_marked_filled(self):
        locked = {"open": 9, "low": 9, "high": 9, "volume": 1000}
        self.assertTrue(strategy_backtest.blocked_fill(locked, 10, "000066", buy=False))
        self.assertFalse(strategy_backtest.blocked_fill(locked, 10, "300001", buy=False))

    def test_locked_stop_stays_pending_until_an_executable_price(self):
        rec = dict(date="2026-12-10", code="000066", captured_at="2026-12-10T14:30:00+08:00",
                   entry_confirmed=True, buy_zone=[9.6, 10.3], stop_loss=9.5, take_profit=11)
        bars = [dict(date="2026-12-10", close=10),
                dict(date="2026-12-11", open=10, low=9.8, high=10.2, close=10, volume=1000),
                dict(date="2026-12-14", open=9, low=9, high=9, close=9, volume=1000),
                dict(date="2026-12-15", open=9.6, low=9.5, high=9.8, close=9.7, volume=1000)]
        result = signal_tracker._evaluate_single_signal(rec, bars)
        self.assertEqual(result["hit"], "sl")
        self.assertEqual(result["exit_date"], "2026-12-15")
        self.assertEqual(result["exit_price"], 9.6)

    def test_stale_snapshot_preserves_reference_but_disables_entry(self):
        plan = {"can_buy": True, "buy_status": "低吸条件满足", "buy_zone": [10, 11]}
        initial = {"list": [{"trade_plan": plan}]}
        view = recommender._observation_snapshot(initial, "报价过期")
        self.assertTrue(initial["list"][0]["trade_plan"]["can_buy"])
        self.assertFalse(view["list"][0]["trade_plan"]["can_buy"])
        self.assertEqual(view["list"][0]["trade_plan"]["buy_zone"], [10, 11])

    def test_signal_archive_preserves_first_confirmed_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signals.json"
            day = "2026-12-11"
            for minute, confirmed in ((0, False), (1, True), (2, True)):
                signal_tracker.record_recommendations(day, [{"code": "601939", "price": 11.8 + minute / 10,
                                                              "entry_confirmed": confirmed}], path,
                                                      captured_at=f"{day}T14:0{minute}:00+08:00")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([r["captured_at"] for r in data], [f"{day}T14:01:00+08:00"])
