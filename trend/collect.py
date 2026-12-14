import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from trend import analyze, db
from trend.quota import QuotaExceeded, QuotaGuard
from trend.topics import load_topics
from trend.transcript import TranscriptBlocked, hook_text
from trend.youtube import YouTube, YouTubeError

BANDS = [(0, 1), (1, 3), (3, 7)]  # days back from now: [now-hi, now-lo]
_KST = ZoneInfo("Asia/Seoul")
HOOK_LIMIT = 40  # transcripts per run: gentle on YouTube
HOOK_DELAY_SEC = 2.0
log = logging.getLogger("trend.collect")


def plan_searches(category_ids, now, cap, topics=()):
    """(kind, key, after, before): overall, then each topic, then each category."""
    bands = [(now - timedelta(days=hi), now - timedelta(days=lo)) for lo, hi in BANDS]
    plan = [("all", None, a, b) for a, b in bands]
    plan += [("topic", t, a, b) for t in topics for a, b in bands]
    plan += [("category", c, a, b) for c in category_ids for a, b in bands]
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
            "audio_lang": s.get("defaultAudioLanguage"), "thumbnail_url": thumb,
            "was_live": int("liveStreamingDetails" in item
                            or s.get("liveBroadcastContent") in ("live", "upcoming"))}


def run(conn, yt, now=None, fetch_hook=hook_text, sleep=time.sleep, topics=None):
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    topic_queries = dict(topics or [])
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
    log.info("[1/7] 카테고리 %d개", len(categories))
    for cid, title in categories:
        db.upsert_category(conn, cid, title)

    # 2. candidate ids
    candidates, tokens, topic_ids = [], {}, {}
    plan = plan_searches([c for c, _ in categories], now, guard.remaining_searches(),
                         topic_queries)
    for i, (kind, key, after, before) in enumerate(plan, 1):
        if kind == "topic":
            log.info("[2/7] 검색 %d/%d (주제: %s)", i, len(plan), key)
            ids, token = attempt(yt.search_ids, None, after, before, q=topic_queries[key],
                                 default=([], None))
            for vid in ids:
                topic_ids.setdefault(vid, set()).add(key)
        else:
            log.info("[2/7] 검색 %d/%d", i, len(plan))
            ids, token = attempt(yt.search_ids, key, after, before, default=([], None))
            if kind == "all":
                tokens[(after, before)] = token
        candidates += ids
    for (after, before), token in tokens.items():
        if token and guard.remaining_searches() > 0:
            log.info("[2/7] 검색 (다음 페이지)")
            ids, _ = attempt(yt.search_ids, None, after, before, page_token=token,
                             default=([], None))
            candidates += ids
    popular = attempt(yt.most_popular_ids, default=[])
    candidates += popular
    log.info("[2/7] 인기 목록 %d개", len(popular))

    # 3. videos -> korean, uploaded within 7 days
    week_ago = now - timedelta(days=7)
    ids = list(dict.fromkeys(candidates + db.recent_video_ids(conn, _iso(week_ago))))
    stored = []
    items = []
    id_chunks = _chunks(ids)
    for i, chunk in enumerate(id_chunks, 1):  # per chunk: a mid-way stop keeps paid chunks
        log.info("[3/7] 영상 정보 청크 %d/%d", i, len(id_chunks))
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
        for topic in sorted(topic_ids.get(v["video_id"], ())):
            db.add_video_topic(conn, v["video_id"], topic, snap_date)
        stored.append(v)

    log.info("[3/7] 저장 %d개 (한국어·7일 이내)", len(stored))

    # 4. channels
    channel_ids = list(dict.fromkeys(v["channel_id"] for v in stored))
    ch_chunks = _chunks(channel_ids)
    for i, chunk in enumerate(ch_chunks, 1):
        log.info("[4/7] 채널 청크 %d/%d", i, len(ch_chunks))
        for chid, ch in attempt(yt.channels, chunk, default={}).items():
            db.upsert_channel(conn, chid, ch["title"], ch["subscribers"])

    # 5. detail targets: overall long+shorts top 20 each, per category/topic top 10 each
    rows = db.snapshot_rows(conn, snap_date)

    def top(limit, category_id=None, topic=None):
        return [r for shorts in ("exclude", "only") for r in analyze.rank(
            rows, shorts=shorts, category_id=category_id, topic=topic, limit=limit,
            now=now, exclude_live=True)]

    groups = {"all": top(20)}
    for cid in {r["category_id"] for r in rows if r["category_id"]}:
        groups[cid] = top(10, cid)
    for name in topic_queries:
        groups["topic:" + name] = top(10, topic=name)
    targets = {r["video_id"]: r for g in groups.values() for r in g}
    log.info("[5/7] 상세 분석 대상 %d개", len(targets))

    # 6. comments + hook (halve comment depth if the budget is tight)
    pages = 1 if guard.remaining_units() < len(targets) * 2 else 2
    comments, hooks = {}, {}
    hook_ids = [r["video_id"] for r in groups["all"]][:HOOK_LIMIT] if fetch_hook else []
    attempts = successes = skipped = 0
    blocked = False
    for i, (vid, r) in enumerate(targets.items(), 1):
        log.info("[6/7] 상세 분석 %d/%d %s", i, len(targets), vid)
        comments[vid] = attempt(yt.comments, vid, pages=pages, default=None)
        if comments[vid] is None and r["keywords"] is not None:
            continue  # fetch skipped/failed: keep the stored detail
        comments[vid] = comments[vid] or []
        hooks[vid] = r["hook_text"]  # keep the stored hook unless refetched below
        if vid not in hook_ids:
            continue
        if blocked:
            skipped += 1
            continue
        if attempts:
            sleep(HOOK_DELAY_SEC)
        attempts += 1
        log.info("[6/7] 자막 %d/%d", attempts, len(hook_ids))
        try:
            hooks[vid] = fetch_hook(vid)
        except TranscriptBlocked:
            blocked = True
            log.warning("자막 차단 — 오늘은 자막 수집 중단")
            continue
        successes += bool(hooks[vid])

    log.info("[6/7] 자막 성공 %d/%d", successes, attempts)
    if blocked:
        log.info("[6/7] 자막 차단으로 %d개 건너뜀", skipped)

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
        top_comments = sorted(comments[vid], key=lambda c: c["likes"], reverse=True)[:10]
        db.save_detail(conn, vid, snap_date, keywords[vid], top_comments,
                       {"count": count, "examples": examples}, hooks[vid],
                       analyze.features(r["title"], r["duration_sec"], published,
                                        r["category_title"]))

    # 8. trend keywords
    log.info("[7/7] 키워드 저장")
    for cid, group in groups.items():
        db.replace_daily_keywords(conn, snap_date, cid, analyze.trend_keywords(
            [keywords[r["video_id"]] for r in group]))

    log.info("사용량: units=%d/%d, 검색=%d/%d", guard.units_used(), guard.unit_cap,
             guard.searches_used(), guard.search_cap)
    return {"snap_date": snap_date, "candidates": len(ids), "stored": len(stored),
            "details": len(targets), "units_used": guard.units_used() - units_before,
            "searches_used": guard.searches_used() - searches_before,
            "stopped_by_quota": stopped}


def main():
    from dotenv import load_dotenv

    os.makedirs("data", exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handlers = [logging.FileHandler("data/collect.log", encoding="utf-8"),
                logging.StreamHandler(sys.stdout)]
    for h in handlers:
        h.setFormatter(fmt)
    logging.basicConfig(handlers=handlers, level=logging.INFO, force=True)
    load_dotenv()
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        log.error("YOUTUBE_API_KEY가 .env에 없습니다")
        raise SystemExit("YOUTUBE_API_KEY가 .env에 없습니다")
    try:
        conn = db.connect()
        result = run(conn, YouTube(key, QuotaGuard(conn)), topics=load_topics())
    except Exception:
        log.exception("collect crashed")
        raise
    log.info("collect done: %s", result)


if __name__ == "__main__":
    main()
