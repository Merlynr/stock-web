"""Local, day-bounded companionship diary. No raw activity or stock text."""

from collections import Counter
from datetime import date

OUTFITS = ("自动", "原装", "程序员眼镜", "机械键盘", "财神帽", "生日帽", "冬日帽")


def outfit(choice, day):
    if choice != "自动":
        return choice
    return {(5, 20): "生日帽", (1, 1): "财神帽", (12, 25): "冬日帽"}.get((day.month, day.day), "原装")


class Life:
    def __init__(self, data):
        self.data = data
        self.days = data.setdefault("days", {})
        self.today = None
        self.visit(date.today())
        self.data.setdefault("xp", sum(min(180, row.get("minutes", 0)) + min(3, row.get("pets", 0)) * 2
                                       for row in self.days.values()))

    def visit(self, day):
        self.today = str(day)
        if self.today not in self.days:
            self.days[self.today] = {"minutes": 0, "pets": 0}
            self.data["visits"] = self.data.get("visits", 0) + 1
        for key in sorted(self.days)[:-90]:
            if key != self.today:
                self.days.pop(key)
        self.row = self.days[self.today]

    def record(self, event):
        if event.startswith("plan:"):
            plans = self.data.setdefault("plans", {})
            name = event[5:]
            today = self.today
            history = plans.setdefault(name, [])
            if today not in history:
                history.append(today)
                self.data["xp"] = self.data.get("xp", 0) + 5
            self.row.setdefault("plans", {})[name] = True
        elif event == "minute" and self.row["minutes"] < 180:
            self.data["xp"] = self.data.get("xp", 0) + 1
        elif event == "pet" and self.row["pets"] < 3:
            self.data["xp"] = self.data.get("xp", 0) + 2
        if event == "pet":
            self.row["pets"] += 1
        elif event == "minute":
            self.row["minutes"] += 1
        elif event in ("review", "plan"):
            if not self.row.get(event):
                self.row[event] = True
                self.data[event] = self.data.get(event, 0) + 1

    def describe(self, mode):
        visits = self.data["visits"]
        affinity = min(
            100, sum(min(3, row["pets"]) + min(3, row["minutes"] // 10) + 1 for row in self.days.values())
        )
        stage = "小牛" if visits < 7 else "青年牛" if visits < 30 else "成熟牛"
        mood = {
            "bell": "警觉",
            "eat": "有点担心",
            "watch": "关注中",
            "market": "关注中",
            "jump": "雀跃",
            "nap": "悠闲",
            "offline": "等待连接",
        }.get(mode, "亲近" if self.row["pets"] else "放松")
        awards = [
            name
            for key, n, name in (
                ("review", 1, "首次复盘"),
                ("review", 7, "七日复盘"),
                ("plan", 3, "计划践行者"),
            )
            if self.data.get(key, 0) >= n
        ]
        return f"Lv.{1 + self.data['xp'] // 60} · 经验 {self.data['xp'] % 60}/60 · 陪伴 {visits} 天   ·   {stage}   ·   {mood}   ·   亲密度 {affinity}/100", "、".join(
            awards
        ) or "完成首次复盘即可解锁成就"

    def diary(self, routine, labels):
        lines = []
        for day, row in sorted(self.days.items(), reverse=True):
            if day[5:] == "05-20":
                lines.append("今天是小满的生日！谢谢你陪我又长大一岁。")
            mins = row["minutes"]
            lines.append(f"{day}   陪伴 {mins // 60} 小时 {mins % 60} 分钟，摸头 {row['pets']} 次。")
            totals = Counter()
            for v in routine.get(day, {}).values():
                totals.update(v)
            items = [
                f"{labels[k]}约 {v // 60} 分钟" for k, v in totals.most_common(3) if k in labels and v >= 60
            ]
            if items:
                lines.append("我们一起" + "，".join(items) + "。")
            if row.get("alerts"):
                lines.append(f"收到 {row['alerts']} 条行情提醒。")
            if row.get("review"):
                lines.append("收盘复盘完成。")
            if row.get("plan"):
                lines.append("今日计划已打卡。")
            if row.get("plans"):
                lines.append("计划打卡：" + "、".join(row["plans"]) + "。")
            lines.append("")
        return "\n".join(lines)
