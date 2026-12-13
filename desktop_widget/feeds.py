"""Independent opt-in subscriptions. Public feeds never receive stock credentials."""

import hashlib
import re
import xml.etree.ElementTree as ET
from urllib import parse, request

SOURCES = {
    "V2EX": "https://www.v2ex.com/index.xml",
    "Hacker News": "https://hnrss.org/frontpage",
    "GitHub Blog": "https://github.blog/feed/",
    "OpenAI": "https://openai.com/news/rss.xml",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
    "Solidot": "https://www.solidot.org/index.rss",
    "OpenWrt": "https://github.com/openwrt/openwrt/releases.atom",
    "财经快讯": None,
}
MAX_BYTES = 3_000_000


def safe_link(url):
    try:
        u = parse.urlsplit(url)
        if (
            u.scheme == "https"
            and u.hostname
            and not u.username
            and not u.password
            and not re.search(r"[\s\\\x00-\x1f]", url)
        ):
            return url
    except ValueError:
        pass
    return ""


def item(source, title, url, date):
    title = " ".join(title.split())[:420]
    url = safe_link(url)
    uid = hashlib.sha256((source + title + url).encode()).hexdigest()[:24]
    return {"id": uid, "title": title, "source": source, "url": url, "date": date.strip()[:36]}


def parse_feed(source, raw):
    if len(raw) > MAX_BYTES or b"<!DOCTYPE" in raw.upper() or b"\x00" in raw:
        raise ValueError("无效订阅内容")
    root = ET.fromstring(raw)
    rows = []
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("entry", "item"):
            continue
        title = node.findtext("{*}title", "")
        if not title.strip():
            continue
        link = next(
            (
                l.get("href") or l.text or ""
                for l in node.findall("{*}link")
                if l.get("rel", "alternate") == "alternate"
            ),
            "",
        )
        date = (
            node.findtext("{*}published") or node.findtext("{*}pubDate") or node.findtext("{*}updated", "")
        )
        rows.append(item(source, title, link.strip(), date))
        if len(rows) >= 15:
            break
    if not rows:
        raise ValueError("暂无条目")
    return rows


def public_feed(source):
    req = request.Request(SOURCES[source], headers={"User-Agent": "Xiaoman/1.4"})
    with request.urlopen(req, timeout=9) as r:
        if not safe_link(r.geturl()):
            raise ValueError("订阅地址无效")
        return parse_feed(source, r.read(MAX_BYTES + 1))


def financial_feed(payload):
    return [
        item("财经快讯", q["content"], "", q.get("ts_key") or q.get("time", ""))
        for q in payload.get("list", [])
        if q.get("content")
    ][:15]


def merge_feeds(old, results, sources, keywords):
    # Keep the last successful batch on transient failures.
    known = {r["id"] for r in old}
    batches = {}
    for src in sources:
        if src in SOURCES:
            batches[src] = results.get(src) or [r for r in old if r["source"] == src]
    unique = {}
    for i in range(15):
        for rows in batches.values():
            if i < len(rows):
                unique.setdefault(rows[i]["id"], rows[i])

    def matches(r):
        return any(word.casefold() in r["title"].casefold() for word in keywords)

    rows = sorted(unique.values(), key=lambda r: not matches(r))
    notice = next((r for r in rows if r["id"] not in known and (not keywords or matches(r))), None)
    return rows, notice
