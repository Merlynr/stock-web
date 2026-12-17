"""小满的数据层。账户目录保存加密配置和备份，升级程序不覆盖个人数据。"""

import base64
import ctypes as ct
import json
import math
import os
import shutil
import socket
import ssl
import sys
import tempfile
import time
import zlib
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib import error, parse, request

if __package__:
    from .companion import website_rules
else:
    from companion import website_rules

CST = timezone(timedelta(hours=8))
HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
def data_path():
    return Path(os.environ.get("LOCALAPPDATA", str(HOME))) / "Xiaoman" / "Xiaoman.json"


def read_saved(path):
    obj = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError("配置格式无效")
    if obj.get("protected"):
        vault = json.loads(zlib.decompress(protect(base64.b64decode(obj["protected"]), True)))
        if not isinstance(vault, dict) or not isinstance(vault.get("life", {}), dict):
            raise ValueError("陪伴数据格式无效")
    return obj


DEFAULT = dict(
    server="https://stock.taiche.eu.org",
    account_capital=0.0,
    privacy=True,
    sound=True,
    ordinary_alerts=False,
    entry_alerts=True,
    infer_apps=True,
    app_titles=False,
    hover_summary=False,
    pet_scale=2,
    roaming=False,
    playful=True,
    tray=True,
    quiet=False,
    fullscreen=True,
    hide_full=False,
    muted_sound=[],
    muted_tip=[],
    outfit="自动",
    updates=False,
    auto_install=False,
    server_updates=False,
    preview_updates=False,
    swing=0.3,
    watch_drop=2.0,
    market_drop=1.0,
    confirmations=2,
    sense=False,
    titles=False,
    learn=False,
    events=False,
    subscriptions=[],
    news_notify=False,
    x=None,
    y=None,
    poll_seconds=30,
    rest_seconds=120,
)
IMPORTANT = {"pos_sl", "pos_time", "pos_tp1", "pos_tp2", "pos_trailing", "price_sl", "price_tp"}
RISK = {
    "pos_near_stop_loss",
    "pos_sector_weak",
    "pos_sl",
    "pos_time",
    "price_sl",
    "broken_limit",
    "pullback",
}


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(raw, decrypt=False):
    """Windows DPAPI, bound to the current Windows account."""
    buf = ct.create_string_buffer(raw)
    source = Blob(len(raw), ct.addressof(buf))
    result = Blob()
    api = ct.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
        raise ct.WinError()
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.data))


def address(value):
    value = value.strip().rstrip("/")
    u = parse.urlsplit(value)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.query
        or u.fragment
        or u.path
        or u.port == 0
    ):
        raise ValueError("地址格式应为 https://域名 或 http://主机:端口")
    return value


def category(a):
    kind = a.get("kind", "")
    if kind in ("brief_open", "brief_close"):
        return "简报"
    if kind.startswith("pos_"):
        return "持仓"
    if kind == "dataset_admitted":
        return "推荐"
    if kind.startswith("price_"):
        return "自选"
    if kind == "market":
        return "大盘"
    return "异动"


def urgent(a):
    return a.get("kind") in IMPORTANT


def rank(a):
    return (a["kind"] not in RISK, not urgent(a), -a["received"])


class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else data_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if path is None and not self.path.exists() and (HOME / "Xiaoman.json").exists():
            legacy = HOME / "Xiaoman.json"
            read_saved(legacy)
            shutil.copy2(legacy, self.path)
        self.recovered = False
        self.cfg = DEFAULT.copy()
        self.auth = ["", ""]
        self.hub_token = ""
        self.device = uuid4().hex
        self.sync_reads = self.sync_diary = False
        self.receipts = {}
        self.rows = []
        self.cursor = ""
        self.gap = False
        self.life = {}
        self.routine = {}
        self.feeds = []
        self.cfg.update(excluded=[], keywords=[], rules=website_rules({}))
        if self.path.exists():
            try:
                obj = read_saved(self.path)
            except (ValueError, OSError, zlib.error):
                backup = self.path.with_suffix(".json.bak")
                if not backup.exists():
                    raise
                obj = read_saved(backup)
                shutil.copy2(self.path, self.path.with_suffix(".json.damaged"))
                shutil.copy2(backup, self.path)
                self.recovered = True
            self.cfg.update({k: obj[k] for k in DEFAULT if k in obj})
            for k in ("swing", "market_drop", "watch_drop", "confirmations"):
                try:
                    val = type(DEFAULT[k])(self.cfg[k])
                    if not (0.01 <= val <= (10 if k == "confirmations" else 100)):
                        raise ValueError
                    self.cfg[k] = val
                except (ValueError, TypeError, OverflowError):
                    self.cfg[k] = DEFAULT[k]
            try:
                cap = float(self.cfg.get("account_capital") or 0.0)
                self.cfg["account_capital"] = cap if math.isfinite(cap) and cap >= 0 else 0.0
            except (ValueError, TypeError, OverflowError):
                self.cfg["account_capital"] = 0.0
            for k in ("muted_sound", "muted_tip"):
                if not isinstance(self.cfg[k], list):
                    self.cfg[k] = []
            for k in ("tray", "quiet", "hide_full", "fullscreen", "updates", "auto_install", "server_updates", "preview_updates",
                      "playful", "ordinary_alerts", "hover_summary", "entry_alerts", "infer_apps", "app_titles"):
                self.cfg[k] = self.cfg[k] is True
            if not isinstance(self.cfg["outfit"], str):
                self.cfg["outfit"] = "自动"
            self.cfg["roaming"] = self.cfg["roaming"] is True
            for key in ("sense", "titles", "learn", "events", "news_notify"):
                self.cfg[key] = self.cfg[key] is True
            if not isinstance(self.cfg["subscriptions"], list):
                self.cfg["subscriptions"] = []
            if type(self.cfg["pet_scale"]) is not int or self.cfg["pet_scale"] not in (1, 2, 3):
                self.cfg["pet_scale"] = DEFAULT["pet_scale"]
            if "pet_scale" not in obj and isinstance(self.cfg["y"], int):
                # Old clients stored the top edge of a 3x sprite.
                self.cfg["y"] += 61 * (3 - self.cfg["pet_scale"])
            self.cfg["server"] = address(self.cfg["server"])
            for k in ("poll_seconds", "rest_seconds"):
                self.cfg[k] = max(15, min(3600, int(self.cfg[k])))
            if obj.get("protected"):
                vault = json.loads(zlib.decompress(protect(base64.b64decode(obj["protected"]), True)))
                self.life = vault.get("life", {})
                self.routine = vault.get("routine", {})
                self.cfg.update(
                    excluded=vault.get("excluded", []),
                    keywords=vault.get("keywords", []),
                    rules=website_rules(vault.get("rules", {}), vault.get("complete_rules", False)),
                )
                if vault["server"] == self.cfg["server"]:
                    self.feeds = vault.get("feeds", [])
                    self.auth = vault["auth"]
                    self.hub_token = str(vault.get("hub_token") or "")
                    self.device = vault.get("device") or self.device
                    self.sync_reads = vault.get("sync_reads") is True
                    self.sync_diary = vault.get("sync_diary") is True
                    self.receipts = vault.get("receipts", {})
                    self.rows = vault["rows"]
                    self.cursor = vault.get("cursor", "")
                    self.gap = vault.get("gap", False)
        self.merge([])
        self.save()

    def save(self):
        payload = dict(
            server=self.cfg["server"],
            auth=self.auth,
            hub_token=self.hub_token,
            device=self.device,
            sync_reads=self.sync_reads,
            sync_diary=self.sync_diary,
            receipts=self.receipts,
            rows=self.rows,
            cursor=self.cursor,
            gap=self.gap,
            life=self.life,
            routine=self.routine,
            feeds=self.feeds,
            excluded=self.cfg["excluded"],
            keywords=self.cfg["keywords"],
            rules=self.cfg["rules"],
            complete_rules=True,
        )
        data = zlib.compress(json.dumps(payload, ensure_ascii=False).encode())
        enc = base64.b64encode(protect(data)).decode()
        text = json.dumps(
            {**{k: self.cfg[k] for k in DEFAULT}, "protected": enc}, ensure_ascii=False, indent=2
        )
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(text.encode())
                f.flush()
            except OSError:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            if self.path.exists():
                read_saved(self.path)
                shutil.copy2(self.path, self.path.with_suffix(".json.bak"))
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def import_data(self, source):
        # Validate a copy so importing never changes the selected backup.
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "Xiaoman.json"
            shutil.copy2(source, candidate)
            other = Store(candidate)
        shutil.copy2(self.path, self.path.with_suffix(".json.before-import"))
        for name in ("cfg", "life", "routine"):
            current = getattr(self, name)
            current.clear()
            current.update(getattr(other, name))
        for name in ("auth", "hub_token", "rows", "cursor", "gap", "feeds", "receipts"):
            setattr(self, name, getattr(other, name))
        self.sync_reads = self.sync_diary = False
        self.device = uuid4().hex
        self.save()

    def merge(self, alerts, now=None):
        now = now or time.time()
        self.rows = [a for a in self.rows if now - a["received"] < 30 * 86400]
        uids = {a["uid"] for a in self.rows if a.get("uid")}
        keys = {a["id"] for a in self.rows}
        existing = {a["id"]: a for a in self.rows if category(a) == "简报"}
        self.report_updated = False
        new = []
        for a in alerts:
            if not isinstance(a, dict):
                continue
            try:
                ts = float(a.get("event_ts") or now)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(ts) or ts <= 0 or now - ts >= 30 * 86400 or ts > now + 300:
                continue
            key = "|".join(
                str(a.get(k, "")) for k in ("event_ts", "code", "kind", "time", "signal", "detail")
            )
            if category(a) == "简报":
                if not a.get("report_day"):
                    continue
                key = f"{a['kind']}:{a['report_day']}"
                old = existing.get(key)
                if old and ts > old["received"]:
                    old.update(a, id=key, read=old["read"], received=ts, time=datetime.fromtimestamp(ts, CST).strftime("%H:%M:%S"))
                    self.report_updated = True
            if a.get("uid") in uids:
                continue
            if a.get("uid"):
                uids.add(a["uid"])
            if key in keys:
                continue
            keys.add(key)
            stamp = datetime.fromtimestamp(ts, CST)
            row = dict(
                a, id=key, received=ts, read=False, kind=a.get("kind", ""), date=stamp.strftime("%Y-%m-%d")
            )
            if a.get("event_ts"):
                row["time"] = stamp.strftime("%H:%M:%S")
            if category(a) == "简报" and (
                now - ts > 3600 or stamp.date() != datetime.fromtimestamp(now, CST).date()
            ):
                row["read"] = True
                self.rows.append(row)
            else:
                new.append(row)
        self.rows = sorted(new + self.rows, key=lambda a: -a["received"])
        return sorted(new, key=rank)

    def pending(self):
        return sorted((a for a in self.rows if urgent(a) and not a["read"]), key=rank)

    def mark_normal(self):
        for a in self.rows:
            if not urgent(a):
                a["read"] = True


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(server, auth, path, post=False, bearer_token="", json_body=None):
    headers = {"User-Agent": "Xiaoman/1.0", "Accept": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    if any(auth):
        if not all(auth) or not server.startswith("https://"):
            raise ValueError("服务令牌需完整填写并使用 HTTPS")
        headers.update({"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1]})
    body_bytes = None
    if json_body is not None:
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
    elif post:
        headers["Content-Type"] = "application/json"
        body_bytes = b'{"force_pool":true}'
    req = request.Request(server + path, data=body_bytes, headers=headers)
    try:
        with request.build_opener(NoRedirect()).open(req, timeout=10) as res:
            if "json" not in res.headers.get_content_type():
                raise ValueError("返回了网页，请检查登录和地址")
            obj = json.load(res)
            if not isinstance(obj, dict) or obj.get("error"):
                raise ValueError("服务返回异常")
            return obj
    except error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            raise ValueError("需要授权 · 登录跳转，请检查站点地址和访问策略") from exc
        if exc.code == 401:
            raise ValueError("需要授权 · 401，请核对服务令牌及有效期") from exc
        if exc.code == 403:
            raise ValueError("需要授权 · 403，请核对访问策略与服务令牌权限") from exc
        raise ValueError(f"服务异常 HTTP {exc.code}") from exc


def diagnose(exc):
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "证书验证失败，请核对域名、证书和系统时间"
    if isinstance(reason, ssl.SSLError):
        return "TLS 连接失败，请检查 HTTPS 设置"
    if isinstance(reason, TimeoutError):
        return "请求超时，请检查网络和后端响应"
    if isinstance(reason, socket.gaierror):
        return "域名解析失败，请检查地址和 DNS"
    if isinstance(reason, ConnectionRefusedError):
        return "连接被拒绝，请检查端口和服务状态"
    if type(exc) == ValueError:
        return str(exc)
    if isinstance(exc, json.JSONDecodeError):
        return "接口未返回有效 JSON，请核对服务版本"
    return "连接失败，请检查地址或网络"


def retry_delay(errors, base):
    return min(60, max(5, base) * 2 ** min(max(0, errors - 1), 4))


def portfolio(rows):
    valid = [
        p
        for p in rows
        if position_quote_ok(p) and p.get("shares", 0) > 0 and p.get("buy_price", 0) > 0
    ]
    if not valid or len(valid) != len(rows):
        return None
    cost = sum(p["shares"] * p["buy_price"] for p in valid)
    value = sum(p["shares"] * p["current_price"] + (p.get("dividend_cash") or 0) for p in valid)
    return value - cost, (value / cost - 1) * 100


def realized_pnl(reviews):
    total = 0.0
    for r in reviews or ():
        if not isinstance(r, dict):
            continue
        if r.get("pnl_amount") is not None:
            try:
                total += float(r["pnl_amount"])
                continue
            except (TypeError, ValueError):
                pass
        bp = float(r.get("buy_price") or 0)
        sp = float(r.get("sell_price") or 0)
        sh = float(r.get("shares") or 0)
        div = float(r.get("dividend_cash") or 0)
        if bp > 0 and sp > 0 and sh > 0:
            total += (sp - bp) * sh + div
    return total


def account_summary(rows, reviews=(), capital=0.0):
    """Return (total_pnl, pct_or_none, realized, unrealized) across held and closed trades."""
    realized = realized_pnl(reviews)
    if rows:
        port = portfolio(rows)
        if port is None:
            return None
        unrealized = port[0]
        cost = sum(p["shares"] * p["buy_price"] for p in rows)
    else:
        unrealized = 0.0
        cost = 0.0
    total = realized + unrealized
    base = float(capital or 0.0)
    if base > 0:
        pct = (total / base) * 100.0
    elif cost > 0:
        pct = (total / cost) * 100.0
    else:
        pct = None
    return total, pct, realized, unrealized


def position_quote_ok(row):
    return bool(row.get("current_price", 0) > 0
                and row.get("quote_status", "live") in ("live", "closed")
                and row.get("corporate_action_status", "ready") == "ready")


def live_alerts(rows, now, *, recovering=False):
    if recovering:
        return []
    return [row for row in rows if -5 <= now - row["received"] < 180]


def notification_candidates(rows, ordinary=False, entries=True):
    important = [row for row in rows if urgent(row)]
    return important or ([r for r in rows if r.get("kind") == "dataset_admitted"] if entries else []) or (rows if ordinary else [])


class Mood:
    def __init__(self, cfg=None):
        self.cfg = cfg or DEFAULT
        self.samples = []
        self.mode = self.candidate = "idle"
        self.count = 0
        self.last = None

    def update(self, scan, positions, watch, indices):
        if not scan or scan == self.last:
            return self.mode
        self.last = scan
        total = portfolio(positions)
        basket = tuple(sorted((p["code"], p["shares"], p["buy_price"]) for p in positions)) if total else ()
        if self.samples and basket != self.samples[-1][0]:
            self.samples.clear()
        self.samples = (self.samples + [(basket, total[1] if total else None)])[-4:]
        delta = total[1] - self.samples[0][1] if total else 0
        mode = "idle"
        if delta <= -self.cfg["swing"]:
            mode = "eat"
        elif delta >= self.cfg["swing"]:
            mode = "jump"
        elif any(w.get("price", 0) > 0 and w.get("pct", 0) <= -self.cfg["watch_drop"] for w in watch):
            mode = "watch"
        elif any(
            i.get("code") == "000001" and i.get("pct", 0) <= -self.cfg["market_drop"] for i in indices
        ):
            mode = "market"
        self.count = self.count + 1 if self.candidate == mode else 1
        self.candidate = mode
        if self.count >= self.cfg["confirmations"]:
            self.mode = mode
        return self.mode
