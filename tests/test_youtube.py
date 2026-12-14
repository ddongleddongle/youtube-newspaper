from datetime import datetime, timezone

import pytest

from trend import db
from trend.quota import QuotaExceeded, QuotaGuard
from trend.youtube import YouTube, YouTubeError


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


def make(tmp_path, session, **kw):
    guard = QuotaGuard(db.connect(tmp_path / "t.db"), **kw)
    return YouTube("KEY", guard, session=session), guard


def test_every_call_spends_first(tmp_path):
    s = FakeSession(FakeResp(body={"items": []}))
    yt, _ = make(tmp_path, s, unit_cap=0)
    with pytest.raises(QuotaExceeded):
        yt.videos(["a"])
    assert s.calls == []


def test_videos_batches_50(tmp_path):
    s = FakeSession(FakeResp(body={"items": [{"id": "x"}]}))
    yt, guard = make(tmp_path, s)
    out = yt.videos([str(i) for i in range(120)])
    assert len(s.calls) == 3
    assert guard.units_used() == 3
    assert out == [{"id": "x"}] * 3
    assert s.calls[0][1]["part"] == "snippet,statistics,contentDetails,liveStreamingDetails"
    assert s.calls[0][2] == 20


def test_channels_hidden_subscribers(tmp_path):
    body = {"items": [
        {"id": "c1", "snippet": {"title": "A"}, "statistics": {"hiddenSubscriberCount": True}},
        {"id": "c2", "snippet": {"title": "B"}, "statistics": {"subscriberCount": "1234"}},
    ]}
    yt, _ = make(tmp_path, FakeSession(FakeResp(body=body)))
    out = yt.channels(["c1", "c2"])
    assert out["c1"] == {"title": "A", "subscribers": None}
    assert out["c2"] == {"title": "B", "subscribers": 1234}


def test_comments_disabled_returns_empty(tmp_path):
    err = {"error": {"errors": [{"reason": "commentsDisabled"}]}}
    yt, guard = make(tmp_path, FakeSession(FakeResp(403, err)))
    assert yt.comments("v") == []
    assert guard.units_used() == 1


def test_comments_parsed(tmp_path):
    body = {"items": [{"snippet": {"topLevelComment": {"snippet": {
        "textDisplay": "hi", "likeCount": 5}}}}]}
    yt, _ = make(tmp_path, FakeSession(FakeResp(body=body)))
    assert yt.comments("v", pages=1) == [{"text": "hi", "likes": 5}]


def test_other_http_error_raises(tmp_path):
    err = {"error": {"errors": [{"reason": "quotaExceeded"}]}}
    yt, _ = make(tmp_path, FakeSession(FakeResp(403, err)))
    with pytest.raises(YouTubeError) as e:
        yt.videos(["a"])
    assert e.value.status == 403 and e.value.reason == "quotaExceeded"


def test_most_popular_error_returns_empty(tmp_path):
    yt, _ = make(tmp_path, FakeSession(FakeResp(404, {"error": {"errors": [{"reason": "x"}]}})))
    assert yt.most_popular_ids() == []


def test_search_params(tmp_path):
    s = FakeSession(FakeResp(body={"items": [{"id": {"videoId": "v1"}}], "nextPageToken": "n"}))
    yt, guard = make(tmp_path, s)
    a = datetime(2026, 12, 1, tzinfo=timezone.utc)
    b = datetime(2026, 12, 8, tzinfo=timezone.utc)
    ids, tok = yt.search_ids(None, a, b)
    p = s.calls[0][1]
    assert (ids, tok) == (["v1"], "n")
    assert p["regionCode"] == "KR" and p["order"] == "viewCount"
    assert p["publishedAfter"].endswith("Z") and p["publishedBefore"].endswith("Z")
    assert "videoCategoryId" not in p
    assert guard.searches_used() == 1
    yt.search_ids("10", a, b)
    assert s.calls[1][1]["videoCategoryId"] == "10"
    assert "q" not in p and "q" not in s.calls[1][1]
    yt.search_ids(None, a, b, q="밸런스게임|vs")
    assert s.calls[2][1]["q"] == "밸런스게임|vs"


def test_categories_assignable_only(tmp_path):
    body = {"items": [
        {"id": "1", "snippet": {"title": "영화", "assignable": True}},
        {"id": "2", "snippet": {"title": "X", "assignable": False}},
    ]}
    yt, _ = make(tmp_path, FakeSession(FakeResp(body=body)))
    assert yt.categories() == [("1", "영화")]
