"""GET /api/review/peek (#1940): the answer of a "Good" rating, computed in a
rolled back transaction on a copy of the queues.

Isolation and helpers: the `env` fixture of test_review_operations (tmp DB,
fuzz switched off, no AI, no network).
"""
import database
import routes.utils
from routes.queue_manager import QueueManager

from test_review_operations import env  # noqa: F401  (fixture)

TABLES = ("cards", "review_log", "review_operations", "conj_review_log", "conj_patterns")


def _queues() -> dict:
    """Plain copy of the live in-memory queues."""
    return {
        key: (list(q.main), [dict(e) for e in q.intraday],
              [dict(e) for e in q.requeued], set(q.new_ids), q.built_date)
        for key, q in routes.utils.queue_mgr._managers.get()._queues.items()
    }


def _peek(env, cid, rating=3, **params):
    return env.client.get("/api/review/peek",
                          params={"card_id": cid, "rating": rating, **params})


def _served_mixed(env) -> dict:
    return env.client.get(f"/api/today-mixed/{env.root}").json()["card"]


def test_peek_changes_neither_the_database_nor_the_queues(env):
    cid = env.review_card("链", "reading", next_note="keep")
    env.add_card("链", "listening", "new", word_id=env.word_id(cid))  # sibling
    env.add_card("另", "reading", "new")
    env.add_card("三", "creating", "new")
    _served_mixed(env)
    env.served("reading")
    state = env.state(TABLES)
    queues = _queues()
    assert queues

    r = _peek(env, cid, root_deck_id=env.root)

    assert r.status_code == 200, r.text
    assert set(r.json()) == {"next_card", "counts", "transition"}
    assert env.state(TABLES) == state
    assert _queues() == queues


def _assert_peek_matches_review(env, card, **ctx):
    peeked = _peek(env, card["id"], card_version=card["version"], **ctx)
    assert peeked.status_code == 200, peeked.text
    peeked = peeked.json()

    real = env.review(card["id"], 3, card_version=card["version"], **ctx)

    assert real["next_card"] is not None
    assert peeked["next_card"]["id"] == real["next_card"]["id"]
    assert peeked["counts"] == real["counts"]
    assert peeked["transition"] == real["transition"]
    # the previewed card can be rated with the version the preview gave it
    follow = env.post(peeked["next_card"]["id"], 3,
                      card_version=peeked["next_card"]["version"], **ctx)
    assert follow.status_code == 200, follow.text


def test_peek_matches_the_real_rating_in_a_mixed_session(env):
    env.add_card("一", "reading", "new")
    env.add_card("二", "listening", "new")
    env.add_card("三", "creating", "new")
    _assert_peek_matches_review(env, _served_mixed(env), root_deck_id=env.root)


def test_peek_matches_the_real_rating_in_a_parent_deck_session(env):
    env.add_card("一", "reading", "new")
    env.add_card("二", "reading", "new")
    env.add_card("三", "reading", "new")
    card = env.client.get(f"/api/today/{env.root}/reading").json()["card"]
    _assert_peek_matches_review(env, card, parent_deck_id=env.root)


def test_peek_matches_the_real_rating_in_unfinished_mode(env):
    # listening: reading is switched off by default and this mode skips it
    for word in ("一", "二", "三"):
        env.add_card(word, "listening", "learning", step_index=0)
    card = env.client.get("/api/today-unfinished").json()["card"]
    _assert_peek_matches_review(env, card, unfinished_mode=True)


def test_peek_with_an_outdated_card_version_is_409(env):
    cid = env.add_card("旧", "reading", "new")
    version = env.served()["version"]
    env.review(cid, 3)
    state = env.state(TABLES)

    r = _peek(env, cid, card_version=version)

    assert r.status_code == 409
    assert r.json()["detail"] == "stale_card"
    assert env.state(TABLES) == state


def test_peek_of_an_unknown_card_is_404(env):
    assert _peek(env, 99999).status_code == 404


def test_peek_with_a_bad_rating_is_400(env):
    cid = env.add_card("坏", "reading", "new")
    assert _peek(env, cid, rating=0).status_code == 400
    assert env.logs() == []


def test_peek_of_again_starts_no_regeneration(env):
    database.set_app_setting("again_regen_enabled", "1")
    cid = env.add_card("再", "reading", "new")
    assert _peek(env, cid, rating=1).status_code == 200
    assert env.spawned == []


def test_peek_of_the_last_card_has_no_next_card(env):
    cid = env.add_card("末", "reading", "new")
    env.served()
    queues = _queues()

    r = _peek(env, cid, parent_deck_id=env.leaf["reading"])

    assert r.status_code == 200, r.text
    assert r.json()["next_card"] is None
    assert _queues() == queues


def test_queue_snapshot_is_independent():
    mgr = QueueManager()
    key = ("single", 1, "reading", None)

    def build():
        return [{"id": 1, "state": "new", "due": "2000-01-01"},
                {"id": 2, "state": "learning", "due": "2999-01-01T00:00:00"}]

    mgr.get_next(key, build, "2000-01-01", "2000-01-01T12:00:00")
    mgr.soft_requeue(key, 3, "2999-01-02T00:00:00")
    copy = mgr.snapshot()

    copy.discard_everywhere([1, 2, 3])

    q = mgr._queues[key]
    assert list(q.main) == [1]
    assert [e["id"] for e in q.intraday] == [2]
    assert [e["id"] for e in q.requeued] == [3]
    assert q.new_ids == {1}
    assert list(copy._queues[key].main) == []
