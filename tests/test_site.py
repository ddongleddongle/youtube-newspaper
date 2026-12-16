import http.server
import json
import os
import re
import threading
from functools import partial

import pytest

SITE = os.path.join(os.path.dirname(__file__), "..", "site")


def _html():
    with open(os.path.join(SITE, "index.html"), encoding="utf-8") as f:
        return f.read()


def test_static_markup():
    html = _html()
    assert "<title>유튜브 신문</title>" in html
    assert "시안" not in html
    assert '<meta name="description"' in html
    assert re.search(r'<link rel="icon" href="data:image/svg\+xml,', html)
    assert 'src="https://i.ytimg.com/vi/${esc(v.id)}/mqdefault.jpg"' in html
    assert 'loading="lazy"' in html
    assert "fetch('data/dates.json')" in html and "fetch('data/'+date+'.json')" in html
    assert "localStorage.getItem('t30')" in html


def _video(i, **kw):
    v = {"id": f"vid{i}", "t": f"제목 {i}", "ch": "채널", "s": 5000, "v": 100000 + i,
         "l": 10, "c": 5, "p": "2026-12-09T12:00:00Z", "d": 600, "lv": 0, "cat": "인물",
         "tp": [], "k": [["여행", 3]], "tc": [{"text": "댓글", "likes": 2}],
         "dv": {"count": 1, "examples": ["갈림"]}, "f": None}
    v.update(kw)
    return v


def test_page_renders_rows_without_errors(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)
    (root / "index.html").write_text(_html(), encoding="utf-8")
    snap = {"snap": "2026-12-10", "total": 3, "videos": [_video(1), _video(2), _video(3, lv=1)],
            "keywords": {"전체": [["여행", 3]]}, "topics": ["토론"]}
    (root / "data" / "2026-12-10.json").write_text(json.dumps(snap), encoding="utf-8")
    (root / "data" / "dates.json").write_text(json.dumps(["2026-12-10"]))

    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    errors = []
    try:
        with sync_api.sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as e:  # browser binary missing
                pytest.skip(f"no chromium: {e}")
            page = browser.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            # keep the test offline: block external fonts/thumbnails
            page.route(re.compile(r"^https://(?!127)"), lambda r: r.abort())
            page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
            page.wait_for_selector(".row")
            assert page.locator(".row").count() == 2  # live hidden by default
            assert page.locator(".row img[src^='https://i.ytimg.com/vi/vid']").count() == 2
            page.click("#live")
            assert page.locator(".row").count() == 3
            browser.close()
    finally:
        server.shutdown()
    assert errors == []
