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
            self.assertEqual(list(Path(tmp).iterdir()), [path])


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
                    self.assertEqual(app.menu.index("end"), 13)
                    app.close("settings")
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
                self.assertIsNotNone(app.settings)
                app.close("settings")
                app.receive("state", {}, "需要授权，右键打开连接设置")
                self.assertIsNone(app.settings)

                app.cfg["sound"] = False
                app.error = ""
                app.trading = True
                for kind, action in (("dataset_admitted", "flag"), ("pos_tp1", "coins"), ("pos_sl", "")):
                    app.ingest([{"kind": kind, "event_ts": time.time()}])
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
