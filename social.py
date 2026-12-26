"""Meta Muse 推進來的社群熱門話題（Threads／FB／IG）

Muse 用 POST /api/social-trends 送進舊機的 tipbot（ingest），存在 tipbot/state/muse.json；
媒體牆用同一個網址 GET 回去顯示。資料是帳號的動態消息整理，不能進 git（repo 是公開的）。

併群規則：Muse 話題只會「掛到」既有話題上，不會改變原本新聞／熱搜之間怎麼分群。
熱度不跨平台比較；計分只看有沒有過各平台自己的門檻。
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))
PLATFORMS = ("threads", "facebook", "instagram")
HEAT_TYPES = ("trending_posts", "post_engagement")
LABEL = {"threads": "Threads", "facebook": "FB", "instagram": "IG"}
KEEP_HOURS = 48      # 存兩天
FRESH_HOURS = 24     # 只顯示、計分 24 小時內的
RAW_KEEP = 200       # 原始 payload 保留份數
MAX_TOPICS = 60
_lock = threading.Lock()


def min_heat(platform: str) -> int:
    """低熱度門檻（照存，但不加分）；可在 tipbot/.env 改 MUSE_MIN_THREADS／FACEBOOK／INSTAGRAM"""
    default = {"threads": 2000, "facebook": 500, "instagram": 500}[platform]
    try:
        return int(os.environ.get(f"MUSE_MIN_{platform.upper()}", default))
    except ValueError:
        return default


def norm(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s or "").lower()


def _time(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # 系統 Python 3.9 不認得 Z
    return d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)


def validate(p) -> str:
    """回傳錯誤訊息（指出哪個欄位）；空字串＝通過"""
    def text(v, limit):
        return isinstance(v, str) and len(v) <= limit

    if not isinstance(p, dict):
        return "最外層要是 JSON 物件"
    if p.get("source") != "muse":
        return "source 要是 \"muse\""
    try:
        _time(p["generated_at"])
    except Exception:
        return "generated_at 要是 ISO 8601 時間，例如 2026-12-10T10:39:51+08:00"
    topics = p.get("topics")
    if not isinstance(topics, list) or not 1 <= len(topics) <= MAX_TOPICS:
        return f"topics 要是 1 到 {MAX_TOPICS} 筆的陣列"
    for i, t in enumerate(topics):
        at = f"topics[{i}]"
        if not isinstance(t, dict):
            return f"{at} 要是物件"
        if t.get("platform") not in PLATFORMS:
            return f"{at}.platform 要是 {' / '.join(PLATFORMS)}"
        if not text(t.get("topic"), 60) or not norm(t["topic"]):
            return f"{at}.topic 要是 60 字內的非空字串"
        if not text(t.get("summary"), 500):
            return f"{at}.summary 要是 500 字內的字串"
        h = t.get("heat")
        if h is not None and (type(h) is not int or h < 0):
            return f"{at}.heat 要是 0 以上的整數或 null"
        if t.get("heat_type") not in HEAT_TYPES:
            return f"{at}.heat_type 要是 {' / '.join(HEAT_TYPES)}"
        if t.get("heat_note") is not None and not text(t["heat_note"], 300):
            return f"{at}.heat_note 要是 300 字內的字串"
        if t.get("media_covered") not in (None, True, False):
            return f"{at}.media_covered 要是 true / false"
        posts = t.get("posts")
        if not isinstance(posts, list) or not 1 <= len(posts) <= 3:
            return f"{at}.posts 要是 1 到 3 筆的陣列"
        for j, x in enumerate(posts):
            # 只收 http(s)：連結會直接放上網頁
            if not isinstance(x, dict) or not text(x.get("url"), 1000) or not re.match(r"https?://", x["url"]):
                return f"{at}.posts[{j}].url 要是 http(s) 開頭的網址"
            if x.get("author") is not None and not text(x["author"], 100):
                return f"{at}.posts[{j}].author 要是字串"
    return ""


def _load(state: Path) -> dict:
    try:
        return json.loads((state / "muse.json").read_text())
    except Exception:
        return {"items": {}, "received_at": None}


def ingest(payload: dict, state: Path, now: datetime | None = None) -> tuple[int, int]:
    """payload 要先過 validate。回傳 (收到筆數, 存入筆數)；同日同平台同話題以最新一次為準"""
    now = now or datetime.now(TZ)
    made = _time(payload["generated_at"])
    day = made.strftime("%Y-%m-%d")
    with _lock:
        raw = state / "muse_raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / f"{now:%Y%m%d-%H%M%S-%f}.json").write_text(
            json.dumps({"received_at": now.isoformat(), "payload": payload}, ensure_ascii=False))
        for old in sorted(raw.glob("*.json"))[:-RAW_KEEP]:
            old.unlink()

        db = _load(state)
        stored = set()
        for t in payload["topics"]:
            key = f"{day}|{t['platform']}|{norm(t['topic'])}"
            old = db["items"].get(key)
            if old and _time(old["generated_at"]) > made:
                continue  # 晚到的舊資料不蓋掉新的
            db["items"][key] = {
                "platform": t["platform"], "topic": t["topic"].strip(), "summary": t["summary"].strip(),
                "heat": t.get("heat"), "heat_type": t["heat_type"], "heat_note": t.get("heat_note") or "",
                "media_covered": bool(t.get("media_covered")),
                "posts": [{"url": x["url"], "author": x.get("author") or ""} for x in t["posts"]],
                "generated_at": made.isoformat(),
            }
            stored.add(key)
        cut = now - timedelta(hours=KEEP_HOURS)
        db["items"] = {k: v for k, v in db["items"].items() if _time(v["generated_at"]) >= cut}
        db["received_at"] = now.isoformat()
        state.mkdir(parents=True, exist_ok=True)
        tmp = state / "muse.json.tmp"
        tmp.write_text(json.dumps(db, ensure_ascii=False, indent=1))
        tmp.replace(state / "muse.json")
    return len(payload["topics"]), len(stored)


def current(state: Path, now: datetime | None = None) -> dict:
    """24 小時內的話題：同平台同名只留最新；各平台內依熱度排"""
    now = now or datetime.now(TZ)
    db = _load(state)
    latest: dict = {}
    for v in sorted(db["items"].values(), key=lambda v: _time(v["generated_at"])):
        if _time(v["generated_at"]) >= now - timedelta(hours=FRESH_HOURS):
            latest[(v["platform"], norm(v["topic"]))] = v
    items = [{**v, "low": v["heat"] is not None and v["heat"] < min_heat(v["platform"])}
             for v in latest.values()]
    items.sort(key=lambda v: (PLATFORMS.index(v["platform"]), -(v["heat"] or 0)))
    return {"items": items, "received_at": db.get("received_at")}


# ── 併群與計分（topics.py 呼叫）──────────────────────────────────

def threads_topics(data: dict, limit: int = 15) -> list[dict]:
    """Muse 的 Threads 熱門榜 → 原本爬蟲的格式 {title, description, count, link}（熱度高的在前）"""
    out = []
    for v in sorted((x for x in data.get("items", []) if x["platform"] == "threads"),
                    key=lambda x: -(x["heat"] or 0)):
        h = v["heat"]
        count = "" if h is None else (f"{h / 10000:.1f} 萬則貼文" if h >= 10000 else f"{h} 則貼文")
        out.append({"title": v["topic"], "description": v["summary"], "count": count,
                    "link": v["posts"][0]["url"]})
    return out[:limit]


def signals(data: dict) -> list[dict]:
    rank: dict[str, int] = {}
    out = []
    for v in data.get("items", []):
        if v["platform"] == "threads":   # Threads 話題已經走「Threads 熱搜」那條路，不重複計分
            continue
        rank[v["platform"]] = rank.get(v["platform"], 0) + 1
        out.append({"kind": "muse", "title": v["topic"], "link": v["posts"][0]["url"],
                    "source": f"Muse {LABEL[v['platform']]}", "rank": rank[v["platform"]],
                    "platform": v["platform"], "heat": v["heat"], "low": v["low"],
                    "desc": v["summary"], "covered": v["media_covered"]})
    return out


def _match(name: str, title: str, grams) -> float:
    """Muse 話題名稱和一則標題有多像；0＝不是同一件事。
    比 Google 熱搜嚴（0.7）：「高雄跨年晚會」和「台南跨年晚會」有 0.6 相同"""
    a, b = norm(name), norm(title)
    if not a or not b:
        return 0
    if a == b:
        return 2
    if min(len(a), len(b)) >= 4 and (a in b or b in a):
        return 1.5
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return 0
    inter = ga & gb
    ratio = len(inter) / min(len(ga), len(gb))
    return ratio if len(inter) >= 3 and ratio >= 0.7 else 0


def attach(groups: list[list[dict]], muse: list[dict], grams) -> list[list[dict]]:
    """把 Muse 訊號掛到最像的一群；掛不上的，同名的（跨平台）自成一群"""
    base = [list(g) for g in groups]
    alone: dict[str, list] = {}
    for m in muse:
        best, score = None, 0
        for i, g in enumerate(groups):  # 只跟原本的成員比，避免 Muse 之間接力串成一大群
            s = max((_match(m["title"], x["title"], grams) for x in g), default=0)
            if s > score:
                best, score = i, s
        if best is None:
            alone.setdefault(norm(m["title"]), []).append(m)
        else:
            base[best].append(m)
    # 同名的 Muse 話題一定要在同一群
    where = {norm(x["title"]): g for g in base for x in g if x["kind"] == "muse"}
    for name, ms in alone.items():
        if name in where:
            where[name].extend(ms)
        else:
            base.append(ms)
    return base


def heat_text(m: dict) -> str:
    if m["heat"] is None:
        return ""
    return f"{m['heat']:,} " + ("則貼文" if m["platform"] == "threads" else "互動")


def score(members: list[dict]) -> tuple[int, list[str]]:
    """Muse 只當加分：過門檻 +2、跨平台再 +1；Threads 爬蟲已經算過的同一題不重複計分"""
    muse = [m for m in members if m["kind"] == "muse"]
    if not muse:
        return 0, []
    scraped = any(m["kind"] == "threads" for m in members)
    strong = {m["platform"] for m in muse if m["heat"] is not None and not m["low"]}
    new = strong - {"threads"} if scraped else strong
    pts = 0
    if new:
        pts = 2 + (1 if len(strong | ({"threads"} if scraped else set())) >= 2 else 0)
    why = []
    for p in PLATFORMS:
        m = max((x for x in muse if x["platform"] == p), key=lambda x: x["heat"] or 0, default=None)
        if m:
            why.append(" ".join(s for s in (f"Muse {LABEL[p]}", heat_text(m)) if s))
    return pts, why
