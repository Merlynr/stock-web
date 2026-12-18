"""Day-bounded companionship diary. Optional slot markers support multi-device merging."""

from collections import Counter
from datetime import date, datetime

TREE = {
    "专注力": ("code", "pair", "terminal", "server", "bug", "commit", "build", "success", "study", "research", "puzzle", "book", "paper", "chart"),
    "自律力": ("plan", "review"),
    "陪伴力": ("pet", "minute", "visit"),
}
CAREERS = {
    "程序员": ("code", "pair", "terminal", "server", "bug", "commit", "build", "success"),
    "备考公": ("study", "research", "puzzle", "book"),
}
MILESTONES = ((0, "种子"), (10, "萌芽"), (40, "新枝"), (100, "成树"), (240, "繁茂"))
EARLY_STAGES = ((0, "绒团"), (7, "探耳"), (30, "月牙"), (100, "追风"), (180, "麦穗"))

OUTFITS = ("自动", "原装", "程序员眼镜", "机械键盘", "学者眼镜", "学士帽", "财神帽", "生日帽", "冬日帽")


def outfit(choice, day):
    if choice != "自动":
        return choice
    return {(5, 20): "生日帽", (1, 1): "财神帽", (12, 25): "冬日帽"}.get((day.month, day.day), "原装")


class Life:
    def __init__(self, data, device=None):
        self.device = device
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
        self._ensure_first_met(day)

    def _ensure_first_met(self, fallback_day=None):
        raw = self.data.get("first_met")
        if isinstance(raw, str) and raw:
            try:
                date.fromisoformat(raw)
                return raw
            except ValueError:
                pass
        earliest = min(self.days) if self.days else str(fallback_day or date.today())
        self.data["first_met"] = earliest
        return earliest

    def met_days(self, today=None):
        first_met = self._ensure_first_met(today)
        try:
            start = date.fromisoformat(first_met)
        except ValueError:
            return 0
        if today is None:
            ref = date.fromisoformat(self.today) if self.today else date.today()
        elif isinstance(today, str):
            ref = date.fromisoformat(today)
        else:
            ref = today
        return max(0, (ref - start).days)

    def growth_stage(self, today=None):
        days = self.met_days(today)
        idx = 0
        name = EARLY_STAGES[0][1]
        for i, (threshold, label) in enumerate(EARLY_STAGES):
            if days >= threshold:
                idx, name = i, label
        return idx, name

    def total_xp(self):
        return self.data.get("xp", 0) + self.data.get("explore_xp", 0)

    def mark_slot(self, key, period):
        if not self.device:
            return True
        now = datetime.now()
        bit = 1 << ((now.hour * 60 + now.minute) // period)
        slots = int(self.row.get(key, "0"), 16)
        self.row[key] = format(slots | bit, "x")
        return not slots & bit

    def record(self, event):
        if event == "minute" and not self.mark_slot("slots", 1):
            return
        if event == "pet" and self.device:
            counts = self.row.setdefault("touches", {})
            counts[self.device] = counts.get(self.device, 0) + 1
        if event.startswith("plan:"):
            plans = self.data.setdefault("plans", {})
            name = event[5:]
            today = self.today
            history = plans.setdefault(name, [])
            if today in history:
                return
            history.append(today)
            self.data["xp"] = self.data.get("xp", 0) + 5
            self.gain("自律力", 5, daily_cap=30)
            self.row.setdefault("plans", {})[name] = True
            streaks = self.data.setdefault("streaks", {})
            previous = plans[name][-2] if len(plans[name]) > 1 else ""
            try:
                consecutive = (date.fromisoformat(today) - date.fromisoformat(previous)).days == 1
            except ValueError:
                consecutive = False
            streaks[name] = streaks.get(name, 0) + 1 if consecutive else 1
            self.data["best_streak"] = max(self.data.get("best_streak", 0), streaks[name])
        elif event == "minute" and self.row["minutes"] < 180:
            self.data["xp"] = self.data.get("xp", 0) + 1
            self.gain("陪伴力", 1, daily_cap=186)
        elif event == "pet" and self.row["pets"] < 3:
            self.data["xp"] = self.data.get("xp", 0) + 2
            self.gain("陪伴力", 2, daily_cap=186)
        if event == "pet":
            self.row["pets"] += 1
        elif event == "minute":
            self.row["minutes"] += 1
        elif event in ("review", "plan"):
            if not self.row.get(event):
                self.row[event] = True
                self.data[event] = self.data.get(event, 0) + 1
                if event == "review":
                    self.gain("自律力", 3, daily_cap=30)
                    self.data["xp"] = self.data.get("xp", 0) + 3

    def gain(self, branch, points, daily_cap):
        branches = self.data.setdefault("branches", {})
        branches[branch] = branches.get(branch, 0) + points
        day = self.row
        earned = day.setdefault("branch_xp", {})
        before = earned.get(branch, 0)
        earned[branch] = min(daily_cap, before + points)
        branches[branch] -= before + points - earned[branch]

    def activity(self, mode, seconds):
        branch = "专注力" if mode in TREE["专注力"] else ""
        # Switch theme only after sustained, positively classified foreground activity.
        career = next((name for name, modes in CAREERS.items() if mode in modes), "")
        if career and seconds >= 300:
            self.data["career"] = career
        career = self.data.get("career", "程序员")
        career_branch = "工程路线" if career == "程序员" else "备考路线"
        is_career_activity = mode in CAREERS.get(career, ())
        if not branch or seconds < 300:
            return False
        cap = 30
        earned = self.row.setdefault("branch_xp", {}).get(branch, 0)
        points = min(seconds // 300, max(0, cap - earned))
        changed = False
        if points and self.mark_slot("focus_slots", 5):
            self.gain(branch, points, cap)
            self.data["xp"] = self.data.get("xp", 0) + points
            changed = True
        if is_career_activity:
            career_xp = self.data.setdefault("career_xp", {})
            before = career_xp.get(career, 0)
            daily = self.row.setdefault("career_xp", {})
            add = min(seconds // 300, max(0, cap - daily.get(career, 0)))
            if add and self.mark_slot("code_slots" if career == "程序员" else "study_slots", 5):
                daily[career] = daily.get(career, 0) + add
                career_xp[career] = before + add
                changed = True
        return changed

    def unlocked_outfits(self):
        unlocked = ["自动", "原装", "财神帽", "生日帽", "冬日帽"]
        xp = self.data.setdefault("career_xp", {})
        if xp.get("程序员", 0) >= 10:
            unlocked.append("程序员眼镜")
        if xp.get("程序员", 0) >= 40:
            unlocked.append("机械键盘")
        if xp.get("备考公", 0) >= 10:
            unlocked.append("学者眼镜")
        if xp.get("备考公", 0) >= 40:
            unlocked.append("学士帽")
        return tuple(unlocked)

    def affinity_breakdown(self):
        visits = min(100, len(self.days))
        pets = min(100, sum(min(3, row.get("pets", 0)) for row in self.days.values()))
        minutes = min(100, sum(min(3, row.get("minutes", 0) // 10) for row in self.days.values()))
        total = min(100, visits + pets + minutes)
        return total, visits, pets, minutes

    def tree(self):
        branches = self.data.setdefault("branches", {})
        career = self.data.get("career", "程序员")
        career_xp = self.data.setdefault("career_xp", {}).get(career, 0)
        career_branch = "工程路线" if career == "程序员" else "备考路线"
        lines = [f"成长树 · 当前主题 {career}（可切换，经验保留）"]
        for name in TREE:
            xp = branches.get(name, 0)
            stage = max((label for n, label in MILESTONES if xp >= n), default="種子")
            next_node = next(((n, label) for n, label in MILESTONES if n > xp), None)
            progress = f"{xp} XP · {stage}"
            if next_node:
                progress += f" · 距{next_node[1]} {next_node[0]-xp}"
            lines.append(f"{name}  ──  {progress}")
        rewards = {"程序员": ((10, "程序员眼镜"), (40, "机械键盘")),
                   "备考公": ((10, "学者眼镜"), (40, "学士帽"))}
        lines.append(f"{career_branch}经验  {career_xp} XP")
        for threshold, item in rewards[career]:
            lines.append(f"{item} · {'已解锁' if career_xp >= threshold else f'路线经验达到 {threshold} 解锁'}")
        lines.append("成长路线随前台活动自动切换，已获得经验保留。")
        streaks = self.data.get("streaks", {})
        if streaks:
            lines.append("各计划连续打卡：" + " · ".join(f"{name} {days} 天" for name, days in sorted(streaks.items())))
        lines.append(f"最佳连续计划打卡 {self.data.get('best_streak', 0)} 天")
        lines.append("解锁节点：种子 0 · 萌芽 10 · 新枝 40 · 成树 100 · 繁茂 240 XP")
        return "\n".join(lines)

    def describe(self, mode):
        visits = self.data["visits"]
        affinity, visit_points, pet_points, minute_points = self.affinity_breakdown()
        _, stage = self.growth_stage()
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
        return f"Lv.{1 + self.data['xp'] // 60} · 经验 {self.data['xp'] % 60}/60 · 陪伴 {visits} 天   ·   {stage}   ·   {mood}   ·   亲密度 {affinity}/100（陪伴 {visit_points} + 摸头 {pet_points} + 时长 {minute_points}）", "、".join(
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
