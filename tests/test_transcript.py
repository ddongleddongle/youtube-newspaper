from types import SimpleNamespace

from trend import transcript


def snip(text, start):
    return SimpleNamespace(text=text, start=start)


def test_hook_first_30s():
    snippets = [snip("a", 0), snip("b", 10), snip("c", 29), snip("d", 31)]
    assert transcript.hook_text("vid", fetch=lambda vid: snippets) == "a b c"


def test_hook_error_returns_none():
    def boom(vid):
        raise RuntimeError("blocked")

    assert transcript.hook_text("vid", fetch=boom) is None


def test_hook_empty_returns_none():
    assert transcript.hook_text("vid", fetch=lambda vid: []) is None
    assert transcript.hook_text("vid", fetch=lambda vid: [snip("x", 31)]) is None


def test_default_fetch_uses_http_client_with_timeout(monkeypatch):
    import sys
    import types

    captured = {}

    class FakeApi:
        def __init__(self, http_client=None):
            captured["client"] = http_client

        def fetch(self, vid, languages):
            return []

    monkeypatch.setitem(sys.modules, "youtube_transcript_api",
                        types.SimpleNamespace(YouTubeTranscriptApi=FakeApi))
    transcript._default_fetch("vid")
    seen = {}
    import requests

    monkeypatch.setattr(requests.Session, "request",
                        lambda self, method, url, **kw: seen.update(kw))
    captured["client"].get("http://example.invalid")
    assert seen["timeout"] == 20


def test_hook_failure_is_logged(caplog):
    import logging

    def boom(vid):
        raise ValueError("boom")

    with caplog.at_level(logging.WARNING, logger="trend.transcript"):
        assert transcript.hook_text("abc123", fetch=boom) is None
    assert any("ValueError" in r.getMessage() and "abc123" in r.getMessage()
               and r.levelno == logging.WARNING for r in caplog.records)


def test_ip_block_raises_transcript_blocked(caplog):
    import logging

    import pytest

    class IpBlocked(Exception):
        pass

    def boom(vid):
        raise IpBlocked("blocked")

    with caplog.at_level(logging.WARNING, logger="trend.transcript"):
        with pytest.raises(transcript.TranscriptBlocked):
            transcript.hook_text("abc123", fetch=boom)
    assert any("자막 차단 감지 abc123: IpBlocked" in r.getMessage() for r in caplog.records)


def test_request_blocked_raises_transcript_blocked():
    import pytest

    class RequestBlocked(Exception):
        pass

    def boom(vid):
        raise RequestBlocked("blocked")

    with pytest.raises(transcript.TranscriptBlocked):
        transcript.hook_text("vid", fetch=boom)
