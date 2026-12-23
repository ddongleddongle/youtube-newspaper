"""Export a day's newspaper as JSON for the static site (site/index.html)."""
import argparse
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from trend import analyze, db
from trend.topics import load_topics

_KST = ZoneInfo("Asia/Seoul")
KEYWORDS_PER_TAB = 12
PER_LIST = 50
BIG_SUBS = 1_000_000


def _selected(rows, snap_date, topics):
    """Union of the lists the page can show: 전체/categories/topics x long/short x live,
    for both 교보재 (daily ratio) and 이슈 (views, growth, big channels)."""
    now = datetime.strptime(snap_date, "%Y-%m-%d").replace(tzinfo=_KST)
    scopes = ([{}] + [{"category_id": c} for c in {r["category_id"] for r in rows}]
              + [{"topic": t} for t in topics])
    keep = {}
    for shorts in ("exclude", "only"):
        for scope in scopes:
            for exclude_live in (False, True):
                for r in analyze.rank(rows, shorts=shorts, limit=PER_LIST, now=now,
                                      min_subs=0, min_views=10000,
                                      exclude_live=exclude_live, **scope):
                    keep[r["video_id"]] = r
                by_views = analyze.rank(rows, sort="조회수", shorts=shorts, limit=None,
                                        now=now, min_subs=0, min_views=10000,
                                        exclude_live=exclude_live, **scope)
                rising = sorted((r for r in by_views if r["g"] is not None),
                                key=lambda r: r["g"], reverse=True)
                big = [r for r in by_views if (r["subscribers"] or 0) >= BIG_SUBS]
                for r in by_views[:PER_LIST] + rising[:PER_LIST] + big[:PER_LIST]:
                    keep[r["video_id"]] = r
    return keep.values()


def _video(r):
    return {"id": r["video_id"], "t": r["title"], "ch": r["channel_title"],
            "s": r["subscribers"], "v": r["views"], "l": r["likes"], "c": r["comments"],
            "p": r["published_at"], "d": r["duration_sec"],
            "lv": 1 if (r.get("was_live") or r["duration_sec"] == 0) else 0,
            "cat": r["category_title"] or "기타", "tp": r.get("topics") or [],
            "k": r["keywords"], "tc": r["top_comments"], "dv": r["divided"],
            "f": r["features"], "g": r["g"]}


def export_snapshot(conn, snap_date, topics):
    rows = db.snapshot_rows(conn, snap_date)
    growth = analyze.daily_growth(rows, snap_date, db.previous_views(conn, snap_date))
    for r in rows:
        r["g"] = growth[r["video_id"]]

    def kw(category_id):
        return [list(k) for k in db.daily_keywords(conn, snap_date, category_id)[:KEYWORDS_PER_TAB]]

    keywords = {"전체": kw("all")}
    for cid, title in conn.execute("SELECT category_id, title FROM categories"):
        if kw(cid):
            keywords[title] = kw(cid)
    for t in topics:
        if kw("topic:" + t):
            keywords["#" + t] = kw("topic:" + t)
    return {"snap": snap_date, "total": len(rows),
            "videos": [_video(r) for r in _selected(rows, snap_date, topics)],
            "keywords": keywords, "topics": list(topics)}


def _write_json(path, data):
    """Write via a temp file, so a failure never leaves a half-written JSON behind."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_archive(conn, out_dir, topics, dates=None):
    """Write out_dir/<date>.json (default: latest snap only) and refresh dates.json."""
    os.makedirs(out_dir, exist_ok=True)
    dates = dates if dates is not None else [db.latest_snap_date(conn)]
    written = []
    for date in filter(None, dates):
        path = os.path.join(out_dir, f"{date}.json")
        _write_json(path, export_snapshot(conn, date, topics))
        written.append(path)
    present = sorted(n[:-5] for n in os.listdir(out_dir)
                     if n.endswith(".json") and n != "dates.json")
    _write_json(os.path.join(out_dir, "dates.json"), present)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=None, help="sqlite path (default: TREND_DB or data/trend.db)")
    ap.add_argument("--out", default="archive")
    ap.add_argument("--all", action="store_true", help="export every snapshot date")
    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    dates = None
    if args.all:
        dates = [r[0] for r in conn.execute(
            "SELECT DISTINCT snap_date FROM video_stats ORDER BY 1")]
    names = [name for name, _ in load_topics()]
    for path in write_archive(conn, args.out, names, dates):
        print(path)


if __name__ == "__main__":
    main()
