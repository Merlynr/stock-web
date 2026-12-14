import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import backend
import market_assistant
import market_quotes
import notification_outbox as outbox
import positions_manager as pm


class HoldingQuoteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = str(Path(tmp.name) / "positions.json")
        self.day = "2026-12-14"
        self.code = "601939"
        pm.upsert_position(dict(code=self.code, buy_date="2026-12-11", buy_price=12.44,
                                shares=100, stop_loss=11.95), self.file, fill_date="2026-12-11")
        self.events = {self.code: {"status": "ready", "events": [dict(
            record_date="2026-12-11", ex_date=self.day, cash_per_share=0.201, share_change=False,
        )]}}

    def evaluate(self, now, quote, *, live=True, alerts=True):
        at = datetime.fromisoformat(f"{self.day}T{now}+08:00")
        inputs = {self.code: quote} if quote else {}
        rows, notices = pm.evaluate_positions(inputs, {}, self.day, self.file, change_state={},
                                              dividends=self.events, alerts_enabled=alerts,
                                              quote_now=at, market_live=live)
        return rows[0], [notice["kind"] for notice in notices]

    def quote(self, price, minute, second="00", **fields):
        return dict(name="XD建设银", price=price, high=11.76, quote_day=self.day,
                    quote_time=minute, quote_second=second) | fields

    def test_outage_preserves_last_good_price_peak_and_active_stop(self):
        row, kinds = self.evaluate("10:00:10", self.quote(11.62, "1000", "05"))
        self.assertEqual(kinds, ["pos_sl"])
        self.assertEqual(row["adjusted_levels"]["stop_loss"], 11.749)
        saved_peak = pm.load_positions(self.file)[0]["peak_price"]

        stale, kinds = self.evaluate("10:05:00", self.quote(12, "1001", high=100))
        self.assertEqual(kinds, [])
        self.assertEqual(stale["quote_status"], "stale")
        self.assertEqual(stale["current_price"], 11.62)
        self.assertEqual(stale["quote_second"], "05")
        self.assertEqual(stale["last_confirmed_risk"], ["持仓触及硬止损"])
        self.assertEqual(pm.load_positions(self.file)[0]["peak_price"], saved_peak)
        missed, _ = self.evaluate("10:06:00", {})
        self.assertEqual((missed["quote_status"], missed["current_price"]), ("stale", 11.62))
        self.assertEqual(self.evaluate("10:07:05", self.quote(11.62, "1007"))[1], [])
        self.evaluate("10:08:05", self.quote(11.80, "1008"))
        self.assertEqual(self.evaluate("10:09:05", self.quote(11.62, "1009"))[1], ["pos_sl"])

    def test_missing_future_and_closed_quote_cannot_trigger_a_stop(self):
        for quote in ({}, self.quote(11.62, "1000", "31"), dict(price=11.62)):
            row, kinds = self.evaluate("10:00:30", quote)
            self.assertEqual((row["quote_status"], kinds), ("missing", []))
        row, kinds = self.evaluate("12:00:00", self.quote(11.62, "1130"), live=False)
        self.assertEqual((row["quote_status"], row["current_price"], kinds), ("closed", 11.62, []))
        latest, kinds = self.evaluate("13:01:02", self.quote(11.62, "1301", "01"), alerts=False)
        self.assertEqual((latest["risk_status"], kinds), (["持仓触及硬止损"], []))
        self.assertEqual(self.evaluate("13:01:03", self.quote(11.62, "1301", "02"))[1], ["pos_sl"])

    def test_live_cutoff_uses_seconds_and_shanghai_day(self):
        now = datetime.fromisoformat("2026-12-14T02:03:21+00:00")
        self.assertTrue(market_quotes.is_current(self.quote(11.62, "1000", "21"), now))
        self.assertFalse(market_quotes.is_current(self.quote(11.62, "1000", "20"), now))
        self.assertFalse(market_quotes.is_current(self.quote(11.62, "1003", "22"), now))
        self.assertFalse(market_quotes.is_current(self.quote(11.62, "1000", quote_day="2026-12-11"), now))


class OutboxTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        self.db = Path(tmp) / "assistant.sqlite3"
        stack.enter_context(patch.object(market_assistant, "DB", self.db))
        stack.enter_context(patch.multiple(backend, _NOTIFY_BUFFER={}, _NOTIFY_RESULTS={}, _MONITOR_ALERTS=[]))
        stack.enter_context(patch.object(pm, "load_positions", return_value=[{
            "code": "601939", "buy_price": 12.44, "stop_loss": 11.95, "tp1": 13.19,
        }]))
        self.cfg = dict(smtp_host="example.invalid", smtp_user="sender@example.invalid", smtp_pass="smtp-test-secret",
                        email_to="recipient@example.invalid", tg_bot_token="1234:telegram-test-secret", tg_chat_id="100")
        stack.enter_context(patch.object(backend, "load_notify_config", side_effect=lambda: self.cfg.copy()))
        self.email = stack.enter_context(patch.object(backend, "_send_email_sync", return_value=None))
        self.telegram = stack.enter_context(patch.object(backend, "_send_tg_sync", return_value=None))
        self.now = datetime.fromisoformat("2026-12-14T10:00:00+08:00").timestamp()

    def tick(self, advance=0):
        with patch.object(backend.time, "time", return_value=self.now + advance):
            backend._deliver_notifications_once()

    def alert(self):
        return dict(alert_id="ccb-stop-event", code="601939", name="建设银行", kind="pos_sl", price=11.62,
                    signal="持仓触及硬止损", detail="现价 11.62 触及止损线 11.749", event_ts=self.now,
                    adjusted_levels={"stop_loss": 11.749, "tp1": 12.989})

    def test_channels_retry_independently_and_confirmed_send_is_deduplicated(self):
        self.telegram.side_effect = ["provider unavailable", None]
        alert = self.alert()
        backend.dispatch_alert_notifications(alert)
        self.assertEqual(outbox.states([alert["alert_id"]])[alert["alert_id"]]["tg"]["status"], "pending")
        self.email.assert_not_called()
        self.tick()
        self.assertEqual(outbox.states([alert["alert_id"]])[alert["alert_id"]]["email"]["status"], "sent")
        retry = outbox.states([alert["alert_id"]])[alert["alert_id"]]["tg"]
        self.assertEqual(retry, {"status": "retrying", "attempts": 1, "next_attempt": self.now + 15})
        self.assertNotIn(b"test-secret", self.db.read_bytes())
        self.tick(14)
        self.telegram.assert_called_once()
        # A recreated process can claim the pending row without relying on an in-memory timer.
        with patch.multiple(backend, _NOTIFY_BUFFER={}, _NOTIFY_RESULTS={}):
            self.tick(15)
            backend.dispatch_alert_notifications(alert)
            self.tick(60)
        self.email.assert_called_once()
        self.assertEqual(self.telegram.call_count, 2)
        self.assertIn("硬止损 11.749", self.telegram.call_args.args[1])
        self.assertIn("2026-12-14 10:00:00", self.telegram.call_args.args[1])
        self.assertEqual(outbox.states([alert["alert_id"]])[alert["alert_id"]]["tg"]["status"], "sent")

    def test_destination_change_does_not_redirect_existing_alert(self):
        backend.dispatch_alert_notifications(self.alert())
        self.cfg["tg_chat_id"] = "200"
        self.tick()
        self.telegram.assert_not_called()
        self.email.assert_called_once()
        self.assertEqual(outbox.states(["ccb-stop-event"])["ccb-stop-event"]["tg"]["status"], "cancelled")

    def test_queue_write_failure_is_recovered(self):
        alert = self.alert()
        with patch.object(outbox, "enqueue", side_effect=sqlite3.OperationalError("busy")):
            with self.assertLogs("root", level="WARNING"):
                backend.dispatch_alert_notifications(alert)
        self.assertEqual(backend._monitor_alert_history([alert])[0]["delivery"]["tg"]["status"], "pending")
        self.tick()
        self.email.assert_called_once()
        self.telegram.assert_called_once()
        self.assertEqual(backend._NOTIFY_BUFFER, {})

    def test_leased_job_cannot_be_claimed_twice_and_expired_lease_can_recover(self):
        backend.dispatch_alert_notifications(self.alert())
        jobs = outbox.claim(self.now)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(outbox.claim(self.now + 100), [])
        reclaimed = outbox.claim(self.now + outbox.LEASE_SECONDS)
        self.assertEqual(len(reclaimed), 2)
        outbox.finish(jobs[0], "sent", self.now + outbox.LEASE_SECONDS)
        state = outbox.states(["ccb-stop-event"])["ccb-stop-event"]
        self.assertEqual(state[jobs[0]["channel"]]["status"], "sending")
