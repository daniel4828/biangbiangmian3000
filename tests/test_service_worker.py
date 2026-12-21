"""Service worker + local caches (#1826)."""
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)
STATIC = Path(__file__).resolve().parent.parent / "static"


def test_sw_is_served_without_caching():
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"
    assert "bbm-audio-v1" in r.text
    assert "/api/tts-file" in r.text


def test_sw_only_caches_clean_responses():
    src = (STATIC / "sw.js").read_text(encoding="utf-8")
    assert "redirected" in src
    assert "res.ok" in src and "status === 200" in src


def test_local_cache_loaded_before_browse():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "/static/js/local-cache.js" in html
    assert html.index("/static/js/local-cache.js") < html.index("/static/js/browse.js")


def test_account_wipe_clears_indexeddb():
    assert "localCacheClear" in (STATIC / "js" / "account.js").read_text(encoding="utf-8")


def test_boot_registers_service_worker():
    assert "register('/sw.js')" in (STATIC / "js" / "boot.js").read_text(encoding="utf-8")
