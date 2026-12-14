"""Opt-in Windows activity sampling. Only coarse categories leave sample()."""

import ctypes as ct
import os
from collections import Counter
from ctypes import wintypes as wt
from datetime import timedelta
from pathlib import PureWindowsPath

LABELS = {
    "code": "写代码",
    "pair": "AI 结对",
    "terminal": "终端",
    "forum": "逛论坛",
    "paper": "读新闻",
    "book": "看文档",
    "chart": "看盘",
    "movie": "看视频",
    "music": "听歌",
    "chat": "聊天",
    "game": "玩游戏",
    "coffee": "夜间咖啡",
    "build": "编译中",
    "success": "构建成功",
    "bug": "调试排错",
    "commit": "提交代码",
    "server": "服务器维护",
    "think": "思考",
    "study": "考试刷题",
    "research": "读论文",
    "puzzle": "算法练习",
}
APPS = {
    "code": "code code-insiders devenv idea64 pycharm64 clion64 goland64 webstorm64 rider64 sublime_text eclipse vim nvim",
    "pair": "chatgpt codex cursor antigravity windsurf claude",
    "terminal": "windowsterminal powershell pwsh cmd conhost wezterm-gui alacritty",
    "server": "xshell mobaxterm oxideterm putty winscp securecrt termius",
    "book": "acrord32 acrobat sumatrapdf winword wps zotero obsidian notion",
    "music": "cloudmusic qqmusic spotify foobar2000",
    "movie": "vlc mpv potplayermini64 bilibili",
    "chat": "wechat weixin qq telegram ayugram discord slack teams ms-teams",
    "chart": "tdxw ths hexin eastmoney",
    "game": "minecraft.windows dota2 leagueoflegends cs2 genshinimpact yuanShen",
}
PROCESS = {exe.lower() + ".exe": mode for mode, names in APPS.items() for exe in names.split()}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "vivaldi.exe", "opera.exe"}
TOPICS = {
    "pair": ("codex", "chatgpt", "claude.ai", "github copilot"),
    "puzzle": ("leetcode", "力扣", "牛客", "nowcoder", "acwing", "洛谷", "代码随想录"),
    "study": (
        "粉笔",
        "公务员",
        "行测",
        "申论",
        "考研",
        "研招网",
        "中国大学mooc",
        "东奥",
        "背单词",
        "扇贝单词",
    ),
    "research": (
        "hugging face",
        "huggingface",
        "modelscope",
        "魔搭社区",
        "arxiv",
        "dblp",
        "openreview",
        "google scholar",
        "谷歌学术",
        "强化学习",
        "deep reinforcement learning",
        "papers with code",
    ),
    "server": (
        "openwrt",
        "群晖",
        "synology",
        "truenas",
        "immortalwrt",
        "luci -",
        "proxmox",
        "grafana",
        "cloudflare dashboard",
        "cloudflare one",
        "宝塔面板",
        "1panel",
    ),
    "book": (
        "文档",
        "documentation",
        "docs.",
        ".pdf",
        "bookstack",
        "看云",
        "net-snmp",
        "dpdk",
        "man pages",
        "linux kernel",
        "cppreference",
        "read the docs",
    ),
    "forum": (
        "github",
        "v2ex",
        "掘金",
        "stack overflow",
        "hacker news",
        "reddit",
        "知乎",
        "论坛",
        "linux do",
        "csdn",
        "博客园",
        "cnblogs",
        "segmentfault",
        "思否",
        "开源中国",
        "oschina",
        "freebuf",
        "amobbs",
        "稀土掘金",
        "linux.do",
        "sourceforge",
    ),
    "chart": ("游资动向", "东方财富", "同花顺", "雪球", "tradingview"),
    "paper": ("新闻", "资讯", "快讯", "solidot", "36氪", "it之家", "机器之心", "量子位"),
    "movie": ("bilibili", "哔哩哔哩", "youtube", "netflix"),
    "music": ("网易云音乐", "spotify", "qq音乐"),
}
DEFAULT_RULES = {word: mode for mode, words in TOPICS.items() for word in words}


def website_rules(saved, complete=False):
    """Before 2.1.1 the vault held overrides, not the complete ordered list."""
    rules = {word.lower(): mode for word, mode in saved.items() if word and mode in LABELS}
    if not complete:
        for word, mode in DEFAULT_RULES.items():
            rules.setdefault(word, mode)
    return rules


EVENTS = ("build", "success", "bug", "commit", "server", "think", "code", "pair")
SAMPLE_SECONDS = 3


class LastInput(ct.Structure):
    _fields_ = [("size", wt.UINT), ("tick", wt.DWORD)]


def classify(exe, title="", idle=0, rules=None, infer=False):
    exe = exe.lower()
    if idle >= 300:
        return "nap"
    if exe in BROWSERS:
        lower = title.lower()
        for keyword, mode in (DEFAULT_RULES if rules is None else rules).items():
            if keyword and keyword.lower() in lower and mode in LABELS:
                return mode
        return "think" if infer else ""
    if exe in PROCESS:
        return PROCESS[exe]
    if infer:
        lower = exe.removesuffix(".exe") + " " + title.lower()
        for keyword, mode in (DEFAULT_RULES if rules is None else rules).items():
            if keyword and keyword.lower() in lower and mode in LABELS:
                return mode
        for mode, names in APPS.items():
            if any(len(name) >= 4 and name.lower() in lower for name in names.split()):
                return mode
        return "think"
    return ""


def sample(cfg):
    if not cfg["sense"]:
        return ""
    u, k = ct.windll.user32, ct.windll.kernel32
    u.GetForegroundWindow.restype = wt.HWND
    hwnd = wt.HWND(u.GetForegroundWindow())
    pid = wt.DWORD()
    if not hwnd or not u.GetWindowThreadProcessId(hwnd, ct.byref(pid)) or pid.value == os.getpid():
        return ""
    k.OpenProcess.restype = wt.HANDLE
    handle = wt.HANDLE(k.OpenProcess(0x1000, False, pid))
    if not handle:
        return ""
    try:
        buf = ct.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(handle, 0, buf, ct.byref(size)):
            return ""
        exe = PureWindowsPath(buf.value).name.lower()
    finally:
        k.CloseHandle(handle)
    if exe in cfg["excluded"]:
        return ""
    info = LastInput(ct.sizeof(LastInput), 0)
    idle = ((k.GetTickCount() - info.tick) & 0xFFFFFFFF) / 1000 if u.GetLastInputInfo(ct.byref(info)) else 0
    title = ""
    if ((exe in BROWSERS and cfg["titles"]) or (exe not in BROWSERS and cfg.get("app_titles", False))) and idle < 300 and u.GetForegroundWindow() == hwnd.value:
        text = ct.create_unicode_buffer(384)
        u.GetWindowTextW(hwnd, text, len(text))
        title = text.value
    return classify(exe, title, idle, cfg["rules"], cfg.get("infer_apps", True))


class Routine:
    """Aggregate seconds per local day/hour. Never store titles, paths or process names."""

    def __init__(self, buckets):
        self.buckets = buckets
        self.last = ""
        self.current = ""
        self.elapsed = 0

    def reset(self):
        self.last = self.current = ""
        self.elapsed = 0

    def prune(self, dt):
        cutoff = (dt.date() - timedelta(days=27)).isoformat()
        for day in list(self.buckets):
            if day < cutoff:
                del self.buckets[day]

    def observe(self, mode, dt, learn):
        if mode != self.last:
            self.reset()
            self.last = mode
            return
        self.current = mode
        self.elapsed += SAMPLE_SECONDS
        if learn and mode in LABELS:
            hours = self.buckets.setdefault(dt.date().isoformat(), {})
            counts = hours.setdefault(str(dt.hour), {})
            counts[mode] = counts.get(mode, 0) + SAMPLE_SECONDS

    def habit(self, dt):
        votes = Counter()
        for day, hours in self.buckets.items():
            if day < dt.date().isoformat():
                top = Counter(hours.get(str(dt.hour), {})).most_common(1)
                if top and top[0][1] >= 300:
                    votes[top[0][0]] += 1
        best = votes.most_common(1)
        return best[0][0] if best and best[0][1] >= 3 and best[0][1] * 2 > sum(votes.values()) else ""

    def pose(self, dt, learn):
        if self.current in ("code", "pair", "server", "terminal"):
            if (dt.hour >= 23 or dt.hour < 6) and self.elapsed % 60 < 7:
                return "coffee"
            if self.elapsed % 45 >= 39:
                return "think"
        if not self.current and not self.last and learn and dt.second < 8:
            return self.habit(dt)
        return self.current


# Fixed one-bit events, confined to this Windows session and installation.
# No network socket, command strings, repository paths or shell execution.
def event_name(key, kind):
    return f"Local\\Xiaoman-{key}-{kind}"


def signal(key, kind):
    if kind not in EVENTS:
        return False
    k = ct.windll.kernel32
    k.OpenEventW.restype = wt.HANDLE
    h = wt.HANDLE(k.OpenEventW(2, False, event_name(key, kind)))
    if not h:
        return False
    try:
        return bool(k.SetEvent(h))
    finally:
        k.CloseHandle(h)


class EventBridge:
    def __init__(self, key):
        self.key = key
        self.handles = {}

    def enable(self, value):
        self.close()
        if value:
            k = ct.windll.kernel32
            k.CreateEventW.restype = wt.HANDLE
            for kind in EVENTS:
                h = wt.HANDLE(k.CreateEventW(None, False, False, event_name(self.key, kind)))
                if not h:
                    self.close()
                    return False
                self.handles[kind] = h
        return True

    def poll(self):
        result = ""
        for kind, h in self.handles.items():
            if ct.windll.kernel32.WaitForSingleObject(h, 0) == 0:
                result = kind
        return result

    def close(self):
        for h in self.handles.values():
            ct.windll.kernel32.CloseHandle(h)
        self.handles.clear()
