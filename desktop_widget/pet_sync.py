"""Merge Xiaoman's portable state. Only explicit allowlisted fields cross the network."""

import hashlib
import json
import queue
import threading
import time
from collections import Counter
from datetime import date

if __package__:
    from .pet_data import category, diagnose, fetch, retry_delay, urgent
    from .treasure import ITEM_BY_ID, MAX_EQUIPPED, normalize_exploration
else:
    from pet_data import category, diagnose, fetch, retry_delay, urgent
    from treasure import ITEM_BY_ID, MAX_EQUIPPED, normalize_exploration

PATH = "/v1/integrations/stock-web/pet-sync"
COUNTS = ("minutes", "pets", "alerts", "focus", "code", "study")
MASKS = ("slots", "focus_slots", "code_slots", "study_slots")
FLAGS = ("review", "plan", "birthday")
BRANCHES = ("专注力", "自律力", "陪伴力")
CAREERS = ("程序员", "备考公")


def receipt_key(row):
    if category(row) == "简报":
        identity = ("report", row["kind"], row.get("report_day") or row["id"])
    elif row.get("kind") == "market" and not row.get("uid"):
        identity = ("market", row["date"])
    else:
        identity = ("ack" if urgent(row) else "alert", row.get("uid") or row.get("alert_id") or row["id"])
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def read_marks(rows, known=(), limit=None):
    cutoff = time.time() - 30 * 86400
    marks = {}
    for row in rows:
        if row["read"] and row["received"] > cutoff:
            key = receipt_key(row)
            if key not in known:
                marks[key] = int(row["received"])
                if len(marks) == limit:
                    break
    return marks


def wire_day(row):
    # Older clients only have aggregate counts. Keep those separate from new tagged actions.
    day = {key: bool(row.get(key)) for key in FLAGS}
    day.update({key: row.get(key, "0") for key in MASKS})
    day["touches"] = dict(row.get("touches", {}))
    day["notices"] = sorted(set(row.get("notices", [])))
    day["plans"] = sorted(row.get("plans", {}))
    career = row.get("career_xp", {})
    totals = [row["minutes"], row["pets"], row.get("alerts", 0),
              row.get("branch_xp", {}).get("专注力", 0), career.get("程序员", 0), career.get("备考公", 0)]
    for key, value, tagged in zip(COUNTS, totals, tagged_counts(day)):
        day[key] = max(0, value - tagged)
    return day


def tagged_counts(day):
    minutes, focus, code, study = (int(day[k], 16).bit_count() for k in MASKS)
    return minutes, sum(day["touches"].values()), len(day["notices"]), focus, code, study


def day_values(day):
    minutes, pets, alerts, focus, code, study = (
        day[k] + extra for k, extra in zip(COUNTS, tagged_counts(day))
    )
    minutes = min(1440, minutes)
    companion = min(180, minutes) + 2 * min(3, pets)
    discipline = 3 * day["review"] + 5 * len(day["plans"])
    focus = min(30, focus)
    score = Counter({"visits": 1, "review": int(day["review"]), "plan": int(day["plan"]),
                     "xp": companion + discipline + focus, "陪伴力": companion,
                     "自律力": min(30, discipline), "专注力": focus,
                     "程序员": min(30, code), "备考公": min(30, study)})
    row = {k: day[k] for k in (*FLAGS, *MASKS, "touches", "notices")}
    row.update(minutes=minutes, pets=pets, alerts=alerts, plans=dict.fromkeys(day["plans"], True),
               branch_xp={k: score[k] for k in BRANCHES}, career_xp={k: score[k] for k in CAREERS})
    return row, score


def _wire_exploration(raw):
    if not isinstance(raw, dict):
        return None
    exp = normalize_exploration(raw)
    has_data = (
        exp["daily_attempts"] > 0
        or exp["total_attempts"] > 0
        or exp["stardust"] > 0
        or any(exp["pity"].values())
        or bool(exp["collection"])
        or bool(exp["equipped"])
    )
    if not has_data:
        return None
    out = {
        "attempts": exp["daily_attempts"],
        "total_attempts": exp["total_attempts"],
        "stardust": exp["stardust"],
        "pity": dict(exp["pity"]),
        "collection": {k: int(v.get("count", 1)) for k, v in exp["collection"].items()},
        "equipped": {ITEM_BY_ID[iid]["slot"]: iid for iid in exp["equipped"] if iid in ITEM_BY_ID},
    }
    if exp["last_day"]:
        out["last_day"] = exp["last_day"]
    return out


def _join_exploration(a, b):
    if a is None:
        return b
    if b is None:
        return a
    a_day = a.get("last_day") or ""
    b_day = b.get("last_day") or ""
    if a_day == b_day:
        last_day = a_day
        attempts = max(int(a.get("attempts") or 0), int(b.get("attempts") or 0))
    elif a_day > b_day:
        last_day = a_day
        attempts = int(a.get("attempts") or 0)
    else:
        last_day = b_day
        attempts = int(b.get("attempts") or 0)
    a_pity, b_pity = a.get("pity") or {}, b.get("pity") or {}
    pity = {k: max(int(a_pity.get(k) or 0), int(b_pity.get(k) or 0)) for k in a_pity.keys() | b_pity.keys()}
    a_col, b_col = a.get("collection") or {}, b.get("collection") or {}
    collection = {k: max(int(a_col.get(k) or 0), int(b_col.get(k) or 0)) for k in a_col.keys() | b_col.keys()}
    out = {
        "attempts": attempts,
        "total_attempts": max(int(a.get("total_attempts") or 0), int(b.get("total_attempts") or 0)),
        "stardust": max(int(a.get("stardust") or 0), int(b.get("stardust") or 0)),
        "pity": pity,
        "collection": collection,
        "equipped": dict(a["equipped"]) if "equipped" in a else dict(b.get("equipped") or {}),
    }
    if last_day:
        out["last_day"] = last_day
    return out


def snapshot(data):
    days = {key: wire_day(row) for key, row in data["days"].items()}
    past = Counter({k: data.get(k, 0) for k in ("visits", "plan", "review", "xp")})
    past.update({k: data.get("branches", {}).get(k, 0) for k in BRANCHES})
    past.update({k: data.get("career_xp", {}).get(k, 0) for k in CAREERS})
    for day in days.values():
        past.subtract(day_values(day)[1])
    plans = {k: sorted(set(v)) for k, v in data.get("plans", {}).items()}
    doc = {"days": days, "past": dict(+past), "plans": plans}
    first_met = data.get("first_met")
    if isinstance(first_met, str) and len(first_met) == 10:
        doc["first_met"] = first_met
    explore_xp = int(data.get("explore_xp") or 0)
    if explore_xp > 0:
        doc["explore_xp"] = explore_xp
    exploration = _wire_exploration(data.get("exploration"))
    if exploration is not None:
        doc["exploration"] = exploration
    return doc


def join_day(a, b):
    day = {k: max(a[k], b[k]) for k in COUNTS}
    day.update({k: a[k] or b[k] for k in FLAGS})
    day.update({k: format(int(a[k], 16) | int(b[k], 16), "x") for k in MASKS})
    for k in ("plans", "notices"):
        day[k] = sorted(set(a[k]) | set(b[k]))
    day["touches"] = dict(Counter(a["touches"]) | Counter(b["touches"]))
    return day


def join_diaries(a, b):
    days = {**a["days"], **b["days"]}
    for key in a["days"].keys() & b["days"].keys():
        days[key] = join_day(a["days"][key], b["days"][key])
    # Align the two archive boundaries before taking the maximum of overlapping legacy totals.
    expired = sorted(days)[:-90]
    archives = []
    for source in (a, b):
        archive = Counter(source["past"])
        for key in expired:
            if key in source["days"]:
                archive.update(day_values(source["days"][key])[1])
        archives.append(archive)
    for key in expired:
        del days[key]
    plans = {k: sorted(set(a["plans"].get(k, [])) | set(b["plans"].get(k, [])))
             for k in a["plans"].keys() | b["plans"].keys()}
    out = {"days": days, "past": dict(archives[0] | archives[1]), "plans": plans}
    dates = [d for d in (a.get("first_met"), b.get("first_met")) if isinstance(d, str) and len(d) == 10]
    if dates:
        out["first_met"] = min(dates)
    explore_xp = max(int(a.get("explore_xp") or 0), int(b.get("explore_xp") or 0))
    if explore_xp > 0:
        out["explore_xp"] = explore_xp
    exploration = _join_exploration(a.get("exploration"), b.get("exploration"))
    if exploration is not None:
        out["exploration"] = exploration
    return out


def restore(data, doc):
    days = {}
    totals = Counter(doc["past"])
    for key, day in doc["days"].items():
        days[key], score = day_values(day)
        totals.update(score)
    streaks, best = {}, 0
    for name, history in doc["plans"].items():
        last, count = None, 0
        for day in history:
            current = date.fromisoformat(day)
            count = count + 1 if last and (current - last).days == 1 else 1
            last = current
            best = max(best, count)
        streaks[name] = count
    data.update(days=days, plans=doc["plans"], streaks=streaks, best_streak=best,
                branches={k: totals[k] for k in BRANCHES}, career_xp={k: totals[k] for k in CAREERS},
                **{k: totals[k] for k in ("visits", "plan", "review", "xp")})
    if isinstance(doc.get("first_met"), str) and len(doc["first_met"]) == 10:
        existing_fm = data.get("first_met")
        if isinstance(existing_fm, str) and len(existing_fm) == 10:
            data["first_met"] = min(existing_fm, doc["first_met"])
        else:
            data["first_met"] = doc["first_met"]
    if "explore_xp" in doc:
        data["explore_xp"] = max(0, int(doc.get("explore_xp") or 0))
    if isinstance(doc.get("exploration"), dict):
        remote_exp = doc["exploration"]
        exp = normalize_exploration(data.get("exploration"))
        if isinstance(remote_exp.get("last_day"), str) and len(remote_exp["last_day"]) == 10:
            exp["last_day"] = remote_exp["last_day"]
        exp["daily_attempts"] = max(0, min(3, int(remote_exp.get("attempts") or 0)))
        exp["total_attempts"] = max(0, int(remote_exp.get("total_attempts") or 0))
        exp["stardust"] = max(0, int(remote_exp.get("stardust") or 0))
        if isinstance(remote_exp.get("pity"), dict):
            for k in ("any_accessory", "rare_or_above", "legendary"):
                if k in remote_exp["pity"]:
                    exp["pity"][k] = max(0, int(remote_exp["pity"][k] or 0))
        if isinstance(remote_exp.get("collection"), dict):
            for iid, cnt in remote_exp["collection"].items():
                if iid in ITEM_BY_ID:
                    prev = exp["collection"].get(iid) or {}
                    exp["collection"][iid] = {
                        "first_day": prev.get("first_day", ""),
                        "count": max(int(prev.get("count") or 1), int(cnt or 1)),
                    }
        if isinstance(remote_exp.get("equipped"), dict):
            eq = [iid for iid in remote_exp["equipped"].values() if iid in exp["collection"]]
            exp["equipped"] = eq[:MAX_EQUIPPED]
        data["exploration"] = exp


def fingerprint(doc):
    return hashlib.sha256(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class PetSync:
    """One request at a time, independently of stock polling. Only the Tk thread touches Store."""

    def __init__(self, store):
        self.store = store
        self.cursor = 0
        self.version = ""
        self.errors = 0
        self.next = 0
        self.status = "等待同步" if self.enabled else "未开启"
        self.inflight = None
        self.started = 0
        # Recover cached receipts after switching from direct mode or restoring a hub backup.
        # Wait for the initial download before sending only what is missing on the hub.
        self.unconfirmed = set(store.receipts)
        self.caught_up = False

    @property
    def enabled(self):
        return bool(self.store.hub_token and (self.store.sync_reads or self.store.sync_diary))

    def apply_reads(self, rows):
        changed = False
        if self.enabled and self.store.sync_reads:
            for row in rows:
                if not row["read"] and receipt_key(row) in self.store.receipts:
                    row["read"] = True
                    changed = True
        return changed

    def prepare(self):
        body = {}
        if self.store.sync_reads:
            cutoff = time.time() - 30 * 86400
            self.store.receipts = {k: v for k, v in self.store.receipts.items() if v > cutoff}
            self.unconfirmed.intersection_update(self.store.receipts)
            receipts = read_marks(self.store.rows, self.store.receipts, 1000)
            if self.caught_up:
                for key in self.unconfirmed:
                    if len(receipts) == 1000:
                        break
                    receipts[key] = self.store.receipts[key]
            body.update(receipts=receipts, cursor=self.cursor)
        if self.store.sync_diary:
            doc = snapshot(self.store.life)
            body["diary_version"] = self.version
            if fingerprint(doc) != self.version:
                body["diary"] = doc
        return body

    def accept(self, body, result):
        changed = again = False
        if "receipts" in body:
            receipts = result["receipts"]
            if not isinstance(receipts, dict) or not isinstance(result["cursor"], int):
                raise ValueError("已读同步响应无效")
            self.cursor = result["cursor"]
            self.store.receipts.update(body["receipts"])
            self.store.receipts.update(receipts)
            self.unconfirmed.difference_update(body["receipts"], receipts)
            if not self.caught_up or receipts or body["receipts"]:
                changed = self.apply_reads(self.store.rows) or bool(receipts or body["receipts"])
            self.caught_up = not result["more"]
            again = bool(result["more"] or self.unconfirmed or len(body["receipts"]) == 1000)
        if "diary_version" in body:
            version = result["diary_version"]
            # On first contact also repair legacy derived totals on the original writer.
            # Do not roll back edits made while an upload was in flight.
            reconcile = not self.version and bool(version)
            if "diary" in result:
                remote = result["diary"]
                if fingerprint(remote) != version:
                    raise ValueError("日记校验失败")
                # Merge against the current state, including clicks made during the request.
                local = snapshot(self.store.life)
                merged = join_diaries(local, remote)
                reconcile |= merged != local
                again |= merged != remote
            elif not version:
                again = True
            elif "diary" in body and fingerprint(body["diary"]) != version:
                raise ValueError("日记上传版本不匹配")
            if reconcile:
                doc = merged if "diary" in result else snapshot(self.store.life)
                restore(self.store.life, doc)
                changed = True
            self.version = version
        return changed, again

    def fail(self, message, now):
        self.errors += 1
        wait = retry_delay(self.errors, 10)
        self.status = f"{message} · {wait} 秒后重试"
        self.next = now + wait
        self.inflight = None

    def poll(self, now):
        if not self.enabled:
            return False
        if self.inflight is not None:
            if self.inflight.empty():
                if now - self.started > 25:
                    self.fail("同步超时", now)
                return False
            body, result, message = self.inflight.get_nowait()
            self.inflight = None
            if message:
                self.fail(message, now)
                return False
            try:
                changed, again = self.accept(body, result)
            except (TypeError, KeyError, ValueError, AttributeError, ArithmeticError):
                self.fail("中台同步响应无效", now)
                return False
            self.errors = 0
            self.status = "合并中" if again else time.strftime("已同步 %H:%M:%S")
            if again:
                self.next = now + 0.5
            return changed
        if now < self.next:
            return False
        base, token = self.store.cfg["server"], self.store.hub_token
        if not base.startswith("https://"):
            self.fail("多端同步需要 HTTPS", now)
            return False
        body = self.prepare()
        self.started = now
        self.next = now + 15
        self.inflight = queue.SimpleQueue()
        self.status = "同步中"
        threading.Thread(target=exchange, args=(self.inflight, base, token, body), daemon=True).start()
        return False


def exchange(out, base, token, body):
    try:
        result = fetch(base, [], PATH, bearer_token=token, json_body=body)
        out.put((body, result, ""))
    except Exception as exc:
        message = diagnose(exc)
        if "403" in message:
            message = "403 · 请检查 pet:sync 权限"
        elif "404" in message:
            message = "404 · 请升级 zZhuan 中台"
        out.put((body, {}, message))
