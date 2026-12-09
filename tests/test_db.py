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
