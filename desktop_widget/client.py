"""小满 Windows 客户端。网络线程只通过队列向 Tk 主线程交付结果。"""

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
import winsound
from sounds import chime
from collections import OrderedDict
from datetime import datetime
from tkinter import messagebox

from activity import Activity, current_period, fit, work_area
from buddy import KEY, Buddy
from companion import signal
from life import Life, outfit
from pet_sync import PetSync, read_marks, receipt_key
from treasure import TreasureHunt, open_treasure_dialog
from pet_data import (
    CST,
    RISK,
    Mood,
    Store,
    account_summary,
    address,
    category,
    diagnose,
    fetch,
    live_alerts,
    notification_candidates,
    portfolio,
    position_quote_ok,
    retry_delay,
    urgent,
)
from preferences import Preferences
from shell_ui import Tray
from updater import Updater
from xiaoman import GRID, INK, MILK, MODES, Pet

RED = "#ad3521"
GOLD = "#ffd273"
PAPER = "#fff7e4"
GREEN = "#33634b"
FONT = "Microsoft YaHei UI"
# Logical pixels at 1x. Scale the entire desktop overlay, including text.
OVERLAY_W = 144
SPRITE_Y = 36
OVERLAY_H = SPRITE_Y + GRID[1] + 2
FOOT_Y = SPRITE_Y + 61


def label(parent, text, fg=INK, size=10, **kw):
    return tk.Label(parent, text=text, fg=fg, bg=parent["bg"], font=(FONT, size, "bold"), **kw)


def button(parent, text, cmd, bg=GOLD):
    return tk.Button(
        parent,
        text=text,
        command=cmd,
        bg=bg,
        fg=INK,
        relief="flat",
        activebackground="#f5b845",
        cursor="hand2",
        font=(FONT, 9, "bold"),
        padx=6,
        pady=4,
    )


def bar(parent):
    row = tk.Frame(parent, bg=parent["bg"])
    row.pack(fill="x", padx=10, pady=4)
    return row


def display_key(item):
    return item.get("id") or item.get("code") or item.get("name")


class Client(Preferences, Pet):
    def __init__(self, root, store):
        self.store = store
        self.cfg = store.cfg
        self.center = self.settings = self.detail = self.trade = None
        self.studio = self.options = self.journal = self.backpack = None
        self.commands = queue.Queue()
        self.tray = Tray(self.commands)
        self.hidden = self.full_hidden = self.in_full = False
        self.full_override = False
        self.hide_deadline = 0
        self.full_check = 0
        self.errors = 0
        self.catching_up = False
        self.checked = "尚未检测"
        self.sync_status = "等待连接"
        self.next_minute = time.monotonic() + 60
        self.next_treasure_minute = time.monotonic() + 60
        self.treasure_queue = []
        self.reset_sync()
        self.updater = Updater()
        self.closing = False
        self.report_status = "等待连接"
        self.trading = self.paused = False
        self.sample = None
        self.error = "正在连接…"
        self.scan = self.status = ""
        self.positions, self.watch, self.indices, self.reviews, self.trades = [], [], [], [], []
        self.mood = Mood(self.cfg)
        self.mode = "idle"
        self.risk_until = 0
        self.frame = 0
        self.cache = OrderedDict()
        self.activity = Activity(time.monotonic())
        self.hover = self.pressed = self.stroked = self.moved = False
        self.hold_timer = None
        self.hover_timer = None
        self.quiet_until = self.next_ordinary = 0
        self.press_kind = ""
        self.press_target = None
        self.tip_priority = False
        self.last_pose = None
        self.jump_until = 0
        self.bounds_check = 0
        self.snooze = False
        self.click = self.hide = None
        self.target = None
        self.jobs = queue.Queue()
        self.generation = 0
        self.busy = set()
        self.next_poll = self.next_market = 0
        self.market_error = self.pos_error = ""
        self.root = root
        self.buddy = Buddy(self)
        root.title("小满 · 像素小金牛")
        root.overrideredirect(True)
        key = "#ff00ff"
        root.attributes("-topmost", True, "-transparentcolor", key)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = self.cfg["x"], self.cfg["y"]
        scale = self.cfg["pet_scale"]
        self.scale = tk.IntVar(root, scale)
        width, height = OVERLAY_W * scale, OVERLAY_H * scale
        if not isinstance(x, int):
            x = max(0, sw - width - 36)
        if not isinstance(y, int):
            y = max(0, sh - height - 77)
        self.area = work_area(x + width // 2, y + height // 2)
        x, y = fit(self.area, x, y, width, height)
        root.geometry(f"{width}x{height}+{x}+{y}")
        c = self.canvas = tk.Canvas(root, bg=key, highlightthickness=0)
        c.pack()
        self.sprite = c.create_image(0, 0, anchor="n")
        self.panel = c.create_rectangle(0, 0, 0, 0, fill=MILK, outline=INK, tags="tip")
        self.tail = c.create_polygon(0, 0, 0, 0, 0, 0, fill=MILK, outline=INK, tags="tip")
        self.header = c.create_text(0, 0, fill=RED, tags="tip")
        self.message = c.create_text(0, 0, fill=INK, tags="tip")
        self.dot = c.create_oval(0, 0, 0, 0, fill=RED, outline=MILK, tags="badge")
        self.number = c.create_text(0, 0, fill="white", tags="badge")
        self.tip_text = ("", "")
        self.menu = tk.Menu(root, tearoff=False, font=(FONT, 10))
        self.size_menu = tk.Menu(self.menu, tearoff=False, font=(FONT, 10))
        for n, name in enumerate(("迷你", "适中", "原版"), 1):
            self.size_menu.add_radiobutton(
                label=f"{name}   {GRID[0] * n} × {GRID[1] * n}",
                variable=self.scale,
                value=n,
                command=self.resize_pet,
            )
        self.layout_overlay()
        c.bind("<Button-3>", self.popup)
        c.bind("<Button-1>", self.press)
        c.bind("<B1-Motion>", self.drag)
        c.bind("<ButtonRelease-1>", self.release)
        c.bind("<Double-Button-1>", self.double)
        c.bind("<Enter>", self.approach)
        c.bind("<Leave>", self.leave)
        root.protocol("WM_DELETE_WINDOW", self.exit)
        self.badge()
        self.hide_tip()
        self.tick()
        self.pump()

    def reset_sync(self):
        self.pet_sync = PetSync(self.store)
        self.life = Life(self.store.life, self.store.device if self.store.sync_diary else None)
        self.treasure = TreasureHunt(self.store.life)

    def sync_tick(self, now):
        if self.pet_sync.poll(now):
            if self.life.days is not self.store.life["days"]:
                self.life = Life(self.store.life, self.store.device)
                self.treasure = TreasureHunt(self.store.life)
                if self.journal:
                    self.refresh_journal()
                if self.backpack and hasattr(self, "refresh_backpack"):
                    self.refresh_backpack()
            self.save()
            self.badge()
            if self.target and self.target.get("read"):
                self.hide_tip()
            self.render()

    def start_treasure_hunt(self, *, cosmetic=False):
        res = self.treasure.start_hunt(cosmetic=cosmetic)
        if res.get("kind") == "blocked":
            return res
        self.pet_sync.next = 0
        self.save()
        if not self.silent() and not self.snooze and not self.risk_until:
            self.treasure_queue = [
                ("explore_find", 2.0, None),
                ("explore_dig", 4.0, None),
                ("explore_found", 3.0, (res["title"], res["detail"])),
            ]
            self.advance_treasure(time.monotonic())
        return res

    def advance_treasure(self, now):
        if not self.treasure_queue:
            return
        if self.risk_until or (self.pressed and self.moved) or self.snooze or self.hidden or self.full_hidden:
            self.treasure_queue.clear()
            return
        if not self.activity.action or now >= self.activity.until:
            scene, duration, tip = self.treasure_queue.pop(0)
            self.activity.play(scene, now, duration)
            if tip:
                self.bubble(tip[0], tip[1])

    def save(self):
        try:
            self.store.save()
        except OSError:
            messagebox.showerror("小满", "配置保存失败，请检查文件夹写入权限和磁盘空间。", parent=self.root)

    def exit(self):
        self.closing = True
        self.tray.stop()
        self.buddy.bridge.close()
        self.save()
        self.root.destroy()

    def approach(self, e):
        self.hover = True
        if self.cfg["hover_summary"] and not self.target and not self.snooze and not self.pressed:
            self.hover_timer = self.root.after(700, self.hover_summary)

    def hover_summary(self):
        self.hover_timer = None
        if self.hover and not self.target and not self.pressed and not self.silent():
            self.activity.play("look", time.monotonic(), 1.25)
            if not self.store.pending():
                self.summary()

    def leave(self, e):
        self.hover = False
        self.cancel_timer("hover_timer")

    def cancel_timer(self, field):
        timer = getattr(self, field)
        if timer is not None:
            self.root.after_cancel(timer)
            setattr(self, field, None)

    def hit(self):
        tags = self.canvas.gettags("current")
        if "tip" in tags:
            return "tip"
        if "badge" in tags:
            return "badge"
        return "pet" if self.sprite in self.canvas.find_withtag("current") else ""

    def stroke(self):
        self.hold_timer = None
        if self.pressed and not self.moved and not self.snooze and not self.silent():
            self.stroked = True
            self.life.record("pet")
            self.activity.play("heart", time.monotonic(), 1.8)
            self.save()

    def press(self, e):
        self.skip = False
        self.pressed = True
        self.stroked = False
        self.press_kind = self.hit()
        self.press_target = self.target
        self.cancel_timer("hover_timer")
        self.cancel_timer("hold_timer")
        super().press(e)
        if self.press_kind == "pet" and not self.snooze and not self.silent():
            self.hold_timer = self.root.after(500, self.stroke)

    def drag(self, e):
        if not self.pressed or self.press_kind != "pet":
            return
        super().drag(e)
        if self.moved:
            self.cancel_timer("hold_timer")
            self.cancel_timer("click")
            self.activity.cancel(time.monotonic())

    def constrain(self):
        x, y = self.root.winfo_x(), self.root.winfo_y()
        width, height = OVERLAY_W * self.scale.get(), OVERLAY_H * self.scale.get()
        self.area = work_area(x + width // 2, y + height // 2)
        nx, ny = fit(self.area, x, y, width, height)
        if (nx, ny) != (x, y):
            self.root.geometry(f"+{nx}+{ny}")
        return nx, ny

    def release(self, e):
        if not self.pressed:
            return
        self.pressed = False
        self.cancel_timer("hold_timer")
        if self.moved:
            self.root.update_idletasks()
            x, y = self.constrain()
            self.cfg.update(x=x, y=y)
            self.save()
        elif self.press_kind != self.hit() or self.stroked:
            return
        elif self.skip and self.press_kind == "pet":
            if not self.snooze:
                self.life.record("pet")
                self.activity.play("heart", time.monotonic(), 1.8)
                self.save()
        elif self.press_kind == "tip" and self.press_target is self.target:
            if self.target and "news_id" in self.target:
                self.buddy.open(4, self.target["news_id"])
            elif self.target:
                self.show_detail(self.target)
            elif self.error:
                self.configure()
            else:
                self.open_center()
        elif self.press_kind == "badge":
            self.open_center()
        elif self.press_kind == "pet":
            self.cancel_timer("click")
            self.click = self.root.after(ctypes.windll.user32.GetDoubleClickTime(), self.single_click)

    def single_click(self):
        self.click = None
        self.summary(manual=True)

    def double(self, e):
        self.press(e)
        if self.press_kind == "pet":
            self.cancel_timer("hold_timer")
            self.cancel_timer("click")
            self.skip = True

    def popup(self, e):
        # Windows can dispatch the selection after tk_popup returns. Keep
        # the Tcl callbacks alive until the next time the menu is opened.
        menu = self.menu
        menu.delete(0, "end")
        for title, cmd in [
            ("小满的情报站", self.open_center),
            ("设置中心", self.open_options),
            ("陪伴日记", self.open_diary),
            ("寻宝背包", lambda: open_treasure_dialog(self)),
            ("显示小满" if self.hidden else "隐藏到托盘", self.toggle_hidden),
            ("连接设置", self.configure),
            ("持仓交易 (建仓/买卖)", self.open_trade_dialog),
            ("资讯阅读", lambda: self.buddy.open(4)),
            ("异动记录", lambda: self.open_messages("异动")),
            ("建仓候选", lambda: self.open_messages("建仓候选")),
            ("行为感知与网站分类", self.buddy.open),
            ("暂停行为感知" if self.cfg["sense"] else "开启行为感知", self.buddy.switch),
            ("唤醒" if self.snooze else "休眠（仍接收重要消息）", self.sleep),
            ("开启声音" if not self.cfg["sound"] else "静音", lambda: self.toggle("sound")),
            ("结束临时免打扰" if self.quiet_until > time.monotonic() else "安静 30 分钟", self.pause_tips),
            ("显示金额" if self.cfg["privacy"] else "隐藏金额", lambda: self.toggle("privacy")),
            ("立即刷新", self.refresh),
            ("退出小满", lambda: self.root.after_idle(self.exit)),
        ]:
            menu.add_command(label=title, command=cmd)
        menu.insert_cascade(2, label="桌宠大小", menu=self.size_menu)
        menu.insert_command(
            3,
            label="切换到固定位置" if self.cfg["roaming"] else "开启自由活动",
            command=self.toggle_roaming,
        )
        self.activity.cancel(time.monotonic())
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def toggle_roaming(self):
        self.cfg["roaming"] = not self.cfg["roaming"]
        x, y = self.constrain()
        self.cfg.update(x=x, y=y)
        self.activity.cancel(time.monotonic())
        self.activity.next_idle = time.monotonic() + 1
        self.save()

    def layout_overlay(self):
        c = self.canvas
        s = self.scale.get()
        c.configure(width=OVERLAY_W * s, height=OVERLAY_H * s)
        mid = OVERLAY_W // 2
        for item, coords in (
            (self.sprite, (mid, SPRITE_Y)),
            (self.panel, (2, 1, OVERLAY_W - 2, 29)),
            (self.tail, (mid - 6, 29, mid, 34, mid + 6, 29)),
            (self.header, (mid, 9)),
            (self.message, (mid, 21)),
            (self.dot, (114, 37, 136, 55)),
            (self.number, (125, 46)),
        ):
            c.coords(item, *(n * s for n in coords))
        for item in (self.panel, self.tail, self.dot):
            c.itemconfigure(item, width=s)
        # Negative Tk font sizes use pixels, just like the pixel-art grid.
        c.itemconfigure(self.header, font=(FONT, -8 * s, "bold"))
        c.itemconfigure(self.message, font=(FONT, -8 * s))
        c.itemconfigure(self.number, font=(FONT, -8 * s, "bold"))
        if c.itemcget("tip", "state") != "hidden":
            self.draw_tip_text()

    def resize_pet(self):
        scale = self.scale.get()
        old = self.cfg["pet_scale"]
        if old == scale:
            return
        # Keep the hoof line at grid row 61 fixed as the sprite changes size.
        width, height = OVERLAY_W * scale, OVERLAY_H * scale
        x = self.root.winfo_x() + OVERLAY_W // 2 * (old - scale)
        y = self.root.winfo_y() + FOOT_Y * (old - scale)
        x, y = fit(self.area, x, y, width, height)
        self.cfg.update(pet_scale=scale, x=x, y=y)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.layout_overlay()
        self.cache.clear()
        self.save()

    def refresh(self):
        self.next_poll = self.next_market = 0
        self.pet_sync.next = 0

    def toggle(self, key):
        self.cfg[key] = not self.cfg[key]
        self.save()
        if self.detail:
            self.close("detail")
        self.render()
        self.summary()

    def sleep(self):
        self.snooze = not self.snooze
        self.buddy.routine.reset()
        self.buddy.clear_action()
        self.hide_tip()

    def pause_tips(self):
        now = time.monotonic()
        self.quiet_until = 0 if self.quiet_until > now else now + 1800
        self.activity.cancel(now)
        self.hide_tip()

    def tick(self):
        if self.hidden or self.full_hidden:
            self.activity.stop_play(time.monotonic())
            self.root.after(500, self.tick)
            return
        if self.risk_until and time.monotonic() >= self.risk_until:
            self.risk_until = 0
            self.update_mood()
        now = time.monotonic()
        self.advance_treasure(now)
        if not self.pressed and now >= self.bounds_check and self.root.winfo_ismapped():
            self.constrain()
            self.bounds_check = now + 2
        base = "idle" if self.mode == "jump" and now >= self.jump_until else self.mode
        mode = self.activity.choose(
            now,
            base,
            roaming=self.cfg["roaming"],
            playful=self.cfg["playful"],
            snooze=self.snooze,
            busy="scan" in self.busy,
            held=self.pressed and self.moved,
            paused=bool(
                self.hover
                or self.pressed
                or self.center
                or self.settings
                or self.detail
                or self.target
                or self.studio
                or self.options
                or self.journal
                or self.backpack
                or self.silent()
            ),
            companion="" if self.silent() else self.buddy.pose(now),
            preview=self.buddy.preview if now < self.buddy.preview_until else "",
            routine=True,
            risk=bool(self.risk_until and not self.silent()),
        )
        walking = mode in ("walk", "run")
        if walking:
            x, y = self.activity.step(
                now,
                self.area,
                self.root.winfo_x(),
                self.root.winfo_y(),
                self.root.winfo_height(),
                mode,
                self.root.winfo_width(),
            )
            # Finish descending to the work-area edge before lying down.
            if y + self.root.winfo_height() < self.area[3]:
                self.activity.until = max(self.activity.until, now + 1)
                self.activity.next_idle = self.activity.until
            self.root.geometry(f"+{x}+{y}")
        if mode != self.last_pose:
            self.frame = 0
            self.last_pose = mode
        stage_idx, _ = self.life.growth_stage(self.life_date())
        equipped = tuple(self.treasure.state["equipped"])
        key = (
            mode,
            self.frame % 32,
            walking and self.activity.direction < 0,
            outfit(self.cfg["outfit"], self.life_date()),
            stage_idx,
            equipped,
        )
        if key not in self.cache:
            from PIL import ImageTk
            from xiaoman import draw_pet

            self.cache[key] = ImageTk.PhotoImage(
                draw_pet(mode, key[1] / 16, self.scale.get(), key[2], key[3], stage=stage_idx, accessories=equipped),
                master=self.root,
            )
            if len(self.cache) > 96:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        self.canvas.itemconfigure(self.sprite, image=self.cache[key])
        step = 4 if mode == "nap" else 2 if mode in ("idle", "offline", "rest") else 1
        self.frame += step
        self.root.after(63 * step, self.tick)

    def badge(self):
        count = sum(not a["read"] for a in self.store.rows)
        if self.tray.count != count:
            self.tray.badge(count)
        self.canvas.itemconfigure("badge", state="normal" if count else "hidden")
        self.canvas.itemconfigure(self.number, text=str(count) if count < 100 else "99+")

    def bubble(self, title, msg, target=None, *, priority=False, manual=False):
        if not manual and (self.silent() or (self.tip_priority and not priority)):
            return False
        self.cancel_timer("hide")
        self.target = target
        self.tip_priority = priority
        self.canvas.itemconfigure("tip", state="normal")
        self.tip_text = (title, msg)
        self.draw_tip_text()
        self.hide = self.root.after(8500 if priority else 6500, self.expire_tip)
        return True

    def draw_tip_text(self):
        title, msg = self.tip_text
        for item, text in ((self.header, title), (self.message, msg)):
            self.canvas.itemconfigure(item, text=text)
            while (
                len(text) > 2
                and self.canvas.bbox(item)[2] - self.canvas.bbox(item)[0]
                > (OVERLAY_W - 12) * self.scale.get()
            ):
                text = text[:-1]
                self.canvas.itemconfigure(item, text=text + "…")

    def expire_tip(self):
        self.hide = None
        self.hide_tip()

    def hide_tip(self):
        self.cancel_timer("hide")
        self.target = None
        self.tip_priority = False
        self.canvas.itemconfigure("tip", state="hidden")

    def totals(self):
        if self.pos_error:
            return self.pos_error
        acct = account_summary(self.positions, self.reviews, self.cfg.get("account_capital", 0.0))
        if not acct:
            return "暂无持仓" if not self.positions else "持仓报价不完整"
        total_pnl, pct, realized, unrealized = acct
        if not self.positions and realized == 0:
            return "暂无持仓"
        pct_text = f" {pct:+.2f}%" if pct is not None else ""
        if self.cfg["privacy"]:
            hint = "含已清仓，右键可显示金额" if realized != 0 else "右键可显示金额"
            return f"账户盈亏{pct_text}  ({hint})"
        cap = float(self.cfg.get("account_capital") or 0.0)
        prefix = f"总资产 {cap + total_pnl:,.2f}  ·  " if cap > 0 else ""
        return f"{prefix}账户盈亏{pct_text} ({total_pnl:+,.2f}元)  ·  持仓 {unrealized:+,.2f}  ·  已清仓 {realized:+,.2f}"

    def summary(self, manual=False):
        pending = self.store.pending()
        if pending and manual:
            self.alert_tip(pending[0], manual=True)
        elif self.error:
            self.bubble("小满 · 连接状态", self.error, manual=manual)
        elif self.snooze:
            self.hide_tip()
        else:
            if self.mode in ("eat", "watch", "market", "jump"):
                self.bubble(MODES[self.mode][0] + " · " + self.scan, self.totals(), manual=manual)
            else:
                self.bubble(self.status + " · " + self.scan, self.totals(), manual=manual)

    def alert_tip(self, a, *, manual=False):
        if category(a) in self.cfg["muted_tip"] and not manual:
            return
        return self.bubble(
            ("待确认" if urgent(a) else category(a)) + " · " + a.get("name", ""),
            a.get("signal", "点击查看详情") + "  ›",
            a,
            priority=urgent(a),
            manual=manual,
        )

    def launch(self, kind):
        if kind in self.busy:
            return
        self.busy.add(kind)
        if not hasattr(self, "request_started"):
            self.request_started = {}
        self.request_started[kind] = time.monotonic()
        if kind == "scan":
            self.activity.scan_until = time.monotonic() + 1.5
        gen = self.generation
        cursor = self.store.cursor or "initial"
        base, auth = self.cfg["server"], list(self.store.auth)
        hub_token = str(self.store.hub_token or "").strip()

        def work():
            try:
                if hub_token:
                    path = {
                        "state": "/v1/integrations/stock-web/pet-state",
                        "position": "/v1/integrations/stock-web/pet-state",
                        "market": "/v1/integrations/stock-web/market",
                        "scan": "/v1/sync/stock-web/run",
                    }[kind]
                    data = fetch(base, [], path, kind == "scan", bearer_token=hub_token)
                else:
                    path = {
                        "state": "/api/monitor/state?pet=1&cursor=" + cursor,
                        "position": "/api/positions",
                        "market": "/api/market/overview",
                        "scan": "/api/monitor/scan",
                    }[kind]
                    data = fetch(base, auth, path, kind == "scan")
                    required = {"state": "alerts", "position": "list", "market": "indices"}.get(kind)
                    if required and not isinstance(data.get(required), list):
                        raise ValueError("接口字段不完整")
                self.jobs.put((gen, kind, data, ""))
            except Exception as ex:
                msg = diagnose(ex)
                self.jobs.put((gen, kind, {}, msg))

        threading.Thread(target=work, daemon=True).start()

    def pump(self):
        # Keep optional companion integrations independent of the stock poll.
        now = time.monotonic()
        try:
            self.desktop_poll(now)
            if self.closing:
                return
            if now >= self.next_treasure_minute:
                self.next_treasure_minute = now + 60
                triggered = self.treasure.record_presence_minute(active=not self.snooze)
                self.save()
                if (
                    (triggered or self.treasure.state["ready"])
                    and self.treasure.state["auto_enabled"]
                    and not self.silent()
                    and not self.snooze
                    and not self.risk_until
                    and not self.store.pending()
                    and not self.pressed
                    and not self.treasure_queue
                    and current_period().get("auto_explore")
                ):
                    ok, _ = self.treasure.can_start_reward_hunt()
                    if ok:
                        self.start_treasure_hunt(cosmetic=False)
            self.buddy.poll(now)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, tk.TclError):
            self.buddy.sample_error = True
        try:
            self.sync_tick(now)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, tk.TclError):
            self.pet_sync.fail("无法合并本机数据", now)
        try:
            if any(now - start > 45 for start in getattr(self, "request_started", {}).values()):
                self.generation += 1
                self.busy.clear()
                self.request_started.clear()
                self.error = "连接超时，正在自动重连"
                self.next_poll = 0
            while not self.jobs.empty():
                gen, kind, data, msg = self.jobs.get_nowait()
                if gen != self.generation:
                    continue
                self.busy.discard(kind)
                getattr(self, "request_started", {}).pop(kind, None)
                self.receive(kind, data, msg)
            if time.monotonic() >= self.next_poll:
                self.launch("state")
        except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError):
            self.error = "数据格式异常，请检查服务版本"
            self.next_poll = time.monotonic() + 30
            self.mode = "offline"
            self.render()
        finally:
            if not self.closing:
                self.root.after(500 if self.hidden or self.full_hidden else 250, self.pump)

    def receive(self, kind, data, msg):
        now = time.monotonic()
        if kind == "scan":
            self.refresh()
            if msg:
                messagebox.showwarning("扫描失败", msg, parent=self.center or self.root)
            return
        if kind == "market":
            self.market_error = "指数暂不可用" if msg or not data.get("indices") else ""
            self.indices = data.get("indices", [])
            sh = next((q for q in self.indices if q.get("code") == "000001"), None)
            if self.trading and not self.error and sh and sh.get("pct", 0) <= -self.cfg["market_drop"]:
                today = datetime.now(CST).date().isoformat()
                if not any(a["kind"] == "market" and a["date"] == today for a in self.store.rows):
                    self.ingest(
                        [
                            dict(
                                kind="market",
                                event_ts=time.time(),
                                name="上证指数",
                                signal="大盘走弱",
                                pct=sh["pct"],
                                detail=f"上证指数日涨跌幅达到或低于 -{self.cfg['market_drop']:g}%",
                            )
                        ]
                    )
            self.next_market = now + (120 if self.trading else 600)
        elif kind == "position":
            self.pos_error = "持仓暂不可用" if msg else ""
            self.positions = data.get("list", []) if "list" in data else [
                dict(item.get("detail") or {}, code=item.get("entity_id"))
                for item in data.get("positions", [])
                if isinstance(item, dict)
            ]
            if isinstance(data.get("reviews"), list):
                self.reviews = data["reviews"]
            if isinstance(data.get("trades"), list):
                self.trades = data["trades"]
            self.render()
            return
        else:
            hub_mode = bool(str(self.store.hub_token or "").strip() and "positions" in data)
            if hub_mode:
                self.positions = [
                    dict(item.get("detail") or item.get("payload") or {}, code=item.get("entity_id"))
                    for item in data.get("positions", [])
                    if isinstance(item, dict) and (item.get("detail") or item.get("payload") or {}).get("action") != "remove"
                ]
                if isinstance(data.get("reviews"), list):
                    self.reviews = data["reviews"]
                if isinstance(data.get("trades"), list):
                    self.trades = data["trades"]
                converted_alerts = []
                for ev in data.get("alerts", []):
                    detail = dict(ev.get("detail") or {})
                    detail.setdefault("uid", ev.get("source_event_id") or str(ev.get("id")))
                    detail.setdefault("alert_id", detail["uid"])
                    detail.setdefault("name", detail.get("name") or ev.get("source"))
                    detail.setdefault("signal", detail.get("signal") or ev.get("summary"))
                    detail.setdefault("kind", detail.get("kind") or ev.get("event_type", "").removeprefix("stock."))
                    if ev.get("event_type") == "stock.brief":
                        detail.setdefault("report_day", detail.get("day") or detail.get("trading_date"))
                    if not detail.get("event_ts") and ev.get("occurred_at"):
                        detail["event_ts"] = datetime.fromisoformat(ev["occurred_at"]).timestamp()
                    converted_alerts.append(detail)
                data = {
                    **data,
                    "alerts": converted_alerts,
                    "reports": [dict(r.get("detail") or r.get("payload") or {}) for r in data.get("reports", []) if isinstance(r, dict)],
                    "pool": data.get("pool") or [],
                    "watchlist": data.get("watchlist") or [],
                }
            self.checked = datetime.now().strftime("%H:%M:%S")
            previous_error = self.error
            self.error = msg
            self.next_poll = now + self.cfg["poll_seconds"]
            if msg:
                self.errors += 1
                self.next_poll = now + retry_delay(self.errors, self.cfg["poll_seconds"])
                self.mode = "offline"
                if not self.tip_priority:
                    self.hide_tip()
                self.render()
                return
            self.errors = 0
            if not self.trading and data.get("trading_session"):
                self.next_market = 0
            self.trading = bool(data.get("trading_session"))
            self.status = data.get("market_status") or ("盘中" if self.trading else "休市")
            self.scan = data.get("last_scan") or "等待扫描"
            snap = data.get("pet_scan") or {}
            self.sample = snap.get("ts") or data.get("last_scan")
            self.paused = not data.get("enabled", True)
            if self.paused:
                self.status = "自动监控已关闭"
            if not self.trading:
                self.next_poll = now + self.cfg["rest_seconds"]
            if now >= self.next_market:
                self.launch("market")
            quotes = {q["code"]: q for q in data.get("pool", [])}
            self.watch = [dict(w, **quotes.get(w["code"], {})) for w in data.get("watchlist", [])]
            if hub_mode:
                self.pos_error = ""
            elif snap and time.time() - snap["ts"] < 240:
                self.positions = snap["positions"]
                self.pos_error = ""
            elif not self.catching_up:
                self.launch("position")
            self.report_status = (
                "服务端读取简报失败"
                if data.get("reports_error")
                else "今天还没有简报"
                if "reports" in data
                else "需升级服务端才能接收简报"
            )
            feed = data.get("feed")
            live = data["alerts"] + data.get("reports", [])
            for report in data.get("reports", []):
                report.setdefault("report_day", report.get("day") or report.get("trading_date"))
            if feed:
                self.store.gap |= bool(feed["gap"])
                self.sync_status = (
                    "历史记录有缺口，请查看设置"
                    if self.store.gap
                    else "正在补发"
                    if feed["more"]
                    else "消息已同步"
                )
                if feed["more"]:
                    self.next_poll = now + 1
                self.ingest(
                    live + feed["items"],
                    bool(previous_error),
                    replay=self.catching_up or feed["more"],
                    cursor=feed["cursor"],
                )
                self.catching_up = feed["more"]
            else:
                self.sync_status = "消息已同步 (中台)" if hub_mode else ("补发暂不可用" if data.get("feed_error") else "旧服务端仅返回最近 80 条")
                self.ingest(live, bool(previous_error))
        self.render()

    def ingest(self, alerts, reconnected=False, replay=False, cursor=None):
        before = len(self.store.rows)
        new = self.store.merge(alerts)
        self.pet_sync.apply_reads(new)
        fresh = live_alerts([a for a in new if not a["read"]], time.time(), recovering=reconnected or replay)
        if fresh:
            row = self.life.row
            row["alerts"] = row.get("alerts", 0) + len(fresh)
            if self.store.sync_diary:
                row.setdefault("notices", []).extend(receipt_key(a) for a in fresh)
        recent = {a["kind"] for a in fresh}
        priority = any(urgent(a) for a in fresh)
        now = time.monotonic()
        if recent & RISK and not self.silent() and (priority or self.cfg["ordinary_alerts"]):
            self.activity.cancel(now)
            self.risk_until = now + 6.5
        elif not self.snooze and not self.risk_until and not self.silent():
            if priority and recent & {"pos_tp1", "pos_tp2", "price_tp"}:
                self.activity.play("coins", now, 2)
            elif self.cfg["entry_alerts"] and self.ordinary_allowed() and "dataset_admitted" in recent:
                self.activity.play("flag", now, 3)
        moved = cursor is not None and cursor != self.store.cursor
        if moved:
            self.store.cursor = cursor
        if moved or new or self.store.report_updated or before != len(self.store.rows):
            self.save()
        self.badge()
        self.update_mood()
        self.notify_alerts(fresh)

    def notify_alerts(self, fresh):
        if self.silent():
            return
        choices = notification_candidates(fresh, self.cfg["ordinary_alerts"] and self.ordinary_allowed(), self.cfg["entry_alerts"])
        if not choices:
            return
        tips = [a for a in choices if category(a) not in self.cfg["muted_tip"]]
        played = bool(tips and self.alert_tip(tips[0]))
        if self.cfg["sound"] and any(category(a) not in self.cfg["muted_sound"] for a in choices):
            chime(self.store.path.parent)
            played = True
        if played and not urgent(choices[0]):
            self.next_ordinary = time.monotonic() + 90

    def update_mood(self):
        if self.risk_until and not self.silent():
            mode = "bell"
            self.buddy.clear_action()
        elif self.error:
            mode = "offline"
        elif not self.trading:
            mode = "nap"
            self.mood = Mood(self.cfg)
        elif self.paused:
            mode = "idle"
        elif self.sample and isinstance(self.sample, (int, float)) and time.time() - self.sample > 300:
            mode = "offline"
            self.status = "扫描数据已过期"
        elif "position" in self.busy:
            return
        elif self.pos_error:
            mode = "offline"
        else:
            mode = self.mood.update(self.sample, self.positions, self.watch, self.indices)
        if mode != self.mode:
            if mode == "jump":
                self.jump_until = time.monotonic() + 2
            self.frame = 0
            if mode in ("jump", "eat", "market", "watch") and self.cfg["ordinary_alerts"] and self.ordinary_allowed():
                group = {"jump": "持仓", "eat": "持仓", "market": "大盘", "watch": "自选"}[mode]
                if group not in self.cfg["muted_tip"]:
                    if self.bubble(MODES[mode][0], MODES[mode][1]):
                        self.next_ordinary = time.monotonic() + 90
        self.mode = mode

    def close(self, which):
        win = getattr(self, which, None)
        if win:
            win.destroy()
            setattr(self, which, None)

    def window(self, which, title, width, height):
        self.close(which)
        w = tk.Toplevel(self.root, bg=PAPER)
        setattr(self, which, w)
        w.title(title)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", lambda: self.close(which))
        w.bind("<Escape>", lambda e: self.close(which))
        left, top, right, bottom = self.area
        # Tk positive font sizes follow display DPI, unlike fixed pixel geometry.
        ratio = max(1.0, self.root.winfo_fpixels("1i") / 96)
        width = min(right - left - 20, round(width * max(1, ratio * 0.81)))
        height = min(bottom - top - 56, round(height * max(1, ratio * 0.82)))
        x, y = self.root.winfo_x(), self.root.winfo_y()
        x = x - width - 10 if x - left > width + 10 else x + self.root.winfo_width() + 6
        y += self.root.winfo_height() - 43 - height
        x, y = fit((left + 6, top + 32, right - 6, bottom - 8), x, y, width, height)
        w.geometry(f"{width}x{height}+{x}+{y}")
        w.focus_force()
        return w

    def configure(self):
        w = self.window("settings", "小满 · 连接设置", 490, 525)
        label(w, "连接到 zZhuan 中台或股票监控服务", size=13).pack(pady=10)
        fields = []
        for title, value in zip(
            ("服务地址", "Client ID", "Client Secret", "中台 Token", "账户本金(元)"),
            [self.cfg["server"], *self.store.auth, self.store.hub_token, str(self.cfg.get("account_capital") or "")],
        ):
            row = bar(w)
            label(row, title, width=12, anchor="w").pack(side="left")
            f = tk.Entry(row, font=(FONT, 10), show="*" if 1 <= len(fields) <= 3 else "")
            f.insert(0, value)
            f.pack(fill="x", expand=True, pady=4)
            fields.append(f)
        label(
            w,
            "推荐填 zZhuan 中台地址 + 中台 Token（此时清空 Client ID/Secret）。\n直连 stock-web 时清空“中台 Token”。",
            GREEN,
            9,
            justify="left",
        ).pack(pady=6)

        group = tk.LabelFrame(w, text="多电脑同步 · 使用同一中台账号", bg=PAPER, fg=INK)
        group.pack(fill="x", padx=16)
        reads = tk.BooleanVar(w, self.store.sync_reads)
        diary = tk.BooleanVar(w, self.store.sync_diary)
        for title, var in (("同步行情已读、简报与风险确认", reads),
                           ("同步日记、成长经验和计划名称", diary)):
            tk.Checkbutton(group, text=title, variable=var, bg=PAPER, font=(FONT, 10)).pack(anchor="w")
        label(group, "会合并已有记录，含陪伴和专注时段。关闭后保留两端数据。", GREEN, 9,
              wraplength=420, justify="left").pack(anchor="w", padx=5, pady=3)

        def apply():
            try:
                server = address(fields[0].get())
                auth = [f.get().strip() for f in fields[1:3]]
                hub_token = fields[3].get().strip()
                cap_raw = fields[4].get().strip()
                capital = float(cap_raw) if cap_raw else 0.0
                if capital < 0:
                    raise ValueError("账户本金不能为负数")
                if any(auth) and (not all(auth) or not server.startswith("https://")):
                    raise ValueError("令牌需完整填写并使用 HTTPS")
                changed = server != self.cfg["server"] or hub_token != self.store.hub_token
                if (reads.get() or diary.get()) and (not hub_token or not server.startswith("https://")):
                    raise ValueError("多电脑同步需要 HTTPS 中台地址和中台 Token")
                if server != self.cfg["server"] and hub_token and hub_token == self.store.hub_token:
                    raise ValueError("更换服务地址时请先清空原中台 Token")
                if changed and any(auth) and any(a and a == b for a, b in zip(auth, self.store.auth)):
                    raise ValueError("更换服务地址时请先清空原令牌")
            except ValueError as ex:
                messagebox.showerror("无法保存", str(ex), parent=w)
                return
            if changed:
                if self.store.hub_token and (reads.get() or diary.get()):
                    if not messagebox.askyesno("更换中台账号", "确认将所选本机数据合并到新账号？", parent=w):
                        return
                migrated = {}
                if self.store.rows or self.store.receipts:
                    prompt = "切换后会清空旧服务的本地消息。"
                    if reads.get():
                        choice = messagebox.askyesnocancel(
                            "迁移已读标记", prompt + "\n新旧服务对应同一股票账号吗？\n"
                            "是：迁移已读和风险确认标记。\n否：清空标记。\n取消：保留当前连接。", parent=w)
                        if choice is None:
                            return
                        if choice:
                            migrated = {**self.store.receipts, **read_marks(self.store.rows)}
                    elif not messagebox.askyesno("切换服务", prompt + "继续吗？", parent=w):
                        return
                self.store.rows.clear()
                self.store.receipts = migrated
                self.catching_up = False
                self.store.cursor = ""
                self.store.gap = False
                self.store.feeds.clear()
                self.close("detail")
                self.close("center")
                self.positions, self.indices, self.watch, self.reviews, self.trades = [], [], [], [], []
                self.mood = Mood(self.cfg)
                self.badge()
            self.cfg["server"] = server
            self.cfg["account_capital"] = capital
            self.store.hub_token = hub_token
            self.store.auth = auth
            self.store.sync_reads = reads.get()
            self.store.sync_diary = diary.get()
            self.reset_sync()
            self.buddy.invalidate()
            if self.studio:
                self.buddy.render_news()
            self.save()
            self.generation += 1
            self.busy.clear()
            getattr(self, "request_started", {}).clear()
            self.close("settings")
            self.error = "正在连接…"
            self.hide_tip()
            self.refresh()

        button(w, "保存并连接", apply).pack(pady=8)

    def website(self, code=""):
        webbrowser.open(self.cfg["server"] + "/" + ("?code=" + code if code.isdigit() else ""))

    def open_center(self):
        if self.center:
            self.center.deiconify()
            self.center.lift()
            return
        w = self.window("center", "小满 · 情报站", 550, 530)
        self.painted_rows = None
        head = bar(w)
        label(head, "小满的情报站", size=14).pack(side="left")
        for title, cmd in [
            ("设置", self.open_options),
            ("扫描", lambda: self.launch("scan")),
            ("打开网站", self.website),
        ]:
            button(head, title, cmd).pack(side="right", padx=2)
        self.info = label(w, "", size=10, anchor="w")
        self.info.pack(fill="x", padx=12, pady=4)
        nav = bar(w)
        self.page = "消息"
        self.tabs = {}
        for name in ("消息", "简报", "我的持仓", "成交记录", "自选股", "大盘"):
            b = button(nav, name, lambda n=name: self.change_page(n))
            b.pack(side="left", padx=2, expand=True, fill="x")
            self.tabs[name] = b
        shortcuts = bar(w)
        for title, command in (("资讯阅读", lambda: self.buddy.open(4)),
                               ("异动记录", lambda: self.open_messages("异动")),
                               ("建仓候选", lambda: self.open_messages("建仓候选"))):
            button(shortcuts, title, command).pack(side="left", padx=4)
        self.filters = bar(w)
        self.category = tk.StringVar(w, "全部")
        start_filter = "待确认" if self.store.pending() else "未读" if any(not a["read"] for a in self.store.rows) else "近30天"
        self.period = tk.StringVar(w, start_filter)
        for var, values in [
            (self.category, ("全部", "持仓", "推荐", "建仓候选", "异动", "自选", "大盘")),
            (self.period, ("近30天", "今日", "未读", "待确认")),
        ]:
            m = tk.OptionMenu(self.filters, var, *values, command=lambda _: self.render())
            m.config(bg=MILK, relief="flat", font=(FONT, 9), width=7)
            m.pack(side="left")
        button(self.filters, "普通消息全部已读", self.mark_all).pack(side="right")
        self.foot = label(w, "单击查看详情  ·  止盈止损须单独确认", GREEN, 9)
        self.foot.pack(side="bottom", pady=7)
        area = bar(w)
        area.pack_configure(expand=True, fill="both")
        scroll = tk.Scrollbar(area)
        scroll.pack(side="right", fill="y")
        self.listbox = tk.Listbox(
            area,
            bg="#fffdf6",
            fg=INK,
            selectbackground="#f6cd83",
            selectforeground=INK,
            font=(FONT, 10),
            relief="flat",
            highlightthickness=1,
            yscrollcommand=scroll.set,
        )
        scroll.configure(command=self.listbox.yview)
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<ButtonRelease-1>", self.select)
        self.listbox.bind("<Return>", self.select)
        self.render()

    def open_messages(self, group):
        self.open_center()
        self.category.set(group)
        self.period.set("近30天")
        self.change_page("消息")

    def change_page(self, page):
        self.page = page
        if page != "消息":
            self.filters.pack_forget()
        else:
            self.filters.pack(fill="x", padx=10, pady=4, before=self.foot)
        self.render()
        self.listbox.yview_moveto(0)

    def mark_all(self):
        self.store.mark_normal()
        self.changed()

    def changed(self):
        self.pet_sync.next = 0
        self.save()
        self.badge()
        self.update_mood()
        if self.target and self.target.get("read"):
            self.hide_tip()
        self.render()

    def render(self):
        if not self.center:
            return
        for name, b in self.tabs.items():
            b.config(bg=GOLD if self.page == name else MILK)
        status = self.error + " · 以下为缓存" if self.error else f"{self.status}  ·  扫描 {self.scan}"
        if self.store.gap:
            status += " · 离线记录有缺口"
        day = ""
        today = datetime.now(CST).date().isoformat()
        report = next(
            (a for a in self.store.rows if a["kind"] == "brief_close" and a.get("report_day") == today),
            None,
        )
        if report and not self.cfg["privacy"]:
            metrics = report["metrics"]
            amount = metrics["amount"]
            tag = "估算" if metrics["estimated"] else "核算"
            day = "   今日盈亏缺失" if amount is None else f"   今日{tag} {amount:+,.2f} 元"
        elif self.positions and not self.cfg["privacy"] and all(
            position_quote_ok(p) and p.get("day_pct", -100) > -100 for p in self.positions
        ):
            # Estimate for current shares only. No intraday executions are available.
            amount = sum(
                p["shares"] * p["current_price"] * p["day_pct"] / (100 + p["day_pct"])
                for p in self.positions
            )
            day = f"   今日估算 {amount:+,.2f} 元"
        self.info.config(text=status + "\n" + self.totals() + day, fg=RED if self.error else GREEN)
        lb = self.listbox
        offset = lb.yview()[0]
        selected = lb.curselection()
        old_display = getattr(self, "display", [])
        selected_key = None
        if getattr(self, "display_page", None) == self.page and selected and selected[0] < len(old_display):
            selected_key = display_key(old_display[selected[0]])
        self.display_page = self.page
        self.display = []
        rows = []
        self.foot.config(
            text="按北京时间生成  ·  点击查看历史简报"
            if self.page == "简报"
            else "单击查看详情  ·  止盈止损须单独确认"
        )
        if self.page == "简报":
            for a in self.store.rows:
                if category(a) != "简报":
                    continue
                self.display.append(a)
                flag = "已读" if a["read"] else "未读"
                rows.append((f"  {flag}    {a['date']}    {a['time']}    {a['signal']}", INK if a["read"] else GREEN))
        elif self.page == "消息":
            for a in self.store.rows:
                cat, period = self.category.get(), self.period.get()
                if cat == "建仓候选" and a.get("kind") != "dataset_admitted":
                    continue
                if cat not in ("全部", "建仓候选", category(a)) and not (
                    cat == "自选" and "自选" in a.get("sources", [])
                ):
                    continue
                if period == "今日" and today != a["date"]:
                    continue
                if period in ("未读", "待确认") and a["read"] or period == "待确认" and not urgent(a):
                    continue
                self.display.append(a)
                flag = "已读" if a["read"] else "确认!" if urgent(a) else "未读"
                rows.append((
                    f" {flag}  {a['date'][5:]} {a.get('time', '')}  {'建仓候选' if a.get('kind') == 'dataset_admitted' else category(a)}  {a.get('name', '')}  {a.get('signal', '')}",
                    INK if a["read"] else RED if urgent(a) else GREEN,
                ))
        elif self.page == "成交记录":
            combined = [
                (str(t.get("time") or "").replace("T", " ")[:19], "trade", t)
                for t in self.trades if isinstance(t, dict)
            ] + [
                (str(r.get("closed_at") or "").replace("T", " ")[:19], "review", r)
                for r in self.reviews if isinstance(r, dict)
            ]
            combined.sort(key=lambda item: item[0], reverse=True)
            for ts, kind, item in combined:
                dt = ts[5:16]
                if kind == "trade":
                    qty = int(item.get("qty") or 0)
                    tag = "买入/加仓" if qty > 0 else "部分卖出"
                    px = item.get("price")
                    fee = float(item.get("fee") or 0)
                    if self.cfg["privacy"]:
                        stat = f"{qty:+d}股"
                    elif px:
                        cash = -qty * float(px) - fee
                        stat = f"{qty:+d}股 @ {px}  资金 {cash:+,.2f}元"
                    else:
                        stat = f"{qty:+d}股 (未填成交价)"
                    color = RED if qty > 0 else GREEN
                    self.display.append({**item, "_record_kind": "trade"})
                    rows.append((f" {dt}  [{tag}] {item.get('name', '')} {item.get('code', '')}  {stat}", color))
                else:
                    sh = f"{item['shares']}股" if item.get("shares") else ""
                    pnl = item.get("pnl_amount")
                    pct = item.get("pnl_pct")
                    if self.cfg["privacy"]:
                        stat = f"收益率 {pct:+.2f}%" if pct is not None else "已平仓"
                    else:
                        bp, sp = item.get("buy_price"), item.get("sell_price")
                        px = f"{bp}→{sp}" if bp and sp else "未填成交价"
                        amt = f"{pnl:+,.2f}元" if pnl is not None and sp else ""
                        pct_s = f"({pct:+.2f}%)" if pct is not None else ""
                        stat = f"{px}  {amt}{pct_s}".strip()
                    color = RED if (pnl or pct or 0) > 0 else GREEN if (pnl or pct or 0) < 0 else INK
                    self.display.append({**item, "_record_kind": "review"})
                    rows.append((f" {dt}  [清仓] {item.get('name', '')} {item.get('code', '')}  {sh}  {stat}", color))
        else:
            for q in {"我的持仓": self.positions, "自选股": self.watch, "大盘": self.indices}[self.page]:
                self.display.append(q)
                is_pos = self.page == "我的持仓"
                price = q.get("current_price" if is_pos else "price") or 0
                pct = q.get("day_pct" if is_pos else "pct") or 0
                value = f"{price:.2f}   今日 {pct:+.2f}%" if price else "待报价"
                if self.cfg["privacy"] and self.page != "大盘" and price:
                    value = f"今日 {pct:+.2f}%"
                if is_pos:
                    if not position_quote_ok(q):
                        value = "报价待核验"
                    else:
                        value += f"  浮盈亏 {q['pnl_pct']:+.2f}%"
                    if "sellable_shares" in q:
                        value += f"  可卖 {q['sellable_shares']} 股"
                rows.append((f"  {q.get('name', '')}  {q['code']}    {value}", RED if pct > 0 else GREEN if pct < 0 else INK))
        if not self.display:
            rows.append(("   " + (
                    (
                        self.market_error
                        if self.page == "大盘"
                        else self.report_status
                        if self.page == "简报"
                        else ""
                    )
                    or "暂无记录"
                ), INK))
        if (self.page, rows) == getattr(self, "painted_rows", None):
            return
        self.painted_rows = self.page, rows
        lb.delete(0, "end")
        for line, color in rows:
            lb.insert("end", line)
            lb.itemconfig("end", fg=color)
        lb.yview_moveto(offset)
        if selected_key:
            for index, item in enumerate(self.display):
                if display_key(item) == selected_key:
                    lb.selection_set(index)
                    lb.activate(index)
                    break

    def select(self, e):
        sel = self.listbox.curselection()
        if sel and sel[0] < len(self.display):
            self.show_detail(self.display[sel[0]], self.page)

    def show_detail(self, a, page="消息", reveal=False):
        if page == "简报":
            page = "消息"
        if page == "消息" and not urgent(a):
            a["read"] = True
            self.changed()
        w = self.window("detail", "小满 · 详情", 460, 430)
        code = str(a.get("code", ""))
        label(w, f"{a.get('name', '')}   {code}", size=14).pack(pady=10)
        label(w, a.get("signal", page), RED, 11, wraplength=430).pack()
        private = self.cfg["privacy"] and not reveal
        lines = []
        if page == "消息":
            lines += [
                a["date"] + "  " + a.get("time", "") + "   ·   " + category(a),
                "来源  " + " / ".join(a.get("sources") or [category(a)]),
            ]
            if private and category(a) == "简报":
                lines.append(a.get("summary", "已生成今日简报"))
                lines.append("点击「本次显示金额」查看明细及计划。")
            elif private and category(a) != "大盘":
                lines.append("隐私模式已隐藏提醒正文。点击下方「本次显示金额」查看。")
            else:
                lines.append(a.get("detail", ""))
        if page == "我的持仓":
            if not position_quote_ok(a):
                lines.append("报价或公司行动待核验，以下为参考记录。")
            for key, title in (("sellable_shares", "可卖"), ("locked_shares", "T+1 锁定")):
                if key in a:
                    lines.append(f"{title}    {a[key]} 股")
        if page == "成交记录":
            if a.get("_record_kind") == "trade":
                qty = int(a.get("qty") or 0)
                lines.append(f"操作类型    {'买入 / 加仓' if qty > 0 else '卖出 / 减仓'}")
                lines.append(f"成交时间    {str(a.get('time') or '').replace('T', ' ')[:19]}")
                if not private:
                    lines.append(f"成交股数    {qty:+d} 股")
                    if a.get("price") is not None:
                        cash = -qty * float(a["price"]) - float(a.get("fee") or 0)
                        lines.append(f"成交均价    {a['price']}")
                        lines.append(f"资金变动    {cash:+,.2f} 元")
                    if a.get("fee") is not None:
                        lines.append(f"手续费      {a['fee']}")
            else:
                for k, title in (("closed_at", "平仓时间"), ("held_days", "持股天数"), ("reason", "平仓原因")):
                    if a.get(k) is not None:
                        lines.append(f"{title}    {a[k]}")
                if not private:
                    for k, title in (("shares", "成交股数"), ("buy_price", "买入价"), ("sell_price", "卖出价"), ("dividend_cash", "分红现金"), ("pnl_amount", "已实现盈亏")):
                        if a.get(k) is not None:
                            lines.append(f"{title}    {a[k]}")
        if private and page in ("我的持仓", "成交记录", "自选股"):
            lines.append("隐私模式已开启。右键小满可显示金额。")
        if page == "大盘" or not private:
            for k, title in (
                ("price", "报价"),
                ("current_price", "当前价"),
                ("buy_price", "持仓成本"),
                ("shares", "持仓股数"),
                ("pnl_amount", "浮盈亏金额"),
                ("tp1", "止盈一"),
                ("tp2", "止盈二"),
                ("take_profit", "止盈"),
                ("stop_loss", "止损"),
                ("buy_low", "关注区下限"),
                ("buy_high", "关注区上限"),
            ):
                targets = a.get("adjusted_levels") or {}
                value = targets.get(k, a.get(k))
                if value is not None:
                    lines.append(f"{title}    {value}")
        for k, title in (("day_pct", "今日"), ("pct", "涨跌幅"), ("pnl_pct", "持仓浮盈亏")):
            if a.get(k) is not None:
                lines.append(f"{title}    {a[k]:+.2f}%")
        if page == "消息" and code and not private:
            pos = next((p for p in self.positions if p["code"] == code), None)
            if pos:
                targets = a.get("adjusted_levels") or pos.get("adjusted_levels") or pos
                lines.append(
                    f"最近持仓快照    成本 {pos.get('buy_price')}    止损 {targets.get('stop_loss')}    止盈 {targets.get('tp1')} / {targets.get('tp2')}"
                )
        actions = bar(w)
        actions.pack_configure(side="bottom", pady=10)
        if private and page != "大盘":
            button(actions, "本次显示金额", lambda: self.show_detail(a, page, True)).pack(
                side="left", padx=3
            )
        if code and page != "大盘":
            button(actions, "网页分析 / K线", lambda: self.website(code)).pack(side="left")
            button(actions, "持仓交易", lambda: self.open_trade_dialog(a)).pack(side="left", padx=3)

        def ack():
            if page == "消息":
                a["read"] = True
                self.changed()
            self.close("detail")

        button(actions, "已知晓" if urgent(a) and not a["read"] else "关闭", ack).pack(side="right")
        box = bar(w)
        box.pack_configure(expand=True, fill="both")
        scroll = tk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        body = tk.Text(
            box,
            yscrollcommand=scroll.set,
            bg=MILK,
            fg=INK,
            relief="flat",
            font=(FONT, 11),
            wrap="char",
            padx=12,
            pady=10,
        )
        scroll.config(command=body.yview)
        body.pack(expand=True, fill="both")
        body.insert("end", "\n\n".join(lines))
        body.configure(state="disabled")

    def open_trade_dialog(self, preset=None):
        import uuid

        w = self.window("trade", "小满 · 持仓交易", 420, 390)
        preset = preset if isinstance(preset, dict) else {}
        label(w, "建仓 / 买卖 / 平仓（经中台幂等同步）", size=12).pack(pady=8)
        entries = {}
        defaults = [
            ("code", "股票代码", str(preset.get("code") or "")),
            ("name", "股票名称", str(preset.get("name") or "")),
            ("shares", "持仓股数", str(preset.get("shares") or preset.get("qty") or "100")),
            ("buy_price", "成本价", str(preset.get("buy_price") or "")),
            ("take_profit", "止盈价(可选)", str(preset.get("take_profit") or preset.get("tp1") or "")),
            ("stop_loss", "止损价(可选)", str(preset.get("stop_loss") or "")),
            ("sell_price", "卖出价(平仓填)", ""),
        ]
        for key, title, val in defaults:
            row = bar(w)
            label(row, title, width=12, anchor="w").pack(side="left")
            ent = tk.Entry(row, font=(FONT, 10))
            ent.insert(0, val)
            ent.pack(fill="x", expand=True, pady=3)
            entries[key] = ent

        action_var = tk.StringVar(value="upsert")
        act_row = bar(w)
        label(act_row, "操作类型", width=12, anchor="w").pack(side="left")
        tk.Radiobutton(act_row, text="建仓/加减仓", variable=action_var, value="upsert", bg=MILK).pack(side="left")
        tk.Radiobutton(act_row, text="清仓平仓", variable=action_var, value="remove", bg=MILK).pack(side="left")

        op_state = {"id": uuid.uuid4().hex, "busy": False}
        submit_btn = None

        def submit():
            if op_state["busy"]:
                return
            code = entries["code"].get().strip()
            if not code:
                messagebox.showerror("参数错误", "请填写股票代码", parent=w)
                return
            action = action_var.get()
            payload = {"code": code, "name": entries["name"].get().strip()}
            if action == "upsert":
                try:
                    payload["shares"] = int(float(entries["shares"].get().strip() or "0"))
                    payload["buy_price"] = float(entries["buy_price"].get().strip() or "0")
                    if payload["buy_price"] > 0:
                        payload["fill_price"] = payload["buy_price"]
                except ValueError:
                    messagebox.showerror("参数错误", "股数和成本价需为数字", parent=w)
                    return
                if entries["take_profit"].get().strip():
                    payload["take_profit"] = float(entries["take_profit"].get().strip())
                if entries["stop_loss"].get().strip():
                    payload["stop_loss"] = float(entries["stop_loss"].get().strip())
            elif entries["sell_price"].get().strip():
                payload["sell_price"] = float(entries["sell_price"].get().strip())

            op_state["busy"] = True
            if submit_btn is not None:
                submit_btn.configure(state="disabled", text="同步中...")
            base, auth = self.cfg["server"], list(self.store.auth)
            hub_token = str(self.store.hub_token or "").strip()

            def finish_ok(res):
                op_state["busy"] = False
                messagebox.showinfo("已同步", f"操作状态: {res.get('status', 'ok')}", parent=w)
                self.close("trade")
                self.refresh()

            def finish_err(ex):
                op_state["busy"] = False
                if submit_btn is not None and w.winfo_exists():
                    submit_btn.configure(state="normal", text="提交并同步")
                messagebox.showerror("同步失败（可重试，不会重复下单）", str(ex), parent=w)

            def send():
                try:
                    if hub_token:
                        res = fetch(
                            base, [], "/v1/integrations/stock-web/positions",
                            bearer_token=hub_token,
                            json_body={"operation_id": op_state["id"], "action": action, "payload": payload},
                        )
                    else:
                        path = "/api/positions/upsert" if action == "upsert" else "/api/positions/remove"
                        res = fetch(base, auth, path, json_body=payload)
                    self.root.after(0, lambda r=res: finish_ok(r))
                except Exception as ex:
                    self.root.after(0, lambda e=ex: finish_err(e))

            threading.Thread(target=send, daemon=True).start()

        submit_btn = button(w, "提交并同步", submit)
        submit_btn.pack(pady=10)


def main():
    import updater

    if sys.argv[1:] == ["--install"]:
        updater.install()
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    if len(sys.argv) > 1 and sys.argv[1] == "--event":
        raise SystemExit(0 if len(sys.argv) == 3 and signal(KEY, sys.argv[2]) else 1)
    mutex = ctypes.windll.kernel32.CreateMutexW
    mutex.restype = ctypes.c_void_p
    handle = mutex(None, False, "Local\\Xiaoman-" + KEY)
    if handle and ctypes.windll.kernel32.GetLastError() == 183:
        return
    root = tk.Tk()
    root.withdraw()
    try:
        store = Store()
    except Exception:
        messagebox.showerror(
            "小满",
            "无法读取或保存用户目录中的 Xiaoman.json。请使用原 Windows 账户并检查目录权限。\n若需重置，请先备份并移走原配置文件。",
        )
        root.destroy()
        return
    app = Client(root, store)
    if app.cfg["tray"]:
        app.enable_tray()
    root.deiconify()
    root.after(1200, lambda: updater.started(app))
    root.mainloop()


if __name__ == "__main__":
    main()
