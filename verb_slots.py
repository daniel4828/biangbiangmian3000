"""Verb slot rotation for story sentences (#1295) — the language-independent
engine. Everything that depends on a language (endings, what is irregular,
compound tenses, labels) lives in verb_grammar/{lang}.py (#1717).

For Chinese, knowing a word = being able to use it. For Spanish, knowing "ir"
is not knowing "fui": a story that always shows verbs as infinitives never
practises conjugation. So each time a story sentence is generated for a verb
card we pick a (tense, person) SLOT and require the sentence to use exactly
that form. Slots are rotated by weighted fair rotation (#1306): the slot with
the smallest (times used + 1) / weight across ALL verbs wins (history =
story_sentences.verb_slot, no extra table), so the long-run share of a slot is
about its share of the total weight (tense weight x person weight, defaults
from corpus frequency, editable in Settings); weight 0 = never. Verbs keep
their three cards; nothing new is scheduled.

Slot codes are "tense:person" ("ind_pret:3s"). Tense codes are the lexicon's
(lexicon.py, #1293) plus the composed "perf" (haber + participle). Which
tenses/persons are enabled lives in languages.py ("verb_slots").

Reflexive infinitives (quejarse, #1301) are supported: the forms come from the
base verb (quejar) and the reflexive pronoun is put in front by person
("me quejé", "te quejas", "me he quejado").

Everything on the generation path is total: failures log a warning and degrade
to "no slots" (the story is generated as before).
"""
import json
import logging
import math
import random

import database
import languages
import lexicon
import verb_grammar
from verb_grammar import es as _es
from verb_grammar import labels
from verb_grammar.common import PERSONS, SEP as _SEP, norm_label as _norm_label  # noqa: F401

logger = logging.getLogger(__name__)


_PERSON_EN = {"1s": "1st person singular", "2s": "2nd person singular",
              "3s": "3rd person singular", "1p": "1st person plural",
              "2p": "2nd person plural", "3p": "3rd person plural"}


def config(lang: str) -> dict | None:
    """The language's "verb_slots" config, or None when the feature is off."""
    try:
        cfg = languages.get_lang_config(lang).get("verb_slots")
        return cfg if cfg and cfg.get("tenses") and cfg.get("persons") else None
    except Exception:
        return None


# Spanish names kept for existing callers and tests.
_IMP_PERSONS = _es.IMP_PERSONS
FORM_CARD_TENSES = _es.FORM_CARD_TENSES
FORM_CARD_ALL_TENSES = _es.FORM_CARD_ALL_TENSES
IRREGULAR_CARD_TENSES = _es.IRREGULAR_CARD_TENSES
# The "Zeit des Tages" (#1434, tense_focus.py) exists for Spanish only.
_FOCUS_LANG = "es"


def grammar(lang: str):
    """The language's grammar module (verb_grammar/), or None."""
    return verb_grammar.get(lang)


def expression_parts(word: str, lang: str) -> dict | None:
    """Split a multi-word verb expression ("tener éxito") into {"head", "clitic",
    "rest", "persons"}; None for anything else. Never raises."""
    g = grammar(lang)
    return g.expression_parts(word) if g else None


def is_slottable_verb(word: str, lang: str) -> bool:
    """True for a plain (or reflexive) infinitive the lexicon can conjugate, or a
    multi-word verb expression whose head verb it can (#1546)."""
    try:
        g = grammar(lang)
        if not g or not config(lang) or not lexicon.available(lang):
            return False
        w = (word or "").strip().lower()
        if not w:
            return False
        return g.is_verb(w) or (len(w.split()) > 1 and g.expression_parts(w) is not None)
    except Exception:
        return False


def target_form(lemma: str, tense: str, person: str, lang: str) -> str | None:
    """The exact string a sentence must contain for this slot, or None."""
    g = grammar(lang)
    return g.target_form(lemma, tense, person) if g else None


def regular_form(lemma: str, tense: str, person: str, lang: str = "es") -> str | None:
    """Rule-based regular form of an infinitive; None when there is none."""
    g = grammar(lang)
    return g.regular_form(lemma, tense, person) if g else None


def irregular_persons(lemma: str, tense: str, lang: str) -> list[str]:
    """Persons (PERSONS order) whose form does not SOUND regular (#1539), for a
    tense of the grammar's IRREGULAR_CARD_TENSES; [""] for an irregular form
    without persons (participle, gerund). Never raises."""
    g = grammar(lang)
    return g.irregular_persons(lemma, tense) if g else []


def tense_code_for_label(label, lang: str = "es") -> str | None:
    """Slot tense code of a free-text conjugation-table label, or None."""
    g = grammar(lang)
    return g.tense_code_for_label(label) if g else None


def person_code_for_label(label, lang: str = "es") -> str | None:
    """"yo" -> "1s", "nous" -> "1p", ... None if the label is no person pronoun."""
    g = grammar(lang)
    return g.person_code_for_label(label) if g else None


def base_verb(lemma: str, lang: str) -> str:
    """Lower-cased infinitive without the reflexive pronoun."""
    g = grammar(lang)
    return g.base_verb(lemma) if g else (lemma or "").strip().lower()


def is_verb_expression(word: str, lang: str = "es") -> bool:
    """True for a multi-word verb expression ("tener éxito", "estar orgulloso",
    "avoir besoin de"). Such expressions always count as regular verbs: no form
    cards, label "reg.", no red dots, plain person rotation — whatever their
    head verb is. A French reflexive infinitive ("se souvenir") is no
    expression. Never raises."""
    try:
        w = (word or "").strip().lower()
        return len(w.split()) > 1 and expression_parts(w, lang) is not None
    except Exception:
        return False


def head_verb(lemma: str, lang: str = "es") -> str:
    """The conjugated verb of a multi-word expression ("tener éxito" -> "tener",
    "darse cuenta de" -> "darse"); any other lemma unchanged (#1546)."""
    parts = expression_parts(lemma, lang)
    return parts["head"] if parts else lemma


def tense_context(slot: str, lang: str = "es") -> str:
    """English hint for the story prompt: which context makes this slot's tense
    the only natural one. '' for unknown tenses."""
    g = grammar(lang)
    return g.TENSE_CONTEXT.get((slot or "").partition(":")[0], "") if g else ""


def tense_cue_de(slot: str, lang: str = "es") -> str:
    """English instruction for the German translation of a sentence in this
    slot's tense. '' for unknown tenses."""
    g = grammar(lang)
    return g.TENSE_CUE_DE.get((slot or "").partition(":")[0], "") if g else ""


def describe(slot: str, lang: str = "es") -> str:
    """English description for the prompt: "Indefinido (preterite), 3rd person singular"."""
    g = grammar(lang)
    tense, _, person = (slot or "").partition(":")
    name = g.TENSE_EN.get(tense, tense) if g else tense
    if not person:  # participle / gerund: no person
        return name
    persons = g.IMP_PERSON_EN if g and tense in IMPERATIVE_TENSES else _PERSON_EN
    return f"{name}, {persons.get(person, person)}"


# ---------------------------------------------------------------------------
# Irregular-verb form cards (#1296)
#
# One CARD per (irregular verb, irregular tense) — "tener · Indefinido" — not
# one per person. The card is a plain `entries` row (note_type 'grammar'); the
# PERSON rotates inside it via assign_slots(): every story sentence for the card
# uses another person of that tense, least-used first. Irregularity is DERIVED
# (lexicon forms vs. rule-generated regular forms), never hand-listed.
# ---------------------------------------------------------------------------

def card_irregular_persons(lemma: str, tense: str, lang: str) -> list[str]:
    """irregular_persons() restricted to the persons a form card asks
    (the grammar's CARD_PERSONS). The conjugation table keeps using irregular_persons().
    Never raises."""
    g = grammar(lang)
    if not g:
        return []
    allowed = g.CARD_PERSONS.get(tense)
    irr = irregular_persons(lemma, tense, lang)
    return [p for p in irr if p in allowed] if allowed else irr


def irregular_form_tenses(lemma: str, lang: str) -> list[str]:
    """Tenses of IRREGULAR_CARD_TENSES in which the verb has irregular persons
    a form card asks — the tenses that get a form card. Imperativo only counts
    when the tú form is irregular (#1706). Never raises."""
    g = grammar(lang)
    return [t for t in g.IRREGULAR_CARD_TENSES
            if card_irregular_persons(lemma, t, lang)] if g else []


def irregular_tenses(lemma: str, lang: str) -> list[str]:
    """Tenses (FORM_CARD_TENSES order) in which any lexicon form sounds
    different from the regular formation (persons the lexicon lacks are
    skipped).

    Only pronunciation counts (#1539): spelling changes such as busqué, cojo,
    leyó are regular. Stem changes (resuelvo), yo-go (tengo) and strong
    preterites (tuve) are irregular. Never raises."""
    g = grammar(lang)
    return [t for t in g.FORM_CARD_TENSES if irregular_persons(lemma, t, lang)] if g else []


def verb_regularity(lemma: str, lang: str) -> str | None:
    """"regular" / "irregular" for a verb headword, None when it is no verb
    the lexicon knows (#1315: Etikett "reg."/"irreg." auf der Karte).

    "irregular" iff the verb has an irregular tense that gets a form card
    (irregular_form_tenses(); pronunciation only, #1539). Never raises."""
    try:
        g = grammar(lang)
        if not g:
            return None
        if is_verb_expression(lemma, lang):  # Verbausdruck zählt als regelmäßig
            return "regular"
        lemma = g.base_verb(lemma)  # Reflexiv (rendirse): Grundverb gilt (#1352)
        if not any(lexicon.form_for(lemma, t, p, lang)
                   for t in g.FORM_CARD_TENSES for p in PERSONS):
            return None
        return "irregular" if irregular_form_tenses(lemma, lang) else "regular"
    except Exception as e:
        logger.debug("verb_regularity(%r) failed — %s", lemma, e)
        return None


def form_card_word(lemma: str, tense: str, lang: str = "es") -> str:
    """Headword of a form card: ("tener", "ind_pret") -> "tener · Indefinido"."""
    return f"{lemma}{_SEP}{labels.tense(tense, lang)}"


def _split_form_card(word: str, lang: str | None) -> tuple[str, str, str] | None:
    """(lemma, tense, lang) of a form-card headword. Without `lang` the tense
    label decides: no label belongs to two languages (verb_grammar/labels.py)."""
    if not word or _SEP not in word:
        return None
    lemma, _, label = word.partition(_SEP)
    lemma, label = lemma.strip().lower(), label.strip()
    if not lemma:
        return None
    for code in ((lang,) if lang else verb_grammar.langs()):
        g = grammar(code)
        if not g or g.expression_parts(lemma) or len(g.base_verb(lemma).split()) != 1:
            continue
        for tense in g.PARSE_TENSES:
            if labels.tense(tense, code) == label:
                return lemma, tense, code
    return None


def form_card_lang(word: str) -> str | None:
    """Language of a form-card headword, None for any other word. Never raises."""
    try:
        split = _split_form_card(word, None)
        return split[2] if split else None
    except Exception:
        return None


def parse_form_card(word: str, lang: str | None = None) -> tuple[str, str] | None:
    """Inverse of form_card_word(): "tener · Indefinido" -> ("tener", "ind_pret").

    None unless the pattern matches, the label maps back to a form-card tense of
    `lang` (None = any language; old cards must keep parsing), and the verb has
    a form in that tense. Never raises."""
    try:
        split = _split_form_card(word, lang)
        if split is None:
            return None
        lemma, tense, code = split
        g = grammar(code)
        probe = "" if tense in g.NO_PERSON_TENSES else ("2s" if tense == "imp_aff" else "1s")
        if target_form(lemma, tense, probe, code) is None and (
                probe != "1s" or target_form(lemma, tense, "3s", code) is None):
            return None
        return lemma, tense
    except Exception:
        return None


def split_form_card_word(word: str, lang: str | None = None) -> tuple[str, str] | None:
    """Like parse_form_card() but without the "verb has this form" check: only
    the headword shape "lemma · Label" with a known tense label. Lets the
    migration (#1539) recognise cards whose tense the lexicon cannot conjugate.
    Never raises."""
    try:
        split = _split_form_card(word, lang)
        return split[:2] if split else None
    except Exception:
        return None


def form_card_persons(lemma: str, tense: str, lang: str) -> list[str]:
    """The persons a form card rotates over: the irregular ones; when the tense
    has none (old cards in a regular tense) every person with a form. part/ger:
    [""] (one form). Never raises."""
    try:
        g = grammar(lang)
        if not g:
            return []
        if tense in g.NO_PERSON_TENSES:
            return [""] if target_form(lemma, tense, "", lang) else []
        irr = card_irregular_persons(lemma, tense, lang)
        if irr:
            return irr
        persons = g.CARD_PERSONS.get(tense) or PERSONS
        return [p for p in persons if target_form(lemma, tense, p, lang)]
    except Exception:
        return []


def pattern_note(lemma: str, tense: str, row: list[str], lang: str) -> str:
    """Short German explanation of what is irregular (heuristic). Never raises."""
    try:
        g = grammar(lang)
        return g.pattern_note(lemma, tense, row) if g else ""
    except Exception:
        return ""


def irregular_card_plan(lemma: str, lang: str) -> list[dict]:
    """The form cards a verb should have (#1539): one per tense of
    irregular_form_tenses(), as [{lemma, tense, word_zh, persons, note_de}].
    [] for non-verbs, verbs without
    irregular forms and languages without verb grammar. Never raises."""
    out: list[dict] = []
    try:
        lemma = (lemma or "").strip().lower()
        g = grammar(lang)
        if not g or not lemma or is_verb_expression(lemma, lang):
            return []
        # Reflexive verbs (rendirse) are judged by the base verb (#1301).
        if not g.has_verb_pos(lemma):
            return []
        for tense in irregular_form_tenses(lemma, lang):
            row = [target_form(lemma, tense, p, lang) for p in PERSONS]
            out.append({"lemma": lemma, "tense": tense,
                        "word_zh": form_card_word(lemma, tense, lang),
                        "persons": card_irregular_persons(lemma, tense, lang),
                        "note_de": pattern_note(lemma, tense, row, lang)})
    except Exception as e:
        logger.warning("irregular_card_plan failed — %s", type(e).__name__)
        logger.debug("irregular_card_plan(%r) failure detail: %s", lemma, e)
    return out


# ---------------------------------------------------------------------------
# Slot weights (#1306)
#
# Not every slot is equally worth drilling: "seréis" is far rarer than "habla".
# Config carries default weights (languages.py); Settings can override them
# (app_settings JSON). A slot's weight = tense weight x person weight; form
# cards (fixed tense) use the person weight only.
# ---------------------------------------------------------------------------

SETTING_KEY = "es_verb_slot_weights"  # Spanish; see setting_key()
MAX_WEIGHT = 1000
_FALLBACK_TENSE_WEIGHTS = {"ind_cond": 3.0}


def setting_key(lang: str) -> str:
    """app_settings key of the language's weight override."""
    return f"{lang}_verb_slot_weights"


def default_weights(lang: str) -> dict:
    """{"tenses": {code: w}, "persons": {code: w}} from the config, in config
    order. Codes without a configured weight get 1.0. {} when the feature is off."""
    cfg = config(lang)
    if not cfg:
        return {}
    tw, pw = cfg.get("tense_weights") or {}, cfg.get("person_weights") or {}
    out = {
        "tenses": {t: float(tw.get(t, _FALLBACK_TENSE_WEIGHTS.get(t, 1.0))) for t in cfg["tenses"]},
        "persons": {p: float(pw.get(p, 1.0)) for p in cfg["persons"]},
    }
    # Imperative persons (#1605) are editable too: key "imp_persons", only for
    # languages that configure imperative_person_weights.
    iw = cfg.get("imperative_person_weights")
    g = grammar(lang)
    if iw and g is not None:
        out["imp_persons"] = {p: float(iw.get(p, 1.0)) for p in g.IMP_PERSONS
                              if p in cfg["persons"]}
    return out


IMPERATIVE_TENSES = ("imp_aff", "imp_neg")


def person_weight(person_weights: dict, tense: str, person: str, lang: str = "es",
                  imp_weights: dict | None = None) -> float:
    """Weight of `person` inside `tense` (#1605). Normally person_weights[person]
    (default 1.0). In the imperative there is no yo and 3s/3p mean usted/ustedes,
    so the imperative person weights apply instead (`imp_weights` = the editable
    weights(lang)["imp_persons"]; None = the configured
    `imperative_person_weights`), rescaled so
    their sum over the imperative persons equals the sum of the general weights
    over the same persons: the imperative's overall share (tense weight x person
    weight) stays unchanged. Never raises (falls back to the general weight)."""
    pw = person_weights or {}
    plain = float(pw.get(person, 1.0))
    if tense not in IMPERATIVE_TENSES:
        return plain
    try:
        imp = imp_weights or (config(lang) or {}).get("imperative_person_weights")
        if not imp:
            return plain
        persons = grammar(lang).IMP_PERSONS
        imp_sum = sum(float(imp.get(p, 1.0)) for p in persons)
        if imp_sum <= 0 or person not in persons:
            return plain
        general_sum = sum(float(pw.get(p, 1.0)) for p in persons)
        return float(imp.get(person, 1.0)) / imp_sum * general_sum
    except Exception as e:
        logger.warning("imperative person weight failed, using general weight — %s", e)
        return plain


def _valid_weight(v) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v) and 0 <= v <= MAX_WEIGHT)


def weights(lang: str) -> dict:
    """Effective weights: defaults overlaid with the stored override. Broken stored data is ignored with a warning. Never raises."""
    try:
        out = default_weights(lang)
        if not out:
            return out
        raw = database.get_app_setting(setting_key(lang))
        if not raw:
            return out
        try:
            stored = json.loads(raw)
        except ValueError:
            logger.warning("verb slot weights: stored value is not JSON, using defaults")
            return out
        if not isinstance(stored, dict):
            logger.warning("verb slot weights: stored value is not an object, using defaults")
            return out
        for part in [k for k in ("tenses", "persons", "imp_persons") if k in out]:
            sub = stored.get(part)
            if part == "imp_persons" and sub is None:
                continue  # stored before the imperative had its own weights
            if not isinstance(sub, dict):
                logger.warning("verb slot weights: %r missing or broken, using defaults", part)
                continue
            for code, v in sub.items():
                if code in out[part] and _valid_weight(v):
                    out[part][code] = float(v)
        return out
    except Exception as e:
        logger.warning("verb slot weights failed, using defaults — %s", e)
        try:
            return default_weights(lang)
        except Exception:
            return {}


def validate_weights(lang: str, data) -> dict:
    """Validate an API payload; return the full normalized set of floats.
    Raises ValueError with a readable reason."""
    defaults = default_weights(lang)
    if not defaults:
        raise ValueError(f"verb slot weights are not available for {lang!r}")
    if not isinstance(data, dict):
        raise ValueError("body must be an object with 'tenses' and 'persons'")
    out = {}
    for part in [k for k in ("tenses", "persons", "imp_persons") if k in defaults]:
        sub = data.get(part)
        if part == "imp_persons" and sub is None:
            sub = {}  # optional: older clients only send tenses + persons
        if not isinstance(sub, dict):
            raise ValueError(f"'{part}' must be an object")
        merged = dict(defaults[part])
        for code, v in sub.items():
            if code not in merged:
                raise ValueError(f"unknown {part[:-1]} code {code!r}")
            if not _valid_weight(v):
                raise ValueError(f"weight for {code!r} must be a number between 0 and {MAX_WEIGHT}")
            merged[code] = float(v)
        if not any(w > 0 for w in merged.values()):
            raise ValueError(f"at least one of the {part} needs a weight above 0")
        out[part] = merged
    return out


def _focus_tense() -> str | None:
    """Today's focus tense (Zeit des Tages, #1434) or None (off / failure)."""
    try:
        import tense_focus
        cur = tense_focus.current()
        return cur["tense"] if cur else None
    except Exception as e:
        logger.warning("tense focus unavailable, using the normal rotation — %s", e)
        return None


def focus_person_weights(lang: str) -> dict | None:
    """Person weights for Zeit-des-Tages mode (#1479): weights(lang)["persons"]
    (the editable "Verb slot weights", default = real usage frequency) when the
    setting "weighted_persons" is on, else None (= even rotation). Never raises."""
    try:
        import tense_focus
        if not tense_focus.settings().get("weighted_persons", True):
            return None
        return dict((weights(lang) or {}).get("persons") or {}) or None
    except Exception as e:
        logger.warning("person weights unavailable, rotating evenly — %s", e)
        return None


def focus_imp_weights(lang: str) -> dict | None:
    """The editable imperative person weights (weights(lang)["imp_persons"]) for
    Zeit-des-Tages mode, or None (= the configured defaults). Never raises."""
    try:
        return dict((weights(lang) or {}).get("imp_persons") or {}) or None
    except Exception as e:
        logger.warning("imperative person weights unavailable — %s", e)
        return None


def _assign_focus(cards: list[dict], focus_tense: str, lang: str) -> dict[int, dict]:
    """Slots in focus mode (#1434). Every card rotates over the persons on its
    OWN (#1475): the person this word has drilled least in the tense (its story
    history, main sentences + legacy Folgesätze rows), then the person given least often to
    the other cards of this story (so cards with the same history — e.g. form
    cards introduced together — differ), then the person least drilled over all
    words, then the oldest last use, then PERSONS order. Exception (#1440): a
    creating card of an irregular verb picks inside the persons of
    conj_patterns.focus_persons() (its irregularity type). Form cards keep their
    fixed tense. Cards with no form in the tense are left out (the caller uses
    the normal logic)."""
    out: dict[int, dict] = {}
    use_patterns = False
    try:
        import conj_patterns
        use_patterns = conj_patterns.settings(lang)["enabled"]
    except Exception as e:
        logger.warning("conjugation pattern settings unavailable — %s", e)
    usage_by_word: dict = {}
    try:
        ids = [c["word_id"] for c in cards if c.get("word_id") is not None]
        usage_by_word = database.verb_slot_usage_by_word(ids)
    except Exception as e:
        logger.warning("per-word slot usage unavailable — %s", e)
        usage_by_word = {}
    hist: dict = {}
    try:
        hist = database.verb_slot_usage(lang) or {}
    except Exception as e:
        logger.warning("slot history unavailable — %s", e)
    # Slots already handed to other cards of this story.
    local: dict[str, int] = {}

    pw = focus_person_weights(lang)
    imp_w = focus_imp_weights(lang)
    verb_mix = None
    try:
        import tense_focus
        verb_mix = tense_focus.verb_tense_weights()
    except Exception as e:
        logger.warning("verb tense weights unavailable — %s", e)
    local_tense: dict[str, int] = {}

    def pick_tense(lemma: str) -> str:
        """Non-form verbs with a tense mix: weighted fair rotation over the
        tenses (this story's picks first, then the global history), so the
        long-run share of a tense ~ its share of the weight."""
        opts = [t for t in verb_mix
                if any(target_form(lemma, t, x, lang) for x in PERSONS)]
        if not opts:
            return focus_tense

        def tkey(t: str):
            w = float(verb_mix[t])
            g = sum((c or 0) for slot, (c, _l) in hist.items()
                    if slot.partition(":")[0] == t)
            return (round((local_tense.get(t, 0) + 1) / w, 9),
                    round((g + 1) / w, 9), -w)
        return min(opts, key=tkey)

    def pick(avail: list[str], tense: str, usage: dict | None) -> str:
        usage = usage or {}
        if pw:
            def w(person: str) -> float:
                try:
                    return max(person_weight(pw, tense, person, lang, imp_w), 0.0)
                except (TypeError, ValueError):
                    return 1.0
            pool = [x for x in avail if w(x) > 0] or list(avail)

            def wkey(person: str):
                # (this word's uses + uses given to other cards of this story + 1)
                # / weight: long-run share of a person ~ its share of the weight
                slot = f"{tense}:{person}"
                wc, wlast = usage.get(slot) or (0, None)
                gc, _glast = hist.get(slot) or (0, None)
                weight = w(person) or 1e-9
                return (round(((wc or 0) + local.get(slot, 0) + 1) / weight, 9),
                        round(((gc or 0) + 1) / weight, 9), wlast or "",
                        PERSONS.index(person))
            return min(pool, key=wkey)

        def key(person: str):
            slot = f"{tense}:{person}"
            wc, wlast = usage.get(slot) or (0, None)
            gc, _glast = hist.get(slot) or (0, None)
            return (wc or 0, local.get(slot, 0), gc or 0, wlast or "",
                    PERSONS.index(person))
        return min(avail, key=key)

    for card in cards:
        word = card.get("word_zh") or ""
        parsed = parse_form_card(word, lang)
        if parsed:
            lemma, tense = parsed
        elif is_slottable_verb(word, lang):
            lemma = word.strip().lower()
            tense = pick_tense(lemma) if verb_mix else focus_tense
        else:
            continue

        def make_entry(person: str) -> dict | None:
            form = target_form(lemma, tense, person, lang)
            if not form:
                return None
            entry = {"slot": f"{tense}:{person}", "form": form,
                     "label": lexicon.slot_label(tense, person, lang)}
            if use_patterns:
                try:
                    pat = conj_patterns.pattern_for(lemma, tense, person, lang)
                    if pat:
                        entry["pattern"] = pat["key"]
                except Exception as e:
                    logger.warning("pattern of %r failed — %s", lemma, e)
            return entry

        usage = usage_by_word.get(card.get("word_id"))
        entry = None
        # A form card only rotates over its own (irregular) persons (#1539).
        if parsed:
            allowed = form_card_persons(lemma, tense, lang)
        else:
            allowed = list(PERSONS)
        # creating + irregular verb: the irregularity type picks the person (#1440)
        if (use_patterns and card.get("category") == "creating"
                and tense in conj_patterns.tenses(lang)):
            try:
                plan = [x for x in conj_patterns.focus_persons(lemma, tense, lang,
                                                               usage=usage, local=local,
                                                               weights=pw,
                                                               imp_weights=imp_w)
                        if x in allowed and target_form(lemma, tense, x, lang)]
            except Exception as e:
                logger.warning("focus persons of %r failed — %s", lemma, e)
                plan = []
            entry = make_entry(plan[0]) if plan else None
        if entry is None:
            avail = [x for x in allowed if target_form(lemma, tense, x, lang)]
            if len(avail) == 1:  # also the person-less participle/gerund ("")
                entry = make_entry(avail[0])
            elif avail:
                entry = make_entry(pick(avail, tense, usage))
        if entry:
            out[card["word_id"]] = entry
            local[entry["slot"]] = local.get(entry["slot"], 0) + 1
            if not parsed:
                local_tense[tense] = local_tense.get(tense, 0) + 1
    return out


def assign_slots(cards: list[dict], lang: str, usage: dict | None = None,
                 rng: random.Random | None = None,
                 weights: dict | None = None, conj_states: dict | None = None,
                 today=None) -> dict[int, dict]:
    """Pick a slot for every slottable verb card: {word_id: {slot, form, label}}.

    Weighted fair rotation (#1306): the slot with the smallest
    (times used + 1) / weight wins, so the long-run share of a slot is about
    its share of the total weight; weight 0 = never. Ties -> larger weight,
    then least recently used (never used = oldest), then random. A slot's
    weight is tense weight x person weight; form cards (fixed tense) use the
    person weight only. `weights` = {"tenses": {...}, "persons": {...}}, default
    = weights(lang). The local count is bumped after each pick so one story
    spreads over several slots. Never raises.

    Conjugation patterns (#1395, switchable in Settings): before
    the rotation, a card gets (1) a slot whose conjugation PATTERN is due for
    review (each (pattern, mode) once per call), else (2) a slot of a not yet
    introduced pattern (not limited per day since #1401), else (3) the
    rotation above restricted to already introduced patterns. Mode: creating
    cards = "prod", reading/listening = "recog". `conj_states` ({(pattern, mode):
    row}) and `today` can be injected (tests);
    the planner is only active when they are given or `usage` is loaded from the
    database here (an injected `usage` = isolated rotation test, old behaviour).
    Any failure in the pattern logic logs a warning and falls back to the plain
    rotation. Entries then carry an extra "pattern" key.
    """
    try:
        cfg = config(lang)
        if not cfg:
            return {}
        # Zeit des Tages (#1434): one tense, fixed person order. Cards it cannot
        # serve (no form in that tense) go through the normal logic below.
        focus_result: dict[int, dict] = {}
        if lang == _FOCUS_LANG:
            focus = _focus_tense()
            if focus:
                focus_result = _assign_focus(cards, focus, lang)
                cards = [c for c in cards if c["word_id"] not in focus_result]
                if not cards:
                    return focus_result
        planner = None
        if (usage is None or conj_states is not None):
            try:
                import conj_patterns
                planner = conj_patterns.SlotPlanner.create(
                    lang, conj_states, today)
            except Exception as e:
                logger.warning("conjugation pattern planner unavailable — %s", e)
        if usage is None:
            usage = database.verb_slot_usage(lang)
        if weights is None:
            weights = globals()["weights"](lang)  # the parameter shadows the function
        w_tense = (weights or {}).get("tenses") or {}
        w_person = (weights or {}).get("persons") or {}
        w_imp = (weights or {}).get("imp_persons") or None
        rng = rng or random.Random()
        counts = {k: v[0] for k, v in usage.items()}
        last = {k: (v[1] or "") for k, v in usage.items()}
        slots = [f"{t}:{p}" for t in cfg["tenses"] for p in cfg["persons"]]

        result: dict[int, dict] = {}
        for card in cards:
            word = card.get("word_zh") or ""
            options = []
            parsed = parse_form_card(word, lang)
            if parsed:
                # Form card (#1296): the tense is fixed by the card, only the
                # person rotates; the enabled-tenses config does not apply.
                # Only its irregular persons (#1539).
                lemma, tense = parsed
                for person in form_card_persons(lemma, tense, lang):
                    form = target_form(lemma, tense, person, lang)
                    if form:
                        options.append((f"{tense}:{person}", form,
                                        person_weight(w_person, tense, person, lang, w_imp)))
            elif is_slottable_verb(word, lang):
                lemma = word.strip().lower()
                for slot in slots:
                    tense, _, person = slot.partition(":")
                    form = target_form(lemma, tense, person, lang)
                    if form:
                        options.append((slot, form,
                                        w_tense.get(tense, 1.0)
                                        * person_weight(w_person, tense, person, lang, w_imp)))
            else:
                continue
            options = [o for o in options if o[2] > 0]  # weight 0 = never
            if not options:
                continue

            pattern_of: dict[str, str | None] = {}
            chosen = None
            mode = None
            if planner is not None:
                try:
                    import conj_patterns
                    mode = conj_patterns.mode_for_category(card.get("category"))
                    for o in options:
                        tense, _, person = o[0].partition(":")
                        pat = conj_patterns.pattern_for(lemma, tense, person, lang)
                        pattern_of[o[0]] = pat["key"] if pat else None
                    chosen = planner.choose(
                        mode, [(o, pattern_of[o[0]]) for o in options], rng)
                except Exception as e:
                    logger.warning("conjugation pattern priority failed, "
                                   "using plain rotation — %s", e)
                    planner, chosen = None, None

            pool = options
            if chosen is None and planner is not None:
                # Stage 3: rotate only over patterns that are already introduced
                # (none introduced yet = all options, i.e. the old behaviour).
                introduced = [o for o in options
                              if planner.introduced(mode, pattern_of.get(o[0]))]
                pool = introduced or options

            def key(o):
                # rounded so float noise can't break ties
                return (round((counts.get(o[0], 0) + 1) / o[2], 9), -round(o[2], 9),
                        last.get(o[0], ""))
            if chosen is not None:
                (slot, form, _w), pattern_key = chosen
            else:
                best = min(key(o) for o in pool)
                tied = [o for o in pool if key(o) == best]
                slot, form, _w = rng.choice(tied)
                pattern_key = pattern_of.get(slot)
            counts[slot] = counts.get(slot, 0) + 1
            tense, _, person = slot.partition(":")
            entry = {"slot": slot, "form": form,
                     "label": lexicon.slot_label(tense, person, lang)}
            if planner is not None and pattern_key:
                entry["pattern"] = pattern_key
            result[card["word_id"]] = entry
        result.update(focus_result)
        return result
    except Exception as e:
        logger.warning("verb slot assignment failed — %s", e)
        return {}


# ---------------------------------------------------------------------------
# Label helpers for the conjugation table (#1356). The practice counts that used
# to live here were replaced by conjugation PATTERNS (conj_patterns.py, #1395).
# ---------------------------------------------------------------------------


def form_is_irregular(lemma: str, tense_label, person_label, form, lang: str) -> bool | None:
    """Does this one conjugation-table cell sound different from the regular
    formation (#1537)? None = no verdict. Verb expressions count as regular.
    Never raises."""
    try:
        g = grammar(lang)
        if not g:
            return None
        if is_verb_expression(lemma, lang):
            return False
        return g.form_is_irregular(lemma, tense_label, person_label, form)
    except Exception:
        return None


def tense_is_irregular(lemma: str, tense: str, lang: str) -> bool:
    """Is `tense` irregular for this verb? Reflexive verbs are judged by the
    base verb. Tenses of IRREGULAR_CARD_TENSES: irregular iff irregular_persons()
    is non-empty (pronunciation, #1539). The rest is derived: ind_cond follows
    ind_fut (same stem), subj_pres follows ind_pres (built on the yo-form),
    subj_impf follows ind_pret (built on the ellos-form); perf is irregular iff
    the participle is (missing participle = regular).
    Never raises (False on error)."""
    try:
        g = grammar(lang)
        if not g:
            return False
        lemma = g.base_verb(lemma)
        if tense in g.IRREGULAR_CARD_TENSES:
            return bool(irregular_persons(lemma, tense, lang))
        if tense == "perf":
            return bool(irregular_persons(lemma, "part", lang))
        if tense == "prog":  # estar + gerund: only the gerund can be irregular
            return bool(irregular_persons(lemma, "ger", lang))
        base = g.DERIVED_TENSE.get(tense, tense)
        return base in irregular_tenses(lemma, lang)
    except Exception:
        return False


def _slot_lemma(word_zh: str, lang: str) -> str | None:
    """The verb a story-sentence word stands for: a form card's lemma, or a
    slottable verb's (base) infinitive; None for any other word."""
    try:
        parsed = parse_form_card(word_zh, lang)
        if parsed:
            return base_verb(parsed[0], lang)
        if is_slottable_verb(word_zh, lang):
            return base_verb(head_verb(word_zh, lang), lang)
    except Exception:
        pass
    return None


def form_persons(word: str, lang: str) -> dict[str, list[str]]:
    """{lower-cased verb form: person codes} of a verb card's word (#1976), for
    the person in front of the German hint in the cloze blank. Imperative codes
    carry an "i" prefix ("i2s"). A form card only covers its own tense. {} for
    non-verbs. Never raises."""
    try:
        lemma = _slot_lemma(word, lang)
        g = grammar(lang)
        if not lemma or not g:
            return {}
        parsed = parse_form_card(word, lang)
        # A reflexive verb also has its own forms ("me suis souvenu": être).
        verbs = [lemma] + ([word] if not parsed and g.is_reflexive(word) else [])
        tenses = [parsed[1]] if parsed else list(labels.TENSE.get(lang, {}))
        out: dict[str, list[str]] = {}
        for tense in tenses:
            # imp_neg is spelled like the subjunctive: "que no hable" would read
            # as an imperative.
            if tense in g.NO_PERSON_TENSES or tense == "imp_neg":
                continue
            imp = tense == "imp_aff"
            for p in (g.IMP_PERSONS if imp else PERSONS):
                code = "i" + p if imp else p
                for verb in verbs:
                    f = target_form(verb, tense, p, lang)
                    if not f:
                        continue
                    codes = out.setdefault(f.lower(), [])
                    if code not in codes:
                        codes.append(code)
        return out
    except Exception as e:
        logger.debug("form_persons(%r) failed — %s", word, e)
        return {}


