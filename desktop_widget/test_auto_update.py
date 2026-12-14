"""Automatic installation policy and transactional data rollback."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent))
import updater as u


class AutomaticUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = NS(
            cfg=dict(updates=True, auto_install=True, server_updates=False, preview_updates=True),
            generation=1,
            options=None,
            root=None,
            silent=lambda: False,
            store=Mock(),
            closing=False,
            exit=Mock(),
        )
        self.app.store.path = self.tmp / "account.json"
        self.app.store.pending.return_value = []
        self.update = u.Updater()
        self.update.next = float("inf")
        self.update.pending = ({"version": "9.9.9"}, b"MZtest", False, False)

    def test_defer_until_dialogs_risks_and_quiet_end(self):
        with patch.object(u, "stage") as stage, patch.object(u.messagebox, "askyesno") as ask:
            self.app.options = object()
            self.update.poll(self.app, 0)
            self.app.options = None
            self.app.store.pending.return_value = [{"kind": "pos_sl"}]
            self.update.poll(self.app, 0)
            self.app.store.pending.return_value = []
            self.app.silent = lambda: True
            self.update.poll(self.app, 0)
            stage.assert_not_called()
            self.app.silent = lambda: False
            self.update.poll(self.app, 0)
            stage.assert_called_once_with({"version": "9.9.9"}, b"MZtest", self.app.store.path)
            self.app.store.save.assert_called_once()
            self.app.exit.assert_called_once()
            ask.assert_not_called()

    def test_preview_never_installs_unattended(self):
        self.update.pending = ({"version": "9.9.9"}, b"MZtest", False, True)
        with (
            patch.object(u, "stage") as stage,
            patch.object(u.messagebox, "askyesno", return_value=False) as ask,
        ):
            self.update.poll(self.app, 0)
            ask.assert_not_called()
            self.update.check(self.app, False)
            ask.assert_called_once()
            stage.assert_not_called()

    def test_automatic_install_selects_stable_and_failure_retries(self):
        self.update.pending = None
        with patch.object(u, "github_check", side_effect=TimeoutError) as check:
            self.update.check(self.app, True)
            result = self.update.results.get(timeout=3)
            check.assert_called_once_with(False)
            self.update.results.put(result)
            self.update.poll(self.app, 100)
            self.assertFalse(self.update.busy)
            self.assertEqual(self.update.next, 220)
            self.assertIn("超时", self.update.status)

    def test_disabling_install_keeps_download_for_manual_retry(self):
        self.app.cfg["auto_install"] = False
        with patch.object(u, "stage") as stage, patch.object(u.messagebox, "askyesno", return_value=True):
            self.update.poll(self.app, 0)
            stage.assert_not_called()
            self.assertIsNotNone(self.update.pending)
            self.update.check(self.app)
            stage.assert_called_once()

    def test_save_failure_leaves_old_process_alive(self):
        self.app.store.save.side_effect = OSError()
        with patch.object(u, "stage") as stage:
            self.update.try_install(self.app)
            stage.assert_not_called()
            self.app.exit.assert_not_called()
            self.assertIsNone(self.update.pending)

    def test_backup_restored_after_failed_start(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key = Ed25519PrivateKey.generate()
        self.enterContext(patch.object(u, "PUBLIC", key.public_key().public_bytes_raw().hex()))
        work = self.tmp / ".xm-update-12345678"
        work.mkdir()
        exe = self.tmp / u.EXE
        exe.write_bytes(b"old-exe")
        cfg = self.tmp / "account" / "Xiaoman.json"
        cfg.parent.mkdir()
        cfg.write_bytes(b"original-data")
        bak = cfg.with_suffix(".json.bak")
        bak.write_bytes(b"original-backup")
        (work / "context").write_text(json.dumps({"config": str(cfg)}))
        new = b"MZnew-exe"
        digest = hashlib.sha256(new).hexdigest()
        v = "9.9.9"
        meta = dict(version=v, sha256=digest, signature=key.sign(u.payload(v, digest)).hex())
        (work / "manifest").write_text(json.dumps(meta))
        (work / "candidate").write_bytes(new)

        def launch(*args):
            if "--updated" in args:
                cfg.write_bytes(b"new-data")
                bak.write_bytes(b"new-backup")
            return Mock(poll=lambda: 1)

        with patch.object(u.shutil, "copyfile", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                u.swap(work)
        self.assertEqual(exe.read_bytes(), b"old-exe")
        self.assertEqual(cfg.read_bytes(), b"original-data")
        with patch.object(u, "launch", side_effect=launch):
            self.assertFalse(u.swap(work))
        self.assertEqual(exe.read_bytes(), b"old-exe")
        self.assertEqual(cfg.read_bytes(), b"original-data")
        self.assertEqual(bak.read_bytes(), b"original-backup")
