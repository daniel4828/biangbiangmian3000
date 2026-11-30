"""#1664: GET /api/story/{deck_id}/{category}/count reports a running generation."""

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import main
from routes import story as story_routes

client = TestClient(main.app)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    # Patch database.core.DB_PATH (not database.DB_PATH), see tests/conftest.py
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    return tmp_path / "test.db"


def _deck_id():
    return next(d["id"] for d in database.get_all_decks() if d["name"] == "All")


def test_generating_false_normally(tmp_db):
    deck_id = _deck_id()
    r = client.get(f"/api/story/{deck_id}/listening/count")
    assert r.status_code == 200
    body = r.json()
    assert body["generating"] is False
    assert "count" in body and "has_story" in body and "estimated_tokens" in body


def test_generating_true_when_key_running(tmp_db, monkeypatch):
    deck_id = _deck_id()
    lang = database.get_deck_lang(deck_id)
    key = f"{deck_id}/listening/{lang}"
    monkeypatch.setattr(story_routes, "_generating", {key})
    r = client.get(f"/api/story/{deck_id}/listening/count")
    assert r.status_code == 200
    assert r.json()["generating"] is True
