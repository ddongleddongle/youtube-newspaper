from datetime import datetime, timedelta, timezone

from trend import analyze

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def test_is_korean():
    assert analyze.is_korean("짜장 vs 짬뽕", None)
    assert not analyze.is_korean("Best goals 2026", None)
    assert analyze.is_korean("MV", "ko")


def test_parse_duration():
    assert analyze.parse_duration("PT1H2M3S") == 3723
    assert analyze.parse_duration("PT45S") == 45
    assert analyze.parse_duration("P0D") == 0
    assert analyze.parse_duration(None) == 0


def test_metrics_hidden_subs():
    m = analyze.metrics(20000, 10, 5, None, NOW - timedelta(hours=48), NOW)
    assert m["ratio"] is None and m["daily_ratio"] is None
    m = analyze.metrics(0, None, None, 1000, NOW - timedelta(hours=48), NOW)
    assert m["ratio"] is None and m["comment_ratio"] is None


def test_metrics_daily_ratio():
    m = analyze.metrics(20000, 200, 100, 1000, NOW - timedelta(hours=48), NOW)
    assert m["ratio"] == 20 and m["daily_ratio"] == 10
    assert m["like_ratio"] == 0.01 and m["comment_ratio"] == 0.005
    m = analyze.metrics(20000, 200, 100, 1000, NOW - timedelta(hours=6), NOW)
    assert m["daily_ratio"] == 20


def _row(vid, subs, hours, dur=600, views=20000, cat="10"):
    pub = (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"video_id": vid, "subscribers": subs, "published_at": pub,
            "duration_sec": dur, "views": views, "likes": 1, "comments": 1,
            "category_id": cat}


def test_rank_filters_and_sorts():
    rows = [_row("a", 1000, 48), _row("small", 500, 48), _row("old", 1000, 8 * 24),
            _row("short", 1000, 48, dur=150), _row("hidden", None, 48),
            _row("b", 2000, 48), _row("c", 1000, 6)]
    out = analyze.rank(rows, now=NOW)
    assert [r["video_id"] for r in out] == ["c", "a", "short", "b"]
    assert out[0]["daily_ratio"] == 20
    out = analyze.rank(rows, shorts="exclude", now=NOW)
    assert "short" not in [r["video_id"] for r in out]
    assert [r["video_id"] for r in analyze.rank(rows, shorts="only", now=NOW)] == ["short"]
    assert len(analyze.rank(rows, limit=2, now=NOW)) == 2
    assert analyze.rank(rows, category_id="99", now=NOW) == []


def test_extract_keywords():
    out = analyze.extract_keywords(["짜장면 짬뽕 짜장면 영상"])
    assert out[0] == ("짜장면", 2)
    assert "영상" not in [w for w, _ in out]


def test_divided_comments():
    n, ex = analyze.divided_comments(["난 짜장파", "부먹 반대", "맛있다"])
    assert n == 2 and len(ex) == 2
    assert analyze.divided_comments(["파도가 좋다"])[0] == 0


def test_features():
    f = analyze.features("짜장 vs 짬뽕?", 100, NOW, "Comedy")
    assert f["has_question"] and f["has_vs"] and f["is_short"]
    assert f["upload_hour_kst"] == 21 and f["category"] == "Comedy"
    assert not f["has_number"] and f["title_len"] == 9


def test_trend_keywords():
    pv = [[("연애", 2), ("a1", 1)], [("연애", 1)], [("회사", 3)]]
    assert analyze.trend_keywords(pv) == [("연애", 2)]


def test_rank_topic_filter_ignores_category():
    a = {**_row("a", 1000, 48, cat="10"), "topics": ["밸런스게임"]}
    b = {**_row("b", 1000, 48, cat="20"), "topics": ["밸런스게임", "토론"]}
    c = {**_row("c", 1000, 48, cat="10"), "topics": []}
    out = analyze.rank([a, b, c], topic="밸런스게임", category_id="10", now=NOW)
    assert {r["video_id"] for r in out} == {"a", "b"}
    assert [r["video_id"] for r in analyze.rank([a, b, c], topic="토론", now=NOW)] == ["b"]


def test_rank_exclude_live():
    rows = [{**_row("live", 1000, 48), "was_live": 1}, {**_row("vod", 1000, 48), "was_live": 0},
            {**_row("old", 1000, 48), "was_live": None}]
    ids = lambda **kw: {r["video_id"] for r in analyze.rank(rows, now=NOW, **kw)}
    assert ids() == {"live", "vod", "old"}
    assert ids(exclude_live=True) == {"vod", "old"}
