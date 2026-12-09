import json
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from trend import analyze, db
from trend.quota import QuotaExceeded, QuotaGuard
from trend.transcript import hook_text
from trend.youtube import YouTube, YouTubeError

BANDS = [(0, 1), (1, 3), (3, 7)]  # days back from now: [now-hi, now-lo]
_KST = ZoneInfo("Asia/Seoul")
log = logging.getLogger("trend.collect")


def plan_searches(category_ids, now, cap):
    bands = [(now - timedelta(days=hi), now - timedelta(days=lo)) for lo, hi in BANDS]
    plan = [(None, a, b) for a, b in bands]
    plan += [(c, a, b) for c in category_ids for a, b in bands]
    return plan[:cap]


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunks(items, n=50):
    return [items[i:i + n] for i in range(0, len(items), n)]


def _video_dict(item):
    s = item["snippet"]
    thumbs = s.get("thumbnails", {})
    thumb = next((thumbs[k]["url"] for k in ("high", "medium", "default") if k in thumbs), None)
    published = datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00"))
    return {"video_id": item["id"], "channel_id": s["channelId"], "title": s["title"],
            "description": s.get("description", ""),
            "tags_json": json.dumps(s.get("tags", []), ensure_ascii=False),
            "category_id": s.get("categoryId"), "published_at": _iso(published),
            "duration_sec": analyze.parse_duration(item["contentDetails"]["duration"]),
            "audio_lang": s.get("defaultAudioLanguage"), "thumbnail_url": thumb}


def run(conn, yt, now=None, fetch_hook=hook_text):
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    guard = yt.guard
    snap_date = now.astimezone(_KST).strftime("%Y-%m-%d")
    units_before, searches_before = guard.units_used(), guard.searches_used()
    stopped = False

    def attempt(fn, *args, default, **kwargs):
        """Call the API; stop on quota, skip (log) other API errors."""
        nonlocal stopped
        if stopped:
            return default
        try:
            return fn(*args, **kwargs)
        except QuotaExceeded:
            stopped = True
        except (YouTubeError, requests.RequestException) as e:
            log.warning("%s skipped: %s", getattr(fn, "__name__", fn), e)
        return default

    # 1. categories
    categories = attempt(yt.categories, default=[])
    for cid, title in categories:
        db.upsert_category(conn, cid, title)

    # 2. candidate ids
    candidates, tokens = [], {}
    plan = plan_searches([c for c, _ in categories], now, guard.remaining_searches())
    for cid, after, before in plan:
        ids, token = attempt(yt.search_ids, cid, after, before, default=([], None))
        candidates += ids
        if cid is None:
            tokens[(after, before)] = token
    for (after, before), token in tokens.items():
        if token and guard.remaining_searches() > 0:
            ids, _ = attempt(yt.search_ids, None, after, before, page_token=token,
                             default=([], None))
            candidates += ids
    candidates += attempt(yt.most_popular_ids, default=[])

    # 3. videos -> korean, uploaded within 7 days
    week_ago = now - timedelta(days=7)
    ids = list(dict.fromkeys(candidates + db.recent_video_ids(conn, _iso(week_ago))))
    stored = []
    items = []
    for chunk in _chunks(ids):  # per chunk, so a mid-way stop keeps paid-for chunks
        items += attempt(yt.videos, chunk, default=[])
    for item in items:
        v = _video_dict(item)
        if v["published_at"] < _iso(week_ago) or not analyze.is_korean(
                v["title"], v["audio_lang"]):
            continue
        st = item.get("statistics", {})
        db.upsert_video(conn, v)
        db.upsert_stats(conn, v["video_id"], snap_date, int(st.get("viewCount", 0)),
                        int(st["likeCount"]) if "likeCount" in st else None,
                        int(st["commentCount"]) if "commentCount" in st else None)
        stored.append(v)

    # 4. channels
    channel_ids = list(dict.fromkeys(v["channel_id"] for v in stored))
    for chunk in _chunks(channel_ids):
        for chid, ch in attempt(yt.channels, chunk, default={}).items():
            db.upsert_channel(conn, chid, ch["title"], ch["subscribers"])

    # 5. detail targets: overall top 10 + per-category top 10
    rows = db.snapshot_rows(conn, snap_date)
    groups = {"all": analyze.rank(rows, limit=10, now=now)}
    for cid in {r["category_id"] for r in rows if r["category_id"]}:
        groups[cid] = analyze.rank(rows, category_id=cid, limit=10, now=now)
    targets = {r["video_id"]: r for g in groups.values() for r in g}

    # 6. comments + hook (halve comment depth if the budget is tight)
    pages = 1 if guard.remaining_units() < len(targets) * 2 else 2
    comments, hooks = {}, {}
    for vid, r in targets.items():
        comments[vid] = attempt(yt.comments, vid, pages=pages, default=None)
        if comments[vid] is None and r["keywords"] is not None:
            continue  # fetch skipped/failed: keep the stored detail
        comments[vid] = comments[vid] or []
        hooks[vid] = fetch_hook(vid) if fetch_hook else None

    # 7. analyze + save details
    keywords = {}
    for vid, r in targets.items():
        if vid not in hooks:
            keywords[vid] = r["keywords"]
            continue
        texts = [c["text"] for c in comments[vid]]
        tags = " ".join(json.loads(r["tags_json"] or "[]"))
        keywords[vid] = analyze.extract_keywords(
            [f"{r['title']} {tags} {r['description']}"] + texts)
        count, examples = analyze.divided_comments(texts)
        published = datetime.fromisoformat(r["published_at"].replace("Z", "+00:00"))
        top = sorted(comments[vid], key=lambda c: c["likes"], reverse=True)[:10]
        db.save_detail(conn, vid, snap_date, keywords[vid], top,
                       {"count": count, "examples": examples}, hooks[vid],
                       analyze.features(r["title"], r["duration_sec"], published,
                                        r["category_title"]))

    # 8. trend keywords
    for cid, group in groups.items():
        db.replace_daily_keywords(conn, snap_date, cid, analyze.trend_keywords(
            [keywords[r["video_id"]] for r in group]))

    return {"snap_date": snap_date, "candidates": len(ids), "stored": len(stored),
            "details": len(targets), "units_used": guard.units_used() - units_before,
            "searches_used": guard.searches_used() - searches_before,
            "stopped_by_quota": stopped}


def main():
    from dotenv import load_dotenv

    os.makedirs("data", exist_ok=True)
    logging.basicConfig(filename="data/collect.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    load_dotenv()
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        log.error("YOUTUBE_API_KEY가 .env에 없습니다")
        raise SystemExit("YOUTUBE_API_KEY가 .env에 없습니다")
    try:
        conn = db.connect()
        result = run(conn, YouTube(key, QuotaGuard(conn)))
    except Exception:
        log.exception("collect crashed")
        raise
    log.info("collect done: %s", result)


if __name__ == "__main__":
    main()
