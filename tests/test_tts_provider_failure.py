"""#1748 scenario N: a failing speech provider gives a clean 503, not a 500."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tts
from routes import story as story_routes


def _client():
    app = FastAPI()
    app.include_router(story_routes.router)
    return TestClient(app, raise_server_exceptions=False)


def test_tts_file_provider_failure_is_503(monkeypatch):
    async def boom(text, lang="zh"):
        raise OSError("Cannot connect to host speech provider")
    monkeypatch.setattr(tts, "get_cached_path", boom)
    r = _client().get("/api/tts-file", params={"text": "你好", "lang": "zh"})
    assert r.status_code == 503
    assert "unavailable" in r.json()["detail"]


def test_tts_file_offline_miss_stays_404(monkeypatch):
    async def miss(text, lang="zh"):
        raise tts.NotCachedOffline()
    monkeypatch.setattr(tts, "get_cached_path", miss)
    assert _client().get("/api/tts-file", params={"text": "你好"}).status_code == 404
