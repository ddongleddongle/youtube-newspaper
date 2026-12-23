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


def test_state_restore_and_save_are_safe():
    t = _text()
    assert "git ls-remote --exit-code --heads origin data" in t
    assert '"$rc" -eq 2' in t and "exit 1" in t
    assert ("gunzip -c state/trend.db.gz > data/trend.db.tmp "
            "&& mv data/trend.db.tmp data/trend.db") in t
    assert "gzip -9" in t and "trend.db.gz" in t
    save = t[t.index("Save state to the data branch"):]
    assert "!cancelled() && hashFiles('data/trend.db') != '' }}" in save.split("run:")[0]
    # pages build only on success (no `if:` override)
    assert "if:" not in save[save.index("Build Pages"):save.index("upload-pages-artifact")]


def test_push_redeploys_without_collecting_and_reexports_all_dates():
    text = _text()
    assert 'paths: ["site/**", "trend/export.py", "trend/analyze.py", "trend/db.py"]' in text
    assert text.count("if: github.event_name != 'push'\n") == 1  # collect only
    export = text[text.index("Export newspaper JSON"):text.index("Save state")]
    assert "${{ github.event_name == 'push' && '--all' || '' }}" in export
    # no data branch yet on a push: do not create (and save) an empty DB
    assert "if: github.event_name != 'push' || hashFiles('data/trend.db') != ''" in export
    save = text[text.index("Save state to the data branch"):].split("run:")[0]
    assert "github.event_name" not in save
