"""V1.4 tests. No real desktop activity, user credentials or network requests."""

import os
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from desktop_widget import companion as cp
from desktop_widget import feeds
from desktop_widget.activity import Activity


class SenseTests(unittest.TestCase):
    def test_defaults_and_browser_classification(self):
        self.assertEqual(cp.sample({"sense": False}), "")
        for title, kind in [
            ("博客园", "forum"),
            ("力扣", "puzzle"),
            ("粉笔行测", "study"),
            ("DPDK 文档", "book"),
            ("Hugging Face", "research"),
            ("OpenWrt", "server"),
            ("Bilibili", "movie"),
            ("GitHub", "forum"),
            ("", ""),
        ]:
            self.assertEqual(cp.classify("Chrome.EXE", title), kind)
        self.assertEqual(cp.classify("chrome.exe", "GitHub", rules={"github": "code"}), "code")
        self.assertEqual(cp.classify("codex.exe"), "pair")
        self.assertEqual(cp.classify("code.exe", idle=301), "nap")
        self.assertEqual(cp.classify("unknown.exe", "GitHub"), "")

    def test_chatgpt_desktop_without_title(self):
        now = datetime(2026, 12, 13, 15)
        routine = cp.Routine({})
        for name in ("ChatGPT.exe", "chatgpt.EXE"):
            routine.observe(cp.classify(name, rules={}), now, False)
        self.assertEqual(routine.pose(now, False), "pair")
        self.assertEqual(cp.classify("ChatGPT.exe", idle=301), "nap")
        self.assertEqual(cp.classify("chrome.exe", rules={}), "")

    def test_legacy_rules_and_deletion(self):
        migrated = cp.website_rules({"GitHub": "code", "私有论坛": "forum"})
        self.assertEqual(cp.classify("chrome.exe", "GitHub Copilot", rules=migrated), "code")
        self.assertEqual(migrated["力扣"], "puzzle")
        self.assertEqual(migrated["私有论坛"], "forum")
        del migrated["github"]
        self.assertEqual(cp.classify("chrome.exe", "GitHub", rules=cp.website_rules(migrated, True)), "")
        self.assertEqual(cp.classify("chrome.exe", "GitHub", rules={}), "")
        self.assertEqual(cp.DEFAULT_RULES["github"], "forum")

    def test_routine(self):
        now = datetime(2026, 12, 13, 15)
        data = {}
        r = cp.Routine(data)
        for _ in range(10):
            r.observe("code", now, False)
        self.assertFalse(data)
        r.reset()
        r.observe("code", now, True)
        r.observe("chat", now, True)
        self.assertFalse(data)
        for d in (1, 2, 3):
            for _ in range(102):
                r.observe("forum", now - timedelta(days=d), True)
        self.assertEqual(r.habit(now), "forum")
        self.assertEqual(r.habit(now + timedelta(hours=1)), "")
        r.reset()
        self.assertEqual(r.pose(now, True), "forum")
        self.assertEqual(r.pose(now, False), "")
        r.prune(now + timedelta(days=30))
        self.assertFalse(data)

    def test_stock_priority(self):
        a = Activity(0)
        flags = dict(roaming=True, snooze=False, busy=False, held=False, paused=False, companion="pair")
        for mode in ("jump", "eat", "bell", "watch", "market"):
            self.assertEqual(a.choose(1, mode, **flags), mode)
        self.assertEqual(a.choose(1, "nap", **flags), "pair")
        a.play("heart", 1, 2)
        self.assertEqual(a.choose(2, "idle", **flags), "heart")

    @unittest.skipUnless(os.name == "nt", "Windows events")
    def test_event_bridge(self):
        key = uuid.uuid4().hex
        b = cp.EventBridge(key)
        self.addCleanup(b.close)
        self.assertFalse(cp.signal(key, "commit"))
        self.assertTrue(b.enable(True))
        for kind in cp.EVENTS:
            self.assertTrue(cp.signal(key, kind))
            self.assertEqual(b.poll(), kind)
            self.assertFalse(b.poll())
        self.assertFalse(cp.signal(key, "arbitrary"))
        b.enable(False)
        self.assertFalse(cp.signal(key, "commit"))


class NewsTests(unittest.TestCase):
    def test_feeds(self):
        first = feeds.parse_feed(
            "OpenAI",
            b"<rss><channel><item><title>News</title><link>https://example.org/</link></item></channel></rss>",
        )
        second = feeds.parse_feed(
            "V2EX",
            b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Linux</title><link href="javascript:alert(1)"/></entry></feed>',
        )
        self.assertEqual(second[0]["url"], "")
        rows, new = feeds.merge_feeds(first, {"V2EX": second}, ["OpenAI", "V2EX"], ["linux"])
        self.assertEqual(new, second[0])
        self.assertEqual(rows, second + first)
        self.assertIsNone(feeds.merge_feeds(rows, {}, ["OpenAI", "V2EX"], [])[1])
        self.assertEqual(feeds.merge_feeds(rows, {}, [], []), ([], None))
        with self.assertRaises(ValueError):
            feeds.parse_feed("test", b"<!DOCTYPE foo><rss/>")
        for url in ("http://example.com", "file:///tmp", "https://x:y@example.org", "https://a\n.com"):
            self.assertFalse(feeds.safe_link(url))


@unittest.skipUnless(os.name == "nt", "desktop tests")
class CompanionWindowTests(unittest.TestCase):
    def test_ui_and_privacy(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
            import buddy
            import client
        root = client.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(client.Client, "launch"),
            patch.object(buddy, "sample", return_value="code") as sample,
        ):
            path = Path(tmp) / "Xiaoman.json"
            store = client.Store(path)
            app = client.Client(root, store)
            b = app.buddy
            b.open()
            b.poll(time.monotonic())
            sample.assert_not_called()
            b.preview_pose("pair")
            self.assertEqual(b.pose(time.monotonic()), "pair")
            b.vars["sense"].set(True)
            b.vars["learn"].set(True)
            self.assertEqual(buddy.rules_from(b.rules.get("1.0", "end")), cp.DEFAULT_RULES)
            b.rules.insert("1.0", "private-example=逛论坛\n")
            b.words.insert(0, "local-example")
            b.apply()
            now = time.monotonic()
            b.poll(now)
            b.poll(now + 4)
            self.assertEqual(b.routine.current, "code")
            self.assertTrue(store.routine)
            b.switch()
            b.poll(now + 10)
            self.assertEqual(sample.call_count, 2)
            self.assertNotIn("private-example", path.read_text(encoding="utf8"))
            self.assertNotIn("local-example", path.read_text(encoding="utf8"))
            self.assertEqual(client.Store(path).cfg["rules"]["private-example"], "forum")
            b.rules.delete("1.0", "end")
            b.apply()
            self.assertEqual(client.Store(path).cfg["rules"], {})
            b.restore_rules()
            self.assertEqual(client.Store(path).cfg["rules"], {})
            b.apply()
            self.assertEqual(client.Store(path).cfg["rules"], cp.DEFAULT_RULES)
            self.assertFalse(client.Store(path).cfg["titles"])
            with patch.object(buddy.messagebox, "askyesno", return_value=True):
                b.clear_stats()
            self.assertFalse(client.Store(path).routine)
            app.close("studio")
