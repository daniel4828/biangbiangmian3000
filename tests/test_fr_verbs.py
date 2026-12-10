"""French as a full verb language (#1717): grammar, patterns, form cards, API."""
import pytest
from fastapi.testclient import TestClient

import ai
import conj_patterns
import database
import database.core
import irregular_cards
import languages
import lexicon
import verb_grammar
import verb_slots
from verb_grammar import fr, labels

TENSES = languages.LANGUAGES["fr"]["verb_slots"]["tenses"]


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


@pytest.fixture
def client(tmp_db):
    import main
    return TestClient(main.app)


def _add(word, lang="fr", category="creating", **extra):
    wid = database.insert_word({"word_zh": word, "lang": lang, "note_type": "vocabulary",
                                "definition_de": "x", **extra})
    day = database.anki_today().isoformat()
    deck, _ = database.get_or_create_daily_deck(day, lang)
    leaf = database.get_or_create_category_decks(deck, day)
    database.insert_card(wid, category, leaf[category], state="new", due=day)
    return wid


@pytest.mark.parametrize("lemma,tense,person,form", [
    ("parler", "ind_pres", "1s", "parle"),
    ("parler", "perf", "1s", "ai parlé"),
    ("aller", "perf", "3s", "est allé"),
    ("venir", "perf", "3p", "sont venus"),
    ("parler", "fut_prox", "2s", "vas parler"),
    ("être", "ind_fut", "1p", "serons"),
    ("se souvenir", "ind_pres", "1s", "me souviens"),
    ("se souvenir", "perf", "2s", "t'es souvenu"),
    ("se souvenir", "imp_aff", "2s", "souviens-toi"),
    ("s'asseoir", "fut_prox", "1s", "vais m'asseoir"),
    ("s'asseoir", "ind_pres", "3p", "s'asseyent"),  # one paradigm only
    ("se heurter", "ind_pres", "1s", "me heurte"),  # h aspiré
    ("s'habiller", "ind_pres", "1s", "m'habille"),
    ("parler", "imp_aff", "2s", "parle"),
    ("parler", "imp_neg", "2s", "ne parle pas"),
    ("appeler", "imp_neg", "2p", "n'appelez pas"),
    ("se lever", "imp_neg", "2s", "ne te lève pas"),
    ("falloir", "ind_pres", "3s", "faut"),
    ("falloir", "ind_pres", "1s", None),
    ("avoir besoin de qch", "ind_pres", "1s", "ai besoin"),
    ("se rendre compte de", "perf", "1s", "me suis rendu compte"),
    ("maison", "ind_pres", "1s", None),
])
def test_target_form(lemma, tense, person, form):
    assert verb_slots.target_form(lemma, tense, person, "fr") == form


def test_only_sound_counts_as_irregular():
    for verb in ("parler", "finir", "vendre", "manger", "commencer", "acheter",
                 "appeler", "préférer", "payer"):
        assert verb_slots.irregular_card_plan(verb, "fr") == [], verb
        assert verb_slots.verb_regularity(verb, "fr") == "regular"
    plan = {p["tense"]: p for p in verb_slots.irregular_card_plan("venir", "fr")}
    assert list(plan) == ["ind_pres", "ind_fut", "part"]
    assert plan["ind_fut"]["word_zh"] == "venir · Futur simple"
    assert "subj_pres" in {p["tense"] for p in verb_slots.irregular_card_plan("aller", "fr")}
    assert "ind_impf" in {p["tense"] for p in verb_slots.irregular_card_plan("être", "fr")}


@pytest.mark.parametrize("lemma,tense,person,key", [
    ("parler", "ind_pres", "1s", "reg:ind_pres:er"),
    ("manger", "ind_pres", "1p", "irr:ind_pres:g_c"),
    ("manger", "ind_impf", "1p", "reg:ind_impf:all"),  # mangions
    ("appeler", "ind_pres", "1s", "irr:ind_pres:e_grave"),
    ("partir", "ind_pres", "1s", "irr:ind_pres:short_sg"),
    ("pouvoir", "ind_fut", "1s", "irr:ind_fut:rr"),
    ("aller", "perf", "1s", "irr:perf:etre"),
    ("se lever", "perf", "1s", "irr:perf:etre"),
    ("mettre", "perf", "1s", "irr:perf:s_t"),
    ("être", "imp_neg", "2s", "irr:imp_aff:subj"),
    ("refaire", "ind_pres", "2p", "verb:faire:ind_pres"),
])
def test_pattern_for(lemma, tense, person, key):
    pat = conj_patterns.pattern_for(lemma, tense, person, "fr")
    assert pat["key"] == key
    assert pat["label"] == conj_patterns.label_for_key(key, "fr") != key


def test_catalog():
    keys = [p["key"] for p in conj_patterns.catalog("fr")]
    assert len(keys) == len(set(keys)) > 40
    assert {"verb:être:ind_pres", "irr:perf:etre", "reg:subj_pres:er"} <= set(keys)


def test_every_frequent_verb_is_total():
    """No crash, no None hole for the 1500 most frequent verbs."""
    for lemma in lexicon.verb_lemmas("fr")[:1500]:
        if lexicon.form_for(lemma, "ind_pres", "1p", "fr") is None:
            continue
        for tense in ("ind_pres", "ind_impf", "ind_fut", "subj_pres"):
            for p in verb_slots.PERSONS:
                if verb_slots.target_form(lemma, tense, p, "fr"):
                    assert conj_patterns.pattern_for(lemma, tense, p, "fr"), (lemma, tense, p)


def test_stored_table_labels_are_understood():
    for label, code in [("présent", "ind_pres"), ("imparfait", "ind_impf"),
                        ("futur simple", "ind_fut"), ("conditionnel présent", "ind_cond"),
                        ("passé composé", "perf"), ("subjonctif présent", "subj_pres"),
                        ("plus-que-parfait", None), ("participe passé", None)]:
        assert verb_slots.tense_code_for_label(label, "fr") == code, label
    for label, code in [("je", "1s"), ("j'", "1s"), ("il/elle", "3s"), ("qu'il/elle", "3s"),
                        ("que je", "1s"), ("qu'ils/elles", "3p"), ("vous", "2p")]:
        assert verb_slots.person_code_for_label(label, "fr") == code, label


@pytest.mark.parametrize("lemma,tense,person,form,expected", [
    ("venir", "présent", "je", "viens", True),
    ("venir", "imparfait", "je", "venais", False),
    ("venir", "passé composé", "elles", "sont venues", True),
    ("aller", "passé composé", "nous", "sommes allés", False),
    ("manger", "présent", "nous", "mangeons", False),
    ("pouvoir", "subjonctif présent", "que je", "puisse", True),
    ("être", "impératif", "tu", "sois", True),
])
def test_form_is_irregular(lemma, tense, person, form, expected):
    assert verb_slots.form_is_irregular(lemma, tense, person, form, "fr") is expected


def test_form_card_headword_names_its_language():
    """A form card is recognised by its tense label alone, so no label may mean
    two languages."""
    seen = {}
    for lang in verb_grammar.langs():
        for code in verb_grammar.get(lang).PARSE_TENSES:
            label = labels.tense(code, lang)
            assert seen.setdefault(label, lang) == lang, label
    assert verb_slots.form_card_lang("venir · Présent") == "fr"
    assert verb_slots.form_card_lang("venir · Presente") == "es"


def test_tense_of_the_day_is_spanish_only(monkeypatch):
    monkeypatch.setattr(verb_slots, "_focus_tense", lambda: "ind_pret")
    cards = [{"word_id": i, "word_zh": w, "category": "creating"}
             for i, w in enumerate(["parler", "finir", "venir", "prendre"])]
    slots = verb_slots.assign_slots(cards, "fr", usage={})
    assert len(slots) == 4
    assert all(s["slot"].split(":")[0] in TENSES for s in slots.values())


def test_new_verb_gets_form_cards_and_view(client):
    wid = _add("venir")
    made = irregular_cards.create_cards_for_verb(wid)
    assert made == ["venir · Présent", "venir · Futur simple", "venir · Participe passé"]
    wid = database.get_word_by_zh("venir · Présent", "fr")["id"]
    entry = client.get(f"/api/word/{wid}").json()
    assert entry["form_lemma"] == "venir" and entry["form_tense"] == "Présent"
    assert entry["conjugation_row"].startswith("viens, viens, vient")
    # table built from the lexicon, irregular cells marked
    rows = {(r["tense"], r["person"]): r for r in entry["conjugations"]}
    assert rows[("présent", "je")]["irregular"] is True
    assert "irregular" not in rows[("imparfait", "je")]


def test_vocab_pause_is_per_language(tmp_db):
    wid = _add("venir")
    irregular_cards.create_cards_for_verb(wid)
    assert database.sync_irregular_vocab_pause(True, "es") == 0
    assert database.sync_irregular_vocab_pause(True, "fr") == 1
    assert database.sync_irregular_vocab_pause(False, "fr") == 1


def test_api(client):
    assert client.get("/api/zh/conj-settings").status_code == 404
    body = client.get("/api/fr/verb-slot-weights").json()
    assert list(body["weights"]["tenses"]) == TENSES
    assert body["labels"]["tenses"]["fut_prox"] == "Futur proche"
    # settings are stored per language
    assert client.put("/api/fr/conj-settings", json={"enabled": False}).json()["enabled"] is False
    assert client.get("/api/es/conj-settings").json()["enabled"] is True
    pats = client.get("/api/fr/conj-patterns").json()["patterns"]
    assert any(p["key"] == "irr:perf:etre" for p in pats)
    _add("venir")
    res = client.post("/api/fr/irregular-form-cards").json()
    assert len(res["created"]) == 3 and res["errors"] == []
    assert client.get("/api/es/irregular-form-cards").status_code == 405


def test_story_uses_the_exact_form(tmp_db, monkeypatch):
    monkeypatch.setattr(ai, "_fill_translations", lambda parsed, progress_key=None, lang="zh": None)
    monkeypatch.setattr(ai, "_retranslate_tense_sentences", lambda *a, **k: None)
    monkeypatch.setattr(verb_slots, "assign_slots", lambda cards, lang, **k: {
        7: {"slot": "ind_pres:1s", "form": "m'appelle", "label": "Présent · 1. Sg."}})
    seen = {}

    def fake(model, messages, *a, **k):
        seen.setdefault("prompt", messages[0]["content"])
        # typographic apostrophe, as models like to write it
        return "1. Bonjour, je m’appelle Léa."

    monkeypatch.setattr(ai, "_call_api", fake)
    out, _ = ai.generate_story([{"word_id": 7, "word_zh": "s'appeler"}], lang="fr")
    assert '"m\'appelle"' in seen["prompt"] and "Présent" in seen["prompt"]
    assert out[0]["verb_slot"] == "ind_pres:1s"


def test_reflexive_is_no_expression():
    assert fr.expression_parts("se souvenir") is None
    assert fr.is_verb("se souvenir")
    assert not verb_slots.is_verb_expression("se souvenir", "fr")
    assert verb_slots.is_verb_expression("avoir besoin de", "fr")
