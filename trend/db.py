import json
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(
  video_id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, description TEXT,
  tags_json TEXT, category_id TEXT, published_at TEXT, duration_sec INTEGER,
  audio_lang TEXT, thumbnail_url TEXT, was_live INTEGER);
CREATE TABLE IF NOT EXISTS video_stats(
  video_id TEXT, snap_date TEXT, views INTEGER, likes INTEGER, comments INTEGER,
  PRIMARY KEY(video_id, snap_date));
CREATE TABLE IF NOT EXISTS channels(
  channel_id TEXT PRIMARY KEY, title TEXT, subscribers INTEGER);
CREATE TABLE IF NOT EXISTS details(
  video_id TEXT PRIMARY KEY, snap_date TEXT, keywords_json TEXT,
  top_comments_json TEXT, divided_json TEXT, hook_text TEXT, features_json TEXT);
CREATE TABLE IF NOT EXISTS daily_keywords(
  snap_date TEXT, category_id TEXT, keyword TEXT, count INTEGER,
  PRIMARY KEY(snap_date, category_id, keyword));
CREATE TABLE IF NOT EXISTS categories(category_id TEXT PRIMARY KEY, title TEXT);
CREATE TABLE IF NOT EXISTS video_topics(
  video_id TEXT, topic TEXT, snap_date TEXT,
  PRIMARY KEY(video_id, topic, snap_date));
CREATE TABLE IF NOT EXISTS quota_usage(
  quota_day TEXT PRIMARY KEY, units INTEGER, searches INTEGER);
"""

_VIDEO_COLS = ["video_id", "channel_id", "title", "description", "tags_json",
               "category_id", "published_at", "duration_sec", "audio_lang",
               "thumbnail_url", "was_live"]


def connect(path=None):
    path = path or os.environ.get("TREND_DB") or "data/trend.db"
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    if "was_live" not in [r["name"] for r in conn.execute("PRAGMA table_info(videos)")]:
        conn.execute("ALTER TABLE videos ADD COLUMN was_live INTEGER")  # pre-existing DBs
        conn.commit()
    return conn


def upsert_video(conn, v):
    vals = [v.get(c) for c in _VIDEO_COLS]
    conn.execute(
        f"INSERT OR REPLACE INTO videos({','.join(_VIDEO_COLS)}) "
        f"VALUES({','.join('?' * len(_VIDEO_COLS))})", vals)
    conn.commit()


def upsert_stats(conn, video_id, snap_date, views, likes, comments):
    conn.execute("INSERT OR REPLACE INTO video_stats VALUES(?,?,?,?,?)",
                 (video_id, snap_date, views, likes, comments))
    conn.commit()


def upsert_channel(conn, channel_id, title, subscribers):
    conn.execute("INSERT OR REPLACE INTO channels VALUES(?,?,?)",
                 (channel_id, title, subscribers))
    conn.commit()


def upsert_category(conn, category_id, title):
    conn.execute("INSERT OR REPLACE INTO categories VALUES(?,?)", (category_id, title))
    conn.commit()


def add_video_topic(conn, video_id, topic, snap_date):
    conn.execute("INSERT OR IGNORE INTO video_topics VALUES(?,?,?)",
                 (video_id, topic, snap_date))
    conn.commit()


def _dump(x):
    return None if x is None else json.dumps(x, ensure_ascii=False)


def _load(s):
    return None if s is None else json.loads(s)


def save_detail(conn, video_id, snap_date, keywords, top_comments, divided,
                hook_text, features):
    conn.execute(
        "INSERT OR REPLACE INTO details VALUES(?,?,?,?,?,?,?)",
        (video_id, snap_date, _dump(keywords), _dump(top_comments), _dump(divided),
         hook_text, _dump(features)))
    conn.commit()


def replace_daily_keywords(conn, snap_date, category_id, items):
    with conn:
        conn.execute("DELETE FROM daily_keywords WHERE snap_date=? AND category_id=?",
                     (snap_date, category_id))
        conn.executemany("INSERT OR REPLACE INTO daily_keywords VALUES(?,?,?,?)",
                         [(snap_date, category_id, k, c) for k, c in items])


def recent_video_ids(conn, since_iso):
    rows = conn.execute("SELECT video_id FROM videos WHERE published_at >= ?",
                        (since_iso,)).fetchall()
    return [r["video_id"] for r in rows]


def latest_snap_date(conn):
    return conn.execute("SELECT MAX(snap_date) FROM video_stats").fetchone()[0]


def previous_views(conn, snap_date):
    """video_id -> (snap_date, views) of its latest snapshot before snap_date."""
    # SQLite takes the bare `views` column from the MAX(snap_date) row
    rows = conn.execute(
        "SELECT video_id, MAX(snap_date), views FROM video_stats "
        "WHERE snap_date < ? GROUP BY video_id", (snap_date,))
    return {r[0]: (r[1], r[2]) for r in rows}


def snapshot_rows(conn, snap_date):
    rows = conn.execute(
        """SELECT v.*, s.views, s.likes, s.comments, s.snap_date,
                  c.subscribers, c.title AS channel_title,
                  cat.title AS category_title,
                  d.keywords_json, d.top_comments_json, d.divided_json,
                  d.hook_text, d.features_json
           FROM video_stats s
           JOIN videos v ON v.video_id = s.video_id
           LEFT JOIN channels c ON c.channel_id = v.channel_id
           LEFT JOIN categories cat ON cat.category_id = v.category_id
           LEFT JOIN details d ON d.video_id = v.video_id
           WHERE s.snap_date = ?""", (snap_date,)).fetchall()
    topics = {}
    for t in conn.execute("SELECT video_id, topic FROM video_topics WHERE snap_date=?",
                          (snap_date,)):
        topics.setdefault(t["video_id"], []).append(t["topic"])
    out = []
    for r in rows:
        d = dict(r)
        d["topics"] = topics.get(d["video_id"], [])
        for name in ("keywords", "top_comments", "divided", "features"):
            d[name] = _load(d.pop(name + "_json"))
        out.append(d)
    return out


def daily_keywords(conn, snap_date, category_id):
    rows = conn.execute(
        "SELECT keyword, count FROM daily_keywords WHERE snap_date=? AND category_id=? "
        "ORDER BY count DESC, keyword", (snap_date, category_id)).fetchall()
    return [(r["keyword"], r["count"]) for r in rows]
