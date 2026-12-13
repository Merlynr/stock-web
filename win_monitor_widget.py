"""Windows 置顶桌面监控浮窗（纯标准库 tkinter，零第三方依赖）。

用于接收远程/本地 stock-web 服务的异动告警、准入关注推送与持仓实时盈亏。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from typing import Any

try:
    import winsound
except ImportError:  # 非 Windows 环境或单测环境
    winsound = None  # type: ignore[assignment]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "win_widget_config.json")
DEFAULT_SERVER_URL = "https://stock.taiche.eu.org"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StockMonitorWidget/1.0"


def normalize_base_url(url: str) -> str:
    raw = str(url or "").strip().rstrip("/")
    if not raw:
        return DEFAULT_SERVER_URL
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw


def load_widget_config(path: str = CONFIG_PATH) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "server_url": DEFAULT_SERVER_URL,
        "poll_seconds": 30,
        "sound": True,
        "alpha": 0.92,
        "x": None,
        "y": None,
    }
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    cfg["server_url"] = normalize_base_url(str(cfg.get("server_url") or DEFAULT_SERVER_URL))
    return cfg


def save_widget_config(cfg: dict[str, Any], path: str = CONFIG_PATH) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def fetch_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def alert_key(alert: dict[str, Any]) -> str:
    return f"{alert.get('code', '')}:{alert.get('kind', '')}:{alert.get('time', '')}:{alert.get('signal', '')}"


def extract_new_alerts(alerts: list[dict[str, Any]], seen_keys: set[str]) -> list[dict[str, Any]]:
    """返回本次新增告警并更新 seen_keys（保持最新在前）。"""
    new_items: list[dict[str, Any]] = []
    for a in alerts:
        k = alert_key(a)
        if k not in seen_keys:
            seen_keys.add(k)
            new_items.append(a)
    if len(seen_keys) > 400:
        keep = {alert_key(a) for a in alerts[:120]}
        seen_keys.clear()
        seen_keys.update(keep)
    return new_items


def format_position_line(p: dict[str, Any]) -> str:
    code = str(p.get("code") or "")
    name = str(p.get("name") or code)
    cur = p.get("current_price") or "-"
    pnl = float(p.get("pnl_pct") or 0.0)
    tp1 = p.get("tp1") or "-"
    sl = p.get("stop_loss") or "-"
    return f"{name}({code}) 现:{cur} {pnl:+.2f}%  盈1:{tp1} 损:{sl}"


def format_alert_line(a: dict[str, Any]) -> str:
    t = str(a.get("time") or "--:--:--")
    name = str(a.get("name") or "")
    code = str(a.get("code") or "")
    sig = str(a.get("signal") or "")
    detail = str(a.get("detail") or "")
    return f"[{t}] {name}({code}) {sig}\n  {detail}"


class MonitorWidgetApp:
    def __init__(self, initial_url: str | None = None) -> None:
        import tkinter as tk

        self.tk = tk
        self.cfg = load_widget_config()
        if initial_url:
            self.cfg["server_url"] = normalize_base_url(initial_url)

        self.root = tk.Tk()
        self.root.title("游资监控浮窗")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", float(self.cfg.get("alpha") or 0.92))
        self.root.configure(bg="#0d1117", highlightbackground="#30363d", highlightthickness=1)

        self.collapsed = False
        self.settings_open = False
        self.seen_keys: set[str] = set()
        self.initialized_alerts = False
        self.flash_ticks = 0
        self._drag_x = 0
        self._drag_y = 0

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w, h = 390, 440
        x = self.cfg.get("x") if isinstance(self.cfg.get("x"), int) else max(20, sw - w - 24)
        y = self.cfg.get("y") if isinstance(self.cfg.get("y"), int) else max(20, sh - h - 64)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self._build_ui()
        self._schedule_poll(150)

    def _build_ui(self) -> None:
        tk = self.tk
        # 顶部拖动标题栏
        self.header = tk.Frame(self.root, bg="#161b22", height=32)
        self.header.pack(fill="x")
        self.header.bind("<Button-1>", self._start_drag)
        self.header.bind("<B1-Motion>", self._on_drag)

        self.title_lbl = tk.Label(
            self.header, text="● 游资监控 · 连接中", fg="#ffd740", bg="#161b22",
            font=("Microsoft YaHei UI", 9, "bold"), anchor="w", padx=8,
        )
        self.title_lbl.pack(side="left", fill="x", expand=True)
        self.title_lbl.bind("<Button-1>", self._start_drag)
        self.title_lbl.bind("<B1-Motion>", self._on_drag)

        btn_cfg = dict(bg="#21262d", fg="#c9d1d9", bd=0, padx=6, pady=2, font=("Microsoft YaHei UI", 8), cursor="hand2")
        self.btn_scan = tk.Button(self.header, text="扫描", command=self._manual_scan, **btn_cfg)
        self.btn_scan.pack(side="right", padx=2, pady=4)

        self.btn_close = tk.Button(self.header, text="✕", command=self._on_close, **btn_cfg)
        self.btn_close.pack(side="right", padx=(2, 4), pady=4)

        self.btn_collapse = tk.Button(self.header, text="收起", command=self._toggle_collapse, **btn_cfg)
        self.btn_collapse.pack(side="right", padx=2, pady=4)

        self.btn_alpha = tk.Button(self.header, text="透", command=self._toggle_alpha, **btn_cfg)
        self.btn_alpha.pack(side="right", padx=2, pady=4)

        self.btn_set = tk.Button(self.header, text="⚙", command=self._toggle_settings, **btn_cfg)
        self.btn_set.pack(side="right", padx=2, pady=4)

        # 主体容器
        self.body = tk.Frame(self.root, bg="#0d1117")
        self.body.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        # 设置折叠栏
        self.set_frame = tk.Frame(self.body, bg="#161b22", padx=6, pady=6)
        tk.Label(self.set_frame, text="服务地址:", fg="#8b949e", bg="#161b22", font=("Microsoft YaHei UI", 8)).pack(side="left")
        self.url_var = tk.StringVar(value=self.cfg["server_url"])
        tk.Entry(self.set_frame, textvariable=self.url_var, bg="#0d1117", fg="#f0f6fc", insertbackground="#fff", bd=1, width=28, font=("Consolas", 8)).pack(side="left", padx=4)
        self.sound_var = tk.BooleanVar(value=bool(self.cfg.get("sound", True)))
        tk.Checkbutton(self.set_frame, text="提示音", variable=self.sound_var, fg="#c9d1d9", bg="#161b22", selectcolor="#0d1117", font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Button(self.set_frame, text="保存", command=self._save_settings, bg="#238636", fg="#fff", bd=0, padx=6, pady=2, font=("Microsoft YaHei UI", 8)).pack(side="right")

        # 持仓摘要区
        self.pos_lbl = tk.Label(self.body, text="我的持仓", fg="#82b1ff", bg="#0d1117", font=("Microsoft YaHei UI", 8, "bold"), anchor="w")
        self.pos_lbl.pack(fill="x", pady=(2, 2))
        self.pos_box = tk.Text(
            self.body, height=4, bg="#12161d", fg="#e6edf3", bd=0, padx=6, pady=4,
            font=("Microsoft YaHei UI", 8), wrap="word", state="disabled",
        )
        self.pos_box.pack(fill="x", pady=(0, 6))

        # 实时异动与准入告警流
        self.alert_hdr = tk.Label(self.body, text="异动 & 准入关注推送", fg="#ffd740", bg="#0d1117", font=("Microsoft YaHei UI", 8, "bold"), anchor="w")
        self.alert_hdr.pack(fill="x", pady=(0, 2))
        self.alert_box = tk.Text(
            self.body, bg="#12161d", fg="#e6edf3", bd=0, padx=6, pady=4,
            font=("Microsoft YaHei UI", 8), wrap="word", state="disabled",
        )
        self.alert_box.pack(fill="both", expand=True)
        self.alert_box.tag_configure("up", foreground="#ff7b72")
        self.alert_box.tag_configure("down", foreground="#56d364")
        self.alert_box.tag_configure("info", foreground="#ffd740")

    def _start_drag(self, event: Any) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: Any) -> None:
        x = self.root.winfo_x() + event.x - self._drag_x
        y = self.root.winfo_y() + event.y - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _toggle_collapse(self) -> None:
        self.collapsed = not self.collapsed
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if self.collapsed:
            self.body.pack_forget()
            self.btn_collapse.config(text="展开")
            self.root.geometry(f"390x34+{x}+{y}")
        else:
            self.body.pack(fill="both", expand=True, padx=8, pady=(4, 8))
            self.btn_collapse.config(text="收起")
            self.root.geometry(f"390x440+{x}+{y}")

    def _toggle_alpha(self) -> None:
        cur = float(self.cfg.get("alpha") or 0.92)
        nxt = 0.72 if cur > 0.85 else 0.95
        self.cfg["alpha"] = nxt
        self.root.attributes("-alpha", nxt)
        save_widget_config(self.cfg)

    def _toggle_settings(self) -> None:
        self.settings_open = not self.settings_open
        if self.settings_open:
            self.set_frame.pack(fill="x", before=self.pos_lbl, pady=(0, 6))
        else:
            self.set_frame.pack_forget()

    def _save_settings(self) -> None:
        self.cfg["server_url"] = normalize_base_url(self.url_var.get())
        self.cfg["sound"] = bool(self.sound_var.get())
        self.url_var.set(self.cfg["server_url"])
        save_widget_config(self.cfg)
        self.initialized_alerts = False
        self.seen_keys.clear()
        self._toggle_settings()
        self._poll_once()

    def _on_close(self) -> None:
        self.cfg["x"] = self.root.winfo_x()
        self.cfg["y"] = self.root.winfo_y()
        save_widget_config(self.cfg)
        self.root.destroy()

    def _manual_scan(self) -> None:
        self.btn_scan.config(state="disabled", text="扫...")
        base = self.cfg["server_url"]

        def _work() -> None:
            try:
                fetch_json(f"{base}/api/monitor/scan", method="POST", payload={"force_pool": True}, timeout=20.0)
            except Exception:
                pass
            self.root.after(0, lambda: (self.btn_scan.config(state="normal", text="扫描"), self._poll_once()))

        threading.Thread(target=_work, daemon=True).start()

    def _schedule_poll(self, delay_ms: int) -> None:
        self.root.after(delay_ms, self._poll_once)

    def _poll_once(self) -> None:
        base = self.cfg["server_url"]

        def _work() -> None:
            try:
                st = fetch_json(f"{base}/api/monitor/state", timeout=8.0)
                pos = fetch_json(f"{base}/api/positions", timeout=8.0)
                self.root.after(0, lambda: self._apply_data(st, pos))
            except Exception as e:
                err_msg = str(e)
                self.root.after(0, lambda: self._apply_error(err_msg))

        threading.Thread(target=_work, daemon=True).start()

    def _apply_error(self, msg: str) -> None:
        self.title_lbl.config(text="● 连接失败（检查地址/网络）", fg="#ff7b72")
        self._set_text(self.alert_box, f"无法连接 {self.cfg['server_url']}\n{msg}")
        self._schedule_poll(30000)

    def _apply_data(self, st: dict[str, Any], pos: dict[str, Any]) -> None:
        mkt = str(st.get("market_status") or ("盘中" if st.get("trading_session") else "休市中"))
        last_scan = str(st.get("last_scan") or "-")
        pos_list = pos.get("list") or []
        alerts = st.get("alerts") or []

        new_alerts = extract_new_alerts(alerts, self.seen_keys)
        if not self.initialized_alerts:
            self.initialized_alerts = True
            new_alerts = []

        if new_alerts:
            self.flash_ticks = 6
            self._flash_title()
            if self.cfg.get("sound") and winsound is not None:
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    pass

        title_color = "#56d364" if st.get("trading_session") else "#ffd740"
        self.title_lbl.config(
            text=f"● {mkt} | 持仓:{len(pos_list)} | 扫描:{last_scan}",
            fg=title_color,
        )

        pos_text = "\n".join(format_position_line(p) for p in pos_list) if pos_list else "暂无持仓（在网页端录入后此处自动同步）"
        self._set_text(self.pos_box, pos_text)

        self.alert_box.config(state="normal")
        self.alert_box.delete("1.0", "end")
        if not alerts:
            self.alert_box.insert("end", "暂无异动/准入关注告警（盘中自动接收推送）", "info")
        else:
            for a in alerts[:15]:
                direction = str(a.get("direction") or "")
                tag = "down" if ("风险" in direction or "止损" in direction) else ("up" if ("拉升" in direction or "准入" in direction or "止盈" in direction) else "info")
                self.alert_box.insert("end", format_alert_line(a) + "\n\n", tag)
        self.alert_box.config(state="disabled")

        interval_ms = (int(self.cfg.get("poll_seconds") or 30) * 1000) if st.get("trading_session") else 120000
        self._schedule_poll(interval_ms)

    def _flash_title(self) -> None:
        if self.flash_ticks <= 0:
            self.header.config(bg="#161b22")
            self.title_lbl.config(bg="#161b22")
            return
        bg = "#5c1d1d" if self.flash_ticks % 2 == 1 else "#161b22"
        self.header.config(bg=bg)
        self.title_lbl.config(bg=bg)
        self.flash_ticks -= 1
        self.root.after(450, self._flash_title)

    @staticmethod
    def _set_text(widget: Any, text: str) -> None:
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.config(state="disabled")

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    arg_url = sys.argv[1] if len(sys.argv) > 1 else None
    MonitorWidgetApp(initial_url=arg_url).run()
