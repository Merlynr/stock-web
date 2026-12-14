"""Release discovery, channel isolation and authenticated update verification."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater as u


def release(v, preview=False, signed=False, **extra):
    return dict(tag_name='v' + v, prerelease=preview, body='Changes ' + v,
                assets=[dict(name=n) for n in ('latest.json', u.EXE)] if signed else [], **extra)


class Updates(unittest.TestCase):
    def discover(self, rows, preview=False):
        with patch.object(u, 'read_asset', return_value=json.dumps(rows).encode()) as read:
            result = u.discover(preview)
            self.assertNotIn('CF-Access-Client-Secret', read.call_args.args[3])
            return result

    def test_channels_and_manual_preview(self):
        rows = [release('2.9.0', True), release('2.8.0'), release('3.0.0', draft=True)]
        result = self.discover(rows)
        self.assertEqual(result['release']['version'], '2.8.0')
        self.assertEqual(result['preview']['version'], '2.9.0')
        self.assertEqual(self.discover(rows, True)['release']['version'], '2.9.0')

    def test_malformed_and_version_order(self):
        result = self.discover([release('../evil'), release('2.9.0'), release('2.10.0')])
        self.assertEqual(result['release']['version'], '2.10.0')
        self.assertEqual(self.discover([])['release'], None)

    def test_unsigned_preview_never_installed(self):
        info = self.discover([release('9.0.0', True)], True)
        with patch.object(u, 'discover', return_value=info), patch.object(u, 'download') as dl:
            self.assertIsNone(u.github_check(True)['package'])
            dl.assert_not_called()
        app = SimpleNamespace(cfg=dict(updates=False, server_updates=False, preview_updates=True),
                              generation=1, options=True, silent=lambda: False)
        updater = u.Updater()
        updater.results.put((1, False, False, True, info))
        updater.poll(app, 0)
        self.assertIn('手动下载', updater.status)
        self.assertIn('9.0.0', updater.notes)
        self.assertEqual(updater.release_url, u.RELEASES + '/tag/v9.0.0')

    def test_preview_hint_with_stable_channel(self):
        info = self.discover([release('2.1.3'), release('9.0.0', True)])
        info['package'] = None
        app = SimpleNamespace(cfg=dict(updates=False, server_updates=False), generation=1,
                              options=True, silent=lambda: False)
        updater = u.Updater()
        updater.results.put((1, False, False, False, info))
        updater.poll(app, 0)
        self.assertIn('另有测试版 9.0.0', updater.status)

    def test_signed_version_pinned(self):
        info = self.discover([release('9.0.0', True, True)], True)
        with patch.object(u, 'discover', return_value=info), patch.object(u, 'download') as dl:
            u.github_check(True)
            dl.assert_called_once_with(release_version='9.0.0')

    def test_channel_switch_cancels_pending_install(self):
        app = SimpleNamespace(cfg=dict(updates=False, server_updates=False, preview_updates=False),
                              generation=1, options=True, silent=lambda: False)
        updater = u.Updater()
        updater.results.put((1, False, False, True, {}))
        updater.poll(app, 0)
        self.assertEqual(updater.status, '检查已取消')

    def test_manifest_different_version_rejected(self):
        with patch.object(u, 'read_asset', return_value=b'{"version":"9.0.1"}'), \
             patch.object(u, 'verify', return_value=True):
            with self.assertRaises(u.UpdateError):
                u.download(release_version='9.0.0')

    def test_bad_signature_rejected(self):
        from cryptography.exceptions import InvalidSignature
        with patch.object(u, 'read_asset', return_value=b'{}'), \
             patch.object(u, 'verify', side_effect=InvalidSignature):
            with self.assertRaisesRegex(u.UpdateError, '签名无效'):
                u.download(release_version='9.0.0')
