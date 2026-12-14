from datetime import datetime, timedelta, timezone

import pytest

from trend import collect, db
from trend.quota import QuotaGuard

NOW = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)


def _iso(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _item(vid, title, days_ago, lang=None, views="100000"):
    snippet = {"channelId": "c1", "title": title, "description": "여행 이야기",
               "tags": ["여행"], "categoryId": "22", "publishedAt": _iso(days_ago),
               "thumbnails": {"high": {"url": f"http://x/{vid}.jpg"}}}
    if lang:
        snippet["defaultAudioLanguage"] = lang
    return {"id": vid, "snippet": snippet,
            "statistics": {"viewCount": views, "likeCount": "500"},
            "contentDetails": {"duration": "PT10M"}}


ITEMS = {
    "v1": _item("v1", "여행 브이로그 최고", 1, "ko"),
    "v2": _item("v2", "여행 맛집 후기", 2, "ko", views="50000"),
    "v3": _item("v3", "Totally English Title", 1),
    "v4": _item("v4", "오래된 여행 영상", 8, "ko"),
}


class FakeYT:
    def __init__(self, conn, unit_cap=3000):
        self.guard = QuotaGuard(conn, unit_cap=unit_cap, now=lambda: NOW)
        self.comment_pages = []

    def categories(self):
        self.guard.spend("videoCategories")
        return [("22", "인물")]

    def search_ids(self, category_id, after, before, page_token=None, q=None):
        self.guard.spend("search")
        return list(ITEMS), None

    def most_popular_ids(self, pages=2):
        self.guard.spend("videos")
        return []

    def videos(self, ids):
        self.guard.spend("videos")
        return [ITEMS[i] for i in ids if i in ITEMS]

    def channels(self, ids):
        self.guard.spend("channels")
        return {"c1": {"title": "채널", "subscribers": 5000}}

    def comments(self, video_id, pages=2):
        self.comment_pages.append(pages)
        self.guard.spend("commentThreads")
        return [{"text": "여행 최고 vs 집이 최고", "likes": 3}]


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "t.db"))


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_plan_searches_cap():
    plan = collect.plan_searches([str(i) for i in range(30)], NOW, 80)
    assert len(plan) == 80
    assert all(p[0] == "all" for p in plan[:3])
    assert plan[0][2] == NOW - timedelta(days=1) and plan[0][3] == NOW


def test_plan_searches_order_with_topics():
    plan = collect.plan_searches(["10", "20"], NOW, 80, topics=["가", "나"])
    assert [(k, key) for k, key, _, _ in plan] == (
        [("all", None)] * 3 + [("topic", "가")] * 3 + [("topic", "나")] * 3
        + [("category", "10")] * 3 + [("category", "20")] * 3)
    assert len(collect.plan_searches(["10"], NOW, 5, topics=["가"])) == 5
    assert collect.plan_searches(["10"], NOW, 5, topics=["가"])[-1][:2] == ("topic", "가")


TOPICS = [("밸런스", "밸런스게임|vs"), ("먹방", "먹방")]


class TopicYT(FakeYT):
    def __init__(self, conn):
        super().__init__(conn)
        self.queries = []

    def search_ids(self, category_id, after, before, page_token=None, q=None):
        self.guard.spend("search")
        self.queries.append((category_id, q))
        if q == "밸런스게임|vs":
            return ["v1", "v3", "v4"], None  # v3 not Korean, v4 too old
        return [], None


def test_topic_searches_and_video_topics_stored(conn):
    yt = TopicYT(conn)
    collect.run(conn, yt, now=NOW, fetch_hook=None, topics=TOPICS)
    assert (None, "밸런스게임|vs") in yt.queries and (None, "먹방") in yt.queries
    rows = conn.execute("SELECT video_id, topic, snap_date FROM video_topics").fetchall()
    assert {tuple(r) for r in rows} == {("v1", "밸런스", "2026-12-10")}


def test_topic_detail_targets_and_keywords(conn):
    class TYT(MixedYT):
        def __init__(self, conn):
            super().__init__(conn, 0, 0)
            for i in range(30):  # high-view non-topic longs fill overall/category top 20
                self.items[f"h{i}"] = _item(f"h{i}", f"여행 영상 h{i}", 1, "ko",
                                            views=str(900000 + i * 1000))
            for i in range(15):  # topic-only longs, lower views
                self.items[f"t{i}"] = _item(f"t{i}", f"여행 영상 t{i}", 1, "ko",
                                            views=str(100000 + i * 1000))

        def search_ids(self, category_id, after, before, page_token=None, q=None):
            self.guard.spend("search")
            if q:
                return [i for i in self.items if i.startswith("t")], None
            return [i for i in self.items if i.startswith("h")], None

    yt = TYT(conn)
    collect.run(conn, yt, now=NOW, fetch_hook=None, topics=[("토픽", "x")])
    assert {f"t{i}" for i in range(5, 15)} <= set(yt.commented)
    assert not {f"t{i}" for i in range(5)} & set(yt.commented)
    assert conn.execute("SELECT COUNT(*) FROM daily_keywords WHERE category_id=?",
                        ("topic:토픽",)).fetchone()[0] > 0


def test_run_logs_topic_progress(conn, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="trend.collect"):
        collect.run(conn, TopicYT(conn), now=NOW, fetch_hook=None, topics=TOPICS)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "(주제: 밸런스)" in text


def test_run_stores_korean_recent_only(conn):
    collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=lambda v: "훅")
    ids = {r["video_id"] for r in conn.execute("SELECT video_id FROM videos")}
    assert ids == {"v1", "v2"}


def test_run_is_idempotent_same_day(conn):
    collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=lambda v: "훅")
    stats, kws = _count(conn, "video_stats"), _count(conn, "daily_keywords")
    collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=lambda v: "훅")
    assert kws > 0
    assert (_count(conn, "video_stats"), _count(conn, "daily_keywords")) == (stats, kws)


def test_run_never_exceeds_cap(conn):
    result = collect.run(conn, FakeYT(conn, unit_cap=5), now=NOW,
                         fetch_hook=lambda v: "훅")
    assert result["stopped_by_quota"] is True
    assert result["units_used"] <= 5
    assert _count(conn, "details") == 2  # analysis still saved


def test_run_hook_missing(conn):
    result = collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=None)
    rows = conn.execute("SELECT hook_text, keywords_json FROM details").fetchall()
    assert result["details"] == 2 and len(rows) == 2
    assert all(r["hook_text"] is None and r["keywords_json"] for r in rows)


def test_run_comment_pages_shrink(conn):
    full = FakeYT(conn)
    collect.run(conn, full, now=NOW, fetch_hook=None)
    assert full.comment_pages == [2, 2]

    conn2 = db.connect(":memory:")
    short = FakeYT(conn2, unit_cap=6)  # 4 used before comments, 2 left < 2 targets x 2
    collect.run(conn2, short, now=NOW, fetch_hook=None)
    assert short.comment_pages == [1, 1]


def test_rerun_with_exhausted_quota_keeps_earlier_details(conn):
    first = collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=lambda v: "훅")

    def snapshot():
        return ([tuple(r) for r in conn.execute("SELECT * FROM details ORDER BY video_id")],
                [tuple(r) for r in conn.execute("SELECT * FROM daily_keywords ORDER BY 1,2,3")])

    before = snapshot()
    again = collect.run(conn, FakeYT(conn, unit_cap=first["units_used"]), now=NOW,
                        fetch_hook=lambda v: "훅")
    assert again["stopped_by_quota"] is True
    assert before[1] and snapshot() == before


def test_earlier_chunks_survive_quota_stop(conn):
    class ManyYT(FakeYT):
        def search_ids(self, category_id, after, before, page_token=None, q=None):
            self.guard.spend("search")
            return [f"x{i}" for i in range(120)], None

        def videos(self, ids):
            self.guard.spend("videos")
            return [_item(i, f"여행 영상 {i}", 1, "ko") for i in ids]

    # categories 1 + popular 1 + two 50-id chunks = 4; third chunk is refused
    result = collect.run(conn, ManyYT(conn, unit_cap=4), now=NOW, fetch_hook=None)
    assert result["stopped_by_quota"] is True and result["stored"] == 100
    assert _count(conn, "videos") == 100


def test_network_error_on_comments_does_not_abort(conn):
    import requests

    class FlakyYT(FakeYT):
        def comments(self, video_id, pages=2):
            if video_id == "v1":
                raise requests.ConnectionError("down")
            return super().comments(video_id, pages=pages)

    collect.run(conn, FlakyYT(conn), now=NOW, fetch_hook=lambda v: "훅")
    saved = {r["video_id"] for r in conn.execute("SELECT video_id FROM details")}
    assert "v2" in saved
    assert _count(conn, "daily_keywords") > 0


def test_main_logs_crash_traceback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _flush_logs()  # basicConfig is a no-op when pytest's handlers are on the root logger
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    monkeypatch.setenv("TREND_DB", str(tmp_path / "t.db"))

    def boom(*a, **k):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(collect, "run", boom)
    with pytest.raises(RuntimeError):
        collect.main()
    _flush_logs()
    text = (tmp_path / "data" / "collect.log").read_text(encoding="utf-8")
    assert "Traceback" in text and "kaboom" in text


def test_main_logs_missing_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _flush_logs()
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    with pytest.raises(SystemExit):
        collect.main()
    _flush_logs()
    text = (tmp_path / "data" / "collect.log").read_text(encoding="utf-8")
    assert "YOUTUBE_API_KEY" in text


def _flush_logs():
    import logging

    for h in logging.getLogger().handlers[:]:
        h.flush()
        logging.getLogger().removeHandler(h)
        h.close()


class MixedYT(FakeYT):
    """n_short shorts + n_long long videos, all in category 22, distinct views."""

    def __init__(self, conn, n_short, n_long):
        super().__init__(conn)
        self.items = {}
        for kind, n, dur in (("s", n_short, "PT2M"), ("l", n_long, "PT10M")):
            for i in range(n):
                it = _item(f"{kind}{i}", f"여행 영상 {kind}{i}", 1, "ko",
                           views=str(100000 + i * 1000))
                it["contentDetails"]["duration"] = dur
                self.items[f"{kind}{i}"] = it
        self.commented = []

    def search_ids(self, category_id, after, before, page_token=None, q=None):
        self.guard.spend("search")
        return list(self.items), None

    def videos(self, ids):
        self.guard.spend("videos")
        return [self.items[i] for i in ids if i in self.items]

    def comments(self, video_id, pages=2):
        self.commented.append(video_id)
        return super().comments(video_id, pages=pages)


def test_targets_include_shorts_and_long(conn):
    yt = MixedYT(conn, 15, 15)
    collect.run(conn, yt, now=NOW, fetch_hook=None)
    assert {f"s{i}" for i in range(15)} | {f"l{i}" for i in range(15)} == set(yt.commented)


def test_targets_top20_each_in_all(conn):
    yt = MixedYT(conn, 25, 25)
    collect.run(conn, yt, now=NOW, fetch_hook=None)
    shorts = {v for v in yt.commented if v.startswith("s")}
    longs = {v for v in yt.commented if v.startswith("l")}
    assert shorts == {f"s{i}" for i in range(5, 25)}  # top 20 by views
    assert longs == {f"l{i}" for i in range(5, 25)}


def test_run_logs_progress(conn, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="trend.collect"):
        collect.run(conn, FakeYT(conn), now=NOW, fetch_hook=lambda v: "훅")
    text = "\n".join(r.getMessage() for r in caplog.records)
    for part in ("[1/7] 카테고리 1개", "[2/7] 검색 1/", "인기 목록", "[3/7] 영상 정보 청크 1/1",
                 "저장 2개 (한국어·7일 이내)", "[4/7] 채널 청크 1/1", "[5/7] 상세 분석 대상 2개",
                 "[6/7] 상세 분석 1/2", "v1", "자막 성공 2/2", "[7/7] 키워드 저장",
                 "사용량: units=", "/3000, 검색=", "/80"):
        assert part in text, part


def test_main_logs_to_file_and_console(tmp_path, monkeypatch, capsys):
    import logging

    monkeypatch.chdir(tmp_path)
    _flush_logs()
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    monkeypatch.setenv("TREND_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(collect, "run", lambda *a, **k: logging.getLogger(
        "trend.collect").info("hello-progress") or {})
    collect.main()
    _flush_logs()
    assert "hello-progress" in (tmp_path / "data" / "collect.log").read_text(encoding="utf-8")
    assert "hello-progress" in capsys.readouterr().out


def test_per_category_top10_each_even_outside_overall_top20(conn):
    class TwoCatYT(MixedYT):
        def __init__(self, conn):
            super().__init__(conn, 0, 0)
            for cat, base, n_s, n_l in (("A", 200000, 25, 25), ("B", 100000, 15, 15)):
                for kind, n, dur in (("s", n_s, "PT2M"), ("l", n_l, "PT10M")):
                    for i in range(n):
                        it = _item(f"{cat}{kind}{i}", f"여행 영상 {cat}{kind}{i}", 1, "ko",
                                   views=str(base + i * 1000))
                        it["snippet"]["categoryId"] = cat
                        it["contentDetails"]["duration"] = dur
                        self.items[f"{cat}{kind}{i}"] = it

        def categories(self):
            self.guard.spend("videoCategories")
            return [("A", "가"), ("B", "나")]

    yt = TwoCatYT(conn)
    collect.run(conn, yt, now=NOW, fetch_hook=None)
    b = {v for v in yt.commented if v.startswith("B")}
    assert b == {f"B{k}{i}" for k in "sl" for i in range(5, 15)}


def _hook_run(conn, yt, hook, sleeps):
    return collect.run(conn, yt, now=NOW, fetch_hook=hook, sleep=sleeps.append)


def test_hooks_limited_to_40_overall_candidates(conn):
    yt = MixedYT(conn, 25, 25)
    calls, sleeps = [], []
    _hook_run(conn, yt, lambda v: calls.append(v) or "훅", sleeps)
    overall = {f"s{i}" for i in range(5, 25)} | {f"l{i}" for i in range(5, 25)}
    assert len(calls) == 40 and set(calls) == overall


def test_hooks_only_for_overall_group_not_category_extras(conn):
    class TwoCatYT(MixedYT):
        def __init__(self, conn):
            super().__init__(conn, 25, 25)
            for i in range(15):
                it = _item(f"B{i}", f"여행 영상 B{i}", 1, "ko", views="1000")
                it["snippet"]["categoryId"] = "B"
                self.items[f"B{i}"] = it

        def categories(self):
            self.guard.spend("videoCategories")
            return [("22", "인물"), ("B", "나")]

    calls = []
    _hook_run(conn, TwoCatYT(conn), lambda v: calls.append(v) or "훅", [])
    assert calls and not any(v.startswith("B") for v in calls)


def test_sleep_between_transcript_requests(conn):
    calls, sleeps = [], []
    _hook_run(conn, MixedYT(conn, 25, 25), lambda v: calls.append(v) or "훅", sleeps)
    assert sleeps == [2.0] * (len(calls) - 1)


def test_block_stops_transcripts_but_not_details(conn):
    from trend.transcript import TranscriptBlocked

    calls = []

    def hook(v):
        calls.append(v)
        if len(calls) == 3:
            raise TranscriptBlocked()
        return "훅"

    yt = MixedYT(conn, 15, 15)
    result = _hook_run(conn, yt, hook, [])
    assert len(calls) == 3
    assert _count(conn, "details") == 30 and len(yt.commented) == 30
    assert result["stopped_by_quota"] is False


def test_unattempted_video_keeps_stored_hook(conn):
    yt = MixedYT(conn, 15, 15)
    collect.run(conn, yt, now=NOW, fetch_hook=lambda v: "저장된훅", sleep=lambda s: None)
    collect.run(conn, MixedYT(conn, 15, 15), now=NOW, fetch_hook=None, sleep=lambda s: None)
    rows = conn.execute("SELECT hook_text FROM details").fetchall()
    assert len(rows) == 30 and all(r["hook_text"] == "저장된훅" for r in rows)
    # blocked mid-run: later targets keep stored hook too
    from trend.transcript import TranscriptBlocked

    def hook(v):
        raise TranscriptBlocked()

    collect.run(conn, MixedYT(conn, 15, 15), now=NOW, fetch_hook=hook, sleep=lambda s: None)
    rows = conn.execute("SELECT hook_text FROM details").fetchall()
    assert all(r["hook_text"] == "저장된훅" for r in rows)


def test_video_dict_was_live_signals():
    plain = _item("p", "여행 영상", 1, "ko")
    assert collect._video_dict(plain)["was_live"] == 0
    replay = _item("r", "여행 다시보기", 1, "ko")
    replay["liveStreamingDetails"] = {"actualStartTime": "2026-12-09T00:00:00Z"}
    assert collect._video_dict(replay)["was_live"] == 1
    for state in ("live", "upcoming"):
        it = _item("u", "여행 생방송", 1, "ko")
        it["snippet"]["liveBroadcastContent"] = state
        assert collect._video_dict(it)["was_live"] == 1
    none = _item("n", "여행 영상", 1, "ko")
    none["snippet"]["liveBroadcastContent"] = "none"
    assert collect._video_dict(none)["was_live"] == 0


def test_targets_skip_live_video(conn):
    yt = MixedYT(conn, 0, 5)
    yt.items["l4"]["liveStreamingDetails"] = {}
    collect.run(conn, yt, now=NOW, fetch_hook=None)
    assert set(yt.commented) == {f"l{i}" for i in range(4)}
