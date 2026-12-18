import contextlib
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from desktop_widget import life, pet_sync as ps
from desktop_widget.pet_data import Store


class PetSyncTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch("desktop_widget.pet_data.protect", side_effect=lambda data, decrypt=False: data))
        self.a, self.b = (Store(self.root / name) for name in ("a.json", "b.json"))
        for store in self.a, self.b:
            store.hub_token = "private-token"
            store.sync_reads = store.sync_diary = True
            life.Life(store.life, store.device)
        self.today = date.today().isoformat()

    def test_existing_data_startup_offline_and_allowlist(self):
        store = self.a
        store.auth = ["client-id", "client-secret"]
        store.routine = {self.today: {"12": {"example.org": 30}}}
        store.merge([dict(uid="a", kind="pos_sl", detail="private text", event_ts=time.time())])
        store.rows[0]["read"] = True
        life.Life(store.life, store.device).record("pet")
        store.save()
        resumed = Store(store.path)
        self.assertEqual(store.device, resumed.device)
        sync = ps.PetSync(resumed)
        body = sync.prepare()
        self.assertEqual(len(body["receipts"]), 1)
        for word in ("private-token", "client-secret", "example.org", "private text"):
            self.assertNotIn(word, json.dumps(body))
        sync.fail("offline", 0)
        self.assertEqual(sync.prepare(), body)
        resumed.sync_diary = False
        self.assertNotIn("diary", sync.prepare())
        resumed.sync_reads = False
        with patch.object(ps, "fetch") as get:
            self.assertFalse(sync.poll(1000))
            get.assert_not_called()
        self.b.import_data(store.path)
        self.assertFalse(self.b.sync_diary or self.b.sync_reads)
        self.assertNotEqual(self.b.device, store.device)

    def test_ack_before_delivery_ordinary_bulk_and_report_revision(self):
        now = time.time()
        alerts = [dict(uid="danger", kind="pos_sl", event_ts=now),
                  dict(uid="ordinary", kind="volume", event_ts=now),
                  dict(kind="brief_close", report_day=self.today, event_ts=now)]
        self.a.merge(alerts)
        self.a.mark_normal()
        a, b = ps.PetSync(self.a), ps.PetSync(self.b)
        self.a.sync_diary = self.b.sync_diary = False
        first = a.prepare()["receipts"]
        self.assertEqual(len(first), 2)
        b.accept(b.prepare(), {"receipts": first, "cursor": 2, "more": False})
        self.b.merge(alerts)
        b.apply_reads(self.b.rows)
        self.assertEqual([r["uid"] for r in self.b.pending()], ["danger"])
        self.a.pending()[0]["read"] = True
        b.accept(b.prepare(), {"receipts": a.prepare()["receipts"], "cursor": 3, "more": False})
        self.assertFalse(self.b.pending())
        self.b.merge([{**alerts[-1], "event_ts": now + 1, "read": False}])
        self.assertTrue(all(r["read"] for r in self.b.rows))
        self.assertEqual(b.prepare()["receipts"], {})

    def test_overlap_sequential_minutes_pets_and_concurrent_plans(self):
        a, b = (life.Life(s.life, s.device) for s in (self.a, self.b))
        with patch.object(life, "datetime") as clock:
            clock.now.return_value = datetime(2026, 1, 1, 10, 1)
            for pet in a, b:
                pet.record("minute")
                pet.record("pet")
                pet.record("review")
                pet.activity("code", 300)
                pet.record("plan:study")
                pet.record("plan:study")
            clock.now.return_value = datetime(2026, 1, 1, 11, 1)
            b.record("minute")
            b.activity("study", 300)
        self.a.sync_reads = False
        sync = ps.PetSync(self.a)
        body = sync.prepare()
        a.record("plan:late")
        remote = ps.snapshot(self.b.life)
        changed, again = sync.accept(body, {"diary_version": ps.fingerprint(remote), "diary": remote})
        self.assertTrue(changed and again)
        row = self.a.life["days"][self.today]
        self.assertEqual((row["minutes"], row["pets"]), (2, 2))
        self.assertEqual(self.a.life["career_xp"], {"程序员": 1, "备考公": 1})
        self.assertEqual(self.a.life["xp"], 2 + 4 + 3 + 2 + 10)
        combined = sync.prepare()["diary"]
        self.assertEqual(ps.join_diaries(combined, remote), combined)
        self.assertEqual(ps.join_diaries(remote, combined), combined)
        sync.accept(sync.prepare(), {"diary_version": ps.fingerprint(combined)})
        self.assertNotIn("diary", sync.prepare())

    def test_legacy_limits_history_and_streaks(self):
        a, b = life.Life(self.a.life), life.Life(self.b.life)
        today = date.today()
        for i in range(100):
            a.visit(today - timedelta(days=99 - i))
            a.record("minute")
        a.visit(today)
        a.record("plan:read")
        b.visit(today - timedelta(days=1))
        b.record("plan:read")
        b.visit(today)
        for i in range(3):
            b.record("minute")
        left, right = ps.snapshot(a.data), ps.snapshot(b.data)
        merged = ps.join_diaries(left, right)
        data = {}
        ps.restore(data, merged)
        self.assertEqual(len(data["days"]), 90)
        self.assertEqual(data["days"][self.today]["minutes"], 3)
        self.assertEqual(data["visits"], 100)
        self.assertEqual(data["xp"], 100 + 2 + 10)
        self.assertEqual(data["streaks"]["read"], 2)
        self.assertEqual(ps.snapshot(data), merged)
        self.assertEqual(ps.join_diaries(merged, left), merged)

    def test_reject_corrupt_diary_before_replace(self):
        self.a.sync_reads = False
        sync = ps.PetSync(self.a)
        before = sync.prepare()
        with self.assertRaises(ValueError):
            sync.accept(before, {"diary_version": "bad", "diary": {}})
        self.assertEqual(sync.prepare(), before)

    def test_migrated_cache_uploads_missing_only_after_last_page(self):
        now = int(time.time())
        self.a.sync_diary = False
        self.a.receipts = {"a" * 64: now, "b" * 64: now}
        sync = ps.PetSync(self.a)
        for more in (True, False):
            body = sync.prepare()
            self.assertEqual(body["receipts"], {})
            sync.accept(body, {"receipts": {"a" * 64: now}, "cursor": 1, "more": more})
        self.assertEqual(sync.prepare()["receipts"], {"b" * 64: now})
        sync.accept(sync.prepare(), {"receipts": {}, "cursor": 1, "more": False})
        self.assertEqual(sync.prepare()["receipts"], {})

    @unittest.skipUnless(os.name == "nt", "Windows Tk")
    def test_connect_settings_and_background_refresh(self):
        with patch.object(sys, "path", [str(Path(__file__).parent), *sys.path]):
            import client
        root = client.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.a.sync_diary = self.a.sync_reads = False
        self.a.auth = ["", ""]
        self.a.cfg["server"] = "https://hub.example.invalid"
        # Keep Tk from starting an independent poll during nested window events.
        # This test drives the actual worker and consumes its queue explicitly.
        with patch.object(client.Client, "pump"), patch("pet_sync.fetch") as get:
            app = client.Client(root, self.a)
            app.configure()
            app.settings.update_idletasks()
            group = next(w for w in app.settings.winfo_children() if isinstance(w, client.tk.LabelFrame))
            for check in group.winfo_children():
                if isinstance(check, client.tk.Checkbutton):
                    check.invoke()
            save = next(w for w in app.settings.winfo_children() if isinstance(w, client.tk.Button))
            self.assertLessEqual(save.winfo_y() + save.winfo_height(), app.settings.winfo_height())
            save.invoke()
            self.assertTrue(app.store.sync_diary and app.store.sync_reads)
            app.open_diary()
            app.ingest([dict(kind="pos_sl", uid="ack", event_ts=time.time())], reconnected=True)
            life.Life(self.b.life, self.b.device).record("plan:remote")
            remote = ps.snapshot(self.b.life)
            response = dict(receipts={ps.receipt_key(self.a.rows[0]): int(time.time())}, cursor=1,
                            more=False, diary=remote, diary_version=ps.fingerprint(remote))
            get.return_value = response
            app.sync_tick(100)
            self.assertIsNotNone(app.pet_sync.inflight, app.pet_sync.status)
            deadline = time.monotonic() + 5
            while app.pet_sync.inflight is not None and time.monotonic() < deadline:
                time.sleep(.01)
                app.sync_tick(100.1)
            self.assertIsNone(app.pet_sync.inflight, app.pet_sync.status)
            get.assert_called_once()
            self.assertFalse(self.a.pending())
            self.assertIn("remote", app.life.row["plans"])
            app.life.record("pet")
            self.assertEqual(self.a.life["days"][self.today]["pets"], 1)
            self.assertTrue(Store(self.a.path).sync_diary)
            app.close("journal")

    def test_extended_exploration_first_met_and_explore_xp_sync(self):
        from desktop_widget.treasure import TreasureHunt

        self.a.life["first_met"] = "2026-10-01"
        self.b.life["first_met"] = "2026-09-15"
        self.a.life["explore_xp"] = 16
        self.b.life["explore_xp"] = 24

        ha = TreasureHunt(self.a.life)
        hb = TreasureHunt(self.b.life)
        ha.state["stardust"] = 10
        ha.state["total_attempts"] = 2
        ha.state["last_day"] = self.today
        ha.state["daily_attempts"] = 1
        ha.state["collection"]["leaf_pin"] = {"first_day": self.today, "count": 1}
        ha.state["equipped"] = ["leaf_pin"]

        hb.state["stardust"] = 25
        hb.state["total_attempts"] = 5
        hb.state["last_day"] = self.today
        hb.state["daily_attempts"] = 2
        hb.state["collection"]["seed_bag"] = {"first_day": self.today, "count": 1}

        snap_a = ps.snapshot(self.a.life)
        snap_b = ps.snapshot(self.b.life)
        merged = ps.join_diaries(snap_a, snap_b)
        self.assertEqual(merged["first_met"], "2026-09-15")
        self.assertEqual(merged["explore_xp"], 24)
        self.assertEqual(merged["exploration"]["stardust"], 25)
        self.assertEqual(merged["exploration"]["total_attempts"], 5)
        self.assertEqual(merged["exploration"]["attempts"], 2)
        self.assertEqual(merged["exploration"]["collection"], {"leaf_pin": 1, "seed_bag": 1})
        self.assertEqual(merged["exploration"]["equipped"], {"chest": "leaf_pin"})

        restored = {}
        ps.restore(restored, merged)
        self.assertEqual(restored["first_met"], "2026-09-15")
        self.assertEqual(restored["explore_xp"], 24)
        self.assertIn("leaf_pin", restored["exploration"]["collection"])
        self.assertIn("seed_bag", restored["exploration"]["collection"])
        self.assertEqual(restored["exploration"]["equipped"], ["leaf_pin"])
