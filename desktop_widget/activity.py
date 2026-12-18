"""Desktop bounds and the pet's animation priorities. All times are monotonic."""

import ctypes
from datetime import datetime
import random
from ctypes import wintypes


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("screen", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


def work_area(x, y):
    user = ctypes.windll.user32
    nearest = user.MonitorFromPoint
    nearest.argtypes = (wintypes.POINT, wintypes.DWORD)
    nearest.restype = wintypes.HANDLE
    monitor = nearest(wintypes.POINT(x, y), 2)
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    if not user.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info)):
        return 0, 0, user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    r = info.work
    return r.left, r.top, r.right, r.bottom


def fit(area, x, y, width, height):
    left, top, right, bottom = area
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


PLAYFUL = {"sip": "喝口水", "bubbles": "吹泡泡", "ball": "玩皮球", "garden": "照料小花"}
ROUTINE_SCENES = {
    "wake": "晨起伸展",
    "snack": "吃草团",
    "read_night": "晚间翻书",
    "blanket": "盖毯小憩",
}
IDLE_COOLDOWN_RANGE = (90, 180)
ROUTINE_PERIODS = (
    {"id": "morning", "label": "晨起", "start": (6, 0), "end": (9, 0), "scenes": ("wake",), "auto_explore": False},
    {"id": "work", "label": "上午", "start": (9, 0), "end": (11, 30), "scenes": ("sip",), "auto_explore": True},
    {"id": "noon", "label": "午间", "start": (11, 30), "end": (13, 0), "scenes": ("snack",), "auto_explore": False},
    {"id": "afternoon", "label": "下午", "start": (13, 0), "end": (18, 0), "scenes": ("garden",), "auto_explore": True},
    {"id": "evening", "label": "傍晚", "start": (18, 0), "end": (21, 0), "scenes": ("ball", "bubbles"), "auto_explore": True},
    {"id": "night", "label": "晚间", "start": (21, 0), "end": (23, 0), "scenes": ("read_night",), "auto_explore": False},
    {"id": "sleep", "label": "深夜", "start": (23, 0), "end": (6, 0), "scenes": ("blanket",), "auto_explore": False},
)


def current_period(now_dt=None):
    """Return the active period dict for local time [start, end)."""
    if now_dt is None:
        now_dt = datetime.now()
    if isinstance(now_dt, tuple):
        mins = now_dt[0] * 60 + now_dt[1]
    else:
        mins = now_dt.hour * 60 + now_dt.minute
    for period in ROUTINE_PERIODS:
        start = period["start"][0] * 60 + period["start"][1]
        end = period["end"][0] * 60 + period["end"][1]
        if start < end:
            if start <= mins < end:
                return period
        elif mins >= start or mins < end:
            return period
    return ROUTINE_PERIODS[-1]


class Activity:
    """Keep temporary gestures separate from market state and alert confirmation."""

    def __init__(self, now):
        self.action = ""
        self.until = 0
        self.next_idle = now + 8
        self.direction = -1
        self.step_at = now
        self.scan_until = 0
        self.next_play = now + random.uniform(*IDLE_COOLDOWN_RANGE)
        self.scene = ""
        self.scene_start = 0
        self.previous_scene = ""

    def play(self, name, now, seconds):
        self.action = name
        self.until = now + seconds
        self.next_idle = self.until + random.uniform(10, 22)
        if name in ("walk", "run", "rest"):
            self.next_idle = self.until

    def stop_play(self, now):
        self.scene = ""
        self.next_play = now + random.uniform(*IDLE_COOLDOWN_RANGE)

    def playful_pose(self, now, period=None, routine=False, now_dt=None):
        if not self.scene:
            if now < self.next_play:
                return ""
            if routine or period is not None:
                active = (
                    current_period(now_dt)
                    if period is None
                    else next((p for p in ROUTINE_PERIODS if p["id"] == period), current_period(now_dt))
                )
                pool = active["scenes"]
            else:
                pool = tuple(PLAYFUL)
            choices = [name for name in pool if name != self.previous_scene] or list(pool)
            self.scene = random.choice(choices)
            self.previous_scene = self.scene
            self.scene_start = now
            # A stationary scene takes over any ordinary walk.
            self.action = ""
            self.until = now
        elapsed = now - self.scene_start
        if elapsed < 1.5:
            return "look"
        if elapsed < 8:
            return self.scene
        if elapsed < 10:
            return "yawn" if self.scene in ("sip", "wake", "read_night") else "look"
        self.stop_play(now)
        self.next_idle = now + 8
        return ""

    def cancel(self, now):
        self.stop_play(now)
        self.action = ""
        self.next_idle = now + 10
        self.until = now

    def choose(
        self,
        now,
        mode,
        *,
        roaming,
        snooze,
        busy,
        held,
        paused,
        companion="",
        preview="",
        playful=False,
        routine=False,
        period=None,
        now_dt=None,
        risk=False,
    ):
        gesture = now < self.until and self.action in ("look", "heart", "flag", "coins", "paper")
        is_risk = risk or mode == "bell"
        eligible = playful and mode in ("idle", "nap") and not any(
            (held, is_risk, snooze, busy, paused, companion, preview, gesture, now < self.scan_until))
        if not eligible:
            self.stop_play(now)
        if held:
            return "lift"
        if is_risk:
            if self.action == "coins" and now < self.until:
                return "coins"
            if self.action:
                self.cancel(now)
            return "bell"
        if snooze:
            return "nap"
        if preview:
            return preview
        if busy or now < self.scan_until:
            return "scan"
        if now < self.until:
            if self.action in ("look", "heart", "flag", "coins"):
                return self.action
            if self.action == "paper" and mode in ("idle", "nap"):
                return "paper"
        if not paused and mode in ("idle", "nap", "offline") and companion:
            return companion
        if mode == "offline":
            return mode
        if eligible:
            pose = self.playful_pose(now, period=period, routine=routine, now_dt=now_dt)
            if pose:
                return pose
        if now < self.until:
            if mode in ("idle", "nap") and not paused:
                return self.action
        if mode not in ("idle", "nap") or paused:
            return mode
        if now >= self.next_idle:
            if roaming:
                if self.action in ("walk", "run"):
                    self.play("rest", now, 5)
                elif self.action == "rest":
                    self.play("yawn", now, 2)
                else:
                    self.play(random.choice(("walk", "walk", "run")), now, random.uniform(3, 6))
            else:
                self.play("yawn", now, 2)
        return mode if now >= self.until else self.action

    def step(self, now, area, x, y, height, mode, width):
        dt = min(0.12, max(0, now - self.step_at))
        self.step_at = now
        speed = 145 if mode == "run" else 54
        dx = round(speed * dt) * self.direction
        floor = area[3] - height
        dy = min(round(145 * dt), abs(floor - y))
        nx, ny = fit(area, x + dx, y + (dy if floor > y else -dy), width, height)
        if nx != x + dx:
            self.direction *= -1
        return nx, ny
