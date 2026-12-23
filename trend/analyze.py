import re
from collections import Counter
from datetime import datetime, timedelta, timezone

STOPWORDS = {"영상", "오늘", "진짜", "사람", "생각", "구독", "좋아요", "댓글", "채널",
             "정말", "이번", "우리", "여러분", "하나", "때문", "이거", "저희"}
DIVIDE_PATTERNS = ["vs", "VS", "파", "반대", "찬성", "무조건", "아니지", "아님",
                   "에 한 표", "갈린다"]
SORTS = {"하루평균배수": "daily_ratio", "배수": "ratio", "조회수": "views",
         "댓글비율": "comment_ratio", "좋아요비율": "like_ratio"}

_PA = re.compile(r"\S+파(\s|$)")
_DURATION = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")
_kiwi = None


def is_korean(title, audio_lang):
    if audio_lang and audio_lang.lower().startswith("ko"):
        return True
    letters = [c for c in title if c.isalpha()]
    if not letters:
        return False
    hangul = sum(1 for c in letters if "가" <= c <= "힣")
    return hangul / len(letters) >= 0.3


def parse_duration(iso):
    m = _DURATION.fullmatch(iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def metrics(views, likes, comments, subs, published_at, now):
    age_days = (now - published_at).total_seconds() / 86400
    ratio = views / subs if subs and views else None
    return {
        "ratio": ratio,
        "daily_ratio": ratio / max(age_days, 1) if ratio is not None else None,
        "comment_ratio": comments / views if views and comments is not None else None,
        "like_ratio": likes / views if views and likes is not None else None,
        "age_days": age_days,
    }


def daily_growth(rows, snap_date, previous):
    """video_id -> views gained per day, or None if unknown. previous: db.previous_views()."""
    kst = timezone(timedelta(hours=9))

    def midnight(date):
        return datetime.fromisoformat(date).replace(tzinfo=kst)

    start = midnight(snap_date)
    last = max((d for d, _ in previous.values()), default=None)
    last = midnight(last) if last else None
    out = {}
    for r in rows:
        vid = r["video_id"]
        if vid in previous:
            prev_date, prev_views = previous[vid]
            days = (start - midnight(prev_date)).days
            out[vid] = max(round((r["views"] - prev_views) / max(days, 1)), 0)
            continue
        published = datetime.fromisoformat(r["published_at"].replace("Z", "+00:00"))
        # untracked: only a video published since the last snapshot counts all its views
        out[vid] = (None if last and published <= last else
                    round(r["views"] / max((start - published).total_seconds() / 86400, 1)))
    return out


def extract_keywords(texts, top=10):
    global _kiwi
    if _kiwi is None:
        from kiwipiepy import Kiwi
        _kiwi = Kiwi()
    counts = Counter()
    for text in texts:
        for t in _kiwi.tokenize(text):
            if t.tag in ("NNG", "NNP") and len(t.form) >= 2 and t.form not in STOPWORDS:
                counts[t.form] += 1
    return counts.most_common(top)


def divided_comments(comments, limit=5):
    hits = [c for c in comments
            if any(p in c for p in DIVIDE_PATTERNS if p != "파") or _PA.search(c)]
    return len(hits), hits[:limit]


def features(title, duration_sec, published_at, category_title):
    kst = published_at.astimezone(timezone(timedelta(hours=9)))
    return {
        "title_len": len(title),
        "has_question": "?" in title,
        "has_number": any(c.isdigit() for c in title),
        "has_vs": "vs" in title.lower(),
        "is_short": duration_sec <= 180,
        "duration_sec": duration_sec,
        "upload_hour_kst": kst.hour,
        "category": category_title,
    }


def rank(rows, sort="하루평균배수", max_age_days=7, shorts="all", min_subs=1000,
         min_views=10000, category_id=None, limit=10, now=None, topic=None,
         exclude_live=False):
    now = now or datetime.now(timezone.utc)
    key = SORTS[sort]
    out = []
    for r in rows:
        published = datetime.fromisoformat(r["published_at"].replace("Z", "+00:00"))
        m = metrics(r["views"], r["likes"], r["comments"], r["subscribers"],
                    published, now)
        is_short = r["duration_sec"] <= 180
        if ((exclude_live and r.get("was_live"))
                or m["age_days"] > max_age_days or r["views"] < min_views
                or (r["subscribers"] or 0) < min_subs
                or (shorts == "exclude" and is_short)
                or (shorts == "only" and not is_short)
                or (topic and topic not in r["topics"])
                or (not topic and category_id and r["category_id"] != category_id)):
            continue
        merged = {**r, **m}
        if merged[key] is not None:
            out.append(merged)
    out.sort(key=lambda r: r[key], reverse=True)
    return out[:limit]


def trend_keywords(per_video, top=15):
    seen = Counter(w for kws in per_video for w in {w for w, _ in kws})
    return [(w, n) for w, n in seen.most_common(top) if n >= 2]
