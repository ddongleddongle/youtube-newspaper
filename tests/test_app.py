from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from streamlit.testing.v1 import AppTest

from trend import db

import app

APP = Path(__file__).resolve().parent.parent / "app.py"


def _iso(hours_ago):
    t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add(conn, vid, cat, title, hook, detailed=True, duration=600):
    db.upsert_video(conn, {
        "video_id": vid, "channel_id": "ch" + cat, "title": title, "description": "",
        "tags_json": "[]", "category_id": cat, "published_at": _iso(48),
        "duration_sec": duration, "audio_lang": "ko", "thumbnail_url": "http://x/t.jpg"})
    db.upsert_stats(conn, vid, "2026-12-10", 500000, 5000, 3000)
    if detailed:
        db.save_detail(conn, vid, "2026-12-10", [["짜장", 3]],
                       [{"text": "짜장파 입니다", "likes": 10}],
                       {"count": 1, "examples": ["짜장파 입니다"]},
                       hook, {"title_len": 5, "has_question": False, "has_number": False,
                               "has_vs": False, "is_short": duration <= 180,
                               "duration_sec": duration, "upload_hour_kst": 18,
                               "category": "음악"})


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
    assert at.radio(key="cat").options == ["전체", "음악", "게임"]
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
    at.number_input(key="subs").set_value(0)
    at.selectbox(key="sort").select("조회수")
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
    at.selectbox(key="days").select(days_label)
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
    assert at.radio(key="cat").options == ["전체", "기타"]


def _titles(at):
    return " ".join(m.value for m in at.markdown)


def _pick(at, key, value):
    at.radio(key=key).set_value(value)
    at.run()
    assert not at.exception


def test_app_shorts_long_radio(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_category(conn, "10", "음악")
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    _add(conn, "vlong", "10", "긴영상제목", "훅", duration=600)
    _add(conn, "vshort", "10", "짧은영상제목", "훅", duration=150)
    conn.close()
    at = _run(monkeypatch, path)
    assert not at.exception
    assert at.radio(key="fmt").options == ["롱폼", "쇼츠"]
    _pick(at, "cat", "음악")
    assert "긴영상제목" in _titles(at) and "짧은영상제목" not in _titles(at)
    _pick(at, "fmt", "쇼츠")
    assert "짧은영상제목" in _titles(at) and "긴영상제목" not in _titles(at)
    assert len(at.selectbox(key="sort").options) == 5  # one set of controls


def test_app_empty_format_caption(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_category(conn, "10", "음악")
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    _add(conn, "vlong", "10", "긴영상제목", "훅", duration=600)
    conn.close()
    at = _run(monkeypatch, path)
    _pick(at, "cat", "음악")
    _pick(at, "fmt", "쇼츠")
    assert any("해당 영상 없음" in c.value for c in at.caption)


def test_app_limits_20_all_50_category(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_category(conn, "10", "음악")
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    for i in range(60):
        _add(conn, f"v{i}", "10", f"롱영상{i:02d}번", None, detailed=False)
    conn.close()
    at = _run(monkeypatch, path)
    assert not at.exception
    assert _titles(at).count("https://youtu.be/") == 20
    assert any("TOP20" in h.value for h in at.subheader)
    _pick(at, "cat", "음악")
    assert _titles(at).count("https://youtu.be/") == 50
    assert any("교보재 50개" in h.value for h in at.subheader)


def test_app_renders_only_selected_category(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    for cat, title in (("10", "음악"), ("20", "게임"), ("30", "뉴스")):
        db.upsert_category(conn, cat, title)
        db.upsert_channel(conn, "ch" + cat, "채널" + cat, 20000)
        for i in range(30):
            _add(conn, f"{cat}v{i}", cat, f"{title}영상{i:02d}번", None, detailed=False)
    conn.close()
    at = _run(monkeypatch, path)
    assert _titles(at).count("youtu.be") <= 50
    _pick(at, "cat", "게임")
    text = _titles(at)
    assert text.count("youtu.be") == 30
    assert "게임영상" in text and "음악영상" not in text and "뉴스영상" not in text


def test_app_sort_reorders(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    # a: older (low daily ratio) but most viewed; b: newer, fewer views
    _add(conn, "va", "10", "많이본영상", "훅")
    _add(conn, "vb", "10", "새영상", "훅")
    for vid, pub in (("va", "2026-12-06T00:00:00Z"), ("vb", "2026-12-09T12:00:00Z")):
        conn.execute("UPDATE videos SET published_at=? WHERE video_id=?", (pub, vid))
    conn.execute("UPDATE video_stats SET views=900000 WHERE video_id='va'")
    conn.execute("UPDATE video_stats SET views=300000 WHERE video_id='vb'")
    conn.commit()
    conn.close()
    at = _run(monkeypatch, path)

    def first():
        return next(m.value for m in at.markdown if "youtu.be" in m.value)

    assert "새영상" in first()  # 하루평균배수: newer video wins
    at.selectbox(key="sort").select("조회수")
    at.run()
    assert not at.exception
    assert "많이본영상" in first()


def test_app_nolive_checkbox(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    _add(conn, "vlive", "10", "라이브다시보기", "훅")
    _add(conn, "vvod", "10", "일반영상", "훅")
    conn.execute("UPDATE videos SET was_live=1 WHERE video_id='vlive'")
    conn.commit()
    conn.close()
    at = _run(monkeypatch, path)
    assert at.checkbox(key="nolive").value is True
    assert "라이브다시보기" not in _titles(at) and "일반영상" in _titles(at)
    at.checkbox(key="nolive").uncheck()
    at.run()
    assert "라이브다시보기" in _titles(at) and "일반영상" in _titles(at)


def _topic_conn(path):
    conn = db.connect(path)
    db.upsert_category(conn, "10", "음악")
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    _add(conn, "vt", "10", "밸런스 영상", "훅")
    _add(conn, "vo", "10", "다른 영상", "훅")
    db.add_video_topic(conn, "vt", "밸런스게임", "2026-12-10")
    db.replace_daily_keywords(conn, "2026-12-10", "topic:밸런스게임", [("선택", 4)])
    conn.close()


def test_app_topic_tab(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    _topic_conn(path)
    at = _run(monkeypatch, path)
    assert not at.exception
    assert at.radio(key="cat").options == ["전체", "음악", "#밸런스게임"]
    _pick(at, "cat", "#밸런스게임")
    text = _titles(at)
    assert "밸런스 영상" in text and "다른 영상" not in text
    assert "선택" in text  # keyword line from "topic:밸런스게임"


def test_app_topic_tabs_follow_file_order(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)  # topics.txt order: 브이로그, 먹방·맛집 (reverse alphabetical)
    db.upsert_channel(conn, "ch10", "채널10", 20000)
    for vid, topic in (("a", "먹방·맛집"), ("b", "브이로그")):
        _add(conn, vid, "10", "영상" + vid, "훅")
        db.add_video_topic(conn, vid, topic, "2026-12-10")
    conn.close()
    at = _run(monkeypatch, path)
    assert not at.exception
    labels = [o for o in at.radio(key="cat").options if o.startswith("#")]
    assert labels == ["#브이로그", "#먹방·맛집"]


def test_chips_escape_and_format():
    html = app.chips([("<b>x</b>", 3), ("짜장", 2)])
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<b>x</b>" not in html
    assert "border-radius:12px" in html and "짜장 <b>2</b>" in html


def test_thumbs_line():
    assert app.thumbs_line(1234) == ":material/thumb_up: 1,234"


def test_app_detail_comments_and_chips(monkeypatch, tmp_path):
    _populate(str(tmp_path / "t.db"))
    at = _run(monkeypatch, tmp_path / "t.db")
    assert not at.exception
    assert any(m.value == ":material/thumb_up: 10" for m in at.markdown)
    assert any("짜장 <b>3</b>" in m.value for m in at.markdown)


def test_describe_features_long():
    f = {"title_len": 32, "has_question": True, "has_number": True, "has_vs": True,
         "is_short": False, "duration_sec": 750, "upload_hour_kst": 18,
         "category": "엔터테인먼트"}
    row = {"comment_ratio": 0.012, "like_ratio": 0.034}
    assert app.describe_features(f, row) == [
        "형식: 롱폼 (12분 30초)", "업로드: 오후 6시", "카테고리: 엔터테인먼트",
        "제목: 32자 · 질문형 · 숫자 포함 · vs 대결형", "반응: 댓글비율 1.2% · 좋아요비율 3.4%"]


def test_describe_features_short_and_live_and_plain():
    base = {"title_len": 10, "has_question": False, "has_number": False, "has_vs": False,
            "is_short": True, "duration_sec": 45, "upload_hour_kst": 0, "category": "게임"}
    row = {"comment_ratio": None, "like_ratio": None}
    out = app.describe_features(base, row)
    assert out[0] == "형식: 쇼츠 (45초)" and out[1] == "업로드: 오전 12시"
    assert out[3] == "제목: 10자 · 특별한 패턴 없음" and out[4] == "반응: 댓글비율 - · 좋아요비율 -"
    assert app.describe_features({**base, "category": None}, row)[2] == "카테고리: 기타"
    live = app.describe_features({**base, "duration_sec": 0, "upload_hour_kst": 12}, row)
    assert live[0] == "형식: 라이브/프리미어" and live[1] == "업로드: 오후 12시"


def test_app_unknown_category_merged_into_etc(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    conn = db.connect(path)
    db.upsert_channel(conn, "ch29", "채널", 20000)
    db.upsert_channel(conn, "ch30", "채널", 20000)
    _add(conn, "a", "29", "미등록카테고리A", None, detailed=False)
    _add(conn, "b", "30", "미등록카테고리B", None, detailed=False)
    conn.close()
    at = _run(monkeypatch, path)
    assert at.radio(key="cat").options == ["전체", "기타"]
    _pick(at, "cat", "기타")
    assert "미등록카테고리A" in _titles(at) and "미등록카테고리B" in _titles(at)
