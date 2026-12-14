"""V1.2 behavior, display boundaries, and pixel animation checks."""

import importlib.util
import unittest

from desktop_widget.activity import PLAYFUL, Activity, fit


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.a = Activity(0)

    def pose(self, now, mode="idle", **opts):
        flags = dict(roaming=False, snooze=False, busy=False, held=False, paused=False)
        flags.update(opts)
        return self.a.choose(now, mode, **flags)

    def test_fixed_position_and_walking_cycle(self):
        self.assertEqual(self.pose(9), "yawn")
        self.assertEqual(self.pose(12), "idle")
        self.assertEqual(self.pose(40, roaming=True, paused=True), "idle")
        self.assertIn(self.pose(41, roaming=True), ("walk", "run"))
        self.assertEqual(self.pose(48, "nap", roaming=True), "rest")
        self.assertEqual(self.pose(54, "nap", roaming=True), "yawn")
        self.assertEqual(self.pose(57, "nap", roaming=True), "nap")

    def test_important_messages_preempt_actions(self):
        for name in ("look", "heart", "flag", "walk", "run", "rest", "yawn"):
            self.a.play(name, 1, 3)
            self.assertEqual(self.pose(2, "bell", busy=True, snooze=True), "bell")
            self.assertEqual(self.pose(3), "idle")
        self.a.play("coins", 5, 2)
        self.assertEqual(self.pose(6, "bell"), "coins")
        self.assertEqual(self.pose(7, "bell"), "bell")

    def test_gesture_scan_and_sleep(self):
        self.assertEqual(self.pose(1, held=True), "lift")
        self.assertEqual(self.pose(1, "bell", held=True, snooze=True), "lift")
        self.assertEqual(self.pose(1, "idle", companion="pair", paused=True), "idle")
        self.assertEqual(self.pose(1, "idle", preview="pair", paused=True), "pair")
        self.assertEqual(self.pose(1, busy=True), "scan")
        self.assertEqual(self.pose(1, snooze=True, busy=True), "nap")
        self.a.play("heart", 1, 2)
        self.assertEqual(self.pose(2, "nap", paused=True), "heart")
        self.assertEqual(self.pose(4, "nap"), "nap")
        self.assertEqual(self.pose(40, "eat", roaming=True), "eat")

    def test_left_display_taskbar_and_unplug(self):
        area = (-1600, -100, 0, 760)
        x, y = self.a.step(0.1, area, -1600, 550, 192, "run", 264)
        self.assertEqual(x, -1600)
        self.assertEqual(self.a.direction, 1)
        for n in range(2, 30):
            x, y = self.a.step(n * 0.1, area, x, y, 192, "walk", 264)
        self.assertGreater(x, -1600)
        self.assertEqual(y, 568)
        self.assertEqual(fit((0, 0, 1280, 720), x, y, 264, 192), (0, 528))
        self.assertEqual(fit(area, 1000, 1000, 264, 258), (-264, 502))

    def test_playful_scene_has_cooldown_and_no_repeat(self):
        self.a.next_play = 35
        self.assertNotIn(self.pose(34, playful=True), PLAYFUL)
        self.assertEqual(self.pose(35, playful=True), "look")
        first = self.pose(37, playful=True)
        self.assertIn(first, PLAYFUL)
        self.assertIn(self.pose(44, playful=True), ("look", "yawn"))
        self.pose(46, playful=True)
        self.assertFalse(self.a.scene)
        self.assertGreaterEqual(self.a.next_play, 81)
        start = self.a.next_play
        self.pose(start, playful=True)
        self.assertNotEqual(self.pose(start + 2, playful=True), first)

    def test_play_is_interrupted_and_does_not_resume_after_blocker(self):
        for opts in ({"paused": True}, {"companion": "pair"}, {"snooze": True},
                     {"busy": True}, {"held": True}, {"playful": False}):
            self.a.next_play = 0
            self.pose(10, playful=True)
            self.assertIn(self.pose(12, playful=True), PLAYFUL)
            flags = {"playful": True} | opts
            self.assertNotIn(self.pose(13, **flags), PLAYFUL)
            self.assertFalse(self.a.scene)
            self.assertGreaterEqual(self.a.next_play, 48)
        self.a.next_play = 0
        self.pose(100, playful=True)
        self.assertEqual(self.pose(102, "bell", playful=True), "bell")
        self.assertFalse(self.a.scene)
        self.assertEqual(self.pose(103, snooze=True, preview="ball"), "nap")

    @unittest.skipUnless(
        importlib.util.find_spec("PIL") and importlib.util.find_spec("tkinter"), "desktop build"
    )
    def test_all_frames_fit_at_every_scale(self):
        from desktop_widget.xiaoman import MODES, draw_pet

        for scale in (1, 2, 3):
            for mode in MODES:
                frames = set()
                for i in range(32):
                    im = draw_pet(mode, i / 16, scale)
                    self.assertEqual(im.size, (80 * scale, 66 * scale))
                    l, t, r, b = im.getbbox()
                    self.assertTrue(l > 0 and t > 0 and r < im.width and b < im.height, (mode, i, scale))
                    frames.add(hash(im.tobytes()))
                    if mode in ("walk", "run"):
                        mirror = draw_pet(mode, i / 16, scale, True)
                        self.assertEqual(mirror.getbbox(), (im.width - r, t, im.width - l, b))
                self.assertGreater(len(frames), 1, mode)
