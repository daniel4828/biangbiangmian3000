"""Language registry — the single source of truth for per-language behavior.

Every language the app supports gets one entry here. Adding a new language
means adding one dict entry (plus an importer YAML format if it needs one) —
no other module should hard-code language-specific values.

Consumers (wired up across PRs #428–#431, #803):
  - tts.py             → tts_voice
  - translator.py      → translator_source
  - routes/story.py    → tokenizer (jieba vs. whitespace)
  - ai.py               → prompt fragments (language_name, learner_level,
                          background_vocab, sentence_limit)
  - static/app.js       → features (which UI elements to show per deck)
  - zh_annotate.py       → annotator (which knowledge-base annotation
                          implementation a language uses; #803)
  - database/entries.py  → features.conjugation / .gender / .inflection
                          (whether entry_forms rows apply to this language)

Language family (issue #803)
-----------------------------
Chinese is structurally unlike anything else the app supports; French and
Spanish are structurally alike (and any future Romance language will be too).
Rather than repeat every shared field per language, each family has a base
dict (`_SINITIC_BASE` / `_ROMANCE_BASE`) that concrete languages spread into
their own entry (`{**_ROMANCE_BASE, "code": "fr", ...}`). `features` is
merged explicitly too — never let a child language's dict silently replace
the whole features block when it only means to override one flag.
"""

DEFAULT_LANG = "zh"

# ---------------------------------------------------------------------------
# Family bases — shared defaults for every language in that family. Concrete
# language entries below spread these in, then override the fields that make
# that specific language distinct (name, voice, level system, ...).
# ---------------------------------------------------------------------------

_SINITIC_BASE = {
    "family": "sinitic",
    # Which knowledge-base annotation implementation this language uses
    # (zh_annotate.py's zero-AI HSK-table + jieba + pypinyin pipeline is
    # Chinese-specific; Romance languages get a different implementation).
    "annotator": "zh",
    "tokenizer": "jieba",
    "features": {
        "pinyin": True,
        "characters": True,        # per-character breakdown (汉字)
        "measure_words": True,     # 量词
        "traditional": True,
        # kahneman/paste/contextsummary story modes are zh-only for now
        "extended_story_modes": True,
        # Morphology (issue #803): whether entry_forms rows apply.
        "conjugation": False,
        "gender": False,
        "inflection": False,
    },
}

_ROMANCE_BASE = {
    "family": "romance",
    "annotator": "romance",
    "tokenizer": "whitespace",
    "features": {
        "pinyin": False,
        "characters": False,
        "measure_words": False,
        "traditional": False,
        "extended_story_modes": False,
        # Morphology (issue #803): Romance languages conjugate verbs, mark
        # noun/adjective gender, and inflect for number/gender — all stored
        # in entry_forms (see docs/multilang.md).
        "conjugation": True,
        "gender": True,
        "inflection": True,
    },
}

LANGUAGES = {
    "zh": {
        **_SINITIC_BASE,
        "code": "zh",
        "name_en": "Mandarin Chinese",     # language name used inside AI prompts
        "name_native": "中文",
        # ── TTS ──
        "tts_voice": "zh-CN-XiaoxiaoNeural",   # edge-tts voice
        # ── Translation (deep-translator source code) ──
        "translator_source": "zh-CN",
        # ── Deck tree root for words added through the UI (issue #726) ──
        # Each language owns a parallel tree under 'All' whose decks carry that
        # lang, because every language filter in the app keys off decks.lang —
        # a French card in a zh deck is invisible under the fr tab and shows up
        # in the Chinese review queue instead.
        "deck_root": "Daily",
        # ── AI prompt fragments ──
        "level_system": "HSK",
        "learner_level": "HSK 4-5",            # the learner's level
        "background_vocab": "HSK 1-2",         # default level cap for non-target words
        "sentence_limit": "15 Chinese characters",
        # Filler sentence when the AI leaves a word out of a story (#1501).
        "fallback_sentence": "我学了{word}这个词。",
        # ── Language-specific features (drive schema usage + frontend UI) ──
        "features": {**_SINITIC_BASE["features"]},
    },
    "fr": {
        **_ROMANCE_BASE,
        "code": "fr",
        "name_en": "French",
        "name_native": "français",
        "tts_voice": "fr-FR-DeniseNeural",
        "translator_source": "fr",
        "deck_root": "Français",
        "level_system": "CEFR",
        "learner_level": "CEFR B1",            # Daniel's French level (2026-07-06)
        "background_vocab": "CEFR A1-A2",
        "sentence_limit": "12 words",
        "fallback_sentence": "J'ai appris le mot {word}.",
        "articles": {"m": "le", "f": "la"},  # elided to l' by article_for()
        # Verb slot rotation (#1717), same mechanism as Spanish. "perf" (Passé
        # composé) and "fut_prox" (aller + infinitive) are composed. No Passé
        # simple / Subjonctif imparfait: literary, only labelled when reading.
        "verb_slots": {
            "tenses": ["ind_pres", "perf", "ind_impf", "fut_prox", "ind_fut",
                       "ind_cond", "subj_pres", "imp_aff", "imp_neg"],
            "persons": ["1s", "2s", "3s", "1p", "2p", "3p"],
            # Relative weights (percent). Source: Lexique 3.83, film-subtitle
            # frequencies split over the readings of each form.
            "tense_weights": {"ind_pres": 55, "perf": 14, "ind_impf": 7, "fut_prox": 5,
                              "ind_fut": 4, "ind_cond": 3, "subj_pres": 5,
                              "imp_aff": 6, "imp_neg": 1.5},
            # Lexique, but tu and vous evened out (vous is also the polite form).
            "person_weights": {"3s": 42, "1s": 22, "2s": 14, "2p": 10, "3p": 7, "1p": 5},
            "imperative_person_weights": {"2s": 50, "2p": 35, "1p": 15},
        },
        "features": {**_ROMANCE_BASE["features"]},
    },
    "en": {
        "code": "en",
        "name_en": "English",
        "name_native": "English",
        "family": "germanic",
        "annotator": "romance",  # Shared Latin-script tokenizer and glosses
        "tokenizer": "whitespace",
        "tts_voice": "en-GB-SoniaNeural",
        "translator_source": "en",
        "deck_root": "English",
        "level_system": "CEFR",
        "learner_level": "CEFR A2",
        "background_vocab": "CEFR A1",
        "sentence_limit": "12 words",
        "fallback_sentence": "I learned the word {word}.",
        "features": dict.fromkeys(_ROMANCE_BASE["features"], False),
    },
    "es": {
        **_ROMANCE_BASE,
        "code": "es",
        "name_en": "Spanish",
        "name_native": "Español",
        "tts_voice": "es-DO-RamonaNeural",
        "translator_source": "es",
        "deck_root": "Español",
        "level_system": "CEFR",
        "learner_level": "CEFR A2",
        "background_vocab": "CEFR A1",
        "sentence_limit": "12 words",
        "fallback_sentence": "Aprendí la palabra {word}.",
        # Definite article by noun gender, shown in front of the headword in the
        # review card back and the word detail page (#1294: "la clima" errors
        # in the placement test).
        "articles": {"m": "el", "f": "la"},
        # Verb slot rotation (#1295): story sentences for verb cards must use a
        # specific (tense, person) form. Order: Presente -> Indefinido ->
        # Imperfecto -> Perfecto -> Futuro -> Subjuntivo presente/imperfecto
        # (#1301). "perf" is composed (haber + participle), "prog" too
        # (estar + gerund, #1606).
        "verb_slots": {
            "tenses": ["ind_pres", "ind_pret", "ind_impf", "perf", "ind_fut",
                       "subj_pres", "subj_impf", "ind_cond", "imp_aff",
                       "imp_neg", "prog"],
            "persons": ["1s", "2s", "3s", "1p", "2p", "3p"],
            # Relative weights (percent) for the slot rotation (#1306). Source:
            # doozan/spanish_data frequency.csv (OpenSubtitles) aggregated by
            # es-lexicon tags. Editable in Settings (app_settings override).
            "tense_weights": {"ind_pres": 62, "ind_pret": 14, "ind_impf": 8,
                              "subj_pres": 7, "ind_fut": 5, "perf": 4,
                              "subj_impf": 1.3, "ind_cond": 3,
                              # Imperativo (#1540): unambiguous imperative forms
                              # (ten, dime, ...) are ~5% of finite verb tokens,
                              # splitting ambiguous ones (mira, vamos) ~15%.
                              "imp_aff": 8,
                              # Imperativo negativo (#1580): no + Subjuntivo
                              # presente; much rarer than the affirmative.
                              "imp_neg": 2,
                              # Presente progresivo (#1606): estar + gerundio,
                              # common in speech.
                              "prog": 4},
            "person_weights": {"3s": 47, "1s": 22.5, "2s": 12, "3p": 11,
                               "1p": 7, "2p": 0.4},
            # Imperative persons (#1605): there is no yo, and 3s/3p mean
            # usted/ustedes, so the general weights (3s = él, 47) would give
            # usted 61%. Used for imp_aff/imp_neg, rescaled so the imperative's
            # overall share stays unchanged (see verb_slots.person_weight).
            "imperative_person_weights": {"2s": 55, "3s": 20, "1p": 15,
                                          "3p": 10, "2p": 0},
        },
        "features": {**_ROMANCE_BASE["features"]},
    },
}

# Spanish feminine nouns that begin with a stressed /a/ take "el" in the
# singular ("el agua", but "las aguas" and "la otra agua"). Explicit list on
# purpose: the rule depends on stress, which can't be derived from spelling
# alone (la aguja, la ambulancia are unstressed and keep "la"). Only the
# unambiguous classics are listed; a word missing here just shows "la".
_ES_EL_FEMININE = frozenset({
    "agua", "águila", "alma", "arma", "área", "hambre", "hacha", "aula",
    "ala", "ave", "haba", "hada", "asma", "ancla", "arpa", "alba", "ánima",
})


def get_lang_config(lang: str | None) -> dict:
    """Return the config for `lang`, falling back to the default language.

    Unknown/legacy values fall back to zh so old rows can never crash the app.
    """
    return LANGUAGES.get(lang or DEFAULT_LANG, LANGUAGES[DEFAULT_LANG])


def is_valid_lang(lang: str | None) -> bool:
    return lang in LANGUAGES


# Artikelwörter, an denen ein bereits mit Artikel gespeicherter Lemma erkannt wird
_ARTICLE_WORDS = {"es": ("el", "la", "los", "las", "un", "una", "unos", "unas"),
                  "fr": ("le", "la", "les", "un", "une", "des")}


def article_for(word: str | None, gender: str | None, lang: str | None) -> str | None:
    """Definite article to show before a noun headword (#1294), or None.

    None when the language has no "articles" table, the gender is empty/unknown
    or the word is empty. "m"/"f" give the matching article; Spanish feminine
    nouns on the _ES_EL_FEMININE list take "el" (el agua). Any gender naming
    both ("mf", "m/f", "mfbysense") gives "el/la". Never raises: this runs on
    every word detail response and must not be able to break it.
    """
    try:
        articles = get_lang_config(lang).get("articles")
        g = (gender or "").strip().lower()
        w = (word or "").strip()
        if not articles or not g or not w:
            return None
        # Lemma schon mit Artikel gespeichert ("la ventaja") → nicht doppelt
        first = w.split(maxsplit=1)[0].lower()
        if " " in w and first in _ARTICLE_WORDS.get(lang, ()):
            return None
        has_m, has_f = "m" in g, "f" in g
        if lang == "fr" and (has_m or has_f):
            if w.lower().startswith(("l'", "l’")):
                return None
            from verb_grammar import fr  # lazy: elision rules incl. h aspiré
            if fr.elides(w):
                return "l'"
        if has_m and has_f:
            return f"{articles['m']}/{articles['f']}"
        if has_m:
            return articles["m"]
        if has_f:
            if (lang == "es" and w.lower() in _ES_EL_FEMININE):
                return articles["m"]
            return articles["f"]
        return None
    except Exception:
        return None


def fallback_sentence(word: str, lang: str | None) -> str:
    """Filler sentence for a word the AI left out of a story (#1501).

    Must be in the card's own language: the French filler used to land in
    Spanish decks. Form-card headwords ("creer · Subjuntivo presente") keep
    only the lemma — the tense label is not part of a sentence.
    """
    word = (word or "").split(" · ")[0].strip()
    template = get_lang_config(lang).get("fallback_sentence") or "{word}."
    return template.format(word=word)


def deck_root(lang: str | None) -> str:
    """Name of the language's top-level deck under 'All' (issue #726).

    zh keeps the historical 'Daily' root, so nothing about existing decks or
    their names changes; every other language gets its own parallel tree.
    """
    return get_lang_config(lang).get("deck_root", "Daily")
