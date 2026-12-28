"""Content-hash cache busting for /static (#1764) and the charts living on the
Progress page instead of the home page."""
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import main
import static_assets

client = TestClient(main.app)
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


def test_index_has_content_hashed_urls():
    r = client.get("/")
    assert r.status_code == 200
    m = re.search(r'/static/js/home\.js\?v=([0-9a-f]{10})"', r.text)
    assert m
    assert m.group(1) == static_assets.asset_hash("js/home.js")
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["etag"]


def test_index_conditional_get_returns_304():
    first = client.get("/")
    second = client.get("/", headers={"If-None-Match": first.headers["etag"]})
    assert second.status_code == 304


def test_index_has_stable_app_version_meta():
    pattern = r'<meta name="app-version" content="([0-9a-f]{16})"></head>'
    first = re.search(pattern, client.get("/").text)
    second = re.search(pattern, client.get("/").text)
    assert first and second
    assert first.group(1) == second.group(1)


def test_app_ready_header_on_200_and_304():
    first = client.get("/")
    assert first.headers["x-app-ready"] == "1"
    second = client.get("/", headers={"If-None-Match": first.headers["etag"]})
    assert second.status_code == 304
    assert second.headers["x-app-ready"] == "1"


def test_app_not_ready_when_page_differs_from_boot(monkeypatch):
    monkeypatch.setitem(static_assets._BOOT_ETAGS, "index.html", '"old"')
    assert client.get("/").headers["x-app-ready"] == "0"


def test_hashed_static_is_immutable():
    h = static_assets.asset_hash("js/home.js")
    r = client.get(f"/static/js/home.js?v={h}")
    assert r.status_code == 200
    cc = r.headers["cache-control"]
    assert "immutable" in cc and "max-age=31536000" in cc


def test_unhashed_or_wrong_hash_keeps_short_cache():
    for url in ("/static/js/home.js?v=wrong", "/static/js/home.js"):
        r = client.get(url)
        assert "max-age=60" in r.headers["cache-control"], url
        assert "immutable" not in r.headers["cache-control"], url


def test_asset_hash_rejects_path_escape():
    assert static_assets.asset_hash("../main.py") is None
    assert static_assets.asset_hash("js/does-not-exist.js") is None


def test_api_is_still_no_store(tmp_db):
    r = client.get("/api/decks")
    assert r.headers["cache-control"] == "no-store"


def test_home_no_longer_renders_charts_and_progress_page_does():
    home = (STATIC / "js" / "home.js").read_text(encoding="utf-8")
    start = home.index("function renderDecks")
    end = home.index("// ── Home: All + one deck per language")
    assert "home-calendar" not in home[start:end]
    assert "initHomeCalendar" not in home[start:end]

    html = (STATIC / "index.html").read_text(encoding="utf-8")
    block = html[html.index('<div id="view-stats">'):]
    assert 'id="home-calendar"' in block
    assert 'id="home-evolution"' in block
