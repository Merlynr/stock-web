"""Local-first fixed-pad treasure hunt, 4-tier accessories, 3-tier pity, and backpack UI."""

from __future__ import annotations

import random
import tkinter as tk
from datetime import date, datetime
from tkinter import messagebox, ttk

try:
    from .pet_data import CST
except ImportError:
    from pet_data import CST

FONT = "Microsoft YaHei UI"
INK = "#4b2e26"
PAPER = "#fff7e4"
MILK = "#fffdf7"
GOLD = "#ffd273"
GREEN = "#33634b"
RED = "#ad3521"

RARITY_LABELS = {
    "common": "普通",
    "fine": "精致",
    "rare": "稀有",
    "legendary": "传说",
}

RARITY_COLORS = {
    "common": "#8b6b4a",
    "fine": "#2b7a78",
    "rare": "#6d3b9e",
    "legendary": "#c58400",
}

SLOT_LABELS = {
    "chest": "胸前",
    "tail": "尾尖",
    "bell": "铃扣",
    "backpack": "背包",
    "eyes": "眼部",
    "scarf": "围巾",
    "ear": "耳部",
    "cape": "身披",
    "head": "头部",
}

ITEMS = (
    {"id": "leaf_pin", "name": "小叶胸针", "rarity": "common", "slot": "chest"},
    {"id": "cloth_tail_knot", "name": "布结尾饰", "rarity": "common", "slot": "tail"},
    {"id": "wood_bell_clasp", "name": "圆木铃扣", "rarity": "common", "slot": "bell"},
    {"id": "seed_bag", "name": "种子挎包", "rarity": "fine", "slot": "backpack"},
    {"id": "copper_monocle", "name": "铜边单片镜", "rarity": "fine", "slot": "eyes"},
    {"id": "fluorite_lamp", "name": "萤石灯坠", "rarity": "fine", "slot": "bell"},
    {"id": "cloud_scarf", "name": "云纹围巾", "rarity": "rare", "slot": "scarf"},
    {"id": "crescent_earring", "name": "月牙耳坠", "rarity": "rare", "slot": "ear"},
    {"id": "sand_compass", "name": "星砂罗盘", "rarity": "rare", "slot": "backpack"},
    {"id": "galaxy_cape", "name": "星河斗篷", "rarity": "legendary", "slot": "cape"},
    {"id": "season_crown", "name": "四季花冠", "rarity": "legendary", "slot": "head"},
    {"id": "time_watch", "name": "时光怀表", "rarity": "legendary", "slot": "chest"},
)
ITEM_BY_ID = {item["id"]: item for item in ITEMS}

BASE_POOL = (
    ("exploration_xp", 4500),
    ("stardust", 2500),
    ("common", 2000),
    ("fine", 700),
    ("rare", 250),
    ("legendary", 50),
)
DUPLICATE_STARDUST = {"common": 2, "fine": 6, "rare": 20, "legendary": 80}
CRAFT_COST = {"common": 12, "fine": 40, "rare": 150, "legendary": 600}

READY_MINUTES = 30
STORED_CAP_MINUTES = 60
AUTO_CHECK_MINUTES = (35, 40, 45, 50, 55)
AUTO_CHECK_PROB = 0.3
MAX_DAILY_ATTEMPTS = 3
MAX_EQUIPPED = 3
MAX_HISTORY = 30
XP_PER_DISCOVERY = 8
STARDUST_PER_DISCOVERY = 3

MILESTONES = (
    (1, "布袋"),
    (10, "小铲"),
    (30, "折叠地图"),
    (100, "整理收藏动作"),
    (365, "探索纪念章"),
)


def default_exploration():
    return {
        "enabled": False,
        "auto_enabled": False,
        "presence_minutes": 0,
        "checked_nodes": [],
        "ready": False,
        "last_day": "",
        "daily_attempts": 0,
        "total_attempts": 0,
        "pity": {"any_accessory": 0, "rare_or_above": 0, "legendary": 0},
        "stardust": 0,
        "collection": {},
        "equipped": [],
        "history": [],
    }


def normalize_exploration(raw):
    base = default_exploration()
    if not isinstance(raw, dict):
        return base
    base["enabled"] = bool(raw.get("enabled"))
    base["auto_enabled"] = bool(raw.get("auto_enabled"))
    base["presence_minutes"] = max(0, min(STORED_CAP_MINUTES, int(raw.get("presence_minutes") or 0)))
    nodes = raw.get("checked_nodes")
    if isinstance(nodes, list):
        base["checked_nodes"] = sorted({int(n) for n in nodes if isinstance(n, (int, float)) and n in AUTO_CHECK_MINUTES})
    base["ready"] = bool(raw.get("ready")) or base["presence_minutes"] >= READY_MINUTES
    last_day = raw.get("last_day")
    if isinstance(last_day, str) and len(last_day) == 10:
        base["last_day"] = last_day
    base["daily_attempts"] = max(0, min(MAX_DAILY_ATTEMPTS, int(raw.get("daily_attempts") or 0)))
    base["total_attempts"] = max(0, int(raw.get("total_attempts") or 0))
    pity = raw.get("pity") if isinstance(raw.get("pity"), dict) else {}
    base["pity"] = {
        "any_accessory": max(0, int(pity.get("any_accessory") or 0)),
        "rare_or_above": max(0, int(pity.get("rare_or_above") or 0)),
        "legendary": max(0, int(pity.get("legendary") or 0)),
    }
    base["stardust"] = max(0, int(raw.get("stardust") or 0))
    col = raw.get("collection")
    if isinstance(col, dict):
        cleaned = {}
        for item_id, meta in col.items():
            if item_id in ITEM_BY_ID and isinstance(meta, dict):
                cleaned[item_id] = {
                    "first_day": str(meta.get("first_day") or ""),
                    "count": max(1, int(meta.get("count") or 1)),
                }
        base["collection"] = cleaned
    eq = raw.get("equipped")
    if isinstance(eq, list):
        valid = []
        for item_id in eq:
            if item_id in base["collection"] and item_id not in valid:
                valid.append(item_id)
        base["equipped"] = valid[:MAX_EQUIPPED]
    hist = raw.get("history")
    if isinstance(hist, list):
        base["history"] = [h for h in hist[-MAX_HISTORY:] if isinstance(h, dict)]
    return base


def _weighted_choice(pairs, rng):
    total = sum(w for _, w in pairs)
    pick = rng.randrange(total)
    acc = 0
    for key, weight in pairs:
        acc += weight
        if pick < acc:
            return key
    return pairs[-1][0]


class TreasureHunt:
    """Manages local-first treasure hunt eligibility, draws, pity, crafting, and equipment."""

    def __init__(self, life_data, rng=None):
        self.life_data = life_data
        self.rng = rng or random.Random()
        self.state = normalize_exploration(life_data.get("exploration"))
        life_data["exploration"] = self.state
        if "explore_xp" not in life_data or not isinstance(life_data.get("explore_xp"), int):
            life_data["explore_xp"] = max(0, int(life_data.get("explore_xp") or 0))

    @staticmethod
    def _day_str(today=None):
        if today is None:
            return datetime.now(CST).date().isoformat()
        if isinstance(today, date):
            return today.isoformat()
        return str(today)

    def _sync_day(self, today_str):
        last = self.state["last_day"]
        if not last:
            self.state["last_day"] = today_str
            self.state["daily_attempts"] = 0
            return "ok"
        if today_str < last:
            return "rollback"
        if today_str > last:
            self.state["last_day"] = today_str
            self.state["daily_attempts"] = 0
        return "ok"

    def remaining_attempts(self, today=None):
        today_str = self._day_str(today)
        if self._sync_day(today_str) == "rollback":
            return 0
        return max(0, MAX_DAILY_ATTEMPTS - self.state["daily_attempts"])

    def record_presence_minute(self, active=True):
        """Record 1 valid companion minute. Returns True if an auto-explore trigger fired."""
        if not self.state["enabled"] or not active:
            return False
        mins = min(STORED_CAP_MINUTES, self.state["presence_minutes"] + 1)
        self.state["presence_minutes"] = mins
        if mins >= READY_MINUTES:
            self.state["ready"] = True
        if not self.state["auto_enabled"]:
            return False
        if mins >= STORED_CAP_MINUTES:
            return True
        if mins in AUTO_CHECK_MINUTES and mins not in self.state["checked_nodes"]:
            self.state["checked_nodes"].append(mins)
            return self.rng.random() < AUTO_CHECK_PROB
        return False

    def can_start_reward_hunt(self, today=None):
        if not self.state["enabled"]:
            return False, "请先在背包/设置中开启窗口寻宝"
        if not self.state["ready"] and self.state["presence_minutes"] < READY_MINUTES:
            need = READY_MINUTES - self.state["presence_minutes"]
            return False, f"还需有效陪伴 {need} 分钟"
        today_str = self._day_str(today)
        if self._sync_day(today_str) == "rollback":
            return False, "检测到系统时间回拨，今日奖励进度已冻结"
        if self.state["daily_attempts"] >= MAX_DAILY_ATTEMPTS:
            return False, "今天已探索 3 次，再去看看风景"
        return True, ""

    def start_hunt(self, *, today=None, cosmetic=False):
        """Execute a fixed-pad treasure hunt and return the fixed result dict."""
        today_str = self._day_str(today)
        day_status = self._sync_day(today_str)
        if cosmetic or day_status == "rollback" or self.state["daily_attempts"] >= MAX_DAILY_ATTEMPTS:
            return {"kind": "sightsee", "title": "散步看看", "detail": "沿小垫子逛了一圈，看看风景。"}

        ok, reason = self.can_start_reward_hunt(today_str)
        if not ok:
            return {"kind": "blocked", "title": "暂不可出发", "detail": reason}

        self.state["presence_minutes"] = 0
        self.state["checked_nodes"] = []
        self.state["ready"] = False
        self.state["daily_attempts"] += 1
        self.state["total_attempts"] += 1

        pity = self.state["pity"]
        if pity["legendary"] >= 199:
            outcome = "legendary"
        elif pity["rare_or_above"] >= 39:
            outcome = _weighted_choice((("rare", 250), ("legendary", 50)), self.rng)
        elif pity["any_accessory"] >= 4:
            outcome = _weighted_choice((("common", 2000), ("fine", 700), ("rare", 250), ("legendary", 50)), self.rng)
        else:
            outcome = _weighted_choice(BASE_POOL, self.rng)

        if outcome == "exploration_xp":
            for k in pity:
                pity[k] += 1
            self.life_data["explore_xp"] = self.life_data.get("explore_xp", 0) + XP_PER_DISCOVERY
            result = {
                "kind": "exploration_xp",
                "amount": XP_PER_DISCOVERY,
                "day": today_str,
                "title": "经验发现",
                "detail": f"今天学到一点新东西，探索经验 +{XP_PER_DISCOVERY}",
            }
        elif outcome == "stardust":
            for k in pity:
                pity[k] += 1
            self.state["stardust"] += STARDUST_PER_DISCOVERY
            result = {
                "kind": "stardust",
                "amount": STARDUST_PER_DISCOVERY,
                "day": today_str,
                "title": "星屑材料",
                "detail": f"捡到 {STARDUST_PER_DISCOVERY} 份星屑",
            }
        else:
            pity["any_accessory"] = 0
            if outcome in ("rare", "legendary"):
                pity["rare_or_above"] = 0
            else:
                pity["rare_or_above"] += 1
            if outcome == "legendary":
                pity["legendary"] = 0
            else:
                pity["legendary"] += 1

            tier_items = [item for item in ITEMS if item["rarity"] == outcome]
            unowned = [item for item in tier_items if item["id"] not in self.state["collection"]]
            chosen = self.rng.choice(unowned or tier_items)
            item_id = chosen["id"]
            if item_id in self.state["collection"]:
                self.state["collection"][item_id]["count"] += 1
                dust = DUPLICATE_STARDUST[outcome]
                self.state["stardust"] += dust
                result = {
                    "kind": "duplicate",
                    "rarity": outcome,
                    "item_id": item_id,
                    "item_name": chosen["name"],
                    "stardust": dust,
                    "day": today_str,
                    "title": f"{RARITY_LABELS[outcome]} · {chosen['name']}",
                    "detail": f"已有这件，收好了 {dust} 份星屑",
                }
            else:
                self.state["collection"][item_id] = {"first_day": today_str, "count": 1}
                result = {
                    "kind": "accessory",
                    "rarity": outcome,
                    "item_id": item_id,
                    "item_name": chosen["name"],
                    "day": today_str,
                    "title": f"新发现 · {RARITY_LABELS[outcome]}",
                    "detail": f"获得 {chosen['name']}（{SLOT_LABELS[chosen['slot']]}）",
                }

        self.state["history"].append(result)
        self.state["history"] = self.state["history"][-MAX_HISTORY:]
        return result

    def craft(self, item_id):
        item = ITEM_BY_ID.get(item_id)
        if not item:
            raise ValueError("未知饰品")
        if item_id in self.state["collection"]:
            raise ValueError("已拥有该饰品")
        cost = CRAFT_COST[item["rarity"]]
        if self.state["stardust"] < cost:
            raise ValueError(f"星屑不足，需要 {cost} 份")
        self.state["stardust"] -= cost
        self.state["collection"][item_id] = {"first_day": self._day_str(), "count": 1}
        entry = {
            "kind": "craft",
            "rarity": item["rarity"],
            "item_id": item_id,
            "item_name": item["name"],
            "stardust": -cost,
            "day": self._day_str(),
            "title": "星屑合成",
            "detail": f"消耗 {cost} 份星屑合成了 {item['name']}",
        }
        self.state["history"].append(entry)
        self.state["history"] = self.state["history"][-MAX_HISTORY:]
        return entry

    def toggle_equip(self, item_id):
        if item_id not in self.state["collection"]:
            raise ValueError("尚未拥有该饰品")
        equipped = list(self.state["equipped"])
        if item_id in equipped:
            equipped.remove(item_id)
            self.state["equipped"] = equipped
            return False
        target = ITEM_BY_ID[item_id]
        target_slot = target["slot"]
        conflict_slots = {target_slot}
        if target_slot == "cape":
            conflict_slots.add("backpack")
        elif target_slot == "backpack":
            conflict_slots.add("cape")
        equipped = [eid for eid in equipped if ITEM_BY_ID[eid]["slot"] not in conflict_slots]
        while len(equipped) >= MAX_EQUIPPED:
            equipped.pop(0)
        equipped.append(item_id)
        self.state["equipped"] = equipped
        return True

    def unlocked_milestones(self):
        total = self.state["total_attempts"]
        return [label for req, label in MILESTONES if total >= req]


def open_treasure_dialog(app):
    """Open or focus the backpack, crafting, and exploration dialog on Client."""
    w = app.window("backpack", "小满 · 寻宝背包与装扮", 540, 560)
    hunt = app.treasure
    status_var = tk.StringVar(w)
    pity_var = tk.StringVar(w)
    enabled_var = tk.BooleanVar(w, hunt.state["enabled"])
    auto_var = tk.BooleanVar(w, hunt.state["auto_enabled"])

    head = tk.Frame(w, bg=PAPER)
    head.pack(fill="x", padx=12, pady=(10, 4))
    tk.Label(head, text="固定小垫子寻宝 · 本机优先", bg=PAPER, fg=INK, font=(FONT, 13, "bold")).pack(side="left")

    toggles = tk.Frame(w, bg=PAPER)
    toggles.pack(fill="x", padx=12, pady=2)

    def save_toggles():
        hunt.state["enabled"] = enabled_var.get()
        hunt.state["auto_enabled"] = auto_var.get()
        app.pet_sync.next = 0
        app.save()
        refresh()

    tk.Checkbutton(toggles, text="开启窗口寻宝", variable=enabled_var, command=save_toggles, bg=PAPER, font=(FONT, 10)).pack(side="left")
    tk.Checkbutton(toggles, text="空闲时自动出发（上午/下午/傍晚）", variable=auto_var, command=save_toggles, bg=PAPER, font=(FONT, 10)).pack(side="left", padx=8)

    tk.Label(w, textvariable=status_var, bg=PAPER, fg=GREEN, font=(FONT, 10), justify="left").pack(anchor="w", padx=14, pady=3)
    tk.Label(w, textvariable=pity_var, bg=PAPER, fg=INK, font=(FONT, 9), justify="left").pack(anchor="w", padx=14, pady=2)

    btn_row = tk.Frame(w, bg=PAPER)
    btn_row.pack(fill="x", padx=12, pady=6)
    start_btn = tk.Button(btn_row, bg=GOLD, fg=INK, relief="flat", font=(FONT, 9, "bold"), padx=10, pady=4, cursor="hand2")
    start_btn.pack(side="left")

    def do_hunt():
        ok, _ = hunt.can_start_reward_hunt()
        res = app.start_treasure_hunt(cosmetic=not ok)
        if res.get("kind") == "blocked":
            messagebox.showinfo("小满寻宝", res["detail"], parent=w)
        refresh()

    start_btn.configure(command=do_hunt)

    nav = ttk.Notebook(w)
    nav.pack(fill="both", expand=True, padx=12, pady=(4, 10))
    col_tab = tk.Frame(nav, bg=MILK)
    log_tab = tk.Frame(nav, bg=MILK)
    nav.add(col_tab, text="饰品收藏与合成")
    nav.add(log_tab, text="探索记录")

    col_canvas = tk.Canvas(col_tab, bg=MILK, highlightthickness=0)
    col_scroll = tk.Scrollbar(col_tab, command=col_canvas.yview)
    col_inner = tk.Frame(col_canvas, bg=MILK)
    col_inner.bind("<Configure>", lambda e: col_canvas.configure(scrollregion=col_canvas.bbox("all")))
    col_canvas.create_window((0, 0), window=col_inner, anchor="nw")
    col_canvas.configure(yscrollcommand=col_scroll.set)
    col_scroll.pack(side="right", fill="y")
    col_canvas.pack(side="left", fill="both", expand=True)

    log_text = tk.Text(log_tab, bg=MILK, fg=INK, relief="flat", font=(FONT, 9), wrap="word", padx=10, pady=8)
    log_text.pack(fill="both", expand=True)

    def refresh():
        hunt._sync_day(hunt._day_str())
        mins = hunt.state["presence_minutes"]
        rem = hunt.remaining_attempts()
        xp = hunt.life_data.get("explore_xp", 0)
        dust = hunt.state["stardust"]
        milestones = "、".join(hunt.unlocked_milestones()) or "暂无"
        status_var.set(
            f"陪伴进度 {mins}/{READY_MINUTES} 分钟{'（可出发）' if mins >= READY_MINUTES else ''}   ·   "
            f"今日剩余 {rem}/{MAX_DAILY_ATTEMPTS} 次   ·   星屑 {dust}   ·   探索经验 {xp}\n"
            f"探索里程碑：{milestones}"
        )
        pity = hunt.state["pity"]
        pity_var.set(
            f"保底计数：饰品 {pity['any_accessory']}/5   ·   稀有及以上 {pity['rare_or_above']}/40   ·   传说 {pity['legendary']}/200"
        )
        ok, _ = hunt.can_start_reward_hunt()
        start_btn.configure(text="出去找找" if ok else "散步看看（只看风景）")

        for child in col_inner.winfo_children():
            child.destroy()

        for item in ITEMS:
            iid = item["id"]
            rarity = item["rarity"]
            owned = iid in hunt.state["collection"]
            equipped = iid in hunt.state["equipped"]
            row = tk.Frame(col_inner, bg=MILK, pady=3)
            row.pack(fill="x", padx=8)
            tag = f"[{RARITY_LABELS[rarity]}] {item['name']} · {SLOT_LABELS[item['slot']]}"
            if owned:
                count = hunt.state["collection"][iid]["count"]
                tag += f"  (拥有×{count})"
            tk.Label(row, text=tag, bg=MILK, fg=RARITY_COLORS[rarity], font=(FONT, 9, "bold" if equipped else "normal")).pack(side="left")
            if owned:
                def on_equip(target=iid):
                    hunt.toggle_equip(target)
                    app.cache.clear()
                    app.pet_sync.next = 0
                    app.save()
                    refresh()

                tk.Button(
                    row,
                    text="卸下" if equipped else "装备",
                    command=on_equip,
                    bg=GOLD if not equipped else "#e8dcc4",
                    fg=INK,
                    relief="flat",
                    font=(FONT, 8, "bold"),
                    padx=8,
                ).pack(side="right")
            else:
                cost = CRAFT_COST[rarity]

                def on_craft(target=iid):
                    try:
                        hunt.craft(target)
                        app.pet_sync.next = 0
                        app.save()
                        refresh()
                    except ValueError as exc:
                        messagebox.showwarning("无法合成", str(exc), parent=w)

                tk.Button(
                    row,
                    text=f"合成 ({cost}星屑)",
                    command=on_craft,
                    bg="#efe6d2",
                    fg=INK,
                    relief="flat",
                    font=(FONT, 8),
                    padx=6,
                    state="normal" if dust >= cost else "disabled",
                ).pack(side="right")

        log_text.configure(state="normal")
        log_text.delete("1.0", "end")
        entries = list(reversed(hunt.state["history"]))
        if not entries:
            log_text.insert("end", "还没有探索记录。开启窗口寻宝并累计陪伴 30 分钟后即可出发！")
        else:
            for e in entries:
                log_text.insert("end", f"[{e.get('day', '')}] {e.get('title', '')} — {e.get('detail', '')}\n")
        log_text.configure(state="disabled")

    app.refresh_backpack = refresh
    refresh()
