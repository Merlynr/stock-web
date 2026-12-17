"""Settings, tray and diary. All widget operations run on Tk's main loop."""

import os
import shutil
import time
import webbrowser
import tkinter as tk
import winsound
from datetime import date
from tkinter import filedialog, messagebox, ttk

from buddy import FONT, GREEN, INK, PAPER, button, text
from companion import LABELS
from life import MILESTONES, OUTFITS, TREE
from sounds import chime
from pet_data import DEFAULT, Mood
from shell_ui import fullscreen, startup
from updater import VERSION

GROUPS = ("持仓", "自选", "大盘", "推荐", "异动", "简报", "资讯")
LIMITS = {
    "swing": ("组合浮盈率变化（百分点）", 0.01, 100),
    "market_drop": ("上证跌幅（%）", 0.01, 100),
    "watch_drop": ("自选跌幅（%）", 0.01, 100),
    "confirmations": ("连续确认次数", 1, 10),
    "poll_seconds": ("盘中轮询（秒）", 15, 3600),
    "rest_seconds": ("休市轮询（秒）", 15, 3600),
}


def validate(values):
    out = {}
    for k, (title, lo, hi) in LIMITS.items():
        try:
            n = type(DEFAULT[k])(values[k])
        except (ValueError, TypeError):
            raise ValueError(title + " 请填写有效数值") from None
        if not lo <= n <= hi:
            raise ValueError(f"{title} 范围为 {lo} 至 {hi}")
        out[k] = n
    return out


class Preferences:
    @staticmethod
    def life_date():
        return date.today()

    def enable_tray(self):
        try:
            self.tray.start()
            self.tray.count = -1
            self.badge()
        except Exception:
            self.tray.stop()
            messagebox.showwarning("小满", "托盘启动失败，保留桌面显示。", parent=self.root)

    def toggle_hidden(self):
        if self.hidden or self.full_hidden:
            self.reveal()
            return
        if self.hide_deadline:
            self.hide_deadline = 0
            return
        if not self.tray.icon:
            self.enable_tray()
            if not self.tray.icon:
                return
            self.cfg["tray"] = True
            self.save()
        if not self.tray.icon.visible:
            self.hide_deadline = time.monotonic() + 3
        else:
            self.hidden = True
            self.visibility()

    def reveal(self):
        self.hide_deadline = 0
        self.hidden = self.full_hidden = False
        self.full_override = self.in_full
        self.visibility()

    def visibility(self):
        if self.hidden or self.full_hidden:
            self.hide_tip()
            self.root.withdraw()
        else:
            self.root.deiconify()
            self.root.lift()
            self.constrain()

    def silent(self):
        return (
            self.hidden
            or self.full_hidden
            or self.cfg["quiet"]
            or time.monotonic() < self.quiet_until
            or (self.in_full and self.cfg["fullscreen"])
        )

    def ordinary_allowed(self):
        return not (self.silent() or self.snooze or self.tip_priority or time.monotonic() < self.next_ordinary)

    def notify_news(self, new):
        if not self.ordinary_allowed():
            return False
        played = False
        if "资讯" not in self.cfg["muted_tip"]:
            played = self.bubble("小满读报 · " + new["source"], new["title"], {"news_id": new["id"]})
        if self.cfg["sound"] and "资讯" not in self.cfg["muted_sound"]:
            chime(self.store.path.parent)
            played = True
        if played:
            self.next_ordinary = time.monotonic() + 90
        return played

    def desktop_poll(self, now):
        while not self.commands.empty():
            cmd = self.commands.get_nowait()
            if cmd == "exit":
                self.exit()
                return
            if cmd == "toggle":
                self.toggle_hidden()
            else:
                self.reveal()
                (self.open_center if cmd == "center" else self.open_options)()
        if self.hide_deadline:
            if self.tray.icon and self.tray.icon.visible:
                self.hide_deadline = 0
                self.hidden = True
                self.visibility()
            elif now >= self.hide_deadline:
                self.hide_deadline = 0
                self.bubble("小满 · 系统托盘", "托盘暂未就绪，已保留桌面显示", manual=True)
        if now >= self.full_check:
            self.full_check = now + 1.5
            self.in_full = fullscreen() if self.cfg["fullscreen"] or self.cfg["hide_full"] else False
            if not self.in_full:
                self.full_override = False
            hide = self.in_full and self.cfg["hide_full"] and not self.full_override
            if hide != self.full_hidden:
                self.full_hidden = hide
                self.visibility()
            if self.silent() and self.canvas.itemcget("tip", "state") != "hidden":
                self.hide_tip()
            if str(date.today()) != self.life.today:
                self.life.visit(date.today())
                self.save()
            if now >= self.next_minute:
                self.next_minute = now + 60
                self.life.record("minute")
                self.save()
            if (
                date.today().strftime("%m-%d") == "05-20"
                and not self.life.row.get("birthday")
                and not self.silent()
                and not self.target
                and not self.error
                and not self.snooze
                and self.cfg["ordinary_alerts"]
                and self.ordinary_allowed()
            ):
                self.life.row["birthday"] = True
                self.activity.play("heart", now, 4)
                self.bubble("5 月 20 日 · 小满生日", "陪我一起许个愿吧！")
                self.save()
            self.updater.poll(self, now)

    def open_diary(self):
        w = self.window("journal", "小满 · 成长树与日记", 560, 600)
        w.minsize(500, 520)
        text(w, "成长树", True).pack(anchor="w", padx=14, pady=(10, 2))
        route = tk.StringVar(w)
        tk.Label(w, textvariable=route, bg=PAPER, fg=GREEN, font=(FONT, 9)).pack(anchor="w", padx=14)
        stats = tk.StringVar(w)
        tk.Label(w, textvariable=stats, bg=PAPER, fg=INK, font=(FONT, 10)).pack(anchor="w", padx=14, pady=4)
        total_bar = ttk.Progressbar(w, maximum=60, mode="determinate")
        total_bar.pack(fill="x", padx=14, pady=(0, 5))
        affinity = tk.StringVar(w)
        tk.Label(w, textvariable=affinity, bg=PAPER, fg=GREEN, font=(FONT, 9)).pack(anchor="w", padx=14)

        planrow = tk.Frame(w, bg=PAPER)
        planrow.pack(fill="x", padx=12, pady=7)
        plan = tk.Entry(planrow, font=(FONT, 10))
        plan.insert(0, "输入已完成的计划，例如：收盘复盘")
        plan.pack(side="left", fill="x", expand=True, padx=(0, 6))

        tree = tk.LabelFrame(w, text="技能分支与路线奖励", bg=PAPER, fg=INK, font=(FONT, 9), padx=8, pady=4)
        tree.pack(fill="x", padx=12, pady=4)
        branch_vars = {}
        for name in TREE:
            row = tk.Frame(tree, bg=PAPER)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=name, width=8, anchor="w", bg=PAPER, fg=INK, font=(FONT, 9)).pack(side="left")
            var = branch_vars[name] = tk.StringVar(w)
            tk.Label(row, textvariable=var, width=24, anchor="w", bg=PAPER, fg=GREEN, font=(FONT, 9)).pack(side="left")
            bar = ttk.Progressbar(row, maximum=40, mode="determinate", length=115)
            bar.pack(side="right", padx=3)
            branch_vars[name + "_bar"] = bar
        career_text = tk.StringVar(w)
        tk.Label(tree, textvariable=career_text, bg=PAPER, fg=GREEN, font=(FONT, 9), justify="left").pack(anchor="w", pady=(3, 0))
        streak = tk.StringVar(w)
        tk.Label(w, textvariable=streak, bg=PAPER, fg=GREEN, font=(FONT, 9)).pack(anchor="w", padx=14, pady=2)

        actions = tk.Frame(w, bg=PAPER)
        actions.pack(pady=5)
        diary_frame = tk.Frame(w, bg=PAPER)
        diary_frame.pack(fill="both", expand=True, padx=12, pady=(3, 10))
        scrollbar = tk.Scrollbar(diary_frame)
        scrollbar.pack(side="right", fill="y")
        diary = tk.Text(diary_frame, wrap="word", bg="#fffdf7", fg="#512e25", relief="flat",
                        font=(FONT, 9), padx=10, pady=8, yscrollcommand=scrollbar.set)
        scrollbar.configure(command=diary.yview)
        diary.pack(fill="both", expand=True)

        def refresh(event=None):
            if event:
                self.life.record(event)
                self.pet_sync.next = 0
                self.save()
            xp = self.life.data.get("xp", 0)
            stats.set(f"Lv.{1 + xp // 60}   ·   总经验 {xp}   ·   下一级 {xp % 60}/60   ·   陪伴 {self.life.data.get('visits', 0)} 天")
            total_bar["value"] = xp % 60
            route_name = self.life.data.get("career", "程序员")
            route.set(f"当前主题  {route_name}  ·  根据持续识别的前台活动自动切换")
            score, visits, pets, mins = self.life.affinity_breakdown()
            affinity.set(f"亲密度 {score}/100   ·   陪伴天数 {visits}   ·   摸头 {pets}   ·   陪伴时长 {mins}")
            branches = self.life.data.setdefault("branches", {})
            for name in TREE:
                value = branches.get(name, 0)
                stage = max((label for threshold, label in MILESTONES if value >= threshold), default="种子")
                next_node = next((threshold for threshold, _ in MILESTONES if threshold > value), None)
                branch_vars[name].set(f"{value} XP · {stage}" + (f" · 下节点 {next_node}" if next_node else " · 满级"))
                branch_vars[name + "_bar"]["value"] = value % 40
            cxp = self.life.data.setdefault("career_xp", {}).get(route_name, 0)
            rewards = ((10, "程序员眼镜"), (40, "机械键盘")) if route_name == "程序员" else ((10, "学者眼镜"), (40, "学士帽"))
            career_text.set(f"路线经验 {cxp} XP    " + "   ·   ".join(f"{item} {'已解锁' if cxp >= need else f'{need} XP解锁'}" for need, item in rewards))
            streaks = self.life.data.get("streaks", {})
            streak.set("连续计划  " + ("  ·  ".join(f"{name} {days}天" for name, days in sorted(streaks.items())) if streaks else "尚无记录"))
            awards = self.life.describe(self.mode)[1]
            diary.configure(state="normal")
            diary.delete("1.0", "end")
            diary.insert("end", "成就  ·  " + awards + "\n\n" + self.life.diary(self.buddy.routine.buckets, LABELS))
            diary.configure(state="disabled")

        def check_plan():
            name = plan.get().strip()
            if name and name != "输入已完成的计划，例如：收盘复盘":
                self.life.record("plan:" + name[:32])
                self.pet_sync.next = 0
                self.save()
                plan.delete(0, "end")
            refresh()

        button(planrow, "计划打卡 +5 XP", check_plan).pack(side="right")
        self.refresh_journal = refresh
        for label, fn in (("今日已复盘", lambda: refresh("review")), ("刷新", refresh)):
            button(actions, label, fn).pack(side="left", padx=4)
        refresh()

    def export_data(self):
        path = filedialog.asksaveasfilename(parent=self.options, defaultextension=".json", initialfile="Xiaoman-backup.json")
        if path:
            try:
                self.store.save()
                shutil.copy2(self.store.path, path)
            except OSError:
                messagebox.showerror("备份失败", "请检查文件权限。", parent=self.options)

    def import_data(self):
        path = filedialog.askopenfilename(parent=self.options, title="选择原 Windows 账户下的 Xiaoman.json 或备份")
        if not path:
            return
        if not messagebox.askyesno("导入数据", "用所选文件恢复日记、规则和设置？当前数据将先保留备份。", parent=self.options):
            return
        try:
            self.store.import_data(path)
        except Exception:
            messagebox.showerror("无法导入", "文件无效或不属于当前 Windows 账户，原数据未被替换。", parent=self.options)
            return
        self.reset_sync()
        self.close("detail")
        self.close("center")
        self.close("journal")
        self.close("settings")
        self.badge()
        self.generation += 1
        self.busy.clear()
        getattr(self, "request_started", {}).clear()
        self.buddy.invalidate()
        self.buddy.routine.reset()
        self.refresh()
        messagebox.showinfo("已恢复", "数据已恢复，退出并重新打开小满可应用所有设置。", parent=self.options)
        self.close("options")

    def open_options(self):
        w = self.window("options", "小满 · 设置中心", 560, 560)
        nav = ttk.Notebook(w)
        nav.pack(fill="both", expand=True, padx=10, pady=10)
        pages = []
        for name in ("日常与外观", "行情", "消息通知", "连接诊断", "版本更新"):
            panel = tk.Frame(nav, bg=PAPER)
            nav.add(panel, text=name)
            pages.append(panel)
        basic, market, alerts, network, version = pages
        values = {}

        def check(container, key, title, initial=None):
            v = values[key] = tk.BooleanVar(w, self.cfg.get(key) if initial is None else initial)
            tk.Checkbutton(
                container, text=title, variable=v, bg=PAPER, activebackground=PAPER, font=(FONT, 10)
            ).pack(anchor="w", padx=12)

        def line(parent):
            f = tk.Frame(parent, bg=PAPER)
            f.pack(fill="x", padx=12, pady=5)
            return f

        try:
            before = startup()
        except OSError:
            before = False
        check(basic, "startup", "登录 Windows 时启动", before)
        for k, title in (
            ("tray", "在系统托盘显示小满"),
            ("roaming", "允许自由活动"),
            ("playful", "空闲时自主玩耍"),
            ("privacy", "隐藏金额和提醒正文"),
            ("hide_full", "全屏应用运行时隐藏桌宠"),
            ("hover_summary", "鼠标悬停时自动显示摘要"),
        ):
            check(basic, k, title)
        row = line(basic)
        scale = tk.StringVar(w, ("迷你", "适中", "原版")[self.scale.get() - 1])
        costume = tk.StringVar(w, self.cfg["outfit"])
        for title, var, choices in (("大小", scale, ("迷你", "适中", "原版")), ("装扮", costume, self.life.unlocked_outfits())):
            tk.Label(row, text=title, bg=PAPER).pack(side="left", padx=6)
            ttk.Combobox(row, textvariable=var, values=choices, width=12, state="readonly").pack(
                side="left"
            )
        row = line(basic)
        for title, fn in (
            ("陪伴日记", self.open_diary),
            ("数字分身", self.buddy.open),
            ("资讯订阅", lambda: self.buddy.open(3)),
        ):
            button(row, title, fn).pack(side="left", padx=3)
        text(basic, "自动装扮会在生日、元旦和圣诞节换装。成长路线可解锁程序员眼镜、机械键盘、学者眼镜和学士帽。")
        for k, (title, lo, hi) in LIMITS.items():
            row = line(market)
            tk.Label(row, text=title, bg=PAPER, width=25, anchor="w", font=(FONT, 10)).pack(side="left")
            v = values[k] = tk.StringVar(w, str(self.cfg[k]))
            ttk.Entry(row, textvariable=v, width=9).pack(side="left")
            tk.Label(row, text=f"  {lo} – {hi}", bg=PAPER).pack(side="left")
        button(market, "恢复行情默认值", lambda: [values[k].set(DEFAULT[k]) for k in LIMITS]).pack()
        text(market, "仅影响本机。止盈止损直接提醒，不等连续确认。")
        for k, label in (
            ("quiet", "手动免打扰"),
            ("fullscreen", "全屏时免打扰"),
            ("sound", "开启提醒声音"),
            ("ordinary_alerts", "普通行情消息也提醒"),
            ("entry_alerts", "建仓候选主动提醒"),
        ):
            check(alerts, k, label)
        grid = line(alerts)
        groups = {}
        for i, key in enumerate(GROUPS):
            tk.Label(grid, text=key, bg=PAPER, width=14).grid(row=i, column=0)
            for j, (k, title) in enumerate((("muted_sound", "声音"), ("muted_tip", "气泡")), 1):
                v = groups[k, key] = tk.BooleanVar(w, key not in self.cfg[k])
                tk.Checkbutton(grid, text=title, bg=PAPER, variable=v).grid(row=i, column=j, padx=13)
        text(alerts, "默认提示止盈止损和建仓候选。异动保留在情报站，普通提醒每 90 秒最多一次。")
        button(alerts, "试听轻柔提示音", lambda: chime(self.store.path.parent)).pack()
        status = tk.StringVar(w)
        text(network, "连接状态会区分网络故障、令牌授权和服务错误，并显示下次重试时间。", True)
        backups = line(network)
        button(backups, "备份日记与网站规则", self.export_data).pack(side="left")
        button(backups, "导入旧配置 / 备份", self.import_data).pack(side="left")
        button(backups, "打开数据目录", lambda: os.startfile(self.store.path.parent)).pack(side="left")
        tk.Label(
            network,
            textvariable=status,
            wraplength=440,
            justify="left",
            bg=PAPER,
            fg=GREEN,
            font=(FONT, 10),
        ).pack(padx=10, pady=12)

        def acknowledge():
            self.store.gap = False
            self.sync_status = "等待下次同步"
            self.save()
            self.refresh()

        row = line(network)
        for title, fn in (
            ("测试连接", self.refresh),
            ("连接设置", self.configure),
            ("已知晓缺口", acknowledge),
        ):
            button(row, title, fn).pack(side="left", padx=4)
        text(network, "长时间离线或服务重置时可能无法补齐历史消息。")
        text(version, "小满  ·  Windows x64  ·  " + VERSION, True)
        check(version, "updates", "每天自动检查并下载签名更新")
        check(version, "auto_install", "自动升级正式版（结束免打扰和窗口操作后重启）")
        check(version, "preview_updates", "接收测试版更新（保存后生效）")
        check(version, "server_updates", "改用自建股票服务检查更新（保存后生效）")
        update_status = tk.StringVar(w)
        tk.Label(
            version, textvariable=update_status, bg=PAPER, fg=GREEN, wraplength=420, font=(FONT, 10)
        ).pack(pady=5)
        actions = line(version)
        button(actions, "检查更新", lambda: self.updater.check(self)).pack(side="left")
        button(actions, "打开发行页 / 手动下载",
               lambda: webbrowser.open(self.updater.release_url)).pack(side="left", padx=8)
        notes = tk.Text(version, height=6, wrap="word", font=(FONT, 9))
        notes.pack(fill="both", expand=True, padx=12)
        notes.insert("1.0", self.updater.notes)
        notes.configure(state="disabled")
        text(version, "默认从 GitHub Releases 获取签名版本，不向 GitHub 发送股票服务令牌。")

        def update():
            if self.options is not w:
                return
            wait = max(0, int(self.next_poll - time.monotonic()))
            status.set(
                f"上次检测  {self.checked}   ·   "
                + ("检测中" if "state" in self.busy else f"{wait} 秒后重试" if self.error else "已连接")
                + "\n"
                + (self.error or self.status)
                + "\n"
                + self.sync_status
                + "\n多电脑同步  " + self.pet_sync.status
            )
            update_status.set(self.updater.status)
            if notes.get("1.0", "end-1c") != self.updater.notes:
                notes.configure(state="normal")
                notes.delete("1.0", "end")
                notes.insert("1.0", self.updater.notes)
                notes.configure(state="disabled")
            w.after(800, update)

        update()

        def save():
            try:
                changes = validate({k: values[k].get() for k in LIMITS})
                if values["startup"].get() != before:
                    startup(not before)
            except (ValueError, OSError) as exc:
                messagebox.showerror("无法保存", str(exc), parent=w)
                return
            for k, v in values.items():
                if k not in LIMITS and k != "startup":
                    changes[k] = v.get()
            for k in ("muted_sound", "muted_tip"):
                changes[k] = [key for key in GROUPS if not groups[k, key].get()]
            self.cfg.update(changes, outfit=costume.get())
            self.scale.set(("迷你", "适中", "原版").index(scale.get()) + 1)
            self.resize_pet()
            self.cache.clear()
            self.mood = Mood(self.cfg)
            self.activity.cancel(time.monotonic())
            if self.cfg["tray"]:
                self.enable_tray()
            else:
                self.reveal()
                self.tray.stop()
            self.hide_tip()
            self.close("detail")
            self.save()
            self.render()
            self.refresh()
            self.close("options")

        row = line(w)
        button(row, "保存设置", save).pack(side="right")
        button(row, "取消", lambda: self.close("options")).pack(side="right", padx=8)
