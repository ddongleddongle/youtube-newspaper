def _default_fetch(video_id):
    from youtube_transcript_api import YouTubeTranscriptApi

    return YouTubeTranscriptApi().fetch(video_id, languages=["ko"])


def hook_text(video_id, seconds=30, fetch=None):
    """Return the transcript text spoken in the first `seconds`, or None."""
    try:
        snippets = (fetch or _default_fetch)(video_id)
        text = " ".join(s.text for s in snippets if s.start < seconds).strip()
    except Exception:
        return None
    return text or None
