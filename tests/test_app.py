from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from streamlit.testing.v1 import AppTest

from trend import db

APP = Path(__file__).resolve().parent.parent / "app.py"


def _iso(hours_ago):
    t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add(conn, vid, cat, title, hook, detailed=True):
    db.upsert_video(conn, {
        "video_id": vid, "channel_id": "ch" + cat, "title": title, "description": "",
        "tags_json": "[]", "category_id": cat, "published_at": _iso(48),
        "duration_sec": 600, "audio_lang": "ko", "thumbnail_url": "http://x/t.jpg"})
    db.upsert_stats(conn, vid, "2026-12-10", 500000, 5000, 3000)
    if detailed:
        db.save_detail(conn, vid, "2026-12-10", [["짜장", 3]],
                       [{"text": "짜장파 입니다", "likes": 10}],
                       {"count": 1, "examples": ["짜장파 입니다"]},
                       hook, {"title_len": 5, "is_short": False})


def _populate(path, hook="안녕하세요 첫 30초"):
    conn = db.connect(path)
    for cat, title in (("10", "음악"), ("20", "게임")):
        db.upsert_category(conn, cat, title)
        db.upsert_channel(conn, "ch" + cat, "채널" + cat, 20000)
    _add(conn, "v1", "10", "짜장 vs 짬뽕 평생 하나", hook)
    _add(conn, "v2", "20", "게임 영상 제목", hook)
    db.replace_daily_keywords(conn, "2026-12-10", "all", [("짜장", 7)])
    conn.close()


def _run(monkeypatch, path):
    monkeypatch.setenv("TREND_DB", str(path))
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    return at


def test_app_empty_db(monkeypatch, tmp_path):
    at = _run(monkeypatch, tmp_path / "t.db")
    assert not at.exception
    assert any("아직 수집된 데이터가 없습니다" in i.value for i in at.info)


def test_app_tabs_and_cards(monkeypatch, tmp_path):
    _populate(str(tmp_path / "t.db"))
    at = _run(monkeypatch, tmp_path / "t.db")
    assert not at.exception
    assert len(at.tabs) == 3
    text = " ".join(m.value for m in at.markdown)
    assert "짜장 vs 짬뽕 평생 하나" in text
    assert "https://youtu.be/v1" in text


def test_app_no_hook_shows_message(monkeypatch, tmp_path):
    _populate(str(tmp_path / "t.db"), hook=None)
    at = _run(monkeypatch, tmp_path / "t.db")
    assert not at.exception
    assert any("자막 없음" in m.value for m in at.markdown)


def test_app_none_metrics_and_thumbnail(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_category(conn, "10", "음악")
    db.upsert_channel(conn, "ch10", None, None)
    _add(conn, "v1", "10", "구독자 비공개 영상", "훅")
    conn.execute("UPDATE videos SET thumbnail_url=NULL")
    conn.commit()
    conn.close()
    at = _run(monkeypatch, path)
    assert not at.exception
    at.number_input(key="subs_all").set_value(0)
    at.selectbox(key="sort_all").select("조회수")
    at.run()
    assert not at.exception
    assert "구독자 비공개 영상" in " ".join(m.value for m in at.markdown)


def _snap_conn(path, snap, hours_before_start, cat="10", cat_title="음악"):
    snap_start = datetime.fromisoformat(snap).replace(tzinfo=ZoneInfo("Asia/Seoul"))
    pub = (snap_start - timedelta(hours=hours_before_start)).astimezone(timezone.utc)
    conn = db.connect(path)
    if cat:
        db.upsert_category(conn, cat, cat_title)
    db.upsert_channel(conn, "chx", "채널", 20000)
    db.upsert_video(conn, {
        "video_id": "vs", "channel_id": "chx", "title": "스냅샷 영상", "description": "",
        "tags_json": "[]", "category_id": cat,
        "published_at": pub.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_sec": 600, "audio_lang": "ko", "thumbnail_url": None})
    db.upsert_stats(conn, "vs", snap, 500000, 5000, 3000)
    conn.close()


def _shown(monkeypatch, tmp_path, hours, days_label):
    path = str(tmp_path / "t.db")
    _snap_conn(path, "2026-11-01", hours)
    at = _run(monkeypatch, path)
    at.selectbox(key="days_all").select(days_label)
    at.run()
    assert not at.exception
    return "스냅샷 영상" in " ".join(m.value for m in at.markdown)


def test_app_ranks_at_snapshot_start_1day(monkeypatch, tmp_path):
    assert _shown(monkeypatch, tmp_path, 3, "1일 이내")


def test_app_ranks_at_snapshot_start_7days(monkeypatch, tmp_path):
    assert _shown(monkeypatch, tmp_path, 6.9 * 24, "7일 이내")


def test_app_missing_category_labelled_etc(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    _snap_conn(path, "2026-11-01", 20, cat=None)
    at = _run(monkeypatch, path)
    assert not at.exception
    assert [t.label for t in at.tabs] == ["전체", "기타"]
