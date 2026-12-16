import os

WF = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "daily.yml")


def _text():
    with open(WF, encoding="utf-8") as f:
        return f.read()


def test_workflow_triggers_and_permissions():
    t = _text()
    assert 'cron: "0 15 * * *"' in t
    assert "workflow_dispatch" in t
    for perm in ("contents: write", "pages: write", "id-token: write"):
        assert perm in t
    assert "group: daily" in t and "cancel-in-progress: false" in t
    assert "timeout-minutes: 60" in t


def test_workflow_steps():
    t = _text()
    assert "secrets.YOUTUBE_API_KEY" in t
    assert "TREND_DB: data/trend.db" in t
    assert "python -m trend.collect" in t
    assert "python -m trend.export --db data/trend.db --out state/archive" in t
    assert "push -f origin HEAD:data" in t
    assert "actions/upload-pages-artifact@v3" in t
    assert "actions/deploy-pages@v4" in t
    assert "needs: collect" in t and "name: github-pages" in t
    assert "git worktree add state origin/data" in t


def test_workflow_has_no_hook_or_streamlit():
    t = _text().lower()
    assert "streamlit" not in t and "transcript" not in t
