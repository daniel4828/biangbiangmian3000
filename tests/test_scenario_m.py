"""Scenario M, offline synchronisation for members (#1748, T51).

What "offline" means per account:
- Members (Clara): the browser loses the connection while rating. It retries
  the same rating with the same op_id when it is back. Exactly one review must
  land, in Clara's database only. Op ids are per account: Alice using the same
  op_id string must not get Clara's stored answer.
- The owner: the laptop sync (scripts/offline_sync_server.py over SSH) merges
  into the owner's database file only; its HTTP routes are owner-only
  (test_route_authorization.test_sync_routes_are_owner_only).
"""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import account_context
import database.core as db_core
import web_auth
from database import accounts
from test_auth_routes import (  # noqa: F401
    ORIGIN, PW, PW2, accept, alice, invite_link, logged_in, new_client, world,
)
from test_route_authorization import cookie_client

CARD = 500


def _seed_due_card(ctx):
    with account_context.use(ctx):
        conn = db_core.get_db()
        try:
            preset = conn.execute("SELECT MIN(id) FROM deck_presets").fetchone()[0]
            conn.execute("INSERT INTO decks (id, name, preset_id) VALUES (500, 'MDeck', ?)", (preset,))
            conn.execute("INSERT INTO entries (id, word_zh) VALUES (500, '离线')")
            conn.execute("INSERT INTO cards (id, word_id, deck_id, category, state, due, interval, "
                         "stability, difficulty, last_review) VALUES "
                         "(?, 500, 500, 'reading', 'review', '2000-01-01', 3, 3.0, 5.0, '1999-12-29')",
                         (CARD,))
            conn.commit()
        finally:
            conn.close()


def _reviews(ctx):
    with account_context.use(ctx):
        conn = db_core.get_db()
        try:
            return conn.execute("SELECT COUNT(*) FROM review_log WHERE card_id=?", (CARD,)).fetchone()[0]
        finally:
            conn.close()


def _rate(client, op_id):
    return client.post("/api/review", headers=ORIGIN, params={
        "card_id": CARD, "rating": 3, "op_id": op_id, "client_session": "phone"})


def test_retry_after_lost_connection_is_one_review_in_the_right_account(world, alice):
    c, r = accept(invite_link(alice), username="clara", display_name="Clara")
    assert r.status_code == 303, r.text
    clara = cookie_client(c)
    alice_c = cookie_client(alice)
    alice_ctx = web_auth.to_context_account(world)
    clara_ctx = web_auth.to_context_account(accounts.get_account_by_key("clara"))
    _seed_due_card(alice_ctx)
    _seed_due_card(clara_ctx)

    first = _rate(clara, "op-offline-1")      # the answer never reached the phone
    assert first.status_code == 200, first.text
    again = _rate(clara, "op-offline-1")      # reconnect: the outbox sends it again
    assert again.status_code == 200, again.text
    assert again.json().get("replayed") is True
    assert _reviews(clara_ctx) == 1
    assert _reviews(alice_ctx) == 0           # nothing reached Alice

    # the same op_id string in another account is a new, independent review
    mine = _rate(alice_c, "op-offline-1")
    assert mine.status_code == 200, mine.text
    assert not mine.json().get("replayed")
    assert _reviews(alice_ctx) == 1
    assert _reviews(clara_ctx) == 1
