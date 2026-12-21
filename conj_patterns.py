"""Conjugation PATTERNS and their scheduler (#1395).

A verb card's story sentence carries a (tense, person) slot
(verb_slots.py). Besides the vocabulary rating, the user rates the conjugation
(right/wrong). That rating does not belong to the verb but to the PATTERN the
concrete form follows: "tengo" (yo-go), "tuve" (strong preterite with -u-),
"hablo" (regular -ar present). A miss brings the same pattern back in a few
days with a different verb.

Pattern keys ("reg:…", "irr:…", "verb:…") and the classification belong to one
language: verb_grammar/{lang}_patterns.py. This module is the language-independent
scheduler around them.

Each pattern has two independent FSRS states (table conj_patterns): mode
"recog" (reading + listening cards) and "prod" (creating cards).

Classification is derived from the lexicon forms, never hand-listed. Everything
on the classification path is total: pattern_for() returns None instead of
raising.
"""
import json
import logging
import math
from datetime import date, timedelta

import database
import fsrs
import verb_grammar
import verb_slots

logger = logging.getLogger(__name__)

LANG = "es"  # default of the lang parameters; the engine serves every verb_grammar language
MODES = ("recog", "prod")
PERSONS = verb_slots.PERSONS

# Settings (app_settings). These are the Spanish keys; _key() derives the key of
# another language from them ("fr_conj_enabled").
KEY_ENABLED = "es_conj_enabled"
KEY_RETENTION = "es_conj_retention"
DEFAULT_RETENTION = 0.90
MIN_RETENTION, MAX_RETENTION = 0.80, 0.97
KEY_PULL_PER_DAY = "es_conj_pull_per_day"
KEY_NO_BURY = "es_conj_irregular_no_bury"
KEY_VOCAB_VISIBLE = "es_irregular_vocab_creating_visible"  # #1552, default off
KEY_PULL_BATCH = "es_conj_pull_batch"
# Tense signal words (#1481): story sentences carry a context that fixes the
# tense, and their German translation (LLM instead of Google) keeps it visible.
KEY_TENSE_CUES = "es_tense_cues"
DEFAULT_PULL_PER_DAY = 10
MAX_PULL_PER_DAY = 50


def mode_for_category(category) -> str:
    """Creating cards train production, reading + listening recognition."""
    return "prod" if category == "creating" else "recog"


def _key(const: str, lang: str) -> str:
    """Setting key of `lang`: "es_conj_enabled" -> "fr_conj_enabled"."""
    return lang + const[2:]


# ---------------------------------------------------------------------------
# Patterns (the classification itself lives in verb_grammar/{lang}_patterns.py)
# ---------------------------------------------------------------------------

def tenses(lang: str = LANG) -> tuple:
    """Tenses that have patterns."""
    p = verb_grammar.patterns(lang)
    return p.TENSES if p else ()


def pattern_for(lemma: str, tense: str, person: str, lang: str = LANG) -> dict | None:
    """{"key", "label", "kind"} of the pattern the form of `lemma` in (tense,
    person) follows; None for unknown verbs/tenses/languages or a missing form.
    Reflexive verbs and expressions are judged by the base verb. Never raises."""
    p = verb_grammar.patterns(lang)
    return p.pattern_for(verb_slots.head_verb(lemma, lang), tense, person) if p else None


def label_for_key(key: str, lang: str = LANG) -> str:
    """German label of a pattern key (the key itself when it can't be parsed)."""
    p = verb_grammar.patterns(lang)
    return p.label_for_key(key) if p else key


def slot_pattern(word_zh: str, slot: str, lang: str = LANG) -> dict | None:
    """Pattern of a story sentence's slot ("ind_pret:3s") for the card's word
    (plain infinitive or a form card like "tener · Indefinido"); None for any
    other word. Never raises."""
    try:
        lemma = verb_slots._slot_lemma(word_zh, lang)
        if not lemma or not slot:
            return None
        tense, _, person = slot.partition(":")
        return pattern_for(lemma, tense, person, lang)
    except Exception:
        return None


def focus_groups(lemma: str, tense: str, lang: str = LANG) -> list[list[str]]:
    """Person groups a creating card practises in Zeit-des-Tages mode (#1440),
    one group per pattern; the caller drills one person of every group
    (pick_person). Irregular groups first, then the regular contrast group, each
    in PERSONS order:
    - no irregular person (regular verb) -> [];
    - stem change only (#1470): every person is a stem + the regular ending of
      that person -> ONE group with all persons (the main
      sentence's person rotates through pick_person);
    - a single-verb pattern (kind "verb": ser, ir, ...) -> every person alone;
    - y_3rd: only persons whose form has a new "y" (leyó, creyeron) are the
      exception; accent-only persons (creíste) join the regular contrast group
      (creer ind_pret: [["3s","3p"],["1s","2s","1p","2p"]]);
    Never raises ([] on any failure)."""
    try:
        if verb_slots.is_verb_expression(lemma, lang):
            return []  # Verbausdrücke zählen als regelmäßig: normale Rotation
        lemma = verb_slots.head_verb(lemma, lang)  # expressions: head verb (#1546)
        pats = []
        for person in PERSONS:
            pat = pattern_for(lemma, tense, person, lang)
            if pat:
                pats.append((person, pat))
        if not any(x["kind"] != "regular" for _, x in pats):
            return []
        p = verb_grammar.patterns(lang)
        base = verb_slots.base_verb(lemma, lang)
        if p.stem_only(base, tense):
            return [[person for person, _ in pats]]
        if any(x["kind"] == "verb" for _, x in pats):
            return [[person] for person, _ in pats]
        irregular: dict[str, list[str]] = {}
        regular: list[str] = []
        for person, pat in pats:
            if pat["kind"] == "regular":
                regular.append(person)
            elif p.accent_only(pat["key"], base, tense, person):
                regular.append(person)
            else:
                irregular.setdefault(pat["key"], []).append(person)
        return [g for g in list(irregular.values()) + [regular] if g]
    except Exception as e:
        logger.warning("focus_groups failed — %s", type(e).__name__)
        logger.debug("focus_groups(%r, %r) failure detail: %s", lemma, tense, e)
        return []


def pick_person(group: list[str], tense: str, usage: dict | None = None,
                local: dict | None = None, weights: dict | None = None,
                lang: str = LANG, imp_weights: dict | None = None) -> str:
    """The person of `group` to drill next.

    Unweighted (weights None): fewest uses of the slot ("{tense}:{person}") in
    `usage` ({slot: (count, last_generated_at)}), then fewest picks of that slot
    in `local` ({slot: n}, the persons already given to other cards of the same
    story), then the oldest last use (never = oldest), then PERSONS order.
    Without usage/local that is the first person of the group.

    Weighted (#1479, `weights` = {person: weight}, e.g. verb_slots.weights()
    ["persons"]): smallest (uses + local picks + 1) / weight, so over time each
    person is drilled about as often as it occurs in real Spanish (él ~ half,
    vosotros rarely); weight 0 = never (unless the whole group is 0). Ties ->
    larger weight, oldest last use, PERSONS order.

    `local` matters because cards introduced together have the same history
    (#1438 introduces ~25 form cards of a tense on one day): without it every
    one of them got the same person in every story."""
    usage = usage or {}
    local = local or {}

    def idx(person: str) -> int:
        return PERSONS.index(person) if person in PERSONS else 99

    if weights:
        def w(person: str) -> float:
            try:
                return max(verb_slots.person_weight(weights, tense, person, lang,
                                                    imp_weights), 0.0)
            except (TypeError, ValueError):
                return 1.0
        pool = [p for p in group if w(p) > 0] or list(group)

        def wkey(person: str):
            slot = f"{tense}:{person}"
            count, last = usage.get(slot) or (0, None)
            weight = w(person) or 1e-9
            return (round(((count or 0) + local.get(slot, 0) + 1) / weight, 9),
                    -weight, last or "", idx(person))
        return min(pool, key=wkey)

    def key(person: str):
        slot = f"{tense}:{person}"
        count, last = usage.get(slot) or (0, None)
        return (count or 0, local.get(slot, 0), last or "", idx(person))

    return min(group, key=key)


def focus_persons(lemma: str, tense: str, lang: str = LANG,
                  usage: dict | None = None, local: dict | None = None,
                  weights: dict | None = None,
                  imp_weights: dict | None = None) -> list[str]:
    """One person per focus_groups() group, chosen by pick_person with the verb's
    own slot `usage` ({slot: (count, last)}; None = first person of each group)
    and the story-local picks `local`. [] for a regular verb (caller uses the
    person pointer)."""
    return [pick_person(g, tense, usage, local, weights, lang, imp_weights)
            for g in focus_groups(lemma, tense, lang)]


def catalog(lang: str = LANG) -> list[dict]:
    """Every pattern that can occur in the enabled tenses: regular keys, all
    irregular groups, and single-verb keys of the special verbs where they are
    irregular. [{key, label, kind, tense}], tense order of the config, then
    regular, group, verb."""
    g = verb_grammar.patterns(lang)
    if not g:
        return []
    try:
        cfg = verb_slots.config(lang)
        # imp_neg (#1580) shares another tense's patterns: none of its own
        enabled = [t for t in (cfg["tenses"] if cfg else g.TENSES)
                   if t in g.TENSES and t != "imp_neg"]
        out = []
        for tense in enabled:
            for cls in g.REG_CLASSES.get(tense, ()):
                out.append({"key": f"reg:{tense}:{cls}", "label": g.reg_label(tense, cls),
                            "kind": "regular", "tense": tense})
            for (t, group), label in g.GROUPS.items():
                if t == tense:
                    out.append({"key": f"irr:{tense}:{group}", "label": label,
                                "kind": "group", "tense": tense})
            seen = set()
            if tense == "perf":
                continue  # #1468: no single-verb patterns here (participle groups only)
            for base in g.SPECIAL:
                for person in PERSONS:
                    p = g.pattern_for(base, tense, person)
                    if p and p["kind"] == "verb" and p["key"] not in seen:
                        seen.add(p["key"])
                        out.append({**p, "tense": tense})
        return out
    except Exception as e:
        logger.warning("conj catalog failed — %s", e)
        return []


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def settings(lang: str = LANG) -> dict:
    """{"enabled", "desired_retention", "pull_per_day", "irregular_creating_unburied",
    "tense_cues"}; defaults when unset, unparsable stored
    values fall back to the default with a warning."""
    enabled, retention = True, DEFAULT_RETENTION
    raw = database.get_app_setting(_key(KEY_ENABLED, lang))
    if raw in ("0", "1"):
        enabled = raw == "1"
    raw = database.get_app_setting(_key(KEY_RETENTION, lang))
    if raw not in (None, ""):
        try:
            v = float(raw)
            if math.isfinite(v):
                retention = max(MIN_RETENTION, min(MAX_RETENTION, v))
        except ValueError:
            logger.warning("conj settings: bad retention %r, using default", raw)
    pull = DEFAULT_PULL_PER_DAY
    raw = database.get_app_setting(_key(KEY_PULL_PER_DAY, lang))
    if raw not in (None, ""):
        try:
            pull = max(0, min(MAX_PULL_PER_DAY, int(raw)))
        except ValueError:
            logger.warning("conj settings: bad pull_per_day %r, using default", raw)
    no_bury = database.get_app_setting(_key(KEY_NO_BURY, lang)) != "0"
    tense_cues = database.get_app_setting(_key(KEY_TENSE_CUES, lang)) != "0"
    return {"tense_cues": tense_cues,
            "enabled": enabled,
            "desired_retention": retention, "pull_per_day": pull,
            "irregular_creating_unburied": no_bury,
            "irregular_vocab_creating_visible":
                database.get_app_setting(_key(KEY_VOCAB_VISIBLE, lang)) == "1"}


def validate_settings(body) -> dict:
    """Validate a (partial) payload; returns only the given keys, normalized.
    Raises ValueError with a readable reason."""
    if not isinstance(body, dict):
        raise ValueError("body must be an object")
    known = {"enabled", "desired_retention", "pull_per_day",
             "irregular_creating_unburied", "tense_cues",
             "irregular_vocab_creating_visible"}
    unknown = sorted(set(body) - known)
    if unknown:
        raise ValueError(f"unknown setting(s): {', '.join(map(str, unknown))}")
    out = {}
    if "enabled" in body:
        v = body["enabled"]
        if isinstance(v, bool):
            out["enabled"] = v
        elif isinstance(v, int) and v in (0, 1):
            out["enabled"] = bool(v)
        else:
            raise ValueError("'enabled' must be true or false")
    if "tense_cues" in body:
        v = body["tense_cues"]
        if isinstance(v, bool):
            out["tense_cues"] = v
        elif isinstance(v, int) and v in (0, 1):
            out["tense_cues"] = bool(v)
        else:
            raise ValueError("'tense_cues' must be true or false")
    if "desired_retention" in body:
        v = body["desired_retention"]
        if (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                or not MIN_RETENTION <= v <= MAX_RETENTION):
            raise ValueError(
                f"'desired_retention' must be a number between {MIN_RETENTION} and {MAX_RETENTION}")
        out["desired_retention"] = float(v)
    if "pull_per_day" in body:
        v = body["pull_per_day"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_PULL_PER_DAY:
            raise ValueError(f"'pull_per_day' must be an integer between 0 and {MAX_PULL_PER_DAY}")
        out["pull_per_day"] = v
    if "irregular_creating_unburied" in body:
        v = body["irregular_creating_unburied"]
        if isinstance(v, bool):
            out["irregular_creating_unburied"] = v
        elif isinstance(v, int) and v in (0, 1):
            out["irregular_creating_unburied"] = bool(v)
        else:
            raise ValueError("'irregular_creating_unburied' must be true or false")
    if "irregular_vocab_creating_visible" in body:
        v = body["irregular_vocab_creating_visible"]
        if isinstance(v, bool):
            out["irregular_vocab_creating_visible"] = v
        elif isinstance(v, int) and v in (0, 1):
            out["irregular_vocab_creating_visible"] = bool(v)
        else:
            raise ValueError("'irregular_vocab_creating_visible' must be true or false")
    return out


def save_settings(clean: dict, lang: str = LANG) -> None:
    """Store the keys of a validate_settings() result."""
    if "enabled" in clean:
        database.set_app_setting(_key(KEY_ENABLED, lang), "1" if clean["enabled"] else "0")
    if "desired_retention" in clean:
        database.set_app_setting(_key(KEY_RETENTION, lang), repr(float(clean["desired_retention"])))
    if "pull_per_day" in clean:
        database.set_app_setting(_key(KEY_PULL_PER_DAY, lang), str(int(clean["pull_per_day"])))
    if "tense_cues" in clean:
        database.set_app_setting(_key(KEY_TENSE_CUES, lang), "1" if clean["tense_cues"] else "0")
    if "irregular_creating_unburied" in clean:
        database.set_app_setting(_key(KEY_NO_BURY, lang), "1" if clean["irregular_creating_unburied"] else "0")
    if "irregular_vocab_creating_visible" in clean:
        database.set_app_setting(
            _key(KEY_VOCAB_VISIBLE, lang), "1" if clean["irregular_vocab_creating_visible"] else "0")


def vocab_creating_visible(lang: str = LANG) -> bool:
    """Setting on -> the normal creating card of irregular verbs with form cards
    stays in the queue (#1552). Default off (hidden). Never raises."""
    try:
        return database.get_app_setting(_key(KEY_VOCAB_VISIBLE, lang)) == "1"
    except Exception:
        return False


def tense_cues_active(lang: str = LANG) -> bool:
    """Setting on (default) -> tense signal words in story sentences and an LLM
    German translation that keeps the tense (#1481). Never raises (False on
    error = Google-only translation, as before)."""
    try:
        return database.get_app_setting(_key(KEY_TENSE_CUES, lang)) != "0"
    except Exception:
        return False


def is_irregular_card_word(word_zh: str, lang: str = LANG) -> bool:
    """True for an irregular verb card (plain verb or a parsed form
    card); used by the bury rules (#1395). Never raises."""
    try:
        if not verb_grammar.has(lang):
            return False
        if verb_slots.parse_form_card(word_zh, lang):
            return True
        return verb_slots.verb_regularity(word_zh, lang) == "irregular"
    except Exception:
        return False


def irregular_no_bury_active(lang: str = LANG) -> bool:
    """Setting on (default) -> reading/listening must not bury creating of an
    irregular verb. Never raises (False on error = old behaviour)."""
    try:
        return bool(settings(lang)["irregular_creating_unburied"])
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------

_SNAPSHOT_FIELDS = ("state", "stability", "difficulty", "due", "last_review",
                    "reps", "lapses")


def _snapshot(row: dict | None) -> str | None:
    if row is None:
        return None
    return json.dumps({k: row.get(k) for k in _SNAPSHOT_FIELDS})


def _rate(base: dict | None, ok: bool, today: str, retention: float) -> dict:
    """Apply one rating (Good for ok, Again otherwise) to the state fields in
    `base` (None / state 'new' = never rated). Returns the new state fields."""
    w = fsrs.DEFAULT_WEIGHTS
    rating = 3 if ok else 1
    today_d = date.fromisoformat(today)
    reps = int((base or {}).get("reps") or 0) + 1
    lapses = int((base or {}).get("lapses") or 0)
    fresh = (base is None or base.get("state") in (None, "new")
             or base.get("stability") is None or base.get("difficulty") is None)
    if fresh:
        s = fsrs.init_stability(w, rating)
        d = fsrs.init_difficulty(w, rating)
    else:
        last = base.get("last_review")
        elapsed = max(0, (today_d - date.fromisoformat(last)).days) if last else 0
        s, d = fsrs.review_state(w, base["difficulty"], base["stability"], elapsed, rating)
        if not ok:
            lapses += 1
    if ok:
        state = "review"
        due = today_d + timedelta(days=fsrs.next_interval(s, retention))
    else:
        state = "learning"
        due = today_d + timedelta(days=1)
    return {"state": state, "stability": s, "difficulty": d, "due": due.isoformat(),
            "last_review": today, "reps": reps, "lapses": lapses}


def record(lang: str, pattern: str, mode: str, ok: bool, *, card_id=None,
           sentence_id=None, slot=None, lemma=None, form=None) -> dict:
    """Rate a pattern (ok = Good, otherwise Again), update its FSRS state and
    log it. Returns {"pattern", "label", "mode", "ok", "due", "state", "undo"}.

    Same-day rule: only the first rating of a day moves the state, except that
    a first success can still be corrected to a failure once (recomputed from
    the snapshot taken before that day's first rating)."""
    if mode not in MODES:
        raise ValueError(f"unknown conjugation mode {mode!r}")
    if not pattern:
        raise ValueError("pattern is required")
    ok = bool(ok)
    retention = settings(lang)["desired_retention"]
    today = database.anki_today().isoformat()
    row_before = database.get_conj_state(lang, pattern, mode)

    if row_before is not None and row_before.get("day") == today:
        if ok or row_before.get("day_failed"):
            row_after = dict(row_before)  # log only
        else:
            snap = json.loads(row_before["day_before"]) if row_before.get("day_before") else None
            row_after = {**row_before, **_rate(snap, False, today, retention),
                         "day_failed": 1}
    else:
        row_after = {
            "lang": lang, "pattern": pattern, "mode": mode,
            **_rate(row_before, ok, today, retention),
            "day": today, "day_before": _snapshot(row_before),
            "day_failed": 0 if ok else 1,
        }
    row_after.update({"lang": lang, "pattern": pattern, "mode": mode})
    database.save_conj_state(row_after)
    log_id = database.add_conj_log(lang, pattern, mode, ok, today, card_id=card_id,
                                   sentence_id=sentence_id, slot=slot, lemma=lemma,
                                   form=form)
    return {
        "pattern": pattern, "label": label_for_key(pattern, lang), "mode": mode, "ok": ok,
        "due": row_after["due"], "state": row_after["state"],
        "undo": {"lang": lang, "pattern": pattern, "mode": mode,
                 "row_before": row_before, "log_id": log_id},
    }


def undo_record(undo: dict) -> bool:
    """Revert one record(): restore the previous state row (delete it if the
    pattern was new) and drop the log row. Returns True when reverted. If the
    same (lang, pattern, mode) was rated again since (another tab), nothing is
    touched and False is returned: restoring the old row would drop that newer
    rating's effect from the state while its log row stays."""
    newest = database.newest_conj_log_id(undo["lang"], undo["pattern"], undo["mode"])
    if newest is not None and newest > undo["log_id"]:
        logger.info("conj undo skipped: pattern rated again since (lang=%s mode=%s)",
                    undo["lang"], undo["mode"])
        return False
    if undo.get("row_before") is None:
        database.delete_conj_state(undo["lang"], undo["pattern"], undo["mode"])
    else:
        database.save_conj_state(undo["row_before"])
    database.delete_conj_log(undo["log_id"])
    return True


# ---------------------------------------------------------------------------
# Status for the UI
# ---------------------------------------------------------------------------

def pattern_status(lang: str, key: str, mode: str, states: dict, stats: dict,
                   today: str) -> dict:
    """{"state", "due", "due_in_days", "interval_days", "reps", "lapses",
    "total", "correct"} of one (pattern, mode); never-rated = state "new"."""
    row = states.get((key, mode))
    st = stats.get((key, mode)) or {}
    state = (row or {}).get("state") or "new"
    due = row.get("due") if row and state != "new" else None
    due_in = interval = None
    try:
        if due:
            due_in = (date.fromisoformat(due) - date.fromisoformat(today)).days
            if row.get("last_review"):
                interval = (date.fromisoformat(due) - date.fromisoformat(row["last_review"])).days
    except ValueError:
        logger.warning("conj status: bad date in %s/%s", key, mode)
    return {"state": state, "due": due, "due_in_days": due_in, "interval_days": interval,
            "reps": int((row or {}).get("reps") or 0),
            "lapses": int((row or {}).get("lapses") or 0),
            "total": int(st.get("total") or 0), "correct": int(st.get("correct") or 0)}


# ---------------------------------------------------------------------------
# Pull-forward: a due pattern counts like a due card
# ---------------------------------------------------------------------------

def _word_pattern_keys(word_zh: str, cfg: dict, w_tense: dict, w_person: dict,
                       cache: dict, lang: str = LANG,
                       w_imp: dict | None = None) -> frozenset:
    """Pattern keys the verb card `word_zh` can produce in a story: the same
    option set as verb_slots.assign_slots (enabled slots with weight > 0; form
    cards only their fixed tense). Empty for any non-verb. Cached per word."""
    if word_zh in cache:
        return cache[word_zh]
    keys = set()
    try:
        parsed = verb_slots.parse_form_card(word_zh, lang)
        if parsed:
            lemma, tense = parsed
            for person in verb_slots.form_card_persons(lemma, tense, lang):
                if verb_slots.person_weight(w_person, tense, person, lang, w_imp) > 0:
                    pat = pattern_for(lemma, tense, person, lang)
                    if pat:
                        keys.add(pat["key"])
        elif verb_slots.is_slottable_verb(word_zh, lang):
            lemma = word_zh.strip().lower()
            for tense in cfg["tenses"]:
                for person in cfg["persons"]:
                    if (w_tense.get(tense, 1.0)
                            * verb_slots.person_weight(w_person, tense, person, lang,
                                                       w_imp)) <= 0:
                        continue
                    if verb_slots.target_form(lemma, tense, person, lang) is None:
                        continue
                    pat = pattern_for(lemma, tense, person, lang)
                    if pat:
                        keys.add(pat["key"])
    except Exception as e:
        logger.debug("pattern keys of %r failed — %s", word_zh, e)
    cache[word_zh] = frozenset(keys)
    return cache[word_zh]


def ensure_pullforward(lang: str = LANG) -> int:
    """Pull learned verb cards forward to today for due patterns nothing else
    covers (settings: es_conj_pull_per_day, 0 = off). Returns the number of
    cards pulled. Only `cards.due` changes. Idempotent per Anki day (batch in
    app_settings es_conj_pull_batch)."""
    if not verb_grammar.has(lang):
        return 0
    s = settings(lang)
    batch_key = _key(KEY_PULL_BATCH, lang)
    limit = s["pull_per_day"]
    cfg = verb_slots.config(lang)
    if not s["enabled"] or limit <= 0 or not cfg:
        return 0
    # Due patterns first (#1771): without one nothing can be pulled, so the
    # expensive card context (every card of the language) is not loaded. This
    # runs on every home page and every "next card" request.
    today = database.anki_today().isoformat()
    states = database.get_conj_states(lang)
    due = [(0 if mode == "prod" else 1, row["due"], key, mode)
           for (key, mode), row in states.items()
           if row.get("state") not in (None, "new") and row.get("due")
           and row["due"][:10] <= today]
    if not due:
        return 0
    ctx = database.load_pull_context(lang, batch_key)
    if ctx is None:
        return 0
    budget = limit - len(ctx["batch_ids"])
    if budget <= 0:
        return 0
    today = ctx["today"]
    due.sort()
    due_list = [(key, mode) for _, _, key, mode in due]

    wts = verb_slots.weights(lang)
    w_tense, w_person = wts.get("tenses") or {}, wts.get("persons") or {}
    cache: dict = {}

    def keys_of(word_zh):
        return _word_pattern_keys(word_zh, cfg, w_tense, w_person, cache, lang,
                                  wts.get("imp_persons") or None)

    cards = ctx["cards"]
    by_id = {c["id"]: c for c in cards}
    tomorrow = ctx["tomorrow_cutoff"]

    def due_today(c):
        d = c["due"] or ""
        if "T" in d:
            return c["state"] in ("learning", "relearn") and d < tomorrow
        return d <= today

    # Cards that already put a pattern in front of the user today
    covering = [c for c in cards if c["eligible"] and due_today(c)]
    covering += [by_id[r["id"]] for r in ctx["reviewed"] if r["id"] in by_id]
    used_words = {c["word_id"] for c in covering}
    used_words |= {by_id[i]["word_id"] for i in ctx["batch_ids"] if i in by_id}
    covered: set = set()
    # pulled cards first: they were chosen for a pattern, keep that stable
    for c in sorted({c["id"]: c for c in covering}.values(),
                    key=lambda c: (c["id"] not in ctx["batch_ids"], c["id"])):
        mode = mode_for_category(c["category"])
        keys = keys_of(c["word_zh"])
        if not keys:
            continue
        for key, m in due_list:
            if m == mode and key in keys and (key, m) not in covered:
                covered.add((key, m))
                break

    pool = {"prod": [], "recog": []}
    for c in cards:
        d = c["due"] or ""
        if (c["eligible"] and c["state"] == "review" and "T" not in d and d > today
                and c["word_id"] not in used_words):
            pool[mode_for_category(c["category"])].append(c)
    for lst in pool.values():
        lst.sort(key=lambda c: (c["due"], c["id"]))

    pulls: list[int] = []
    for key, mode in due_list:
        if budget <= 0:
            break
        if (key, mode) in covered:
            continue
        for c in pool[mode]:
            if c["word_id"] in used_words:
                continue
            if key in keys_of(c["word_zh"]):
                pulls.append(c["id"])
                used_words.add(c["word_id"])
                budget -= 1
                break
    return database.commit_pulls(lang, batch_key, pulls, limit)


# ---------------------------------------------------------------------------
# Story slot planning (used by verb_slots.assign_slots)
# ---------------------------------------------------------------------------

class SlotPlanner:
    """Priority of conjugation patterns when slots are assigned for one batch:
    1. DUE   - a pattern whose review is due (each (pattern, mode) once per call)
    2. NEW   - a not yet introduced pattern (no daily limit since #1401)
    3. rest  - the caller's weighted rotation, restricted to introduced patterns
    """

    def __init__(self, states: dict, today: str):
        self.states = states
        self.today = today
        self.used_due: set = set()
        self.planned_new: set = set()

    @classmethod
    def create(cls, lang, conj_states=None, today=None):
        """None when conjugation scheduling is disabled."""
        s = settings(lang)
        if not s["enabled"]:
            return None
        if today is None:
            today = database.anki_today().isoformat()
        elif hasattr(today, "isoformat"):
            today = today.isoformat()
        states = conj_states if conj_states is not None else database.get_conj_states(lang)
        return cls(states, today)

    def introduced(self, mode: str, key) -> bool:
        row = self.states.get((key, mode)) if key else None
        return bool(row) and row.get("state") != "new"

    def choose(self, mode: str, cands: list, rng):
        """cands = [((slot, form, weight), pattern_key | None)]. Returns the
        chosen (option, pattern_key) from stage DUE or NEW, or None."""
        due = []
        for opt, key in cands:
            if not key or (key, mode) in self.used_due:
                continue
            row = self.states.get((key, mode))
            if (row and row.get("state") != "new" and row.get("due")
                    and row["due"] <= self.today):
                due.append((opt, key, row["due"]))
        if due:
            oldest = min(d[2] for d in due)
            pool = [d for d in due if d[2] == oldest]
            top = max(d[0][2] for d in pool)
            opt, key, _ = rng.choice([d for d in pool if d[0][2] == top])
            self.used_due.add((key, mode))
            return opt, key
        fresh = [(opt, key) for opt, key in cands
                 if key and not self.introduced(mode, key)
                 and (key, mode) not in self.planned_new]
        if fresh:
            top = max(o[2] for o, _ in fresh)
            opt, key = rng.choice([c for c in fresh if c[0][2] == top])
            self.planned_new.add((key, mode))
            return opt, key
        return None
