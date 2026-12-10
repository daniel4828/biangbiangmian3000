"""Verb grammar per language (#1717).

The verb drill has two halves:
  * the ENGINE, the same for every language: verb_slots.py (which tense/person a
    story sentence drills, form cards), conj_patterns.py (second rating and its
    scheduler), irregular_cards.py;
  * the GRAMMAR of one language: the modules in this package. They know the
    endings, which forms are irregular, how compound tenses are built and what
    the tenses are called. Nothing outside this package may test for a language
    to decide a question of grammar.

Adding a language = es.py/fr.py as the template, one line in _MODULES, labels in
labels.py, "verb_slots" in languages.py and resources/{lang}-lexicon.json.gz.

Interface of get(lang) — every function is total (never raises):
    LANG, TENSE_EN, IMP_PERSON_EN, TENSE_CONTEXT, TENSE_CUE_DE
    FORM_CARD_TENSES, IRREGULAR_CARD_TENSES, PARSE_TENSES, CARD_PERSONS,
    IMP_PERSONS, NO_PERSON_TENSES, DERIVED_TENSE
    base_verb, is_reflexive, has_verb_pos, is_verb, expression_parts, target_form,
    regular_form, irregular_persons, form_is_irregular, pattern_note,
    tense_code_for_label, person_code_for_label

Interface of patterns(lang):
    TENSES, SPECIAL, REG_CLASSES, GROUPS, reg_label, verb_pattern,
    label_for_key, regular, lex_form, pattern_for, accent_only, stem_only
"""
import importlib

_MODULES = {"es": ("verb_grammar.es", "verb_grammar.es_patterns"),
            "fr": ("verb_grammar.fr", "verb_grammar.fr_patterns")}


def langs() -> tuple[str, ...]:
    """Languages that have verb grammar."""
    return tuple(_MODULES)


def has(lang) -> bool:
    return lang in _MODULES


def get(lang):
    """Grammar module of `lang`, or None."""
    names = _MODULES.get(lang)
    return importlib.import_module(names[0]) if names else None


def patterns(lang):
    """Conjugation-pattern module of `lang`, or None."""
    names = _MODULES.get(lang)
    return importlib.import_module(names[1]) if names else None
