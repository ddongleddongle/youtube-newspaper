import json
import os

import pytest

from trend import db, export

VIDEO_KEYS = {"id", "t", "ch", "s", "v", "l", "c", "p", "d", "lv", "cat", "tp", "k", "tc",
              "dv", "f", "g"}


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "t.db"))


def _add(conn, vid, snap="2026-12-10", dur=600, was_live=0, topic=None, detail=False,
         views=50000, channel="c1", published="2026-12-09T00:00:00Z"):
    db.upsert_video(conn, dict(
        video_id=vid, channel_id=channel, title=f"영상 {vid}", description="d", tags_json="[]",
        category_id="22", published_at=published, duration_sec=dur,
        audio_lang="ko", thumbnail_url=None, was_live=was_live))
    db.upsert_stats(conn, vid, snap, views, 10, 2)
    if topic:
        db.add_video_topic(conn, vid, topic, snap)
    if detail:
        db.save_detail(conn, vid, snap, [["여행", 3]],
                       [{"text": f"c{i}", "likes": i} for i in range(10)],
                       {"count": 1, "examples": ["x"]}, None, {"is_short": False})


@pytest.fixture
def seeded(conn):
    db.upsert_category(conn, "22", "인물")
    db.upsert_channel(conn, "c1", "채널", 5000)
    _add(conn, "a", topic="밸런스", detail=True)
    _add(conn, "b", dur=0)                 # duration 0 -> live
    _add(conn, "c", was_live=1)
    _add(conn, "d", dur=60)                # short
    _add(conn, "low", views=500)           # under min_views
    db.replace_daily_keywords(conn, "2026-12-10", "all", [("여행", 4)])
    db.replace_daily_keywords(conn, "2026-12-10", "22", [("맛집", 2)])
    db.replace_daily_keywords(conn, "2026-12-10", "topic:밸런스", [("vs", 3)])
    return conn


def test_snapshot_shape(seeded):
    snap = export.export_snapshot(seeded, "2026-12-10", ["밸런스", "토론"])
    assert set(snap) == {"snap", "total", "videos", "keywords", "topics"}
    assert snap["snap"] == "2026-12-10" and snap["total"] == 5
    assert snap["topics"] == ["밸런스", "토론"]
    assert {v["id"] for v in snap["videos"]} == {"a", "b", "c", "d"}  # "low" filtered
    assert all(set(v) == VIDEO_KEYS for v in snap["videos"])
    a = next(v for v in snap["videos"] if v["id"] == "a")
    assert (a["t"], a["ch"], a["s"], a["v"], a["l"], a["c"]) == ("영상 a", "채널", 5000, 50000, 10, 2)
    assert a["cat"] == "인물" and a["tp"] == ["밸런스"] and a["k"] == [["여행", 3]]
    assert len(a["tc"]) == 10 and a["dv"]["count"] == 1 and a["f"] == {"is_short": False}
    assert snap["keywords"] == {"전체": [["여행", 4]], "인물": [["맛집", 2]],
                                "#밸런스": [["vs", 3]]}
    json.dumps(snap, ensure_ascii=False)


def test_live_flag(seeded):
    lv = {v["id"]: v["lv"] for v in export.export_snapshot(seeded, "2026-12-10", [])["videos"]}
    assert lv == {"a": 0, "b": 1, "c": 1, "d": 0}


def test_missing_detail_fields_are_null(seeded):
    d = next(v for v in export.export_snapshot(seeded, "2026-12-10", [])["videos"]
             if v["id"] == "d")
    assert d["k"] is None and d["dv"] is None and d["f"] is None and d["tc"] is None


def test_write_archive_default_latest_and_dates(seeded, tmp_path):
    _add(seeded, "old", snap="2026-12-09")
    out = str(tmp_path / "arc")
    os.makedirs(out)
    open(os.path.join(out, "2026-12-01.json"), "w").write("OLD")
    paths = export.write_archive(seeded, out, [])
    assert paths == [os.path.join(out, "2026-12-10.json")]
    assert open(os.path.join(out, "2026-12-01.json")).read() == "OLD"  # untouched
    assert not os.path.exists(os.path.join(out, "2026-12-09.json"))
    assert json.load(open(os.path.join(out, "dates.json"))) == ["2026-12-01", "2026-12-10"]
    assert json.load(open(paths[0], encoding="utf-8"))["snap"] == "2026-12-10"


def test_write_archive_explicit_dates(seeded, tmp_path):
    _add(seeded, "old", snap="2026-12-09")
    out = str(tmp_path / "arc")
    paths = export.write_archive(seeded, out, [], dates=["2026-12-09", "2026-12-10"])
    assert len(paths) == 2
    assert json.load(open(os.path.join(out, "dates.json"))) == ["2026-12-09", "2026-12-10"]


def test_cli_all_writes_every_snap(seeded, tmp_path, monkeypatch):
    _add(seeded, "old", snap="2026-12-09")
    seeded.commit()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "topics.txt").write_text("밸런스: 밸런스게임\n", encoding="utf-8")
    out = tmp_path / "arc"
    export.main(["--db", str(tmp_path / "t.db"), "--out", str(out), "--all"])
    assert json.loads((out / "dates.json").read_text()) == ["2026-12-09", "2026-12-10"]
    assert json.loads((out / "2026-12-10.json").read_text(encoding="utf-8"))["topics"] == ["밸런스"]
    export.main(["--db", str(tmp_path / "t.db"), "--out", str(tmp_path / "arc2")])
    assert json.loads((tmp_path / "arc2" / "dates.json").read_text()) == ["2026-12-10"]


def _g(conn, snap="2026-12-10"):
    return {v["id"]: v["g"] for v in export.export_snapshot(conn, snap, [])["videos"]}


def test_growth_tracked_video_per_day_and_floor(conn):
    _add(conn, "up", snap="2026-12-07", views=20000)
    _add(conn, "up", views=50000)                      # +30000 over 3 days
    _add(conn, "down", snap="2026-12-09", views=60000)
    _add(conn, "down", views=50000)
    assert _g(conn) == {"up": 10000, "down": 0}


def test_growth_new_video_and_untracked_old_video(conn):
    _add(conn, "seed", snap="2026-12-07", views=20000)  # previous snapshot of the DB
    # KST 2026-12-10 00:00 == 2026-12-09T15:00Z
    _add(conn, "new", published="2026-12-07T15:00:00Z", views=50000)    # 2 days old
    _add(conn, "fresh", published="2026-12-09T03:00:00Z", views=40000)  # under 1 day
    _add(conn, "old", published="2026-12-06T00:00:00Z", views=90000)    # before 12-07
    assert _g(conn) == {"new": 25000, "fresh": 40000, "old": None}


def test_growth_first_ever_snapshot(conn):
    _add(conn, "a", published="2026-12-05T15:00:00Z", views=50000)      # 4 days old
    assert _g(conn) == {"a": 12500}


def test_issue_lists_are_exported(conn):
    db.upsert_channel(conn, "c1", "채널", 5000)
    db.upsert_channel(conn, "big", "대형", 2_000_000)
    db.upsert_channel(conn, "huge", "초대형", 100_000_000)
    for i in range(60):  # higher views and ratio than the big channel video
        _add(conn, f"n{i}", snap="2026-12-09", views=100000 + i)
        _add(conn, f"n{i}", views=200000 + i)
    _add(conn, "big", snap="2026-12-09", channel="big", views=19000)
    _add(conn, "big", channel="big", views=20000)      # tiny ratio, tiny growth
    _add(conn, "rise", snap="2026-12-09", channel="huge", views=1000)
    _add(conn, "rise", channel="huge", views=190000)   # low views, biggest growth
    _add(conn, "none", snap="2026-12-09", channel="huge", views=19000)
    _add(conn, "none", channel="huge", views=20000)
    ids = set(_g(conn))
    assert {"big", "rise", "none"} <= ids              # big channels
    db.upsert_channel(conn, "huge", "초대형", 900_000)
    db.upsert_channel(conn, "big", "대형", 900_000)
    ids = set(_g(conn))
    assert "rise" in ids                               # by growth alone
    assert not {"big", "none"} & ids


def test_failed_write_keeps_previous_files(seeded, tmp_path, monkeypatch):
    out = tmp_path / "arc"
    export.write_archive(seeded, str(out), [])
    before = {p.name: p.read_bytes() for p in out.iterdir()}

    def broken(data, f, **kw):
        f.write("{")
        raise OSError("disk full")

    monkeypatch.setattr(export.json, "dump", broken)
    with pytest.raises(OSError):
        export.write_archive(seeded, str(out), [])
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before  # no .tmp either
