"""Offline V1.3 checks. No live market, credentials or user database."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import backend
import market_assistant as ma
from desktop_widget import pet_data


class AssistantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(ma, "DB", Path(tmp.name) / "reports.sqlite3")
        db.start()
        self.addCleanup(db.stop)
        self.now = datetime(2026, 12, 14, 15, 10, tzinfo=ma.CST)
        self.day = "2026-12-14"
        self.prev = "2026-12-11"
        self.p = dict(
            code="600001",
            name="测试持仓",
            shares=100,
            buy_price=10,
            buy_date=self.day,
            stop_loss=9,
            tp1=11,
            tp2=12,
        )
        self.position_path = str(Path(tmp.name) / "positions.json")
        self.p = backend.positions_manager.upsert_position(self.p, self.position_path, fill_date=self.day)[0]
        self.q = dict(price=11, prev_close=9, quote_day=self.day, quote_time="1501")
        self.index = [dict(self.q, code="000001", pct=1.5)]

    def test_exchange_clock(self):
        no = lambda _: False
        self.assertIsNone(ma.due(self.now.replace(hour=8, minute=29), no))
        self.assertEqual(
            ma.due(self.now.replace(hour=8, minute=30).astimezone(timezone.utc), no), "brief_open"
        )
        self.assertIsNone(ma.due(self.now.replace(hour=9, minute=30), no))
        self.assertIsNone(ma.due(self.now.replace(minute=4), no))
        self.assertEqual(ma.due(self.now.replace(minute=5), no), "brief_close")
        self.assertIsNone(ma.due(self.now - timedelta(days=1), no))
        self.assertIsNone(ma.due(self.now, lambda _: True))
        self.assertEqual(ma.previous_day(self.now, lambda d: d.day == 11), "2026-12-10")

    def test_once_and_missing_snapshot(self):
        now = self.now.replace(hour=9)
        for _ in range(2):
            ma.publish(now, "brief_open", self.prev, [self.p], [dict(code="600002", buy_high=12)], {}, [])
        reports = ma.reports(now)
        self.assertEqual(len(reports), 1)
        self.assertIn("缺少上日快照", reports[0]["detail"])
        self.assertIn("上限 12", reports[0]["detail"])

    def test_close_new_purchase_and_fee(self):
        ma.trade(None, self.p, dict(fee=3), self.now)
        ma.trade(self.p, dict(self.p, tp1=12), dict(fee=3), self.now)
        ma.record_alerts([dict(kind="pos_near_tp1", code="600001", event_ts=123)], self.now)
        ma.publish(self.now, "brief_close", self.prev, [self.p], [], {"600001": self.q}, self.index)
        report = ma.reports(self.now)[0]
        self.assertEqual(report["metrics"], dict(amount=97, pct=9.7, benchmark=1.5, estimated=False))
        self.assertIn("+8.20 个百分点", report["detail"])
        self.assertIn("其中预警 1 条", report["detail"])
        self.assertIn("下个交易日", report["detail"])

    def test_full_close_and_revision(self):
        with ma.journal() as con:
            ma.put(con, self.prev, "snapshot", "close", {"600001": dict(shares=100, close=10)})
        ma.publish(self.now, "brief_close", self.prev, [self.p], [], {"600001": self.q}, [])
        late = self.now + timedelta(minutes=10)
        ma.trade(self.p, None, dict(sell_price=9.8, fee=5), late)
        ma.publish(late, "brief_close", self.prev, [], [], {}, [])
        self.assertEqual(len(ma.reports(late)), 1)
        self.assertEqual(ma.reports(late)[0]["metrics"]["amount"], -25)

    def test_partial_and_missing_fills(self):
        start = {"A": dict(close=10, shares=200)}
        end = {"A": dict(close=11, shares=100)}
        partial = dict(code="A", qty=-100, price=12, fee=2)
        self.assertEqual(ma.performance(end, start, [partial]), (298, 14.9, []))
        self.assertIsNone(ma.performance(end, start, [])[0])
        self.assertIsNone(ma.performance(end, start, [dict(partial, price=None)])[0])
        self.assertTrue(ma.performance(end, start, [dict(partial, fee=None)])[2])
        self.assertIsNone(ma.performance({}, {}, [partial])[0])
        self.assertEqual(ma.performance({}, {}, [dict(partial, qty=100, price=10), partial])[0], 196)

    def test_missing_and_stale_data(self):
        ma.publish(
            self.now,
            "brief_close",
            self.prev,
            [self.p],
            [],
            {"600001": dict(self.q, quote_time="1459")},
            [dict(self.index[0], quote_day=self.prev)],
        )
        metrics = ma.reports(self.now)[0]["metrics"]
        self.assertIsNone(metrics["amount"])
        self.assertIsNone(metrics["benchmark"])
        for invalid in ("nan", -1, "abc", "inf"):
            with self.assertRaises(ValueError):
                ma.optional_number(invalid, True)

    def test_warn_before_hit_only_once(self):
        def warn(px, day=self.day):
            return [
                a["kind"]
                for a in ma.warnings(
                    [self.p],
                    {"600001": dict(self.q, price=px, quote_day=day)},
                    {"600001": "软件"},
                    {"软件": -2},
                    self.now,
                )
            ]

        self.assertFalse(warn(9.01, self.prev))
        self.assertEqual(warn(9.09), ["pos_near_stop_loss", "pos_sector_weak"])
        self.assertEqual(warn(9.03), [])
        self.assertEqual(warn(10.95), ["pos_near_tp1"])
        self.assertFalse(warn(12))
        self.assertFalse(warn(11.95))

    def test_server_cycle_dedup_and_client_merge(self):
        with (
            patch.object(backend, "is_cn_market_holiday", return_value=False),
            patch.object(backend.positions_manager, "load_positions", return_value=[self.p]),
            patch.object(backend.positions_manager, "save_positions"),
            patch.object(backend, "get_position_distributions", return_value={}),
            patch.object(backend, "load_watchlist", return_value=[]),
            patch.object(backend, "fetch_indices", return_value=self.index) as indices,
            patch.object(backend, "fetch_batch_quotes", return_value={"600001": self.q}),
        ):
            backend._daily_cycle(self.now)
            backend._daily_cycle(self.now)
            indices.assert_called_once()
        report = ma.reports(self.now)[0]
        store = pet_data.Store.__new__(pet_data.Store)
        store.rows = []
        ts = self.now.timestamp()
        self.assertEqual(len(store.merge([report], ts)), 1)
        store.mark_normal()
        self.assertFalse(store.merge([dict(report, event_ts=ts + 60, detail="更新")], ts + 70))
        self.assertEqual(store.rows[0]["detail"], "更新")
        self.assertTrue(store.rows[0]["read"])
        store.rows = []
        self.assertFalse(store.merge([report], ts + 7200))
        self.assertEqual(len(store.rows), 1)
        self.assertEqual(pet_data.category(report), "简报")
        self.assertFalse(pet_data.urgent(dict(kind="pos_near_stop_loss")))

    def test_delayed_close(self):
        with (
            patch.object(backend, "is_cn_market_holiday", return_value=False),
            patch.object(backend.positions_manager, "load_positions", return_value=[self.p]),
            patch.object(backend.positions_manager, "save_positions"),
            patch.object(backend, "get_position_distributions", return_value={}),
            patch.object(backend, "load_watchlist", return_value=[]),
            patch.object(backend, "fetch_indices", return_value=self.index),
            patch.object(backend, "fetch_batch_quotes", return_value={}),
        ):
            backend._daily_cycle(self.now)
            self.assertFalse(ma.reports(self.now))
            backend._daily_cycle(self.now.replace(minute=15))
            self.assertIsNone(ma.reports(self.now)[0]["metrics"]["amount"])

    def test_stamp(self):
        self.assertEqual(
            backend._quote_stamp("20261214150038"), dict(quote_day=self.day, quote_time="1500", quote_second="38")
        )
        self.assertFalse(backend._quote_stamp(""))
