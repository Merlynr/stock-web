"""Desktop bounds and the pet's animation priorities. All times are monotonic."""

import ctypes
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


class Activity:
    """Keep temporary gestures separate from market state and alert confirmation."""

    def __init__(self, now):
        self.action = ""
        self.until = 0
        self.next_idle = now + 8
        self.direction = -1
        self.step_at = now
        self.scan_until = 0

    def play(self, name, now, seconds):
        self.action = name
        self.until = now + seconds
        self.next_idle = self.until + random.uniform(10, 22)
        if name in ("walk", "run", "rest"):
            self.next_idle = self.until

    def cancel(self, now):
        self.action = ""
        self.next_idle = now + 10
        self.until = now

    def choose(self, now, mode, *, roaming, snooze, busy, held, paused, companion="", preview=""):
        if held:
            return "lift"
        if mode == "bell":
            if self.action == "coins" and now < self.until:
                return "coins"
            if self.action:
                self.cancel(now)
            return "bell"
        if preview:
            return preview
        if snooze:
            return "nap"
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
