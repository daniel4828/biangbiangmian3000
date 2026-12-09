"""Custom queue mix per preset (issue #1694).

NULL queue_mix = the old behaviour (learning cards always first, #920).  A mix
says in which stretch (percent of the session) each of the three card groups
appears.
"""
import datetime
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database
import database.core
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)

FULL = {"learning": [0, 100], "review": [0, 100], "new": [0, 100]}
json_dumps = json.dumps


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    """Must patch database.core.DB_PATH (see conftest.py and #615)."""
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test_srs.db"))
    database.init_db()


# ---------------------------------------------------------------------------
# parse / normalize
# ---------------------------------------------------------------------------

def test_parse_accepts_none_empty_dict_and_json():
    assert database.parse_queue_mix(None) is None
    assert database.parse_queue_mix("") is None
    parsed = database.parse_queue_mix(FULL)
    assert parsed == {"learning": (0, 100), "review": (0, 100), "new": (0, 100)}
    assert database.parse_queue_mix(
        '{"learning":[0,10],"review":[10,60],"new":[60,100]}'
    )["review"] == (10, 60)


def test_parse_never_raises_on_bad_data():
    assert database.parse_queue_mix("not json") is None
    assert database.parse_queue_mix({"learning": [0, 100]}) is None
    assert database.parse_queue_mix(42) is None


def test_normalize_none_like_values():
    assert database.normalize_queue_mix(None) is None
    assert database.normalize_queue_mix("") is None
    assert database.normalize_queue_mix("null") is None


def test_normalize_valid_dict_and_string_give_same_canonical_json():
    a = database.normalize_queue_mix(FULL)
    b = database.normalize_queue_mix(a)
    assert a == b
    assert database.parse_queue_mix(a) == database.parse_queue_mix(FULL)


@pytest.mark.parametrize("bad", [
    {"learning": [50, 10], "review": [0, 100], "new": [0, 100]},        # start > end
    {"learning": [0, 101], "review": [0, 100], "new": [0, 100]},        # > 100
    {"learning": [-1, 10], "review": [0, 100], "new": [0, 100]},        # < 0
    {"learning": [0, 100], "review": [0, 100]},                          # missing group
    {"learning": ["a", 100], "review": [0, 100], "new": [0, 100]},      # not a number
    {"learning": [float("nan"), 100], "review": [0, 100], "new": [0, 100]},
    {"learning": [0, float("inf")], "review": [0, 100], "new": [0, 100]},
    {**FULL, "extra": [0, 1]},                                            # unknown key
    {"learning": [True, 100], "review": [0, 100], "new": [0, 100]},     # bool
    "[1, 2]",
    "{broken",
])
def test_normalize_rejects_invalid(bad):
    with pytest.raises(ValueError):
        database.normalize_queue_mix(bad)


# ---------------------------------------------------------------------------
# apply_queue_mix
# ---------------------------------------------------------------------------

def _groups(nl, nr, nn):
    return {
        "learning": [{"id": f"L{i}"} for i in range(nl)],
        "review": [{"id": f"R{i}"} for i in range(nr)],
        "new": [{"id": f"N{i}"} for i in range(nn)],
    }


def test_full_range_interleaves_deterministically():
    mix = database.parse_queue_mix(FULL)
    out = database.apply_queue_mix(_groups(2, 2, 4), mix)
    assert [c["id"] for c in out] == ["N0", "L0", "R0", "N1", "N2", "L1", "R1", "N3"]
    assert all(c["_mix_ordered"] for c in out)
    # not learning-first
    assert out[0]["id"] != "L0"
    again = database.apply_queue_mix(_groups(2, 2, 4), mix)
    assert [c["id"] for c in again] == [c["id"] for c in out]


def test_review_window_in_second_half():
    mix = database.parse_queue_mix(
        {"learning": [0, 50], "review": [50, 100], "new": [0, 50]})
    out = [c["id"] for c in database.apply_queue_mix(_groups(2, 2, 2), mix)]
    assert out[-2:] == ["R0", "R1"]


def test_empty_groups_are_skipped():
    out = database.apply_queue_mix(_groups(0, 0, 2), database.parse_queue_mix(FULL))
    assert [c["id"] for c in out] == ["N0", "N1"]


def test_remix_with_story_orders_inside_groups():
    mix = database.parse_queue_mix(FULL)
    groups = {
        "learning": [],
        "review": [{"id": "A", "word_id": 1, "state": "review"},
                   {"id": "B", "word_id": 2, "state": "review"}],
        "new": [],
    }
    out = database.apply_queue_mix(groups, mix)
    remixed = database.remix_with_story(out, {1: 5, 2: 0})
    assert [c["id"] for c in remixed] == ["B", "A"]


# ---------------------------------------------------------------------------
# get_due_cards end to end
# ---------------------------------------------------------------------------

def _add_entry(word: str) -> int:
    conn = database.core.get_db()
    cur = conn.execute(
        "INSERT INTO entries (word_zh, pinyin, definition, note_type, lang) "
        "VALUES (?, 'x', ?, 'vocabulary', 'zh')", (word, word))
    conn.commit()
    wid = cur.lastrowid
    conn.close()
    return wid


def _setup_cards():
    deck_id = database.get_or_create_deck("MixDeck")
    today = database.anki_today().isoformat()
    past = (datetime.datetime.now() - datetime.timedelta(minutes=5)).isoformat(timespec="seconds")
    learn_ids = [database.insert_card(_add_entry(w), "listening", deck_id, state="learning", due=past)
                 for w in ("学一", "学二")]
    new_ids = [database.insert_card(_add_entry(w), "listening", deck_id, state="new", due=today)
               for w in ("新一", "新二", "新三", "新四")]
    return deck_id, learn_ids, new_ids


def test_null_mix_keeps_learning_first(tmp_db):
    deck_id, learn_ids, new_ids = _setup_cards()
    order = [c["id"] for c in database.get_due_cards(deck_id, "listening")]
    assert order[:2] == sorted(learn_ids, key=order.index)
    assert set(order[:2]) == set(learn_ids)
    assert not any(c.get("_mix_ordered") for c in database.get_due_cards(deck_id, "listening"))


def test_mix_lets_new_card_come_before_learning(tmp_db):
    deck_id, learn_ids, new_ids = _setup_cards()
    preset_id = database.get_deck(deck_id)["preset_id"]
    database.update_preset(preset_id, {"queue_mix": {
        "learning": [50, 100], "review": [0, 100], "new": [0, 50]}})
    cards = database.get_due_cards(deck_id, "listening")
    order = [c["id"] for c in cards]
    assert all(c["_mix_ordered"] for c in cards)
    assert order.index(new_ids[0]) < order.index(learn_ids[0])
    assert set(order[-2:]) == set(learn_ids)


# ---------------------------------------------------------------------------
# persistence / API
# ---------------------------------------------------------------------------

def test_update_preset_invalid_mix_raises_and_writes_nothing(tmp_db):
    deck_id = database.get_or_create_deck("MixDeck")
    preset_id = database.get_deck(deck_id)["preset_id"]
    with pytest.raises(ValueError):
        database.update_preset(preset_id, {
            "new_per_day": 77,
            "queue_mix": {"learning": [90, 10], "review": [0, 100], "new": [0, 100]}})
    preset = database.get_preset(preset_id)
    assert preset["queue_mix"] is None
    assert preset["new_per_day"] != 77


def test_update_preset_stores_canonical_json_and_null_clears(tmp_db):
    deck_id = database.get_or_create_deck("MixDeck")
    preset_id = database.get_deck(deck_id)["preset_id"]
    database.update_preset(preset_id, {"queue_mix": FULL})
    stored = database.get_preset(preset_id)["queue_mix"]
    assert database.parse_queue_mix(stored) == database.parse_queue_mix(FULL)
    database.update_preset(preset_id, {"queue_mix": None})
    assert database.get_preset(preset_id)["queue_mix"] is None


def test_put_deck_preset_invalid_mix_is_400(tmp_db):
    deck_id = database.get_or_create_deck("MixDeck")
    r = client.put(f"/api/decks/{deck_id}/preset",
                   json={"queue_mix": {"learning": [0, 200], "review": [0, 100], "new": [0, 100]}})
    assert r.status_code == 400
    preset_id = database.get_deck(deck_id)["preset_id"]
    assert database.get_preset(preset_id)["queue_mix"] is None


def test_put_deck_preset_valid_mix_roundtrips(tmp_db):
    deck_id = database.get_or_create_deck("MixDeck")
    r = client.put(f"/api/decks/{deck_id}/preset", json={"queue_mix": FULL})
    assert r.status_code == 200
    assert database.parse_queue_mix(r.json()["queue_mix"]) is not None


def test_put_presets_invalid_mix_is_400(tmp_db):
    deck_id = database.get_or_create_deck("MixDeck")
    preset_id = database.get_deck(deck_id)["preset_id"]
    r = client.put(f"/api/presets/{preset_id}", json={"queue_mix": "{broken"})
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# per-language queue mix (#1696)
# ---------------------------------------------------------------------------

def _lang_setup():
    zh_deck = database.get_or_create_deck("MixDeck")
    es_deck = database.get_or_create_deck("EsMixDeck", lang="es")
    return (database.get_deck(zh_deck)["preset_id"],
            database.get_deck(es_deck)["preset_id"])


def test_set_lang_queue_mix_writes_only_that_languages_presets(tmp_db):
    zh_pid, es_pid = _lang_setup()
    assert zh_pid != es_pid
    result = database.set_lang_queue_mix("es", FULL)
    assert es_pid in [p["id"] for p in result["presets"]]
    assert database.parse_queue_mix(database.get_preset(es_pid)["queue_mix"]) is not None
    assert database.get_preset(zh_pid)["queue_mix"] is None
    assert database.parse_queue_mix(result["queue_mix"]) is not None


def test_set_lang_queue_mix_invalid_writes_nothing(tmp_db):
    zh_pid, es_pid = _lang_setup()
    with pytest.raises(ValueError):
        database.set_lang_queue_mix(
            "es", {"learning": [90, 10], "review": [0, 100], "new": [0, 100]})
    assert database.get_preset(es_pid)["queue_mix"] is None


def test_lang_queue_mix_endpoints(tmp_db):
    zh_pid, es_pid = _lang_setup()
    r = client.get("/api/lang-queue-mix", params={"lang": "es"})
    assert r.status_code == 200
    assert r.json()["queue_mix"] is None
    assert es_pid in [p["id"] for p in r.json()["presets"]]

    r = client.put("/api/lang-queue-mix", params={"lang": "es"}, json={"queue_mix": FULL})
    assert r.status_code == 200
    assert database.parse_queue_mix(r.json()["queue_mix"]) is not None
    assert database.get_preset(zh_pid)["queue_mix"] is None

    r = client.put("/api/lang-queue-mix", params={"lang": "es"}, json={"queue_mix": None})
    assert r.status_code == 200
    assert database.get_preset(es_pid)["queue_mix"] is None


def test_lang_queue_mix_endpoint_errors(tmp_db):
    _lang_setup()
    bad = {"learning": [0, 200], "review": [0, 100], "new": [0, 100]}
    assert client.put("/api/lang-queue-mix", params={"lang": "es"},
                      json={"queue_mix": bad}).status_code == 400
    assert client.get("/api/lang-queue-mix", params={"lang": "xx"}).status_code == 400
    assert client.put("/api/lang-queue-mix", params={"lang": "xx"},
                      json={"queue_mix": None}).status_code == 400
    assert client.get("/api/lang-queue-mix", params={"lang": "fr"}).status_code == 404


# ---------------------------------------------------------------------------
# per-(language, category) override (#1698)
# ---------------------------------------------------------------------------

NEW_FIRST = {"learning": [50, 100], "review": [0, 100], "new": [0, 50]}
OTHER = {"learning": [0, 50], "review": [0, 100], "new": [50, 100]}


def test_resolve_override_custom_wins_over_preset(tmp_db):
    database.set_category_queue_mix("zh", "listening", "custom", OTHER)
    got = database.resolve_queue_mix({"queue_mix": json_dumps(NEW_FIRST)}, "zh", "listening")
    assert got == database.parse_queue_mix(OTHER)
    # other category / language is untouched
    got = database.resolve_queue_mix({"queue_mix": json_dumps(NEW_FIRST)}, "zh", "reading")
    assert got == database.parse_queue_mix(NEW_FIRST)


def test_resolve_override_off_beats_preset(tmp_db):
    database.set_category_queue_mix("zh", "listening", "off")
    assert database.resolve_queue_mix({"queue_mix": json_dumps(NEW_FIRST)}, "zh", "listening") is None


def test_resolve_absent_inherits_preset(tmp_db):
    got = database.resolve_queue_mix({"queue_mix": json_dumps(NEW_FIRST)}, "zh", "listening")
    assert got == database.parse_queue_mix(NEW_FIRST)
    assert database.resolve_queue_mix({}, "zh", "listening") is None


def test_resolve_corrupt_setting_falls_back_to_preset(tmp_db):
    database.set_app_setting("queue_mix_cat", "{not json")
    got = database.resolve_queue_mix({"queue_mix": json_dumps(NEW_FIRST)}, "zh", "listening")
    assert got == database.parse_queue_mix(NEW_FIRST)


def test_set_category_queue_mix_validation_writes_nothing(tmp_db):
    for args in [("zh", "listening", "bogus", None),
                 ("zh", "unified", "off", None),
                 ("zh", "listening", "custom", None),
                 ("zh", "listening", "custom", {"learning": [90, 10], "review": [0, 100], "new": [0, 100]})]:
        with pytest.raises(ValueError):
            database.set_category_queue_mix(*args)
    assert database.get_app_setting("queue_mix_cat") is None


def test_set_category_queue_mix_roundtrip(tmp_db):
    r = database.set_category_queue_mix("zh", "listening", "custom", OTHER)
    assert r["mode"] == "custom"
    assert database.parse_queue_mix(r["queue_mix"]) == database.parse_queue_mix(OTHER)
    assert database.set_category_queue_mix("zh", "listening", "off")["mode"] == "off"
    assert database.set_category_queue_mix("zh", "listening", "inherit")["mode"] == "inherit"
    assert database.get_category_queue_mix("zh", "listening")["queue_mix"] is None


def test_multi_category_off_gives_legacy_order_without_tags(tmp_db):
    deck_id, learn_ids, new_ids = _setup_cards()
    preset_id = database.get_deck(deck_id)["preset_id"]
    database.update_preset(preset_id, {"queue_mix": NEW_FIRST})
    tagged = database.get_due_cards_multi([deck_id], "listening")
    assert all(c.get("_mix_ordered") for c in tagged)
    database.set_category_queue_mix("zh", "listening", "off")
    cards = database.get_due_cards_multi([deck_id], "listening")
    order = [c["id"] for c in cards]
    assert set(order[:2]) == set(learn_ids)
    assert not any("_mix_ordered" in c or "_mix_group" in c or "_mix_spec" in c for c in cards)


def test_any_cat_ignores_category_override(tmp_db, monkeypatch):
    deck_id, learn_ids, new_ids = _setup_cards()
    preset_id = database.get_deck(deck_id)["preset_id"]
    database.update_preset(preset_id, {"queue_mix": NEW_FIRST})
    database.set_category_queue_mix("zh", "listening", "off")
    monkeypatch.setattr(database.cards, "_leaf_decks_with_category",
                        lambda root, lang=None: [(deck_id, "listening")])
    cards = database.get_due_cards_any_cat(deck_id)
    assert cards and all(c.get("_mix_ordered") for c in cards)
    order = [c["id"] for c in cards]
    assert order.index(new_ids[0]) < order.index(learn_ids[0])


def test_category_queue_mix_endpoints(tmp_db):
    _lang_setup()
    q = {"lang": "es", "category": "reading"}
    r = client.get("/api/category-queue-mix", params=q)
    assert r.status_code == 200 and r.json()["mode"] == "inherit"
    r = client.put("/api/category-queue-mix", params=q, json={"mode": "custom", "queue_mix": OTHER})
    assert r.status_code == 200 and r.json()["mode"] == "custom"
    r = client.put("/api/category-queue-mix", params=q, json={"mode": "off"})
    assert r.json()["mode"] == "off"
    for params, body in [
        ({"lang": "xx", "category": "reading"}, {"mode": "off"}),
        ({"lang": "es", "category": "unified"}, {"mode": "off"}),
        ({"lang": "es", "category": "reading"}, {"mode": "bogus"}),
        ({"lang": "es", "category": "reading"}, {"mode": "custom", "queue_mix": None}),
    ]:
        assert client.put("/api/category-queue-mix", params=params, json=body).status_code == 400
    assert client.get("/api/category-queue-mix", params={"lang": "xx", "category": "reading"}).status_code == 400
    assert client.get("/api/category-queue-mix", params={"lang": "es", "category": "x"}).status_code == 400
    # failed PUTs left the earlier "off" in place
    assert client.get("/api/category-queue-mix", params=q).json()["mode"] == "off"


# ---------------------------------------------------------------------------
# QueueManager._build
# ---------------------------------------------------------------------------

def _qcards(mix_ordered):
    now = "2026-12-03T10:00:00"
    cards = [
        {"id": 1, "state": "new", "due": "2026-12-03"},
        {"id": 2, "state": "learning", "due": "2026-12-03T09:00:00"},   # already due
        {"id": 3, "state": "learning", "due": "2026-12-03T10:30:00"},   # future
    ]
    if mix_ordered:
        for c in cards:
            c["_mix_ordered"] = True
    return cards, now


def test_build_keeps_due_learning_card_in_main_with_mix():
    from routes.queue_manager import QueueManager
    qm = QueueManager()
    cards, now = _qcards(True)
    qm._build(("k", 1, None), lambda: cards, "2026-12-03", now)
    q = qm._queues[("k", 1, None)]
    assert list(q.main) == [1, 2]
    assert [e["id"] for e in q.intraday] == [3]


def test_build_without_mix_still_sends_due_learning_intraday():
    from routes.queue_manager import QueueManager
    qm = QueueManager()
    cards, now = _qcards(False)
    qm._build(("k", 2, None), lambda: cards, "2026-12-03", now)
    q = qm._queues[("k", 2, None)]
    assert list(q.main) == [1]
    assert sorted(e["id"] for e in q.intraday) == [2, 3]


def test_any_cat_leaves_with_different_presets_do_not_crash_unified(tmp_db, monkeypatch):
    """#1708: one leaf with a queue mix, another without → the "All" story count
    crashed with KeyError '_mix_group' and the app fell back to words-only."""
    root = database.get_or_create_deck("Root")
    a = database.get_or_create_deck("A", parent_id=root)
    b = database.get_or_create_deck("B", parent_id=root)
    today = database.anki_today().isoformat()
    database.insert_card(_add_entry("一"), "listening", a, state="new", due=today)
    database.insert_card(_add_entry("二"), "reading", b, state="new", due=today)
    pid = database.insert_preset({**database.default_preset(), "name": "Mixed"})
    database.assign_preset_to_deck(b, pid)
    database.update_preset(pid, {"queue_mix": FULL})
    monkeypatch.setattr(database.cards, "_leaf_decks_with_category",
                        lambda r, lang=None: [(a, "listening"), (b, "reading")])
    cards = database.get_due_cards_any_cat(root)
    assert len(cards) == 2
    assert not any("_mix_ordered" in c or "_mix_group" in c for c in cards)
    r = client.get(f"/api/story/{root}/unified/count")
    assert r.status_code == 200 and r.json()["count"] == 2
    r = client.get(f"/api/today-mixed/{root}")
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# category switches on the language gear (#1711)
# ---------------------------------------------------------------------------

def test_lang_gear_switches_zh_write_zh_presets_only(tmp_db):
    zh_pid, es_pid = _lang_setup()
    es_lang_pid = database.get_lang_preset("es", create=True)["id"]
    r = client.get("/api/lang-queue-mix", params={"lang": "zh"})
    assert r.json()["switches"]["creating_enabled"] == 1

    r = client.put("/api/lang-queue-mix", params={"lang": "zh"},
                   json={"switches": {"creating_enabled": 0}})
    assert r.status_code == 200
    assert r.json()["switches"]["creating_enabled"] == 0
    assert database.get_preset(zh_pid)["creating_enabled"] == 0
    assert database.get_preset(es_lang_pid)["creating_enabled"] == 1

    r = client.put("/api/lang-queue-mix", params={"lang": "zh"},
                   json={"switches": {"creating_enabled": 1}})
    assert database.get_preset(zh_pid)["creating_enabled"] == 1


def test_lang_gear_switches_es_never_touch_a_shared_default_preset(tmp_db):
    """A Spanish deck bound to the Chinese default preset must not switch Chinese."""
    zh_pid, _ = _lang_setup()
    es_deck = database.get_or_create_deck("EsOnDefault", lang="es")
    database.assign_preset_to_deck(es_deck, zh_pid)
    r = client.put("/api/lang-queue-mix", params={"lang": "es"},
                   json={"switches": {"listening_enabled": 0}})
    assert r.status_code == 200
    assert database.get_preset(zh_pid)["listening_enabled"] == 1
    es_lang = database.get_lang_preset("es")
    assert es_lang["listening_enabled"] == 0
    assert r.json()["switches"]["listening_enabled"] == 0


def test_lang_gear_switches_only_does_not_clear_queue_mix(tmp_db):
    _, es_pid = _lang_setup()
    database.set_lang_queue_mix("es", FULL)
    client.put("/api/lang-queue-mix", params={"lang": "es"},
               json={"switches": {"reading_enabled": 1}})
    assert database.parse_queue_mix(database.get_preset(es_pid)["queue_mix"]) is not None


def test_lang_gear_invalid_switch_writes_nothing(tmp_db):
    zh_pid, _ = _lang_setup()
    for bad in ({"creating_enabled": 5}, {"bogus": 1}, "nope"):
        r = client.put("/api/lang-queue-mix", params={"lang": "zh"},
                       json={"queue_mix": FULL, "switches": bad})
        assert r.status_code == 400
    assert database.get_preset(zh_pid)["queue_mix"] is None
