"""Offline regression cases for the Windows portable release."""

import hashlib
import json
import os
import socket
import ssl
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import market_assistant as ma
from desktop_widget import pet_data as pd
from desktop_widget.life import Life, outfit


class Replay(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.enterContext(patch.object(ma, "DB", Path(d.name) / "test.sqlite3"))
        self.now = datetime.now(ma.CST)

    def test_reopen_and_replay(self):
        start = ma.replay("", self.now)["cursor"]
        alerts = [dict(kind="pos_sl", code="600001", event_ts=time.time() + n) for n in range(230)]
        ma.record_alerts(alerts, self.now)
        ma.record_alerts(alerts[:10], self.now)
        page = ma.replay(start, self.now)
        self.assertEqual(len(page["items"]), 100)
        self.assertTrue(page["more"])
        self.assertFalse(page["gap"])
        self.assertEqual(page, ma.replay(start, self.now))
        self.assertEqual(
            len(ma.replay(ma.replay(page["cursor"], self.now)["cursor"], self.now)["items"]), 30
        )
        expired = ma.replay(start, self.now + timedelta(days=32))
        self.assertTrue(expired["gap"])
        self.assertFalse(expired["items"])
        ma.DB.unlink()
        self.assertTrue(ma.replay(start, self.now)["gap"])

    def test_read_state(self):
        a = dict(kind="pos_sl", code="600001", event_ts=time.time())
        ma.record_alerts([a], self.now)
        page = ma.replay("", self.now)
        store = pd.Store.__new__(pd.Store)
        store.rows = []
        self.assertEqual(len(store.merge([a] + page["items"])), 1)
        store.rows[0]["read"] = True
        self.assertFalse(store.merge(page["items"]))
        self.assertFalse(store.pending())

    def test_diary(self):
        data = {}
        life = Life(data)
        today = date.today()
        for i in range(10):
            life.visit(today + timedelta(days=i))
            for _ in range(2):
                life.record("review")
                life.record("plan")
                life.record("minute")
                life.record("pet")
        self.assertEqual(data["visits"], 10)
        self.assertEqual(data["review"], 10)
        self.assertIn("青年牛", life.describe("idle")[0])
        self.assertIn("七日复盘", life.describe("idle")[1])
        self.assertIn("摸头 2 次", life.diary({}, {}))
        self.assertEqual(outfit("自动", date(2027, 5, 20)), "生日帽")
        self.assertEqual(outfit("原装", date(2027, 5, 20)), "原装")

    def test_tuning(self):
        mood = pd.Mood(dict(pd.DEFAULT, confirmations=1, watch_drop=3))
        self.assertEqual(mood.update("a", [], [dict(price=10, pct=-2)], []), "idle")
        self.assertEqual(mood.update("a", [], [dict(price=10, pct=-4)], []), "idle")
        self.assertEqual(mood.update("b", [], [dict(price=10, pct=-4)], []), "watch")
        self.assertEqual([pd.retry_delay(i, 30) for i in (1, 3, 8)], [60, 240, 900])
        for e, hint in [
            (TimeoutError(), "超时"),
            (ssl.SSLCertVerificationError(), "证书"),
            (socket.gaierror(), "DNS"),
        ]:
            self.assertIn(hint, pd.diagnose(e))
        for code, hint in [(302, "跳转"), (401, "401"), (403, "403"), (500, "500")]:
            with patch.object(pd.request, "build_opener") as opener:
                opener.return_value.open.side_effect = pd.error.HTTPError(
                    "https://example.org", code, "secret", {}, None
                )
                with self.assertRaisesRegex(ValueError, hint) as cm:
                    pd.fetch("https://example.org", ["", ""], "/")
                self.assertNotIn("secret", str(cm.exception))


@unittest.skipUnless(os.name == "nt", "Windows")
class Windows(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).parent.resolve()), *sys.path]))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_startup_scope(self):
        import shell_ui as ui
        from unittest.mock import MagicMock

        registry = MagicMock()
        registry.QueryValueEx.side_effect = FileNotFoundError
        with patch.object(ui, "winreg", registry):
            self.assertFalse(ui.startup())
            ui.startup(True)
            self.assertEqual(registry.OpenKey.call_args.args[:2], (registry.HKEY_CURRENT_USER, ui.RUN))
            command = registry.SetValueEx.call_args.args[-1]
            registry.QueryValueEx.side_effect = None
            registry.QueryValueEx.return_value = (command, 1)
            self.assertTrue(ui.startup())
            ui.startup(False)
            registry.DeleteValue.assert_called_once()
            registry.QueryValueEx.return_value = ("other", 1)
            ui.startup(False)
            registry.DeleteValue.assert_called_once()

    def test_settings(self):
        import client
        import preferences

        root = client.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.enterContext(patch.object(client.Client, "launch"))
        store = client.Store(self.tmp / "Xiaoman.json")
        app = client.Client(root, store)
        app.open_options()
        root.update_idletasks()

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)

        def click(label):
            next(
                w
                for w in widgets(app.options)
                if isinstance(w, (client.tk.Button, client.tk.Checkbutton)) and w["text"] == label
            ).invoke()

        if app.cfg["tray"]:
            click("在系统托盘显示小满")
        click("手动免打扰")
        click("保存设置")
        self.assertFalse(app.options)
        self.assertTrue(app.silent())
        app.open_diary()
        self.assertTrue(app.journal)
        app.close("journal")
        with patch.object(client.winsound, "MessageBeep") as beep:
            a = dict(kind="pos_sl", signal="止损", event_ts=time.time())
            app.receive(
                "state",
                dict(
                    alerts=[a],
                    feed=dict(items=[a], cursor="epoch.2", more=False, gap=True),
                    pool=[],
                    watchlist=[],
                ),
                "",
            )
            beep.assert_not_called()
            self.assertEqual(len(store.pending()), 1)
            self.assertTrue(store.gap)
            self.assertEqual(client.Store(store.path).cursor, "epoch.2")
            app.cfg.update(quiet=False, muted_sound=["持仓"], muted_tip=["持仓"])
            app.ingest([dict(a, event_ts=time.time() + 1)])
            beep.assert_not_called()
            self.assertFalse(app.target)
        with self.assertRaises(ValueError):
            preferences.validate(dict(pd.DEFAULT, swing="nan"))

    def test_release_source_and_token_isolation(self):
        import updater as u
        from types import SimpleNamespace

        app = SimpleNamespace(
            cfg={"server_updates": False, "updates": False},
            generation=1,
            options=True,
            silent=lambda: False,
        )
        check = u.Updater()
        with patch.object(u, "github_check", return_value=None) as download:
            check.check(app)
            result = check.results.get(timeout=3)
            download.assert_called_once_with(False)
            check.results.put(result)
            check.poll(app, 0)
            self.assertIn("GitHub", check.status)
            self.assertIn("已是最新版本", check.status)

    def test_redirects_and_diagnostics(self):
        import updater as u

        req = u.request.Request(u.RELEASES + "/latest/download/latest.json")
        redirect = u.AssetRedirect()
        for url in (
            "http://github.com/a",
            "https://github.com.other.example/path",
            "https://user@github.com/a",
        ):
            with self.assertRaises(u.UpdateError):
                redirect.redirect_request(req, None, 302, "", {}, url)
        safe = redirect.redirect_request(
            req, None, 302, "", {}, "https://release-assets.githubusercontent.com/asset"
        )
        self.assertEqual(safe.host, "release-assets.githubusercontent.com")
        self.assertIn("403", u.failure(u.error.HTTPError("https://example.org", 403, "", {}, None)))
        self.assertIn("超时", u.failure(u.error.URLError(TimeoutError())))
        self.assertIn("HTTPS", u.failure(u.error.URLError(ssl.SSLError())))
        with patch.object(u, "read_asset", return_value=b"bad"):
            with self.assertRaisesRegex(u.UpdateError, "清单格式"):
                u.download()

    def test_sign_and_rollback(self):
        import updater as u
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key = Ed25519PrivateKey.generate()
        self.enterContext(patch.object(u, "PUBLIC", key.public_key().public_bytes_raw().hex()))
        data = b"MZcandidate"
        digest = hashlib.sha256(data).hexdigest()

        def signed(v):
            return dict(version=v, sha256=digest, signature=key.sign(u.payload(v, digest)).hex())

        meta = signed("2.2.0")
        self.assertTrue(u.verify(meta, data))
        with patch.object(u, "read_asset", side_effect=[json.dumps(meta).encode(), data]) as reader:
            self.assertEqual(u.download(), (meta, data))
            first, second = reader.call_args_list
            self.assertEqual(first.args[1], u.RELEASES + "/latest/download/latest.json")
            self.assertEqual(first.args[3], {})
            self.assertEqual(second.args[1], u.RELEASES + "/download/v2.2.0/Xiaoman.exe")
            self.assertEqual(second.args[3], {})
        with patch.object(u, "read_asset", return_value=json.dumps(signed("1.0.0")).encode()) as reader:
            self.assertIsNone(u.download("https://example.org", ["test-id", "test-secret"]))
            self.assertEqual(reader.call_args.args[1], "https://example.org/xiaoman-release/latest.json")
            self.assertIn("CF-Access-Client-Id", reader.call_args.args[3])
        with patch.object(
            u, "read_asset", return_value=json.dumps(dict(meta, version="3.0.0")).encode()
        ) as reader:
            with self.assertRaisesRegex(u.UpdateError, "签名无效"):
                u.download()
            reader.assert_called_once()
        self.assertFalse(u.verify(signed("1.0.0"), data))
        with self.assertRaises(InvalidSignature):
            u.verify(dict(meta, version="3.0.0"), data)
        with self.assertRaises(ValueError):
            u.verify(meta, data + b"bad")
        with self.assertRaises(ValueError):
            u.download("http://example.org", ["", ""])
        work = self.tmp / "upgrade"
        work.mkdir()
        exe = self.tmp / u.EXE
        cfg = self.tmp / "Xiaoman.json"
        exe.write_bytes(b"old")
        cfg.write_bytes(b"preferences")
        (work / "candidate").write_bytes(data)
        (work / "manifest").write_text(json.dumps(meta))

        def failed(*args):
            if args[1] == "--updated":
                cfg.write_bytes(b"changed")
            return Mock(poll=lambda: 1)

        with patch.object(u, "launch", side_effect=failed):
            self.assertFalse(u.swap(work))
        self.assertEqual(exe.read_bytes(), b"old")
        self.assertEqual(cfg.read_bytes(), b"preferences")
        (work / "candidate").write_bytes(data)
        (work / "ready").touch()
        with patch.object(u, "launch", return_value=Mock(poll=lambda: None)):
            self.assertTrue(u.swap(work))
        self.assertEqual(exe.read_bytes(), data)
