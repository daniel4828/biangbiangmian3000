"""Verb slot rotation for Spanish story sentences (#1295)."""
import json
import random
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import ai
import database
import lexicon
import verb_slots


def _verb(lemma, rank=10):
    return {"r": rank, "p": "v", "en": lemma}


LEXICON = {
    "lemmas": {
        "hablar": _verb("to speak"), "comer": _verb("to eat"),
        "haber": _verb("to have"), "ir": _verb("to go"),
        "quejar": _verb("to complain"),
        "casa": {"r": 50, "p": "n", "g": "f", "en": "house"},
    },
    "forms": {"habló": ["hablar"], "hablo": ["hablar"], "fui": ["ir", "ser"]},
    "verbs": {
        "hablo": [["hablar", "ind_pres", "1s"]],
        "hablas": [["hablar", "ind_pres", "2s"]],
        "habla": [["hablar", "ind_pres", "3s"]],
        "hablamos": [["hablar", "ind_pres", "1p"]],
        "habláis": [["hablar", "ind_pres", "2p"]],
        "hablan": [["hablar", "ind_pres", "3p"]],
        "habló": [["hablar", "ind_pret", "3s"]],
        "hablaba": [["hablar", "ind_impf", "1s"]],
        "hablado": [["hablar", "part", ""]],
        "como": [["comer", "ind_pres", "1s"]],
        "he": [["haber", "ind_pres", "1s"]],
        "has": [["haber", "ind_pres", "2s"]],
        "ha": [["haber", "ind_pres", "3s"]],
        "hemos": [["haber", "ind_pres", "1p"]],
        "habéis": [["haber", "ind_pres", "2p"]],
        "han": [["haber", "ind_pres", "3p"]],
        "voy": [["ir", "ind_pres", "1s"]],
        "fui": [["ir", "ind_pret", "1s"]],
        "quejo": [["quejar", "ind_pres", "1s"]],
        "quejé": [["quejar", "ind_pret", "1s"]],
        "quejado": [["quejar", "part", ""]],
    },
}


@pytest.fixture(autouse=True)
def _lex():
    lexicon.inject("es", LEXICON)
    lexicon.inject("fr", None)
    yield
    lexicon.clear_cache()


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


def _card(wid, word):
    return {"word_id": wid, "word_zh": word, "pinyin": "", "definition": "", "pos": ""}


# --- lexicon additions -------------------------------------------------------

def test_form_for_and_forms_of_and_label():
    assert lexicon.form_for("hablar", "ind_pret", "3s", "es") == "habló"
    assert lexicon.form_for("hablar", "ind_pret", "1p", "es") is None
    assert lexicon.form_for("hablar", "ind_pret", "3s", "fr") is None
    forms = lexicon.forms_of("hablar", "es")
    assert {"hablar", "hablo", "habló", "hablado", "habla"} <= set(forms)
    assert lexicon.forms_of("hablar", "fr") == []
    assert lexicon.slot_label("ind_pret", "3s") == "Indefinido · 3. Sg."
    assert lexicon.slot_label("perf", "1p") == "Perfecto · 1. Pl."
    assert lexicon.grammar_label("fui", "es").endswith("Indefinido · 1. Sg.")


# --- verb_slots helpers ------------------------------------------------------

def test_target_form_simple_and_perfect():
    assert verb_slots.target_form("hablar", "ind_pret", "3s", "es") == "habló"
    assert verb_slots.target_form("hablar", "perf", "3s", "es") == "ha hablado"
    assert verb_slots.target_form("hablar", "perf", "1p", "es") == "hemos hablado"
    assert verb_slots.target_form("comer", "perf", "3s", "es") is None  # no participle


def test_is_slottable_verb():
    assert verb_slots.is_slottable_verb("hablar", "es")
    assert not verb_slots.is_slottable_verb("casa", "es")
    assert verb_slots.is_slottable_verb("quejarse", "es")  # reflexive (#1301)
    assert not verb_slots.is_slottable_verb("casarse", "es")  # base not a known verb
    # multi-word verb expressions are slottable since #1546 ("voy a casa")
    assert verb_slots.is_slottable_verb("ir a casa", "es")
    assert not verb_slots.is_slottable_verb("hablar", "fr")
    assert verb_slots.config("zh") is None


def test_target_form_reflexive():
    assert verb_slots.target_form("quejarse", "ind_pret", "1s", "es") == "me quejé"
    assert verb_slots.target_form("quejarse", "perf", "1s", "es") == "me he quejado"
    assert verb_slots.target_form("quejarse", "ind_pret", "3s", "es") is None  # no such form


def test_assign_slots_reflexive():
    usage = _full_usage(**{"ind_pret:1s": (0, None)})
    out = verb_slots.assign_slots([_card(1, "quejarse")], "es", usage=usage, weights=_UNIFORM)
    assert out[1]["form"] == "me quejé"


def test_config_enables_future_and_subjunctive():
    tenses = verb_slots.config("es")["tenses"]
    assert "ind_fut" in tenses and "subj_pres" in tenses and "subj_impf" in tenses
    assert "subjunctive" in verb_slots.describe("subj_pres:1s")


@pytest.mark.skipif(not (lexicon._RESOURCE_DIR / "es-lexicon.json.gz").exists(),
                    reason="bundled es lexicon missing")
def test_real_lexicon_has_haber_supplement():
    lexicon.clear_cache()
    assert lexicon.form_for("haber", "ind_pret", "1s", "es") == "hube"
    assert lexicon.form_for("haber", "part", "", "es") == "habido"
    assert verb_slots.irregular_card_plan("haber", "es")


# --- person codes of the forms (#1976) ----------------------------------------

def test_form_persons():
    # own copy: an imperative tag in the shared LEXICON would change other tests
    data = json.loads(json.dumps(LEXICON))
    data["verbs"]["habla"].append(["hablar", "imp_aff", "2s"])
    lexicon.inject("es", data)
    persons = verb_slots.form_persons("hablar", "es")
    assert persons["hablo"] == ["1s"]
    assert persons["habla"] == ["3s", "i2s"]
    assert persons["habló"] == ["3s"]
    assert "hablado" not in persons  # participle has no person
    assert verb_slots.form_persons("casa", "es") == {}
    assert verb_slots.form_persons("说", "zh") == {}


def test_form_persons_form_card_keeps_its_tense():
    persons = verb_slots.form_persons("hablar · Indefinido", "es")
    assert persons == {"habló": ["3s"]}


def _full_usage(n=1, **overrides):
    usage = {}
    for t in ("ind_pres", "ind_pret", "ind_impf", "perf"):
        for p in ("1s", "2s", "3s", "1p", "2p", "3p"):
            usage[f"{t}:{p}"] = (n, "2026-01-02T00:00:00")
    usage.update(overrides)
    return usage


_TENSES = ("ind_pres", "ind_pret", "ind_impf", "perf", "ind_fut", "subj_pres", "subj_impf",
           "ind_cond", "imp_aff", "imp_neg", "prog")
_PERSONS = ("1s", "2s", "3s", "1p", "2p", "3p")
_UNIFORM = {"tenses": {t: 1.0 for t in _TENSES}, "persons": {p: 1.0 for p in _PERSONS}}


def _w(tenses=None, persons=None):
    """Weights with every code at 0 except the given ones."""
    return {"tenses": {t: float((tenses or {}).get(t, 0)) for t in _TENSES},
            "persons": {p: float((persons or {}).get(p, 0)) for p in _PERSONS}}


def test_assign_slots_least_used_first():
    usage = _full_usage(**{"ind_pret:3s": (0, None)})
    out = verb_slots.assign_slots([_card(1, "hablar")], "es", usage=usage, weights=_UNIFORM)
    assert out[1] == {"slot": "ind_pret:3s", "form": "habló", "label": "Indefinido · 3. Sg."}


def test_assign_slots_ties_least_recent():
    usage = _full_usage(**{"ind_impf:1s": (1, "2025-01-01T00:00:00")})
    out = verb_slots.assign_slots([_card(1, "hablar")], "es", usage=usage, weights=_UNIFORM)
    assert out[1]["slot"] == "ind_impf:1s"


def test_assign_slots_spreads_within_batch_and_skips_non_verbs():
    usage = _full_usage(**{"ind_pret:3s": (0, None), "ind_impf:1s": (0, None)})
    cards = [_card(1, "hablar"), _card(2, "casa"), _card(3, "hablar")]
    out = verb_slots.assign_slots(cards, "es", usage=usage, weights=_UNIFORM)
    assert set(out) == {1, 3}
    assert {out[1]["slot"], out[3]["slot"]} == {"ind_pret:3s", "ind_impf:1s"}


def test_assign_slots_seeded_rng_deterministic_and_error_safe():
    cards = [_card(1, "hablar")]
    a = verb_slots.assign_slots(cards, "es", usage={}, rng=random.Random(7))
    b = verb_slots.assign_slots(cards, "es", usage={}, rng=random.Random(7))
    assert a == b and a
    assert verb_slots.assign_slots(cards, "es", usage=42) == {}
    assert verb_slots.assign_slots(cards, "zh", usage={}) == {}


# --- weights (#1306) -----------------------------------------------------------

def test_assign_slots_weighted_distribution():
    # hablar in 3s: ind_pres (weight 3) vs ind_pret (weight 1); perf weight 0.
    w = _w(tenses={"ind_pres": 3, "ind_pret": 1}, persons={"3s": 1})
    cards = [_card(i, "hablar") for i in range(1, 41)]
    out = verb_slots.assign_slots(cards, "es", usage={}, rng=random.Random(1), weights=w)
    slots = [v["slot"] for v in out.values()]
    assert slots.count("ind_pres:3s") == 30
    assert slots.count("ind_pret:3s") == 10
    assert len(slots) == 40


def test_assign_slots_zero_weight_never_chosen():
    w = _w(tenses={"ind_pres": 1, "ind_pret": 0}, persons={"3s": 1, "1s": 0})
    cards = [_card(i, "hablar") for i in range(1, 11)]
    out = verb_slots.assign_slots(cards, "es", usage={}, weights=w)
    assert {v["slot"] for v in out.values()} == {"ind_pres:3s"}


def test_assign_slots_all_options_zero_skips_card():
    w = _w(tenses={"ind_fut": 1}, persons={"3s": 1})  # hablar has no future form
    assert verb_slots.assign_slots([_card(1, "hablar")], "es", usage={}, weights=w) == {}


def test_assign_slots_first_pick_is_highest_weight():
    w = _w(tenses={"ind_pres": 1, "ind_pret": 5}, persons={"3s": 1, "1s": 1})
    out = verb_slots.assign_slots([_card(1, "hablar")], "es", usage={}, weights=w)
    assert out[1]["slot"] == "ind_pret:3s"


def test_assign_slots_form_card_uses_person_weights_only():
    lex = dict(LEXICON)
    lex["lemmas"] = {**LEXICON["lemmas"], "tener": _verb("to have")}
    lex["verbs"] = {**LEXICON["verbs"],
                    "tuve": [["tener", "ind_pret", "1s"]],
                    "tuvo": [["tener", "ind_pret", "3s"]]}
    lexicon.inject("es", lex)
    assert verb_slots.parse_form_card("tener · Indefinido") == ("tener", "ind_pret")
    # tense weight of the card's own tense is 0 and must not block it
    w = _w(persons={"3s": 3, "1s": 1})
    cards = [_card(i, "tener · Indefinido") for i in range(1, 5)]
    out = verb_slots.assign_slots(cards, "es", usage={}, weights=w)
    slots = [v["slot"] for v in out.values()]
    assert slots.count("ind_pret:3s") == 3 and slots.count("ind_pret:1s") == 1


# --- imperative person weights (#1605) -----------------------------------------

def test_person_weight_non_imperative_unchanged():
    pw = verb_slots.default_weights("es")["persons"]
    for p in pw:
        assert verb_slots.person_weight(pw, "ind_pres", p) == pw[p]
    assert verb_slots.person_weight({}, "ind_pret", "3s") == 1.0


@pytest.mark.parametrize("tense", ["imp_aff", "imp_neg"])
def test_person_weight_imperative_rescaled(tense):
    pw = verb_slots.default_weights("es")["persons"]
    w = {p: verb_slots.person_weight(pw, tense, p) for p in verb_slots._IMP_PERSONS}
    assert w["2s"] > w["3s"]
    assert w["2p"] == 0
    assert sum(w.values()) == pytest.approx(sum(pw[p] for p in verb_slots._IMP_PERSONS))


def _persons_share(tense, n=200):
    forms = {"imp_aff": verb_slots._IMP_PERSONS}.get(tense, verb_slots.PERSONS)

    def fake_form(lemma, t, person, lang="es"):
        return f"{lemma}-{t}-{person}" if t == tense and person in forms else None

    w = {"tenses": {t: (1.0 if t == tense else 0.0) for t in _TENSES},
         "persons": verb_slots.default_weights("es")["persons"]}
    cards = [_card(i, "hablar") for i in range(1, n + 1)]
    with patch.object(verb_slots, "target_form", fake_form):
        out = verb_slots.assign_slots(cards, "es", usage={}, rng=random.Random(3), weights=w)
    slots = [v["slot"].partition(":")[2] for v in out.values()]
    assert len(slots) == n
    return {p: 100.0 * slots.count(p) / n for p in verb_slots.PERSONS}


def test_imperative_rotation_uses_imperative_person_weights():
    share = _persons_share("imp_aff")
    assert abs(share["2s"] - 55) <= 5
    assert abs(share["3s"] - 20) <= 5
    assert share["2p"] == 0 and share["1s"] == 0


def test_indicative_rotation_keeps_general_person_weights():
    share = _persons_share("ind_pres")
    assert max(share, key=share.get) == "3s"


def test_imperative_person_weights_are_editable(tmp_db):
    d = verb_slots.default_weights("es")
    assert "1s" not in d["imp_persons"]
    assert d["imp_persons"]["2s"] > d["imp_persons"]["3s"]
    # old payloads / stored data without imp_persons stay valid (defaults)
    clean = verb_slots.validate_weights("es", {"tenses": {}, "persons": {}})
    assert clean["imp_persons"] == d["imp_persons"]
    database.set_app_setting(verb_slots.SETTING_KEY, '{"tenses": {}, "persons": {"3s": 2}}')
    assert verb_slots.weights("es")["imp_persons"] == d["imp_persons"]
    # an override changes the imperative weights, rescaled to the general sum
    pw = d["persons"]
    imp = {"2s": 1, "3s": 3, "1p": 0, "2p": 0, "3p": 0}
    w2s = verb_slots.person_weight(pw, "imp_aff", "2s", "es", imp)
    w3s = verb_slots.person_weight(pw, "imp_aff", "3s", "es", imp)
    assert w3s == pytest.approx(3 * w2s)
    assert verb_slots.person_weight(pw, "ind_pres", "3s", "es", imp) == pw["3s"]
    # stored override is picked up by weights() and validated
    ok = verb_slots.validate_weights("es", {"tenses": {}, "persons": {}, "imp_persons": {"3s": 99}})
    assert ok["imp_persons"]["3s"] == 99.0
    for bad in ({"imp_persons": {"1s": 1}}, {"imp_persons": {"3s": -1}},
                {"imp_persons": {p: 0 for p in d["imp_persons"]}}):
        with pytest.raises(ValueError):
            verb_slots.validate_weights("es", {"tenses": {}, "persons": {}, **bad})
    database.set_app_setting(verb_slots.SETTING_KEY, json.dumps(ok))
    assert verb_slots.weights("es")["imp_persons"]["3s"] == 99.0


def test_imperative_rotation_follows_edited_imp_weights():
    forms = verb_slots._IMP_PERSONS

    def fake_form(lemma, t, person, lang="es"):
        return f"{lemma}-{t}-{person}" if t == "imp_aff" and person in forms else None

    w = {"tenses": {t: (1.0 if t == "imp_aff" else 0.0) for t in _TENSES},
         "persons": verb_slots.default_weights("es")["persons"],
         "imp_persons": {"2s": 0, "3s": 1, "1p": 0, "2p": 0, "3p": 0}}
    cards = [_card(i, "hablar") for i in range(1, 21)]
    with patch.object(verb_slots, "target_form", fake_form):
        out = verb_slots.assign_slots(cards, "es", usage={}, rng=random.Random(3), weights=w)
    assert {v["slot"] for v in out.values()} == {"imp_aff:3s"}


def test_default_weights_follow_config():
    d = verb_slots.default_weights("es")
    assert list(d["tenses"]) == verb_slots.config("es")["tenses"]
    assert list(d["persons"]) == verb_slots.config("es")["persons"]
    assert d["tenses"]["ind_pres"] == 62 and d["persons"]["3s"] == 47
    assert verb_slots.default_weights("zh") == {}


def test_weights_override_merge(tmp_db):
    assert verb_slots.weights("es") == verb_slots.default_weights("es")
    database.set_app_setting(
        verb_slots.SETTING_KEY,
        '{"tenses": {"ind_pres": 5, "bogus": 3, "ind_pret": -1}, "persons": {"3s": 2}}')
    got = verb_slots.weights("es")
    assert got["tenses"]["ind_pres"] == 5.0
    assert got["tenses"]["ind_pret"] == 14.0  # invalid value ignored
    assert "bogus" not in got["tenses"]
    assert got["persons"]["3s"] == 2.0 and got["persons"]["1s"] == 22.5


def test_weights_broken_setting_falls_back_to_defaults(tmp_db):
    for raw in ("not json", "[1, 2]", '{"tenses": 3}'):
        database.set_app_setting(verb_slots.SETTING_KEY, raw)
        assert verb_slots.weights("es") == verb_slots.default_weights("es")
    database.set_app_setting(verb_slots.SETTING_KEY, "")
    assert verb_slots.weights("es") == verb_slots.default_weights("es")


def test_validate_weights():
    ok = verb_slots.validate_weights("es", {"tenses": {"ind_pres": 2}, "persons": {"3s": 0}})
    assert ok["tenses"]["ind_pres"] == 2.0 and ok["tenses"]["ind_pret"] == 14.0
    assert ok["persons"]["3s"] == 0.0
    bad = [
        {"tenses": {"nope": 1}, "persons": {}},
        {"tenses": {"ind_pres": -1}, "persons": {}},
        {"tenses": {"ind_pres": True}, "persons": {}},
        {"tenses": {"ind_pres": "3"}, "persons": {}},
        {"tenses": {"ind_pres": float("nan")}, "persons": {}},
        {"tenses": {"ind_pres": 1001}, "persons": {}},
        {"tenses": {}, "persons": {p: 0 for p in _PERSONS}},
        {"tenses": {t: 0 for t in _TENSES}, "persons": {}},
        {"tenses": {}},
        [],
    ]
    for data in bad:
        with pytest.raises(ValueError):
            verb_slots.validate_weights("es", data)
    with pytest.raises(ValueError):
        verb_slots.validate_weights("zh", {"tenses": {}, "persons": {}})


# --- weights API ---------------------------------------------------------------

@pytest.fixture
def client(tmp_db):
    import main
    return TestClient(main.app)


def test_weights_api_get_put_delete(client):
    r = client.get("/api/es/verb-slot-weights")
    assert r.status_code == 200
    body = r.json()
    assert body["weights"] == body["defaults"]
    assert body["labels"]["tenses"]["ind_pret"] == "Indefinido"
    assert body["labels"]["tenses"]["perf"] == "Perfecto"
    assert body["labels"]["persons"]["3s"] == "3. Sg."

    r = client.put("/api/es/verb-slot-weights",
                   json={"tenses": {"ind_pres": 1}, "persons": {"2p": 9}})
    assert r.status_code == 200
    assert r.json()["weights"]["tenses"]["ind_pres"] == 1.0
    assert verb_slots.weights("es")["persons"]["2p"] == 9.0
    assert client.get("/api/es/verb-slot-weights").json()["weights"]["persons"]["2p"] == 9.0

    r = client.delete("/api/es/verb-slot-weights")
    assert r.status_code == 200
    assert r.json()["weights"] == r.json()["defaults"]
    assert verb_slots.weights("es") == verb_slots.default_weights("es")


def test_weights_api_put_invalid_is_400_and_stores_nothing(client):
    r = client.put("/api/es/verb-slot-weights",
                   json={"tenses": {"ind_pres": -2}, "persons": {}})
    assert r.status_code == 400 and "ind_pres" in r.json()["detail"]
    r = client.put("/api/es/verb-slot-weights", json={"tenses": {"x": 1}, "persons": {}})
    assert r.status_code == 400
    assert verb_slots.weights("es") == verb_slots.default_weights("es")


# --- database ----------------------------------------------------------------

def test_verb_slot_usage_and_round_trip(tmp_db):
    deck_id = database.get_or_create_deck("T")
    sentences = [
        {"position": 1, "sentence_zh": "Ella habló.", "word_ids": [],
         "verb_slot": "ind_pret:3s", "grammar_hint": "Indefinido · 3. Sg."},
        {"position": 2, "sentence_zh": "Ella habló otra vez.", "word_ids": [],
         "verb_slot": "ind_pret:3s", "grammar_hint": "Indefinido · 3. Sg."},
        {"position": 3, "sentence_zh": "La casa.", "word_ids": []},
    ]
    story_id = database.create_story("2026-01-01", "reading", deck_id, sentences, lang="es")
    database.create_story("2026-01-01", "reading", deck_id,
                          [{"position": 1, "sentence_zh": "Il parle.", "word_ids": [],
                            "verb_slot": "ind_pres:3s"}], lang="fr")

    usage = database.verb_slot_usage("es")
    assert set(usage) == {"ind_pret:3s"}
    count, last = usage["ind_pret:3s"]
    assert count == 2 and last
    assert database.verb_slot_usage("zh") == {}

    got = database.get_story_sentences(story_id)
    assert got[0]["verb_slot"] == "ind_pret:3s"
    assert got[0]["grammar_hint"] == "Indefinido · 3. Sg."
    assert got[2]["verb_slot"] is None


def test_surface_forms_includes_lexicon_forms():
    forms = database.surface_forms(None, "hablar", "es")
    assert forms == ["hablar"]  # no word_id -> unchanged short-circuit
    forms = database.surface_forms(999, "hablar", "es")
    assert {"hablar", "habló", "hablado"} <= set(forms)
    assert forms == sorted(forms, key=len, reverse=True)


# --- generate_story ----------------------------------------------------------

_FIXED = {1: {"slot": "ind_pret:3s", "form": "habló", "label": "Indefinido · 3. Sg."}}


@pytest.fixture
def _no_translation(monkeypatch):
    monkeypatch.setattr(ai, "_fill_translations", lambda parsed, progress_key=None, lang="zh": None)


def test_generate_story_es_uses_slot(tmp_db, _no_translation, monkeypatch):
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **kw: dict(_FIXED))
    cards = [_card(1, "hablar"), _card(2, "casa")]
    with patch("ai._call_api", return_value="1. Ayer ella habló con su madre.\n2. La casa es grande."):
        sentences, prompt = ai.generate_story(cards, lang="es")
    assert 'hablar → write exactly "habló" (Indefinido (preterite), 3rd person singular)' in prompt
    assert "marked with →" in prompt
    assert sentences[0]["verb_slot"] == "ind_pret:3s"
    assert sentences[0]["grammar_hint"] == "Indefinido · 3. Sg."
    assert "verb_slot" not in sentences[1]


def test_generate_story_es_wrong_form_keeps_card_without_slot(tmp_db, _no_translation, monkeypatch):
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **kw: dict(_FIXED))
    cards = [_card(1, "hablar"), _card(2, "casa")]
    with patch("ai._call_api", return_value="1. Ella habla mucho.\n2. La casa es grande."):
        sentences, _prompt = ai.generate_story(cards, lang="es")
    assert sentences[0]["word_ids"] == [1]
    assert "verb_slot" not in sentences[0] and "grammar_hint" not in sentences[0]


def test_generate_story_fr_prompt_has_no_slot_lines(_no_translation):
    cards = [_card(1, "parler"), _card(2, "maison")]
    with patch("ai._call_api", return_value="1. Il aime parler.\n2. La maison est grande."):
        sentences, prompt = ai.generate_story(cards, lang="fr")
    assert "→" not in prompt and "write exactly" not in prompt
    assert all("verb_slot" not in s for s in sentences)


# --- practice counts in the conjugation table (#1356) ---------------------------

@pytest.mark.parametrize("label,code", [
    ("Presente", "ind_pres"),
    ("Pretérito perfecto", "perf"),
    ("Pretérito indefinido", "ind_pret"),
    ("Indefinido", "ind_pret"),
    ("Imperfecto", "ind_impf"),
    ("Pretérito imperfecto", "ind_impf"),
    ("Futuro", "ind_fut"),
    ("Futuro simple", "ind_fut"),
    ("Condicional", "ind_cond"),
    ("Condicional simple", "ind_cond"),
    ("Presente de subjuntivo", "subj_pres"),
    ("Subjuntivo presente", "subj_pres"),
    ("Imperfecto de subjuntivo", "subj_impf"),
    ("Pluscuamperfecto", None),
    ("Pretérito anterior", None),
    ("Futuro perfecto", None),
    ("Condicional compuesto", None),
    ("Futuro de subjuntivo", None),
    ("Imperativo", None),
    ("Participio", None),
    ("Gerundio", None),
    ("", None),
])
def test_tense_code_for_label(label, code):
    assert verb_slots.tense_code_for_label(label) == code


@pytest.mark.parametrize("label,code", [
    ("yo", "1s"), ("tú", "2s"), ("él/ella/usted", "3s"), ("nosotros/as", "1p"),
    ("vosotros/as", "2p"), ("ellos/ellas/ustedes", "3p"), ("Ella", "3s"),
    ("", None), ("Gerundio", None), (None, None),
])
def test_person_code_for_label(label, code):
    assert verb_slots.person_code_for_label(label) == code


def test_tense_is_irregular_derivations(monkeypatch):
    assert verb_slots.tense_is_irregular("ir", "ind_pret", "es") is True
    assert verb_slots.tense_is_irregular("hablar", "ind_pret", "es") is False
    # conditional follows the future, subjunctives follow ind_pres / ind_pret
    monkeypatch.setattr(verb_slots, "irregular_tenses", lambda lemma, lang: ["ind_fut"])
    assert verb_slots.tense_is_irregular("x", "ind_cond", "es") is True
    assert verb_slots.tense_is_irregular("x", "subj_pres", "es") is False
    monkeypatch.setattr(verb_slots, "irregular_tenses", lambda lemma, lang: ["ind_pres", "ind_pret"])
    assert verb_slots.tense_is_irregular("x", "subj_pres", "es") is True
    assert verb_slots.tense_is_irregular("x", "subj_impf", "es") is True
    assert verb_slots.tense_is_irregular("x", "ind_cond", "es") is False


def test_tense_is_irregular_perfect_uses_participle(monkeypatch):
    orig = lexicon.form_for
    monkeypatch.setattr(lexicon, "form_for", lambda lemma, t, p, lang: (
        "hecho" if (lemma, t) == ("hacer", "part") else orig(lemma, t, p, lang)))
    assert verb_slots.tense_is_irregular("hacer", "perf", "es") is True
    assert verb_slots.tense_is_irregular("hablar", "perf", "es") is False
    assert verb_slots.tense_is_irregular("comer", "perf", "es") is False  # no participle = regular
    assert verb_slots.tense_is_irregular("unknown", "perf", "es") is False


def test_practice_counts_removed():
    # replaced by conjugation patterns (#1395, tests/test_conj_patterns.py)
    assert not hasattr(verb_slots, "practice_counts")
    assert not hasattr(database, "verb_slot_rows")


# --- tense signal words + LLM German translation (#1481) ----------------------

def test_generate_story_es_tense_context_and_llm_translation(tmp_db, _no_translation, monkeypatch):
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **kw: dict(_FIXED))
    cards = [_card(1, "hablar"), _card(2, "casa")]
    calls = []

    def fake(model, messages, max_tokens, purpose, **kw):
        calls.append((purpose, messages[0]["content"]))
        if purpose == "tense_translate":
            return ('[{"index": 1, "de": "Gestern hat sie mit ihrer Mutter gesprochen.", '
                    '"why": "**ayer** = abgeschlossener Zeitpunkt."}]')
        return "1. Ayer ella habló con su madre.\n2. La casa es grande."

    with patch("ai._call_api", side_effect=fake):
        sentences, prompt = ai.generate_story(cards, lang="es")
    assert "— context: one completed action" in prompt
    assert "ONLY natural choice" in prompt
    assert [c[0] for c in calls] == ["story", "tense_translate"]
    tprompt = calls[1][1]
    assert "Ayer ella habló con su madre." in tprompt and "La casa" not in tprompt
    assert "gestern" in tprompt and "Imperfecto" not in tprompt  # only tenses present
    assert sentences[0]["sentence_de"] == "Gestern hat sie mit ihrer Mutter gesprochen."
    assert sentences[0]["tense_reason"] == "**ayer** = abgeschlossener Zeitpunkt."
    assert "tense_reason" not in sentences[1]
    assert "sentence_de" not in sentences[1] or sentences[1]["sentence_de"] != sentences[0]["sentence_de"]


def test_tense_translation_failure_keeps_google(tmp_db, monkeypatch):
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **kw: dict(_FIXED))

    def fill(parsed, progress_key=None, lang="zh"):
        for s in parsed:
            s["sentence_de"] = "GOOGLE"
    monkeypatch.setattr(ai, "_fill_translations", fill)

    def fake(model, messages, max_tokens, purpose, **kw):
        if purpose == "tense_translate":
            raise RuntimeError("down")
        return "1. Ayer ella habló con su madre.\n2. La casa es grande."

    with patch("ai._call_api", side_effect=fake):
        sentences, _ = ai.generate_story([_card(1, "hablar"), _card(2, "casa")], lang="es")
    assert [s["sentence_de"] for s in sentences] == ["GOOGLE", "GOOGLE"]


def test_tense_cues_off_keeps_old_behaviour(tmp_db, _no_translation, monkeypatch):
    import conj_patterns
    conj_patterns.save_settings({"tense_cues": False})
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **kw: dict(_FIXED))
    purposes = []

    def fake(model, messages, max_tokens, purpose, **kw):
        purposes.append(purpose)
        return "1. Ayer ella habló con su madre.\n2. La casa es grande."

    with patch("ai._call_api", side_effect=fake):
        _, prompt = ai.generate_story([_card(1, "hablar"), _card(2, "casa")], lang="es")
    assert "context:" not in prompt and "ONLY natural choice" not in prompt
    assert purposes == ["story"]


def test_translate_tense_sentences_parses_and_drops_bad_rows():
    items = [{"sentence": "Ayer comí.", "slot": "ind_pret:1s"},
             {"sentence": "Siempre comía.", "slot": "ind_impf:1s"}]
    reply = ('```json\n[{"index": 2, "de": "Früher habe ich immer gegessen.", "why": "siempre"}, '
             '{"index": 9, "de": "x"}, {"index": 1, "de": "  "}]\n```')
    with patch("ai._call_api", return_value=reply):
        assert ai.translate_tense_sentences(items) == [
            None, {"de": "Früher habe ich immer gegessen.", "why": "siempre"}]
    with patch("ai._call_api", return_value='[{"index": 1, "de": "Gestern aß ich."}]'):
        assert ai.translate_tense_sentences(items)[0] == {"de": "Gestern aß ich.", "why": ""}
    with patch("ai._call_api", return_value="kein json"):
        assert ai.translate_tense_sentences(items) == [None, None]


def test_tense_reason_is_stored_and_read_back(tmp_db):
    import database
    deck = database.get_or_create_deck("ReasonDeck")
    sid = database.create_story("2026-11-07", "creating", deck, [
        {"position": 0, "sentence_zh": "Ayer comí.", "word_ids": [], "tokens": [],
         "verb_slot": "ind_pret:1s", "tense_reason": "**ayer** → Indefinido"}])
    rows = database.get_story_sentences(sid)
    assert rows[0]["tense_reason"] == "**ayer** → Indefinido"


def test_presente_progresivo_target_forms():
    """#1606: prog = estar (present) + gerund; composed like perf."""
    import copy
    lex = copy.deepcopy(LEXICON)
    lex["lemmas"]["decir"] = _verb("to say")
    lex["verbs"]["hablando"] = [["hablar", "ger", ""]]
    lex["verbs"]["diciendo"] = [["decir", "ger", ""]]
    lex["verbs"]["quejando"] = [["quejar", "ger", ""]]
    lexicon.inject("es", lex)
    assert verb_slots.target_form("hablar", "prog", "1s", "es") == "estoy hablando"
    assert verb_slots.target_form("decir", "prog", "3s", "es") == "está diciendo"
    assert verb_slots.target_form("quejarse", "prog", "1s", "es") == "me estoy quejando"
    assert lexicon.slot_label("prog", "2s") == "Presente progresivo · 2. Sg."
    assert verb_slots.tense_code_for_label("Presente progresivo") == "prog"
    assert "prog" in verb_slots.config("es")["tenses"]


def test_negative_imperative_target_forms():
    """#1580: Imperativo negativo = "no" + Subjuntivo presente, no yo."""
    import copy
    lex = copy.deepcopy(LEXICON)
    lex["verbs"]["hables"] = [["hablar", "subj_pres", "2s"], ["hablar", "imp_neg", "2s"]]
    lex["verbs"]["quejes"] = [["quejar", "subj_pres", "2s"], ["quejar", "imp_neg", "2s"]]
    lexicon.inject("es", lex)
    assert verb_slots.target_form("hablar", "imp_neg", "1s", "es") is None
    assert verb_slots.target_form("hablar", "imp_neg", "2s", "es") == "no hables"
    assert verb_slots.target_form("quejarse", "imp_neg", "2s", "es") == "no te quejes"
    assert "Imperativo negativo" in verb_slots.describe("imp_neg:3s")
