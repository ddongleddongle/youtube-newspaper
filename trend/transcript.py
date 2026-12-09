TIMEOUT = 20


def _session():
    import requests

    class TimeoutSession(requests.Session):
        def request(self, *args, **kwargs):
            kwargs.setdefault("timeout", TIMEOUT)
            return super().request(*args, **kwargs)

    return TimeoutSession()


def _default_fetch(video_id):
    from youtube_transcript_api import YouTubeTranscriptApi

    return YouTubeTranscriptApi(http_client=_session()).fetch(video_id, languages=["ko"])


def hook_text(video_id, seconds=30, fetch=None):
    """Return the transcript text spoken in the first `seconds`, or None."""
    try:
        snippets = (fetch or _default_fetch)(video_id)
        text = " ".join(s.text for s in snippets if s.start < seconds).strip()
    except Exception:
        return None
    return text or None
