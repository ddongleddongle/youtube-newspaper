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
