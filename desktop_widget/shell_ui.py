"""Windows user-session integration. Tray callbacks never touch Tk."""

import ctypes as ct
import os
import sys
import winreg
from ctypes import wintypes as wt
from pathlib import Path

from activity import MonitorInfo

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "XiaomanPet"


def startup(enabled=None):
    command = f'"{Path(sys.executable).resolve()}"'
    if not getattr(sys, "frozen", False):
        command += f' "{Path(__file__).with_name("client.py").resolve()}"'
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        RUN,
        0,
        winreg.KEY_READ | (winreg.KEY_SET_VALUE if enabled is not None else 0),
    ) as key:
        try:
            old = winreg.QueryValueEx(key, NAME)[0]
        except FileNotFoundError:
            old = None
        if enabled is None:
            return old == command
        if enabled:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command)
        elif old == command:
            winreg.DeleteValue(key, NAME)


def fullscreen():
    user = ct.windll.user32
    user.GetForegroundWindow.restype = wt.HWND
    hwnd = wt.HWND(user.GetForegroundWindow())
    if not hwnd.value:
        return False
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
    name = ct.create_unicode_buffer(128)
    user.GetClassNameW(hwnd, name, len(name))
    if pid.value == os.getpid() or name.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    rect = wt.RECT()
    user.MonitorFromWindow.restype = wt.HANDLE
    monitor = wt.HANDLE(user.MonitorFromWindow(hwnd, 2))
    info = MonitorInfo()
    info.size = ct.sizeof(info)
    if not user.GetWindowRect(hwnd, ct.byref(rect)) or not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return False
    s = info.screen
    return (
        rect.left <= s.left
        and rect.top <= s.top
        and rect.right >= s.right
        and rect.bottom >= s.bottom
        and not user.IsZoomed(hwnd)
    )


class Tray:
    def __init__(self, commands):
        self.commands = commands
        self.icon = None
        self.count = 0

    def start(self):
        if self.icon:
            return
        import pystray as p
        from xiaoman import draw_pet

        def action(name):
            return lambda icon, item: self.commands.put(name)

        self.icon = p.Icon(
            "Xiaoman",
            draw_pet("idle", 0).crop((30, 0, 228, 198)),
            "小满",
            p.Menu(
                p.MenuItem("显示 / 隐藏小满", action("toggle"), default=True),
                p.MenuItem(lambda item: f"情报站 · {self.count} 条未读", action("center")),
                p.MenuItem("设置中心", action("options")),
                p.MenuItem("退出小满", action("exit")),
            ),
        )
        self.icon.run_detached()

    def badge(self, count):
        self.count = count
        if self.icon:
            self.icon.title = f"小满 · {count} 条未读"
            if self.icon.visible:
                self.icon.update_menu()

    def stop(self):
        if self.icon:
            self.icon.stop()
            self.icon = None
