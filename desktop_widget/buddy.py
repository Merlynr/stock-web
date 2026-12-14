"""Pet preferences, local routine and subscription UI."""

import hashlib
import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
from collections import Counter
from datetime import datetime
from tkinter import messagebox, ttk

from activity import PLAYFUL
from companion import DEFAULT_RULES, LABELS, SAMPLE_SECONDS, EventBridge, Routine, sample
from feeds import SOURCES, financial_feed, merge_feeds, public_feed, safe_link
from pet_data import HOME, data_path, fetch

KEY = hashlib.sha256(str(data_path()).lower().encode()).hexdigest()[:16]
PAPER = "#fff7e4"
INK = "#512e25"
GOLD = "#ffd273"
GREEN = "#33634b"
FONT = "Microsoft YaHei UI"


def split_words(text):
    return list(dict.fromkeys(x.strip() for x in re.split("[,，;；\n]", text) if x.strip()))


def rules_from(text):
    result = {}
    modes = {name: key for key, name in LABELS.items()}
    for row in text.splitlines():
        if not row.strip():
            continue
        word, _, name = row.partition("=")
        if not word.strip() or name.strip() not in modes:
            raise ValueError("每行填写一个关键词和动作名称，例如  开发者社区=逛论坛")
        key = word.strip().lower()
        if key in result:
            raise ValueError(f"关键词「{key}」重复，请保留一条规则")
        result[key] = modes[name.strip()]
    return result


def button(parent, text, cmd):
    return tk.Button(
        parent,
        text=text,
        command=cmd,
        bg=GOLD,
        fg=INK,
        bd=0,
        padx=10,
        pady=5,
        font=(FONT, 9, "bold"),
        cursor="hand2",
    )


def text(parent, value, strong=False):
    w = tk.Label(
        parent,
        text=value,
        font=(FONT, 10, "bold" if strong else "normal"),
        bg=PAPER,
        fg=INK if strong else GREEN,
        anchor="w",
        justify="left",
        wraplength=515,
    )
    w.pack(fill="x", pady=3)
    return w


class Buddy:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store
        self.routine = Routine(self.store.routine)
        self.routine.prune(datetime.now())
        self.bridge = EventBridge(KEY)
        self.bridge_error = not self.bridge.enable(self.cfg["events"])
        self.next_sample = self.next_feed = self.next_save = 0
        self.preview = self.event = ""
        self.preview_until = self.event_until = 0
        self.queue = queue.Queue()
        self.loading = False
        self.epoch = 0
        self.status = "已保存上次结果" if self.store.feeds else "未获取资讯"
        self.last_refresh = 0
        self.sample_error = False

    def clear_action(self):
        self.preview_until = self.event_until = 0

    def pose(self, now):
        if now < self.preview_until:
            return self.preview
        if now < self.event_until:
            return self.event
        if not self.cfg["sense"] or self.sample_error:
            return ""
        return self.routine.pose(datetime.now(), self.cfg["learn"])

    def poll(self, now):
        if self.cfg["events"]:
            kind = self.bridge.poll()
            if kind and not self.app.snooze and self.app.mode != "bell":
                self.event = kind
                self.event_until = now + (90 if kind == "build" else 6)
        if self.cfg["sense"] and not self.app.snooze and now >= self.next_sample:
            self.next_sample = now + SAMPLE_SECONDS
            dt = datetime.now()
            try:
                mode = sample(self.cfg)
                self.sample_error = False
            except (OSError, ValueError):
                mode = ""
                self.sample_error = True
            self.routine.observe(mode, dt, self.cfg["learn"])
            if self.cfg["sense"] and self.routine.current and self.routine.elapsed % 300 < SAMPLE_SECONDS:
                if self.app.life.activity(self.routine.current, SAMPLE_SECONDS):
                    self.app.save()
            if self.cfg["learn"] and now >= self.next_save:
                self.routine.prune(dt)
                self.next_save = now + 300
                self.app.save()
            if self.app.studio:
                self.render_stats()
        if self.cfg["subscriptions"] and not self.loading and now >= self.next_feed:
            self.refresh()
        while not self.queue.empty():
            epoch, results, failed = self.queue.get_nowait()
            if epoch != self.epoch:
                continue
            self.loading = False
            self.status = datetime.now().strftime("%H:%M") + " 更新"
            if failed:
                self.status += " · 暂不可用（保留旧条目） " + "、".join(failed)
            rows, new = merge_feeds(
                self.store.feeds, results, self.cfg["subscriptions"], self.cfg["keywords"]
            )
            if rows != self.store.feeds:
                self.store.feeds = rows
                self.app.save()
            if self.app.studio:
                self.render_news()
            if (
                new
                and self.cfg["news_notify"]
                and not self.app.snooze
                and not self.app.target
                and not self.app.error
                and self.app.mode in ("idle", "nap")
                and not self.app.risk_until
            ):
                if self.app.notify_news(new):
                    self.app.activity.play("paper", now, 6)

    def invalidate(self):
        self.epoch += 1
        self.loading = False
        self.next_feed = 0
        self.store.feeds = [r for r in self.store.feeds if r["source"] in self.cfg["subscriptions"]]
        if self.app.target and "news_id" in self.app.target:
            self.app.hide_tip()
        self.status = "等待刷新" if self.cfg["subscriptions"] else "尚未订阅"

    def refresh(self):
        sources = [s for s in self.cfg["subscriptions"] if s in SOURCES]
        now = time.monotonic()
        if not sources or self.loading:
            return
        if self.last_refresh and now - self.last_refresh < 15:
            if self.app.studio:
                self.feed_status.config(text="请稍后再刷新，最短间隔 15 秒")
            self.next_feed = self.last_refresh + 15
            return
        self.last_refresh = now
        self.next_feed = now + 1800
        self.loading = True
        self.status = "正在获取资讯…"
        if self.app.studio:
            self.feed_status.config(text=self.status)
        epoch = self.epoch
        server, auth = self.cfg["server"], list(self.store.auth)

        def work():
            results = {}
            failed = []
            for name in sources:
                if epoch != self.epoch:
                    return
                try:
                    if name == "财经快讯":
                        results[name] = financial_feed(fetch(server, auth, "/api/news?limit=15"))
                    else:
                        results[name] = public_feed(name)
                    if not results[name]:
                        failed.append(name)
                except Exception:
                    failed.append(name)
            self.queue.put((epoch, results, failed))

        threading.Thread(target=work, daemon=True).start()

    def switch(self):
        self.cfg["sense"] = not self.cfg["sense"]
        self.routine.reset()
        self.next_sample = 0
        self.app.save()
        if self.app.studio:
            self.vars["sense"].set(self.cfg["sense"])
            self.render_stats()

    def open(self, tab=0, news_id=None):
        if self.app.studio:
            self.app.studio.deiconify()
            self.app.studio.lift()
            self.tabs.select(tab)
            if news_id:
                self.render_news(news_id)
            return
        w = self.app.window("studio", "小满 · 数字分身与资讯", 590, 566)
        self.tabs = ttk.Notebook(w)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=10)
        pages = []
        for title in ("行为感知", "网站分类", "作息统计", "订阅设置", "资讯", "动作预览"):
            p = tk.Frame(self.tabs, bg=PAPER, padx=13, pady=8)
            self.tabs.add(p, text=title)
            pages.append(p)
        a, b, c, d, e, f = pages
        self.vars = {}

        def check(parent, k, name, value):
            v = self.vars[k] = tk.BooleanVar(w, value)
            tk.Checkbutton(
                parent,
                text=name,
                variable=v,
                bg=PAPER,
                fg=INK,
                activebackground=PAPER,
                font=(FONT, 10),
                anchor="w",
            ).pack(fill="x", pady=2)

        def entry(parent, value):
            field = tk.Entry(parent, font=(FONT, 10))
            field.insert(0, value)
            field.pack(fill="x", pady=3)
            return field

        text(a, "只在本机识别，按需开启", True)
        check(a, "sense", "跟随前台应用（每 3 秒采样）", self.cfg["sense"])
        check(a, "titles", "允许在本机匹配浏览器当前窗口标题", self.cfg["titles"])
        check(a, "infer_apps", "推测未匹配应用，无法识别时显示专注陪伴", self.cfg["infer_apps"])
        check(a, "app_titles", "允许在本机匹配其他应用窗口标题", self.cfg["app_titles"])
        check(a, "learn", "记住最近 28 天各时段的活动类别和时长", self.cfg["learn"])
        check(a, "events", "接收本地 IDE / Git 事件（独立开关）", self.cfg["events"])
        text(
            a,
            "标题和统计只在开启跟随后生效。小满不记录输入、窗口标题或网页地址。休眠暂停采样，资讯订阅独立运行。",
        )
        text(a, "忽略这些进程（逗号分隔，例如 chrome.exe）", True)
        self.excluded = entry(a, ", ".join(self.cfg["excluded"]))
        self.indicator = text(a, "")
        text(b, "网站分类 · 从上到下匹配浏览器标题", True)
        text(b, "每行一个关键词=动作，不区分大小写。请把优先使用的规则放在前面。")
        editor = tk.Frame(b, bg=PAPER)
        self.rules = tk.Text(editor, width=42, height=7, font=(FONT, 10), wrap="char", undo=True)
        scroll = ttk.Scrollbar(editor, command=self.rules.yview)
        self.rules.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.rules.pack(fill="both", expand=True)
        self.fill_rules(self.cfg["rules"])
        self.rules.edit_reset()
        actions = tk.Frame(b, bg=PAPER)
        actions.pack(side="bottom", fill="x", pady=4)
        button(actions, "恢复默认", self.restore_rules).pack(side="left")
        button(actions, "保存设置", self.apply).pack(side="right")
        hint = text(b, "可选动作  " + "、".join(LABELS.values()))
        hint.pack_configure(side="bottom")
        editor.pack(fill="both", expand=True, pady=5)
        text(c, "按这台电脑的本地时间统计", True)
        text(
            c,
            "连续两次识别一致后开始累计。过去至少 3 天在相同时段有一致的主要活动，小满会在无法识别应用时短暂模仿。",
        )
        self.summary = text(c, "")
        self.bars = tk.Canvas(c, bg=PAPER, height=255, highlightthickness=0)
        self.bars.pack(fill="x")
        button(c, "清空作息记录", self.clear_stats).pack(side="bottom")
        text(d, "只请求勾选的来源，每 30 分钟更新", True)
        grid = tk.Frame(d, bg=PAPER)
        grid.pack(fill="x")
        for i, name in enumerate(SOURCES):
            cell = tk.Frame(grid, bg=PAPER, width=200)
            cell.grid(row=i // 2, column=i % 2, sticky="w", padx=8)
            check(cell, name, name, name in self.cfg["subscriptions"])
        text(d, "感兴趣的关键词（逗号分隔，可留空）", True)
        self.words = entry(d, ", ".join(self.cfg["keywords"]))
        check(d, "news_notify", "每轮最多提醒一条新资讯", self.cfg["news_notify"])
        text(
            d,
            "关键词仅在本地排序和筛选提醒。公开源直接联网，财经快讯通过股票服务获取。新消息在「资讯」中查看。",
        )
        self.feedback = {}
        self.rule_status = self.feedback[b] = text(actions, "")
        for page in (a, d):
            button(page, "保存设置", self.apply).pack(side="bottom", pady=4)
            self.feedback[page] = text(page, "")
        self.feed_status = text(e, self.status)
        row = tk.Frame(e, bg=PAPER)
        row.pack(side="bottom", fill="x")
        button(row, "立即刷新", self.refresh).pack(side="left")
        button(row, "浏览器打开原文", self.read).pack(side="right")
        self.article = text(e, "")
        self.article.pack_configure(side="bottom")
        self.listbox = tk.Listbox(
            e,
            font=(FONT, 10),
            bg="#fffdf6",
            fg=INK,
            selectbackground=GOLD,
            selectforeground=INK,
            exportselection=False,
        )
        scrollbar = tk.Scrollbar(e, command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=scrollbar.set)
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", lambda _: self.describe())
        self.listbox.bind("<Double-Button-1>", lambda _: self.read())
        self.render_news(news_id)
        text(f, "点击预览 5 秒，无需开启感知", True)
        text(f, "预览不会记录统计或发出推送。行情动作和休眠状态优先。")
        grid = tk.Frame(f, bg=PAPER)
        grid.pack(fill="x")
        for i, (name, title) in enumerate({**LABELS, **PLAYFUL}.items()):
            grid.columnconfigure(i % 4, weight=1)
            button(grid, title, lambda n=name: self.preview_pose(n)).grid(
                row=i // 4, column=i % 4, padx=3, pady=4, sticky="ew"
            )
        self.render_stats()
        self.tabs.select(tab)

    def fill_rules(self, rules):
        self.rules.delete("1.0", "end")
        self.rules.insert("1.0", "\n".join(f"{k}={LABELS[v]}" for k, v in rules.items()))
        self.rules.mark_set("insert", "1.0")
        self.rules.yview_moveto(0)

    def restore_rules(self):
        self.fill_rules(DEFAULT_RULES)
        self.rule_status.configure(text="已填入默认值，保存后生效")

    def preview_pose(self, mode):
        self.app.activity.cancel(time.monotonic())
        self.preview = mode
        self.preview_until = time.monotonic() + 5

    def apply(self):
        try:
            rules = rules_from(self.rules.get("1.0", "end"))
        except ValueError as ex:
            messagebox.showerror("网站分类", str(ex), parent=self.app.studio)
            return
        updates = {k: self.vars[k].get() for k in ("sense", "titles", "infer_apps", "app_titles", "learn", "events", "news_notify")}
        before = self.cfg["subscriptions"]
        old_words = self.cfg["keywords"]
        self.cfg.update(
            updates,
            rules=rules,
            excluded=[s.lower() for s in split_words(self.excluded.get())],
            subscriptions=[s for s in SOURCES if self.vars[s].get()],
            keywords=split_words(self.words.get()),
        )
        self.routine.reset()
        self.next_sample = 0
        self.clear_action()
        self.bridge_error = not self.bridge.enable(self.cfg["events"])
        if before != self.cfg["subscriptions"] or old_words != self.cfg["keywords"]:
            self.invalidate()
            self.render_news()
        self.app.save()
        self.render_stats()
        for w in self.feedback.values():
            w.config(text="设置已保存" if not self.bridge_error else "开发事件通道不可用")

    def clear_stats(self):
        if messagebox.askyesno("清空记录", "删除本机全部作息统计？", parent=self.app.studio):
            self.routine.buckets.clear()
            self.routine.reset()
            self.app.save()
            self.render_stats()

    def render_stats(self):
        dt = datetime.now()
        totals = Counter()
        for v in self.routine.buckets.get(dt.date().isoformat(), {}).values():
            totals.update(v)
        state = LABELS.get(self.routine.current, "空闲" if self.routine.current == "nap" else "等待识别")
        if not self.cfg["sense"] or self.app.snooze:
            state = "已暂停"
        elif self.sample_error:
            state = "暂时无法识别"
        self.indicator.config(text="当前状态  " + state)
        habit = self.routine.habit(dt) if self.cfg["learn"] else ""
        self.summary.config(
            text=f"今日累计 {sum(totals.values()) // 60} 分钟  ·  本时段习惯  " + LABELS.get(habit, "暂无")
        )
        canvas = self.bars
        canvas.delete("all")
        for i, (mode, seconds) in enumerate(totals.most_common(8)):
            y = i * 30 + 15
            canvas.create_text(0, y, text=LABELS.get(mode, "其他"), anchor="w", fill=INK)
            canvas.create_rectangle(
                90, y - 6, 90 + 300 * seconds / max(totals.values()), y + 6, fill=GOLD, outline=""
            )
            canvas.create_text(400, y, text=f"{seconds // 60} 分 {seconds % 60} 秒", anchor="w", fill=INK)

    def render_news(self, uid=None):
        lb = self.listbox
        if uid is None and lb.curselection() and lb.curselection()[0] < len(self.visible):
            uid = self.visible[lb.curselection()[0]]["id"]
        self.visible = self.store.feeds[:]
        lb.delete(0, "end")
        self.feed_status.config(text=self.status)
        idx = 0
        for i, r in enumerate(self.visible):
            if uid == r["id"]:
                idx = i
            lb.insert("end", f" {r['source']}  ·  {r['title'][:85]}")
        if self.visible:
            lb.selection_set(idx)
            lb.see(idx)
        self.describe()

    def describe(self):
        sel = self.listbox.curselection()
        self.link = ""
        if not sel:
            self.article.config(text="请在订阅设置选择来源并保存")
            return
        row = self.visible[sel[0]]
        self.link = safe_link(row["url"])
        self.article.config(
            text=row["date"]
            + "  "
            + row["title"][:210]
            + "\n"
            + (self.link.split("/")[2] if self.link else "本条无原文链接")
        )

    def read(self):
        self.describe()
        if self.link:
            webbrowser.open(self.link)
