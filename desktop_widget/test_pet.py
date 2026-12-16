"""Offline tests for Xiaoman. No production services are contacted."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from desktop_widget import pet_data as pd


class PetTests(unittest.TestCase):
    def test_confirm_and_expire(self):
        store = pd.Store.__new__(pd.Store)
        store.rows = []
        alerts = [{"kind": "pos_tp1"}, {"kind": "pos_sl"}, {"kind": "dataset_admitted"}]
        self.assertEqual(len(store.merge(alerts, 100)), 3)
        self.assertFalse(store.merge(alerts, 101))
        store.mark_normal()
        self.assertEqual([a["kind"] for a in store.pending()], ["pos_sl", "pos_tp1"])
        store.merge([], 101 + 86400 * 30)
        self.assertFalse(store.rows)

    def test_independent_samples(self):
        m = pd.Mood()

        def scan(n, p):
            return m.update(
                n,
                [dict(code="1", shares=100, buy_price=100, current_price=p)],
                [dict(price=10, pct=-3)],
                [dict(code="000001", pct=-2)],
            )

        self.assertEqual(scan(1, 100), "idle")
        self.assertEqual(scan(1, 100), "idle")
        self.assertEqual(scan(2, 100), "watch")
        self.assertEqual(scan(3, 99), "watch")
        self.assertEqual(scan(4, 99), "eat")
        self.assertEqual(scan(5, 102), "eat")
        self.assertEqual(scan(6, 102), "jump")

    def test_no_partial_portfolio(self):
        self.assertIsNone(pd.portfolio([dict(current_price=0)]))
        self.assertIsNone(pd.portfolio([]))

    def test_token_restrictions(self):
        with self.assertRaises(ValueError):
            pd.fetch("http://127.0.0.1", ["id", "secret"], "/")
        with self.assertRaises(ValueError):
            pd.address("https://user:pass@host")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_vault(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Xiaoman.json"
            s = pd.Store(path)
            s.auth = ["id", "test-secret"]
            s.merge([dict(kind="pos_sl", detail="test-detail", event_ts=time.time())])
            s.save()
            raw = path.read_text(encoding="utf8")
            self.assertNotIn("test-secret", raw)
            self.assertNotIn("test-detail", raw)
            self.assertEqual(pd.Store(path).pending()[0]["detail"], "test-detail")
            path.write_text(json.dumps(dict(json.loads(raw), server="https://example.org")))
            self.assertEqual(pd.Store(path).auth, ["", ""])
            self.assertEqual(set(Path(tmp).iterdir()), {path, path.with_suffix(".json.bak")})


@unittest.skipUnless(os.name == "nt", "Windows Tk menu")
class MenuTests(unittest.TestCase):
    def test_delayed_menu_selection(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch

        with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
            import client

        root = client.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch.object(client.Client, "launch"):
            app = client.Client(root, client.Store(Path(tmp) / "Xiaoman.json"))
            with patch.object(client.tk.Menu, "tk_popup") as popup:
                for _ in range(2):
                    app.popup(SimpleNamespace(x_root=1, y_root=1))
                    # Windows delivers the selected command after tk_popup returns.
                    app.menu.invoke("连接设置")
                    self.assertIsNotNone(app.settings)
                    self.assertEqual(app.menu.index("end"), 18)
                    app.close("settings")
                app.menu.invoke("持仓交易 (建仓/买卖)")
                self.assertIsNotNone(app.trade)
                app.close("trade")
                app.store.hub_token = "tok"
                app.open_center()
                app.receive("state", {
                    "trading_session": True,
                    "market_status": "盘中",
                    "last_scan": "14:30:00",
                    "alerts": [],
                    "reports": [],
                    "positions": [{"entity_id": "601939", "detail": {"code": "601939", "name": "建设银行", "shares": 800, "buy_price": 12.44, "current_price": 11.52, "day_pct": 0.17, "pnl_pct": -7.43, "quote_status": "live", "corporate_action_status": "ready"}}],
                    "reviews": [{"code": "000066", "name": "中国长城", "shares": 700, "buy_price": 13.0, "sell_price": 14.0, "pnl_amount": 700.0, "pnl_pct": 7.69, "closed_at": "2026-12-16 14:20"}],
                    "trades": [{"code": "601939", "name": "建设银行", "qty": 200, "price": 11.52, "time": "2026-12-16T15:00:00+08:00"}],
                }, "")
                self.assertIn("账户盈亏", app.info.cget("text"))
                app.change_page("成交记录")
                self.assertEqual(len(app.display), 2)
                self.assertEqual(app.display[0]["_record_kind"], "trade")
                app.close("center")
                self.assertEqual(popup.call_count, 2)
                app.menu.invoke("开启自由活动")
                self.assertTrue(client.Store(app.store.path).cfg["roaming"])
                app.toggle_roaming()
                self.assertFalse(client.Store(app.store.path).cfg["roaming"])
                self.assertEqual(app.scale.get(), 2)
                for scale in (1, 3, 2):
                    app.size_menu.invoke(scale - 1)
                    self.assertEqual(client.Store(app.store.path).cfg["pet_scale"], scale)
                    self.assertEqual(int(app.canvas["height"]), client.OVERLAY_H * scale)
                app.receive("state", {}, "需要授权，右键打开连接设置")
                self.assertIsNone(app.settings)
                app.receive("state", {}, "需要授权，右键打开连接设置")
                self.assertIsNone(app.settings)

                app.busy.add("state")
                app.request_started = {"state": time.monotonic() - 46}
                generation = app.generation
                app.pump()
                self.assertEqual(app.generation, generation + 1)
                self.assertNotIn("state", app.busy)
                app.cfg.update(sound=False, fullscreen=False)
                app.error = ""
                app.trading = True
                for kind, action in (("dataset_admitted", "flag"), ("pos_tp1", "coins"), ("pos_sl", "")):
                    app.ingest([{"kind": kind, "event_ts": time.time() - 1}])
                    self.assertEqual(app.activity.action, action)
                self.assertEqual(app.mode, "bell")
                self.assertEqual(app.target["kind"], "pos_sl")
                for scale in (1, 2, 3):
                    app.size_menu.invoke(scale - 1)
                    tip, badge = app.canvas.bbox("tip"), app.canvas.bbox("badge")
                    width = client.OVERLAY_W * scale
                    self.assertTrue(tip[2] <= width and badge[2] <= width)
                    self.assertEqual(int(app.canvas["width"]), width)
                    for item in (app.header, app.message, app.number):
                        self.assertIn(f"-{8 * scale}", app.canvas.itemcget(item, "font"))
                    self.assertEqual(app.target["kind"], "pos_sl")
                    self.assertLessEqual(app.canvas.bbox(app.header)[3], app.canvas.bbox(app.message)[1])
                    self.assertLessEqual(tip[3], badge[1])

                app.hide_tip()
                with patch.object(app, "hit", return_value="pet"), patch.object(app, "open_center") as center:
                    event = SimpleNamespace(x_root=50, y_root=50)
                    app.press(event)
                    app.release(event)
                    self.assertIsNotNone(app.click)
                    app.double(event)
                    self.assertIsNone(app.click)
                    center.assert_not_called()
                    app.release(event)
                    center.assert_not_called()
                    self.assertEqual(app.activity.action, "heart")
                    self.assertEqual(app.life.row["pets"], 1)


class QuietBehaviorTests(unittest.TestCase):
    def test_replayed_events_stay_silent_and_regular_alerts_are_opt_in(self):
        from desktop_widget.pet_data import live_alerts, notification_candidates

        recent = [{"kind": "dataset_admitted", "received": 99}, {"kind": "pos_sl", "received": 98}]
        self.assertEqual(live_alerts(recent, 100, recovering=True), [])
        self.assertEqual(live_alerts(recent + [{"kind": "pos_sl", "received": 120}], 100), recent)
        self.assertEqual(live_alerts([{"kind": "pos_sl", "received": 102}], 100)[0]["kind"], "pos_sl")
        self.assertEqual(notification_candidates(recent, ordinary=True), [recent[1]])
        self.assertEqual(notification_candidates(recent[:1], entries=False), [])
        self.assertEqual(notification_candidates(recent[:1], ordinary=True), recent[:1])

    def test_stale_prices_do_not_drive_portfolio_and_dividends_count(self):
        from desktop_widget.pet_data import portfolio

        row = {"shares": 100, "buy_price": 12.44, "current_price": 11.62, "dividend_cash": 20.1}
        self.assertIsNone(portfolio([{**row, "quote_status": "stale"}]))
        self.assertAlmostEqual(portfolio([{**row, "quote_status": "live"}])[0], -61.9)
