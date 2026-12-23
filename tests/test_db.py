import pytest

from trend import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "sub" / "t.db"))


def _video(vid="v1", **kw):
    v = dict(video_id=vid, channel_id="c1", title="t", description="d",
             tags_json="[]", category_id="22", published_at="2026-12-08T00:00:00Z",
             duration_sec=300, audio_lang="ko", thumbnail_url="http://x/y.jpg")
    v.update(kw)
    return v


def test_connect_creates_schema(tmp_path):
    c = db.connect(str(tmp_path / "a" / "t.db"))
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"videos", "video_stats", "channels", "details", "daily_keywords",
            "categories", "quota_usage", "video_topics"} <= names


def test_upsert_stats_is_idempotent(conn):
    db.upsert_stats(conn, "v1", "2026-12-10", 10, 1, 1)
    db.upsert_stats(conn, "v1", "2026-12-10", 99, 5, 3)
    rows = conn.execute("SELECT * FROM video_stats").fetchall()
    assert len(rows) == 1 and rows[0]["views"] == 99 and rows[0]["likes"] == 5


def _seed(conn):
    db.upsert_category(conn, "22", "People")
    db.upsert_channel(conn, "c1", "Chan", 5000)
    db.upsert_video(conn, _video())
    db.upsert_stats(conn, "v1", "2026-12-10", 20000, 10, 2)


def test_snapshot_rows_joins_detail_and_channel(conn):
    _seed(conn)
    db.save_detail(conn, "v1", "2026-12-10", [["a", 2]], [{"text": "hi", "likes": 3}],
                   {"count": 1, "examples": ["x"]}, "hook", {"k": 1})
    rows = db.snapshot_rows(conn, "2026-12-10")
    assert len(rows) == 1
    r = rows[0]
    assert r["subscribers"] == 5000 and r["category_title"] == "People"
    assert r["channel_title"] == "Chan" and r["views"] == 20000
    assert r["keywords"] == [["a", 2]] and r["hook_text"] == "hook"
    assert r["divided"] == {"count": 1, "examples": ["x"]}
    assert r["top_comments"][0]["likes"] == 3 and r["features"] == {"k": 1}


def test_snapshot_rows_without_detail(conn):
    _seed(conn)
    r = db.snapshot_rows(conn, "2026-12-10")[0]
    assert r["keywords"] is None and r["hook_text"] is None
    assert r["top_comments"] is None and r["divided"] is None and r["features"] is None


def test_replace_daily_keywords(conn):
    db.replace_daily_keywords(conn, "2026-12-10", "all", [("a", 1), ("b", 5)])
    db.replace_daily_keywords(conn, "2026-12-10", "all", [("c", 2)])
    assert db.daily_keywords(conn, "2026-12-10", "all") == [("c", 2)]
    db.replace_daily_keywords(conn, "2026-12-10", "all", [("a", 1), ("b", 5)])
    assert db.daily_keywords(conn, "2026-12-10", "all") == [("b", 5), ("a", 1)]


def test_latest_snap_date_empty(conn):
    assert db.latest_snap_date(conn) is None


def test_latest_and_recent(conn):
    _seed(conn)
    assert db.latest_snap_date(conn) == "2026-12-10"
    assert db.recent_video_ids(conn, "2026-12-07T00:00:00Z") == ["v1"]
    assert db.recent_video_ids(conn, "2026-12-09T00:00:00Z") == []


def test_connect_uses_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TREND_DB", str(tmp_path / "e" / "x.db"))
    db.connect()
    assert (tmp_path / "e" / "x.db").exists()


def test_video_topics_in_snapshot_rows(conn):
    _seed(conn)
    db.add_video_topic(conn, "v1", "밸런스게임", "2026-12-10")
    db.add_video_topic(conn, "v1", "밸런스게임", "2026-12-10")  # idempotent
    db.add_video_topic(conn, "v1", "토론", "2026-12-10")
    db.add_video_topic(conn, "v1", "이슈", "2026-12-09")  # other day
    r = db.snapshot_rows(conn, "2026-12-10")[0]
    assert sorted(r["topics"]) == ["밸런스게임", "토론"]
    assert _count_topics(conn) == 3


def test_snapshot_rows_topics_empty(conn):
    _seed(conn)
    assert db.snapshot_rows(conn, "2026-12-10")[0]["topics"] == []


def _count_topics(conn):
    return conn.execute("SELECT COUNT(*) FROM video_topics").fetchone()[0]


def test_was_live_roundtrip(conn):
    db.upsert_video(conn, _video("v1", was_live=1))
    db.upsert_video(conn, _video("v2"))
    db.upsert_stats(conn, "v1", "2026-12-10", 1, 1, 1)
    db.upsert_stats(conn, "v2", "2026-12-10", 1, 1, 1)
    got = {r["video_id"]: r["was_live"] for r in db.snapshot_rows(conn, "2026-12-10")}
    assert got == {"v1": 1, "v2": None}


def test_connect_migrates_old_videos_table(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE videos(video_id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, "
                "description TEXT, tags_json TEXT, category_id TEXT, published_at TEXT, "
                "duration_sec INTEGER, audio_lang TEXT, thumbnail_url TEXT)")
    old.execute("INSERT INTO videos(video_id, title) VALUES('x', 't')")
    old.commit()
    old.close()
    for _ in range(2):  # second connect must be a no-op
        c = db.connect(path)
        cols = [r["name"] for r in c.execute("PRAGMA table_info(videos)")]
        assert cols.count("was_live") == 1
        assert c.execute("SELECT was_live FROM videos WHERE video_id='x'").fetchone()[0] is None
        c.close()


def test_previous_views_latest_earlier_snapshot(conn):
    for snap, views in (("2026-12-07", 10), ("2026-12-09", 30), ("2026-12-10", 90),
                        ("2026-12-11", 99)):
        db.upsert_stats(conn, "v1", snap, views, 1, 1)
    db.upsert_stats(conn, "new", "2026-12-10", 5, 1, 1)
    assert db.previous_views(conn, "2026-12-10") == {"v1": ("2026-12-09", 30)}
