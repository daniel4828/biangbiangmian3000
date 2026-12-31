import re
import hashlib
import json
import logging
import math
from datetime import date, datetime, time, timedelta, timezone
from functools import cached_property
from languages import DEFAULT_LANG
from .core import get_db, anki_today, get_day_cutoff_hour
from .new_limits import (NewCardGates, cap_new_cards_by_gates, clamp_new_by_gates,
                         effective_new_limits, load_new_limits)
from .presets import get_preset_for_deck, effective_preset_id_sql, get_bound_new_per_day, get_lang_new_per_day
from .decks import get_deck, get_locked_deck_ids
from .entries import surface_forms
from .siblings import sibling_group_members, sibling_group_map
from .daily_target import limit_new_cards, daily_target_card_ids, daily_target_new_counts, ordinary_new_sql

# Pseudo language code of the cross-language review session (#1378). Same value
# as routes.utils.MULTI_LANG (database must not import routes).
MULTI_LANG = "multi"

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def insert_card(word_id: int, category: str, deck_id: int,
                state: str = "new", due: str | None = None) -> int:
    conn = get_db()
    if due is not None:
        conn.execute(
            """INSERT OR IGNORE INTO cards (word_id, deck_id, category, state, due)
               VALUES (?, ?, ?, ?, ?)""",
            (word_id, deck_id, category, state, due),
        )
    else:
        conn.execute(
            """INSERT OR IGNORE INTO cards (word_id, deck_id, category, state)
               VALUES (?, ?, ?, ?)""",
            (word_id, deck_id, category, state),
        )
    conn.commit()
    row = conn.execute(
        "SELECT id FROM cards WHERE word_id = ? AND category = ?",
        (word_id, category),
    ).fetchone()
    conn.close()
    return row["id"]


def reset_word_to_new(word_id: int, target_deck_ids: dict, due: str,
                      from_deck_id: int | None = None) -> int:
    """Move a word's cards into the per-category leaf decks as fresh 'new' cards
    due on `due`, clearing all scheduling state.

    target_deck_ids: {"listening": id, "reading": id, "creating": id} — each card is
    routed to the leaf deck matching its category, so due counts and review queues
    (keyed by deck_id, category) pick it up.

    from_deck_id restricts the move to cards currently in that one deck; None
    takes the word's cards wherever they are. Note what "clearing" costs when
    the card was actually being studied: stability/difficulty/interval/lapses
    are the word's entire FSRS memory model and there is no undo. Callers must
    only pass from_deck_id=None when the user asked for exactly that (#675).

    Returns the number of cards reset.
    """
    conn = get_db()
    count = 0
    for category, target_deck_id in target_deck_ids.items():
        sql = """UPDATE cards
                 SET deck_id=?, state='new', due=?, step_index=0, interval=0,
                     ease=2.5, repetitions=0, lapses=0, stability=NULL, difficulty=NULL,
                     last_review=NULL, learning_again_count=0, is_leech=0, leeched_at=NULL,
                     probation=0, buried_until=NULL, pre_suspend_state=NULL
                 WHERE word_id=? AND category=? AND deleted_at IS NULL"""
        params = [target_deck_id, due, word_id, category]
        if from_deck_id is not None:
            sql += " AND deck_id=?"
            params.append(from_deck_id)
        count += conn.execute(sql, params).rowcount
    conn.commit()
    conn.close()
    return count


def stage_word_in_saved(word_id: int, saved_deck_id: int) -> int:
    """Park all of a word's cards in the Saved deck as suspended — the "add it
    to my list, I'm not studying it yet" case (#677).

    The inverse of promote_saved_word. Scheduling fields are deliberately left
    alone: state='suspended' is what keeps a card out of every queue (`due` is
    NOT NULL and stays whatever it was), and promote_saved_word resets them
    anyway if the word is ever activated — so parking a word costs nothing that
    promoting wouldn't cost later.

    Returns the number of cards staged.
    """
    conn = get_db()
    cur = conn.execute(
        """UPDATE cards SET deck_id=?, state='suspended', buried_until=NULL
           WHERE word_id=? AND deleted_at IS NULL""",
        (saved_deck_id, word_id),
    )
    conn.commit()
    conn.close()
    return cur.rowcount


def promote_saved_word(word_id: int, target_deck_ids: dict,
                       saved_deck_id: int, due: str) -> int:
    """Promote a word staged in the Saved deck — reset_word_to_new limited to
    cards sitting in Saved (which are suspended and carry no progress)."""
    return reset_word_to_new(word_id, target_deck_ids, due, from_deck_id=saved_deck_id)


def saved_form_cards(saved_deck_id: int, lang: str = "es") -> list[dict]:
    """Irregular form entries of `lang` ({id, word_zh}) with a live card in the
    given (Saved) deck, ordered by entry id."""
    conn = get_db()
    try:
        rows = conn.execute(
            """SELECT DISTINCT e.id, e.word_zh FROM entries e
               JOIN cards c ON c.word_id=e.id
               WHERE e.source='irregular-forms' AND e.lang=?
                 AND c.deleted_at IS NULL AND c.deck_id=? ORDER BY e.id""",
            (lang, saved_deck_id)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


_FORM_CARD_SELECT = """SELECT e.id AS word_id, e.word_zh, c.id AS card_id,
              c.deck_id, d.name AS deck_name, c.due, c.state
       FROM entries e
       LEFT JOIN cards c ON c.word_id=e.id AND c.category='creating' AND c.deleted_at IS NULL
       LEFT JOIN decks d ON d.id=c.deck_id"""


# Headwords that can be one infinitive, reflexive ones included for French
# ("se souvenir", "s'asseoir"; Spanish form cards are not made for quejarse).
_INFINITIVE = {
    "es": re.compile(r"^[^ ]+(?:ar|er|ir|ír)$"),
    "fr": re.compile(r"^(?:se )?[^ ]+(?:er|ir|ïr|re)$"),
}


def verb_creating_cards(lang: str = "es") -> list[dict]:
    """Verb candidates of `lang` (#1539): every entry that is not a form card
    and whose headword is a lowercase infinitive, with its live `creating` card
    ({word_id, word_zh, card_id, deck_id, deck_name, due, state}; the card
    fields are None when it has none). By spelling only — the caller decides
    which of them really are verbs."""
    pattern = _INFINITIVE.get(lang)
    if pattern is None:
        return []
    conn = get_db()
    try:
        rows = conn.execute(
            _FORM_CARD_SELECT + """
               WHERE e.lang=? AND COALESCE(e.source,'') != 'irregular-forms'
               ORDER BY e.id""", (lang,)).fetchall()
        return [dict(r) for r in rows
                if r["word_zh"] == r["word_zh"].lower() and pattern.match(r["word_zh"])]
    finally:
        conn.close()


def form_cards(lang: str = "es") -> list[dict]:
    """Irregular-verb form entries of `lang` (source 'irregular-forms') with their
    live `creating` card: {word_id, word_zh, card_id, deck_id, deck_name, due,
    state}. Entries without a live card are left out."""
    conn = get_db()
    try:
        rows = conn.execute(
            _FORM_CARD_SELECT + """
               WHERE e.lang=? AND e.source='irregular-forms' AND c.id IS NOT NULL
               ORDER BY e.id""", (lang,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def live_creating_card(word_id: int) -> dict | None:
    """The word's live `creating` card as {card_id, deck_id, deck_name, due,
    state}, or None."""
    conn = get_db()
    try:
        row = conn.execute(
            """SELECT c.id AS card_id, c.deck_id, d.name AS deck_name, c.due, c.state
               FROM cards c JOIN decks d ON d.id=c.deck_id
               WHERE c.word_id=? AND c.category='creating' AND c.deleted_at IS NULL""",
            (word_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def soft_delete_card(card_id: int) -> bool:
    """Put a card in the trash (deleted_at). review_log rows stay — never
    hard-delete cards/entries here (review_log has ON DELETE CASCADE)."""
    conn = get_db()
    try:
        cur = conn.execute(
            "UPDATE cards SET deleted_at=datetime('now') WHERE id=? AND deleted_at IS NULL",
            (card_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


IMP_TU_MARKER = "retired_tu_regular_imperative_cards"


def retire_tu_regular_imperative_cards() -> list[str]:
    """One-time cleanup (#1706): soft-delete the live "<verb> · Imperativo"
    form cards whose tú imperative is regular — those cards would only ask
    usted/nosotros/ustedes, i.e. the Presente de subjuntivo. Marker-guarded
    (init_db runs on every restart, #688); without the Spanish lexicon nothing
    happens and no marker is written (every verb would look regular). Soft
    delete keeps review_log. Returns the retired headwords."""
    import lexicon
    import verb_slots
    conn = get_db()
    try:
        if conn.execute("SELECT 1 FROM app_settings WHERE key=?",
                        (IMP_TU_MARKER,)).fetchone():
            return []
        if not lexicon.available("es"):
            return []
        rows = conn.execute(
            """SELECT c.id, e.word_zh FROM cards c JOIN entries e ON e.id = c.word_id
               WHERE e.lang = 'es' AND e.note_type = 'grammar'
                 AND e.word_zh LIKE '% · Imperativo' AND c.deleted_at IS NULL""").fetchall()
        retired = []
        for r in rows:
            parsed = verb_slots.parse_form_card(r["word_zh"])
            if not parsed or parsed[1] != "imp_aff":
                continue
            lemma = parsed[0]
            if not verb_slots.target_form(lemma, "imp_aff", "2s", "es"):
                continue  # no verdict without a tú form: leave the card alone
            if verb_slots.card_irregular_persons(lemma, "imp_aff", "es"):
                continue
            conn.execute("UPDATE cards SET deleted_at=datetime('now') "
                         "WHERE id=? AND deleted_at IS NULL", (r["id"],))
            retired.append(r["word_zh"])
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
                     (IMP_TU_MARKER, str(len(retired))))
        conn.commit()
        if retired:
            logger.info("#1706: retired %d Imperativo form cards", len(retired))
            logger.debug("#1706: retired: %s", ", ".join(retired))
        return retired
    finally:
        conn.close()


FORM_PAUSE_KEY = "es_tense_focus_paused"
FORM_RELEASED_KEY = "es_form_intro_released"


def sync_form_card_pause(focus_tense: str | None) -> int:
    """One-way introduction gate for Spanish irregular form cards (#1438).

    The tense of the day only decides WHEN a form card is introduced: today's
    tense is added to app_settings['es_form_intro_released'] (never removed),
    and only brand-new cards of a not-yet-released tense are paused
    (state='suspended', pre_suspend_state remembers 'new'; ids go into
    app_settings['es_tense_focus_paused']). learning/review/relearn cards are
    never paused. Marker cards whose tense is released are restored and stay
    active on later days. Manual suspensions, leeches and ★ List cards are
    never touched; a marker card now in a 'Saved' deck stays parked and leaves
    the marker. focus_tense None (focus off) restores every marker card and
    leaves the released set alone. Form cards of imp_aff/part/ger are never
    paused (#1539). Idempotent. Returns the number of state changes."""
    import json
    from verb_slots import parse_form_card, FORM_CARD_ALL_TENSES

    conn = get_db()
    try:
        raw = conn.execute("SELECT value FROM app_settings WHERE key=?",
                           (FORM_PAUSE_KEY,)).fetchone()
        marker: set[int] = set()
        if raw and raw["value"]:
            try:
                parsed = json.loads(raw["value"])
                if not isinstance(parsed, list):
                    raise ValueError("not a list")
                marker = {int(i) for i in parsed}
            except (ValueError, TypeError):
                logger.warning("form card pause marker is broken, starting empty")
        original = set(marker)
        raw_rel = conn.execute("SELECT value FROM app_settings WHERE key=?",
                               (FORM_RELEASED_KEY,)).fetchone()
        released: list[str] = []  # ordered: tenses in the order they were released
        if raw_rel and raw_rel["value"]:
            try:
                parsed = json.loads(raw_rel["value"])
                if not isinstance(parsed, list):
                    raise ValueError("not a list")
                for t in parsed:
                    if str(t) not in released:
                        released.append(str(t))
            except (ValueError, TypeError):
                logger.warning("form card released-tenses setting is broken, starting empty")
                released = []
        released_original = list(released)
        if focus_tense is not None and focus_tense not in released:
            released.append(focus_tense)

        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """SELECT c.id, c.state, c.pre_suspend_state, e.word_zh, d.name AS deck_name
               FROM cards c JOIN entries e ON e.id=c.word_id
               JOIN decks d ON d.id=c.deck_id
               WHERE c.deleted_at IS NULL AND e.source='irregular-forms' AND e.lang='es'"""
        ).fetchall()
        changed = 0
        seen = set()
        for r in rows:
            cid = r["id"]
            seen.add(cid)
            parsed_card = parse_form_card(r["word_zh"])
            in_saved = r["deck_name"] == "Saved"
            if cid in marker and (r["state"] != "suspended" or in_saved):
                marker.discard(cid)  # no longer ours to restore
                continue
            if parsed_card is None:
                continue
            tense = parsed_card[1]
            # imp_aff/part/ger (#1539) are not part of the tense-of-the-day
            # rotation, so the gate would never release them: treat as released.
            tense_released = tense in released or tense not in FORM_CARD_ALL_TENSES
            if (cid in marker and r["state"] == "suspended"
                    and (focus_tense is None or tense_released)):
                conn.execute(
                    "UPDATE cards SET state=COALESCE(pre_suspend_state,'new'), "
                    "pre_suspend_state=NULL WHERE id=?", (cid,))
                marker.discard(cid)
                changed += 1
            elif (cid not in marker and focus_tense is not None and not tense_released
                  and r["state"] == "new"):
                conn.execute(
                    "UPDATE cards SET pre_suspend_state=state, state='suspended' WHERE id=?",
                    (cid,))
                marker.add(cid)
                changed += 1
        marker &= seen  # drop ids of deleted / vanished cards
        if marker != original:
            conn.execute(
                "INSERT INTO app_settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (FORM_PAUSE_KEY, json.dumps(sorted(marker))))
        if released != released_original:
            conn.execute(
                "INSERT INTO app_settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (FORM_RELEASED_KEY, json.dumps(released)))
        conn.commit()
        return changed
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def vocab_pause_key(lang: str) -> str:
    """app_settings key of the marker: "es_irregular_vocab_paused" for Spanish."""
    return f"{lang}_irregular_vocab_paused"


def _irregular_vocab_target_rows(conn, lang: str) -> list:
    """Live `creating` cards of vocabulary entries of `lang` whose headword is the
    lemma of at least one form-card entry with a live card (#1552):
    rows of id, state, pre_suspend_state, deck_name."""
    from verb_slots import split_form_card_word
    lemmas = set()
    for r in conn.execute(
            """SELECT DISTINCT e.word_zh FROM entries e JOIN cards c ON c.word_id=e.id
               WHERE e.lang=? AND e.source='irregular-forms' AND c.deleted_at IS NULL""",
            (lang,)):
        parsed = split_form_card_word(r["word_zh"], lang)
        if parsed:
            lemmas.add(parsed[0])
    if not lemmas:
        return []
    rows = conn.execute(
        """SELECT c.id, c.state, c.pre_suspend_state, d.name AS deck_name, e.word_zh
           FROM cards c JOIN entries e ON e.id=c.word_id JOIN decks d ON d.id=c.deck_id
           WHERE c.category='creating' AND c.deleted_at IS NULL AND e.lang=?
             AND COALESCE(e.source,'') != 'irregular-forms'""", (lang,)).fetchall()
    return [r for r in rows if r["word_zh"] in lemmas]


def irregular_vocab_creating_card_ids(conn=None, lang: str = "es") -> set[int]:
    """Ids of the normal `creating` cards of irregular verbs of `lang` that have
    form cards (#1552)."""
    own_conn = conn is None
    if own_conn:
        conn = get_db()
    try:
        return {r["id"] for r in _irregular_vocab_target_rows(conn, lang)}
    finally:
        if own_conn:
            conn.close()


def sync_irregular_vocab_pause(hide: bool, lang: str = "es") -> int:
    """Hide (suspend) or restore the normal `creating` card of irregular verbs
    of `lang` that have form cards (#1552). Same marker mechanism as
    sync_form_card_pause: only cards in new/learning/review/relearn outside the
    'Saved' deck are suspended (pre_suspend_state remembers the state, ids go
    into app_settings[vocab_pause_key(lang)]); manual suspensions, leeches
    and ★ List cards are never touched. Idempotent. Returns the number of state
    changes."""
    import json

    conn = get_db()
    try:
        raw = conn.execute("SELECT value FROM app_settings WHERE key=?",
                           (vocab_pause_key(lang),)).fetchone()
        marker: set[int] = set()
        if raw and raw["value"]:
            try:
                parsed = json.loads(raw["value"])
                if not isinstance(parsed, list):
                    raise ValueError("not a list")
                marker = {int(i) for i in parsed}
            except (ValueError, TypeError):
                logger.warning("irregular vocab pause marker is broken, starting empty")
        original = set(marker)

        conn.execute("BEGIN IMMEDIATE")
        targets = {r["id"]: r for r in _irregular_vocab_target_rows(conn, lang)}
        changed = 0
        if marker:
            ph = ",".join("?" * len(marker))
            live = {r["id"]: r for r in conn.execute(
                f"""SELECT c.id, c.state, d.name AS deck_name FROM cards c
                    JOIN decks d ON d.id=c.deck_id
                    WHERE c.deleted_at IS NULL AND c.id IN ({ph})""", sorted(marker))}
            for cid in sorted(marker):
                r = live.get(cid)
                if r is None or r["state"] != "suspended" or r["deck_name"] == "Saved":
                    marker.discard(cid)  # vanished or no longer ours to restore
                elif not hide or cid not in targets:
                    conn.execute(
                        "UPDATE cards SET state=COALESCE(pre_suspend_state,'new'), "
                        "pre_suspend_state=NULL WHERE id=?", (cid,))
                    marker.discard(cid)
                    changed += 1
        if hide:
            for cid, r in targets.items():
                if (cid not in marker and r["deck_name"] != "Saved"
                        and r["state"] in ("new", "learning", "review", "relearn")):
                    conn.execute(
                        "UPDATE cards SET pre_suspend_state=state, state='suspended' WHERE id=?",
                        (cid,))
                    marker.add(cid)
                    changed += 1
        if marker != original:
            conn.execute(
                "INSERT INTO app_settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (vocab_pause_key(lang), json.dumps(sorted(marker))))
        conn.commit()
        return changed
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_card_note(card_id: int, note: str | None) -> None:
    """Store (or clear) the free-text 'note for next time' on a card.

    Empty/blank strings are stored as NULL so the card shows no note next time.
    """
    note = (note or "").strip() or None
    conn = get_db()
    conn.execute("UPDATE cards SET next_note=? WHERE id=?", (note, card_id))
    conn.commit()
    conn.close()


def move_card_to_deck(card_id: int, deck_id: int) -> bool:
    conn = get_db()
    cur = conn.execute(
        "UPDATE cards SET deck_id=? WHERE id=? AND deleted_at IS NULL",
        (deck_id, card_id),
    )
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def reset_card_progress(word_id: int) -> int:
    """Reset all cards for a word to 'new' state, clearing all SRS progress.

    Returns the number of cards reset.
    """
    today = anki_today()
    conn = get_db()
    cur = conn.execute(
        """UPDATE cards
           SET state='new', due=?, interval=0, ease=2.5,
               step_index=0, lapses=0, buried_until=NULL, probation=0,
               stability=NULL, difficulty=NULL, last_review=NULL
           WHERE word_id=? AND deleted_at IS NULL AND state != 'suspended'""",
        (today, word_id),
    )
    conn.commit()
    conn.close()
    return cur.rowcount


def move_cards_to_deck(word_id: int, target_deck_ids: dict,
                       categories: list[str] | None = None) -> int:
    """Move cards for a word to new deck IDs.

    target_deck_ids: {"reading": deck_id, "listening": deck_id, "creating": deck_id}
    categories: if given, only move cards in those categories; else move all.

    Returns the number of cards moved.
    """
    conn = get_db()
    moved = 0
    cats = categories if categories else list(target_deck_ids.keys())
    for cat in cats:
        deck_id = target_deck_ids.get(cat)
        if deck_id is None:
            continue
        cur = conn.execute(
            """UPDATE cards SET deck_id=?,
               state=CASE WHEN state='suspended' THEN COALESCE(pre_suspend_state,'new') ELSE state END,
               pre_suspend_state=CASE WHEN state='suspended' THEN NULL ELSE pre_suspend_state END
               WHERE word_id=? AND category=? AND deleted_at IS NULL""",
            (deck_id, word_id, cat),
        )
        moved += cur.rowcount
    conn.commit()
    conn.close()
    return moved


def get_card(card_id: int) -> dict | None:
    """Joined with word, deck, and preset — everything srs.py needs."""
    conn = get_db()
    row = conn.execute(
        """WITH RECURSIVE ancestors(id, name, parent_id, depth) AS (
               SELECT id, name, parent_id, 0 FROM decks WHERE id = (
                   SELECT deck_id FROM cards WHERE id = ?
               )
               UNION ALL
               SELECT d.id, d.name, d.parent_id, a.depth + 1
               FROM decks d JOIN ancestors a ON d.id = a.parent_id
           )
           SELECT c.*,
                  w.word_zh, w.pinyin, w.definition, w.pos, w.hsk_level,
                  w.traditional, w.definition_zh, w.note_type, w.notes, w.definition_de, w.definition_fr, w.register,
                  w.lang AS word_lang,
                  d.name AS deck_name,
                  CASE WHEN d.category IS NOT NULL THEN
                    (SELECT group_concat(name, ' › ')
                     FROM (SELECT name FROM ancestors WHERE depth > 0 ORDER BY depth DESC))
                    || ' · ' ||
                    CASE c.category
                      WHEN 'listening' THEN 'Listening'
                      WHEN 'reading'   THEN 'Reading'
                      WHEN 'creating'  THEN 'Creating'
                      ELSE c.category
                    END
                  ELSE
                    (SELECT group_concat(name, ' › ')
                     FROM (SELECT name FROM ancestors ORDER BY depth DESC))
                  END AS deck_path,
                  p.id AS preset_id,
                  p.learning_steps, p.graduating_interval, p.easy_interval,
                  p.relearning_steps, p.minimum_interval, p.learned_interval,
                  p.leech_threshold, p.learning_leech_threshold, p.enable_learning_leech, p.leech_action,
                  p.desired_retention, p.maximum_interval, p.fsrs_weights, p.enable_fsrs,
                  p.learning_hard_1d, p.learning_hard_days,
                  p.learning_good_compromise, p.learning_good_compromise_pct,
                  p.new_per_day, p.reviews_per_day
           FROM cards c
           JOIN entries w ON w.id = c.word_id
           JOIN decks d ON d.id = c.deck_id
           JOIN deck_presets p ON p.id = """ + effective_preset_id_sql("d", "c.category") + """
           WHERE c.id = ?""",
        (card_id, card_id),
    ).fetchone()
    if not row:
        conn.close()
        return None
    card = dict(row)
    # Apply category-level scheduling overrides on top of the preset defaults
    category = card.get("category")
    preset_id = card.get("preset_id")
    if category and preset_id:
        override = conn.execute(
            "SELECT * FROM preset_category_overrides WHERE preset_id = ? AND category = ?",
            (preset_id, category),
        ).fetchone()
        if override:
            for key, val in dict(override).items():
                if key not in ("id", "preset_id", "category") and val is not None:
                    card[key] = val
    conn.close()
    _attach_word_forms(card)
    return card


def _attach_word_forms(card: dict) -> None:
    """Attach card["word_forms"] — every conjugated/inflected surface form of
    this card's word (issue #903), for the review UI's cloze-blank matcher —
    and card["form_persons"] (form -> person codes, #1976) for the person shown
    in front of the German hint.

    Chinese words never change form, and the frontend's existing plain
    indexOf() matching is already exact for them, so this deliberately skips
    zh cards rather than adding a field every caller has to ignore.
    """
    if card.get("word_lang", "zh") == "zh":
        return
    card["word_forms"] = surface_forms(card.get("word_id"), card.get("word_zh") or "", card["word_lang"])
    import verb_slots  # lazy: verb_slots imports database
    card["form_persons"] = verb_slots.form_persons(card.get("word_zh") or "", card["word_lang"])



def _anki_day_utc_bounds(today: str) -> tuple[str, str]:
    """UTC [start, end) of the Anki day `today` (#1608).

    review_log.reviewed_at is UTC (SQLite datetime('now')), the Anki day runs
    from the cutoff hour in the process timezone (Europe/Berlin). Comparing
    date(reviewed_at) with anki_today() dropped every review made between
    local midnight+offset and the cutoff (Berlin 01:00-04:00), so the daily
    new-card cap stopped counting during late sessions.
    """
    day = date.fromisoformat(today)
    hour = get_day_cutoff_hour()
    start_local = datetime.combine(day, time(hour)).astimezone()
    end_local = datetime.combine(day + timedelta(days=1), time(hour)).astimezone()
    fmt = "%Y-%m-%d %H:%M:%S"
    return (start_local.astimezone(timezone.utc).strftime(fmt),
            end_local.astimezone(timezone.utc).strftime(fmt))


def _intro_window(today: str) -> tuple[str, str, str]:
    """Params for 'first review falls in the Anki day': (start, end, start)."""
    start, end = _anki_day_utc_bounds(today)
    return start, end, start

def _count_new_introduced_today_multi(conn, deck_ids: list[int], category: str, today: str) -> int:
    """Batched: one grouped query instead of one query per deck (issue #513)."""
    if not deck_ids:
        return 0
    ph = ",".join("?" * len(deck_ids))
    row = conn.execute(
        f"""SELECT COUNT(DISTINCT c.id) FROM cards c
            WHERE c.deck_id IN ({ph}) AND c.category = ?
              {ordinary_new_sql(conn)}
              AND EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at >= ? AND rl.reviewed_at < ?
              )
              AND NOT EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at < ?
              )""",
        deck_ids + [category, *_intro_window(today)],
    ).fetchone()
    return row[0]


def _new_done_today_bulk(deck_ids: list[int], category: str) -> dict[int, int]:
    """{deck_id: new cards introduced today}; decks with none are absent."""
    if not deck_ids:
        return {}
    today = anki_today().isoformat()
    conn = get_db()
    ph = ",".join("?" * len(deck_ids))
    rows = conn.execute(
        f"""SELECT c.deck_id, COUNT(DISTINCT c.id) AS cnt FROM cards c
            WHERE c.deck_id IN ({ph}) AND c.category = ?
              {ordinary_new_sql(conn)}
              AND EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at >= ? AND rl.reviewed_at < ?
              )
              AND NOT EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at < ?
              )
            GROUP BY c.deck_id""",
        list(deck_ids) + [category, *_intro_window(today)],
    ).fetchall()
    conn.close()
    return {r["deck_id"]: r["cnt"] for r in rows}


def parent_new_remaining(parent_id: int, deck_ids: list[int], category: str,
                         langs_of: dict | None = None) -> int | None:
    """New cards a parent deck still allows today for one category (#1595).

    Same cap the review queue applies (count_due_multi / count_due_by_category
    with root_deck_id): the parent's new_per_day minus new cards introduced
    today across its leaves. Without it the home-page pill of a language root
    summed every dated leaf's own limit (3 dates x 50 = 150) although the
    queue only ever hands out 50. None = no cap (single leaf / no preset).
    langs_of: {deck_id: lang} the caller already has (#1771: the home page
    asked the database once per parent deck and category).
    """
    deck_ids = _root_lang_deck_ids(parent_id, deck_ids, langs_of=langs_of)
    if len(deck_ids) <= 1:
        return None
    preset = get_preset_for_deck(parent_id, category)
    if not preset:
        return None
    conn = get_db()
    try:
        done = _count_new_introduced_today_multi(conn, deck_ids, category, anki_today().isoformat())
    finally:
        conn.close()
    return max(0, preset["new_per_day"] - done)


def _root_lang_deck_ids(root_deck_id, deck_ids, conn=None, langs_of=None) -> list[int]:
    """Leaves a root deck's new/day cap applies to (#1736): only those sharing
    the root's language. The shared root All carries the Chinese preset;
    capping Français/Español with it made their own settings meaningless.
    Single-language roots (Français deck itself) keep every leaf = unchanged."""
    deck_ids = list(deck_ids)
    if not deck_ids:
        return deck_ids
    if langs_of is not None and root_deck_id in langs_of and all(d in langs_of for d in deck_ids):
        langs = langs_of
    else:
        langs = deck_langs([root_deck_id, *deck_ids], conn)
    root_lang = langs.get(root_deck_id, "zh")
    return [d for d in deck_ids if langs.get(d, "zh") == root_lang]


def deck_langs(deck_ids, conn=None) -> dict[int, str]:
    """{deck_id: lang} (NULL lang counts as 'zh')."""
    deck_ids = list(deck_ids)
    if not deck_ids:
        return {}
    own = conn is None
    if own:
        conn = get_db()
    try:
        ph = ",".join("?" * len(deck_ids))
        rows = conn.execute(
            f"SELECT id, COALESCE(lang, 'zh') AS lang FROM decks WHERE id IN ({ph})",
            deck_ids,
        ).fetchall()
    finally:
        if own:
            conn.close()
    return {r["id"]: r["lang"] for r in rows}


def lang_new_remaining(category: str, langs=None, conn=None) -> dict[str, int]:
    """New cards still allowed today per language for one category (#1599).

    Languages with a (lang, category) binding appear: the bound preset's
    effective new_per_day (incl. category override) is a TOTAL daily cap over
    all dated leaf decks of that language and category, not a per-leaf limit.
    #1736: unbound non-default languages that have decks of this category also
    appear, capped by their language preset (get_lang_new_per_day) - the one
    the category ⚙ shows. Unbound default language (zh) is absent = unchanged
    per-leaf behaviour.
    """
    from languages import DEFAULT_LANG

    own = conn is None
    if own:
        conn = get_db()
    try:
        bound = [r["lang"] for r in conn.execute(
            "SELECT lang FROM category_presets WHERE category = ?", (category,)
        ).fetchall()]
        for r in conn.execute(
            "SELECT DISTINCT COALESCE(lang, 'zh') AS lang FROM decks "
            "WHERE category = ? AND deleted_at IS NULL", (category,)
        ).fetchall():
            if r["lang"] != DEFAULT_LANG and r["lang"] not in bound:
                bound.append(r["lang"])
        if langs is not None:
            wanted = set(langs)
            bound = [lg for lg in bound if lg in wanted]
        today = anki_today().isoformat()
        result: dict[str, int] = {}
        own_limits = load_new_limits(conn) if bound else {}
        for lg in bound:
            limit = own_limits.get((f"lang:{lg}", category))  # #1942
            if limit is None:
                limit = get_lang_new_per_day(lg, category)
            if limit is None:
                continue
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM decks WHERE COALESCE(lang, 'zh') = ? AND category = ? "
                "AND deleted_at IS NULL", (lg, category),
            ).fetchall()]
            done = _count_new_introduced_today_multi(conn, ids, category, today)
            result[lg] = max(0, limit - done)
        return result
    finally:
        if own:
            conn.close()


def cap_new_cards_by_lang(cards: list, remaining: dict, langs_of: dict) -> list:
    """Keep new cards in order while their language's remaining budget lasts.
    Cards carry deck_id; langs_of maps deck_id -> lang. Non-new / unbound
    languages pass through untouched."""
    if not remaining:
        return cards
    used: dict[str, int] = {}
    out = []
    for c in cards:
        lg = langs_of.get(c["deck_id"])
        if c["state"] == "new" and lg in remaining:
            if used.get(lg, 0) >= remaining[lg]:
                continue
            used[lg] = used.get(lg, 0) + 1
        out.append(c)
    return out


def clamp_new_by_lang(per_key_new: dict, remaining: dict, langs_of: dict) -> dict:
    """per_key_new: {(deck_id, category): n}; remaining: {lang: n} for ONE
    category. Returns a new dict with each bound language's total clamped to
    its remaining budget (reduced in iteration order)."""
    out = dict(per_key_new)
    if not remaining:
        return out
    left = dict(remaining)
    for key, n in per_key_new.items():
        lg = langs_of.get(key[0])
        if lg in left:
            take = min(n, left[lg])
            left[lg] -= take
            out[key] = take
    return out


def _count_new_introduced_today(conn, deck_id: int, category: str, today: str) -> int:
    """Cards whose very first review log entry is today (introduced as new today)."""
    return conn.execute(
        f"""SELECT COUNT(DISTINCT c.id) FROM cards c
           WHERE c.deck_id = ? AND c.category = ?
             {ordinary_new_sql(conn)}
             AND EXISTS (
               SELECT 1 FROM review_log rl
               WHERE rl.card_id = c.id AND rl.reviewed_at >= ? AND rl.reviewed_at < ?
             )
             AND NOT EXISTS (
               SELECT 1 FROM review_log rl
               WHERE rl.card_id = c.id AND rl.reviewed_at < ?
             )""",
        (deck_id, category, *_intro_window(today)),
    ).fetchone()[0]


def _get_virtually_buried_word_ids(
    word_ids: set[int], category: str, conn, today: str, now: str
) -> set[int]:
    """Return the subset of word_ids suppressed by a higher-priority sibling card due today.

    Each word is "owned" by the due card with the best rank
    (database/sibling_priority.sibling_rank): learning/relearn first, then the
    language's sibling priority (default creating → listening → reading,
    changeable per language in Settings), then review before new, then card id.
    Siblings are the cards of the same sibling group (#1553, database/siblings.py):
    same word_id, or - Spanish/French - a verb and its irregular form cards.
    """
    if not word_ids:
        return set()
    placeholders = ",".join("?" * len(word_ids))
    members = sibling_group_members(word_ids, conn)
    pairs = [(w, m) for w, ms in members.items() for m in sorted(ms) if m != w]
    if pairs:
        cte = "WITH sibmap(word_id, sib) AS (VALUES " + ",".join("(?, ?)" for _ in pairs) + ") "
        cte_params = [v for p in pairs for v in p]
    else:
        cte = "WITH sibmap(word_id, sib) AS (SELECT NULL, NULL WHERE 0) "
        cte_params = []
    cand = conn.execute(
        cte + f"""SELECT c_mine.word_id AS word_id, c_mine.id AS mine_id,
                   c_mine.state AS mine_state, COALESCE(e.lang, 'zh') AS lang,
                   c_sib.id AS sib_id, c_sib.word_id AS sib_word_id,
                   c_sib.category AS sib_category, c_sib.state AS sib_state
            FROM cards c_mine
            JOIN entries e ON e.id = c_mine.word_id
            JOIN cards c_sib ON c_sib.id != c_mine.id
                 AND (c_sib.word_id = c_mine.word_id
                      OR c_sib.word_id IN (SELECT m.sib FROM sibmap m WHERE m.word_id = c_mine.word_id))
            WHERE c_mine.word_id IN ({placeholders})
              AND c_mine.category = ?
              AND c_mine.deleted_at IS NULL
              AND c_sib.deleted_at IS NULL
              AND c_sib.state != 'suspended'
              AND (c_sib.buried_until IS NULL OR c_sib.buried_until < ?)
              AND (
                (c_sib.state IN ('learning', 'relearn') AND {_learning_due_now_sql('c_sib.')})
                OR (c_sib.state IN ('review', 'new') AND c_sib.due <= ?)
              )""",
        (*cte_params, *word_ids, category, today, now, today, today),
    ).fetchall()
    from .sibling_priority import CategoryRanks, sibling_rank
    ranks_by_lang = CategoryRanks()
    rows = []
    for r in cand:
        cr = ranks_by_lang[r["lang"]]
        if (sibling_rank(r["sib_state"], r["sib_category"], r["sib_id"], cr)
                < sibling_rank(r["mine_state"], category, r["mine_id"], cr)):
            rows.append(r)
    suppressed = {r["word_id"] for r in rows}
    if suppressed and category == "creating":
        # #1395: irregular Spanish verbs - reading/listening of the SAME entry
        # don't bury its creating card. Form cards are never exempt (#1553).
        exempt = _irregular_verb_word_ids(conn, suppressed)
        if exempt:
            by_word: dict[int, list[tuple[int, str]]] = {}
            for r in rows:
                by_word.setdefault(r["word_id"], []).append((r["sib_word_id"], r["sib_category"]))
            for w in exempt:
                if all(sw == w and sc in ("reading", "listening") for sw, sc in by_word[w]):
                    suppressed.discard(w)
    return suppressed


def _irregular_verb_word_ids(conn, word_ids) -> set[int]:
    """Subset of word_ids that are irregular verbs of a language with a verb
    grammar (plain verb entries, not form cards - #1553), without the languages
    whose {lang}_conj_irregular_no_bury setting is off (#1395)."""
    if not word_ids:
        return set()
    import conj_patterns
    import verb_slots
    import verb_grammar
    langs = [l for l in verb_grammar.langs() if conj_patterns.irregular_no_bury_active(l)]
    if not langs:
        return set()
    ids = list(word_ids)
    ph = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT id, word_zh, lang FROM entries WHERE id IN ({ph})", ids
    ).fetchall()
    return {r["id"] for r in rows
            if r["lang"] in langs
            and verb_slots.split_form_card_word(r["word_zh"], r["lang"]) is None
            and conj_patterns.is_irregular_card_word(r["word_zh"], r["lang"])}


def resolve_bury_flags(preset: dict) -> tuple[bool, bool, bool]:
    """Return (bury_new, bury_review, bury_learning) based on bury_quick_mode."""
    mode = preset.get("bury_quick_mode", "all")
    if mode == "all":
        return True, True, True
    if mode == "none":
        return False, False, False
    # custom: use the individual fields
    return (
        bool(preset.get("bury_new_siblings", 0)),
        bool(preset.get("bury_review_siblings", 0)),
        bool(preset.get("bury_interday_siblings", 0)),
    )


def _still_learning(card: dict, learned_interval: int) -> bool:
    """True if a card is not yet "learned" — either in learning/relearn, or a
    review card whose interval hasn't reached the learned_interval threshold.
    Such cards queue with the learning group and are shown before learned cards.
    """
    if card["state"] in ("learning", "relearn"):
        return True
    return card["state"] == "review" and (card.get("interval") or 0) < learned_interval


def learning_rank(card: dict) -> int:
    """0 for cards actually sitting in the learning/relearn steps, 1 otherwise.

    The outermost sort key of every review queue (issue #920).  It has to be
    separate from _still_learning() because that one deliberately lumps short-
    interval review cards in with the learning group — and inside that merged
    group the sort was by `due`, where the two states carry different shapes:
    a review card's due is a bare date ('2026-08-24'), a learning card's is a
    timestamp ('2026-08-24T09:00:00').  String-compared, the bare date always
    wins, so review cards were served ahead of same-day learning cards.

    It also overrides story order: a story only reads top-to-bottom if you take
    its sentences in sequence, but Daniel wants the cards he is still learning
    first, story or no story (decided 2026-08-25, overriding issue #462).
    """
    return 0 if card["state"] in ("learning", "relearn") else 1


def story_sort_key(card: dict, story_pos: dict) -> tuple[int, int]:
    """Where a due card sits relative to today's story (issue #732).

    Every caller that orders a review queue by story position used to write
    `story_pos.get(word_id, <some max>)`, which drops cards missing from the
    story behind *everything* — including new cards.  A story only covers the
    words that were due when it was generated, so re-generating it after a
    partial review session leaves the morning's leftovers (especially the ones
    rated Again) outside it, and on a day with many new cards they were never
    reached.  Deck badges still counted them, so they looked lost.

    Three groups instead:
      0 — due cards outside the story that are NOT new: real debt with no
          sentence to read, and the learning-first order that applies when no
          story exists must keep applying when one does.
      1 — cards in the story, in narrative order.
      2 — new cards outside the story (added or promoted after generation).
    """
    pos = story_pos.get(card.get("word_id"))
    if pos is not None:
        return (1, pos)
    return (2, 0) if card.get("state") == "new" else (0, 0)


def _interleave_cards(base: list, inserts: list) -> list:
    """Distribute inserts evenly across the full combined length.

    Uses Bresenham-style spacing so inserts are spread uniformly from
    start to end, regardless of whether base or inserts is larger.
    """
    if not inserts:
        return base
    if not base:
        return inserts
    total = len(base) + len(inserts)
    result = []
    bi = ii = 0
    # For each of the `total` slots, decide whether to place a base or insert
    # card by tracking accumulated "debt" for insert cards.
    # insert cards get slot k if: round(k * len(inserts) / total) > ii
    for k in range(total):
        next_insert_count = round((k + 1) * len(inserts) / total)
        if next_insert_count > ii and ii < len(inserts):
            result.append(inserts[ii])
            ii += 1
        else:
            result.append(base[bi])
            bi += 1
    return result


_MIX_GROUPS = ("learning", "review", "new")


def _mix_number(v, group: str, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"queue_mix: {group} {what} must be a number, got {v!r}")
    if not math.isfinite(v):
        raise ValueError(f"queue_mix: {group} {what} must be finite, got {v!r}")
    if v < 0 or v > 100:
        raise ValueError(f"queue_mix: {group} {what} must be between 0 and 100, got {v!r}")
    return float(v)


def _validate_queue_mix(data) -> dict:
    """Strict validation; returns {"learning": (s, e), ...} or raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("queue_mix must be an object with learning, review and new")
    unknown = set(data) - set(_MIX_GROUPS)
    if unknown:
        raise ValueError(f"queue_mix: unknown keys {sorted(unknown)}")
    result = {}
    for g in _MIX_GROUPS:
        if g not in data:
            raise ValueError(f"queue_mix: missing group '{g}'")
        pair = data[g]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"queue_mix: {g} must be [start, end]")
        s = _mix_number(pair[0], g, "start")
        e = _mix_number(pair[1], g, "end")
        if s > e:
            raise ValueError(f"queue_mix: {g} start ({s:g}) must not be greater than end ({e:g})")
        result[g] = (s, e)
    return result


def parse_queue_mix(value) -> dict | None:
    """Stored/queued mix → {"learning": (s, e), "review": (s, e), "new": (s, e)}
    or None (= no custom mix).  Never raises: bad stored data means "off"."""
    if value is None or value == "":
        return None
    try:
        data = value
        if isinstance(value, str):
            import json
            data = json.loads(value)
        if data is None:
            return None
        return _validate_queue_mix(data)
    except (ValueError, TypeError) as e:
        logging.getLogger(__name__).warning("Ignoring invalid queue_mix %r: %s", value, e)
        return None


def normalize_queue_mix(value) -> str | None:
    """For writes: canonical JSON string or None; raises ValueError if invalid."""
    import json
    if value is None or value == "" or value == "null":
        return None
    data = value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except ValueError as e:
            raise ValueError(f"queue_mix is not valid JSON: {e}")
        if data is None:
            return None
    mix = _validate_queue_mix(data)
    def _n(x: float):
        return int(x) if x == int(x) else x
    return json.dumps({g: [_n(mix[g][0]), _n(mix[g][1])] for g in _MIX_GROUPS})


def apply_queue_mix(groups: dict, mix: dict) -> list:
    """Place the three card groups in the session according to `mix`.

    Card i of a group with n cards gets target position
    s + (e - s) * (i + 0.5) / n  (percent of the session); all cards are then
    sorted by (target, group rank, index).  Within-group order is preserved.
    Every card is tagged with _mix_ordered / _mix_group / _mix_spec so later
    stages (story re-ordering, queue manager) know the mix was applied.
    """
    spec = {g: tuple(mix[g]) for g in _MIX_GROUPS}
    keyed = []
    for rank, g in enumerate(_MIX_GROUPS):
        cards = groups.get(g) or []
        n = len(cards)
        s, e = spec[g]
        for i, c in enumerate(cards):
            c["_mix_ordered"] = True
            c["_mix_group"] = g
            c["_mix_spec"] = spec
            keyed.append((s + (e - s) * (i + 0.5) / n, rank, i, c))
    keyed.sort(key=lambda t: t[:3])
    return [t[3] for t in keyed]


def remix_with_story(cards: list, story_pos: dict) -> list:
    """Re-apply a queue mix to cards built by apply_queue_mix, with the story
    position as the within-group order."""
    groups: dict = {g: [] for g in _MIX_GROUPS}
    spec = None
    for c in cards:
        groups[c["_mix_group"]].append(c)
        spec = c["_mix_spec"]
    for g in _MIX_GROUPS:
        groups[g].sort(key=lambda c: story_sort_key(c, story_pos))
    return apply_queue_mix(groups, spec)


_QUEUE_MIX_CAT_KEY = "queue_mix_cat"
_QUEUE_MIX_CATEGORIES = ("reading", "listening", "creating")
_QUEUE_MIX_MODES = ("inherit", "off", "custom")


def _load_cat_queue_mix_overrides() -> dict:
    """{"<lang>:<category>": mix dict | "off"}; corrupt data counts as empty."""
    from .stories import get_app_setting
    raw = get_app_setting(_QUEUE_MIX_CAT_KEY)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return data
    except ValueError as e:
        logging.getLogger(__name__).warning(
            "app_settings.%s is not a JSON object (%r): %s", _QUEUE_MIX_CAT_KEY, raw, e)
        return {}


def resolve_queue_mix(preset: dict, lang: str | None, category: str | None) -> dict | None:
    """Queue mix for a single-category session (#1698): a per-(lang, category)
    override wins ("off" = no mix); otherwise the preset's mix. Never raises."""
    try:
        if lang and category in _QUEUE_MIX_CATEGORIES:
            ov = _load_cat_queue_mix_overrides().get(f"{lang}:{category}")
            if ov == "off":
                return None
            if isinstance(ov, dict):
                mix = parse_queue_mix(ov)
                if mix is not None:
                    return mix
    except Exception:
        logging.getLogger(__name__).warning("resolve_queue_mix failed", exc_info=True)
    return parse_queue_mix((preset or {}).get("queue_mix"))


def get_category_queue_mix(lang: str, category: str) -> dict:
    from .presets import get_lang_queue_mix
    ov = _load_cat_queue_mix_overrides().get(f"{lang}:{category}")
    mode, value = "inherit", None
    if ov == "off":
        mode = "off"
    elif isinstance(ov, dict):
        value = normalize_queue_mix(ov) if parse_queue_mix(ov) is not None else None
        if value is not None:
            mode = "custom"
    return {
        "lang": lang,
        "category": category,
        "mode": mode,
        "queue_mix": value,
        "inherited": get_lang_queue_mix(lang)["queue_mix"],
    }


def set_category_queue_mix(lang: str, category: str, mode: str, value=None) -> dict:
    """Validates everything first; an invalid request writes nothing."""
    from .stories import set_app_setting
    if mode not in _QUEUE_MIX_MODES:
        raise ValueError(f"mode must be one of {list(_QUEUE_MIX_MODES)}, got {mode!r}")
    if category not in _QUEUE_MIX_CATEGORIES:
        raise ValueError(f"category must be one of {list(_QUEUE_MIX_CATEGORIES)}, got {category!r}")
    canonical = None
    if mode == "custom":
        canonical = normalize_queue_mix(value)
        if canonical is None:
            raise ValueError("custom mode needs a queue_mix")
    data = _load_cat_queue_mix_overrides()
    key = f"{lang}:{category}"
    if mode == "inherit":
        data.pop(key, None)
    elif mode == "off":
        data[key] = "off"
    else:
        data[key] = json.loads(canonical)
    set_app_setting(_QUEUE_MIX_CAT_KEY, json.dumps(data))
    return get_category_queue_mix(lang, category)


# ── Per-(lang, category) new card order (#1713) ─────────────────────────────
# Which new cards come first: by when the card was added (card id) or a daily
# shuffle. Applied BEFORE every new-card cap, so it decides which new cards make
# it into today's queue. Only reorders new cards among themselves: the mix of
# new / learning / review cards is untouched.
_NEW_ORDER_CAT_KEY = "new_order_cat"
NEW_CARD_ORDERS = ("inherit", "oldest", "newest", "random")


def _load_new_order_overrides() -> dict:
    """{"<lang>:<category>": "oldest"|"newest"|"random"}; corrupt data counts as empty."""
    from .stories import get_app_setting
    raw = get_app_setting(_NEW_ORDER_CAT_KEY)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return {k: v for k, v in data.items() if v in NEW_CARD_ORDERS and v != "inherit"}
    except ValueError as e:
        logging.getLogger(__name__).warning(
            "app_settings.%s is not a JSON object (%r): %s", _NEW_ORDER_CAT_KEY, raw, e)
        return {}


def get_category_new_order(lang: str, category: str) -> dict:
    order = _load_new_order_overrides().get(f"{lang}:{category}", "inherit")
    return {"lang": lang, "category": category, "order": order}


def set_category_new_order(lang: str, category: str, order: str) -> dict:
    """Validates first; an invalid request writes nothing."""
    from .stories import set_app_setting
    if order not in NEW_CARD_ORDERS:
        raise ValueError(f"order must be one of {list(NEW_CARD_ORDERS)}, got {order!r}")
    if category not in _QUEUE_MIX_CATEGORIES:
        raise ValueError(f"category must be one of {list(_QUEUE_MIX_CATEGORIES)}, got {category!r}")
    data = _load_new_order_overrides()
    key = f"{lang}:{category}"
    if order == "inherit":
        data.pop(key, None)
    else:
        data[key] = order
    set_app_setting(_NEW_ORDER_CAT_KEY, json.dumps(data))
    return get_category_new_order(lang, category)


def _new_order_key(order: str, today: str):
    if order == "oldest":
        return lambda c: c["id"]
    if order == "newest":
        return lambda c: -c["id"]
    # random: stable within one Anki day, so a rebuilt queue keeps the same
    # new cards (they may already be in today's story); a new set tomorrow.
    return lambda c: hashlib.sha1(f"{today}:{c['id']}".encode()).hexdigest()


def reorder_new_cards(cards: list, langs_of: dict,
                      overrides: dict | None = None) -> list:
    """Reorder the new cards of every (lang, category) that has an override,
    each group within the slots its own cards already hold. Other cards and
    groups keep their place. Never raises (falls back to the input order).
    overrides: pre-loaded _load_new_order_overrides() for batched callers."""
    try:
        if overrides is None:
            overrides = _load_new_order_overrides()
        if not overrides:
            return cards
        today = anki_today().isoformat()
        groups: dict = {}
        for i, c in enumerate(cards):
            if c.get("state") != "new":
                continue
            key = f"{langs_of.get(c.get('deck_id'))}:{c.get('category')}"
            if key in overrides:
                groups.setdefault(key, []).append(i)
        if not groups:
            return cards
        out = list(cards)
        for key, slots in groups.items():
            order = overrides[key]
            ordered = sorted((cards[i] for i in slots), key=_new_order_key(order, today))
            for slot, card in zip(slots, ordered):
                out[slot] = card
        return out
    except Exception:
        logging.getLogger(__name__).warning("reorder_new_cards failed", exc_info=True)
        return cards


# ── Reset a whole (lang, category) to new (#1715) ────────────────────────────
# Only cards with progress (learning/review/relearn). Never suspended cards
# (manual, leech, ★ List staging, tense/irregular gates) nor the Saved deck.
# Keeps the deck; review_log stays, so statistics do not change.
_CATEGORY_RESET_WHERE = """
    FROM cards c JOIN decks d ON d.id = c.deck_id
    WHERE d.lang = ? AND c.category = ? AND c.deleted_at IS NULL
      AND d.deleted_at IS NULL AND d.name != 'Saved'
      AND c.state IN ('learning', 'review', 'relearn')"""


def category_reset_preview(lang: str, category: str) -> dict:
    if category not in _QUEUE_MIX_CATEGORIES:
        raise ValueError(f"category must be one of {list(_QUEUE_MIX_CATEGORIES)}, got {category!r}")
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT c.state, COUNT(*) AS n" + _CATEGORY_RESET_WHERE + " GROUP BY c.state",
            (lang, category)).fetchall()
    finally:
        conn.close()
    by_state = {r["state"]: r["n"] for r in rows}
    return {"lang": lang, "category": category,
            "count": sum(by_state.values()), "by_state": by_state}


def reset_category_to_new(lang: str, category: str, expected: int) -> dict:
    """Irreversible. `expected` must equal the current count (else ValueError):
    the user confirmed a number, nothing else may be reset."""
    preview = category_reset_preview(lang, category)
    if preview["count"] != expected:
        raise ValueError(
            f"count changed: confirmed {expected}, now {preview['count']}")
    today = anki_today().isoformat()
    conn = get_db()
    try:
        cur = conn.execute(
            """UPDATE cards
               SET state='new', due=?, step_index=0, interval=0, ease=2.5,
                   repetitions=0, lapses=0, stability=NULL, difficulty=NULL,
                   last_review=NULL, learning_again_count=0, is_leech=0, leeched_at=NULL,
                   probation=0, buried_until=NULL, pre_suspend_state=NULL
               WHERE id IN (SELECT c.id""" + _CATEGORY_RESET_WHERE + ")",
            (today, lang, category))
        conn.commit()
    finally:
        conn.close()
    return {**preview, "reset": cur.rowcount}


def _strip_mix_tags(cards: list) -> None:
    for c in cards:
        c.pop("_mix_ordered", None)
        c.pop("_mix_group", None)
        c.pop("_mix_spec", None)


def _fetch_due_card_rows(conn, deck_ids: list, categories: list, today: str) -> list:
    """Raw due-card rows of the given decks and categories: the one query behind
    get_due_cards() and _DueBatch.due_cards. The ORDER BY is the order of
    idx_cards_deck_cat_state, i.e. what a single-leaf query returns."""
    return conn.execute(
        f"""SELECT c.*, w.word_zh, w.pinyin, w.definition, w.pos,
                  w.hsk_level, w.traditional, w.definition_zh,
                  w.note_type, w.source_sentence, w.notes, w.definition_de, w.definition_fr, w.register,
                  w.lang AS word_lang
           FROM cards c
           JOIN entries w ON w.id = c.word_id
           WHERE c.deck_id IN ({",".join("?" * len(deck_ids))})
             AND c.category IN ({",".join("?" * len(categories))})
             AND c.state != 'suspended'
             AND c.deleted_at IS NULL
             AND (c.buried_until IS NULL OR c.buried_until < ?)
             AND (
               (c.state IN ('learning', 'relearn') AND {_learning_due_today_sql()})
               OR (c.state = 'review' AND c.due <= ?)
               OR (c.state = 'new' AND c.due <= ?)
             )
           ORDER BY c.deck_id, c.category, c.state, c.id""",
        (*deck_ids, *categories, today, _tomorrow_cutoff(), today, today, today),
    ).fetchall()


def get_due_cards(deck_id: int, category: str, *, sibling_suppression: bool = False,
                   _preset: dict | None = None, _new_done_today: int | None = None,
                   _cat_override: bool = True,
                   _new_order_overrides: dict | None = None,
                   _rows: list | None = None,
                   _langs: dict | None = None) -> list[dict]:
    """All due cards for a category, ordered per preset display-order settings.

    _preset / _new_done_today let callers that already batch-fetched these values
    for many decks at once (get_due_cards_multi, issue #513) skip the per-deck
    preset/new-count queries this function would otherwise run on every call.
    _rows / _langs: this leaf's due rows and a {deck_id: lang} map, pre-fetched
    by _DueBatch; with all four given no database connection is opened (#1907).
    """
    import random
    from itertools import groupby

    # Future-dated daily decks are locked until their date — no card is reviewable.
    if deck_id in get_locked_deck_ids():
        return []

    today = anki_today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    need_conn = (_rows is None or _preset is None or _new_done_today is None
                 or sibling_suppression)
    conn = get_db() if need_conn else None

    def _leaf_langs() -> dict:
        return _langs if _langs is not None else deck_langs([deck_id], conn)

    preset = _preset if _preset is not None else get_preset_for_deck(deck_id, category)
    new_limit = preset["new_per_day"]
    new_done_today = (_new_done_today if _new_done_today is not None
                       else _count_new_introduced_today(conn, deck_id, category, today))
    new_remaining = max(0, new_limit - new_done_today)
    if _preset is None:
        # Direct call (single leaf): the language-wide cap applies too (#1599).
        # Batched callers (get_due_cards_multi) apply it across leaves instead.
        lg = _leaf_langs().get(deck_id)
        lang_rem = lang_new_remaining(category, [lg], conn) if lg else {}
        if lg in lang_rem:
            new_remaining = min(new_remaining, lang_rem[lg])

    rows = _rows if _rows is not None else _fetch_due_card_rows(
        conn, [deck_id], [category], today)

    all_cards = [dict(r) for r in rows]
    # A 'review' card whose interval hasn't reached learned_interval is still a
    # learning card: it queues with the learning group (before learned cards).
    threshold = preset.get("learned_interval", 4)
    learning_cards = [c for c in all_cards if _still_learning(c, threshold)]
    review_cards   = [c for c in all_cards if c["state"] == "review" and not _still_learning(c, threshold)]
    new_cards_raw  = [c for c in all_cards if c["state"] == "new"]

    # ── 1. Gather & sort new cards ────────────────────────────────────────────
    gather = preset.get("new_gather_order", "ascending_position")
    if gather == "ascending_position":
        new_cards_raw.sort(key=lambda c: c["id"])
    elif gather == "descending_position":
        new_cards_raw.sort(key=lambda c: c["id"], reverse=True)
    elif gather == "deck":
        new_cards_raw.sort(key=lambda c: (c["deck_id"], c["id"]))
    elif gather == "deck_random_notes":
        by_deck: dict = {}
        for c in new_cards_raw:
            by_deck.setdefault(c["deck_id"], []).append(c)
        gathered = []
        for dk in sorted(by_deck):
            grp = by_deck[dk]
            random.shuffle(grp)
            gathered.extend(grp)
        new_cards_raw = gathered
    elif gather in ("random_notes", "random_cards"):
        random.shuffle(new_cards_raw)

    sort_o = preset.get("new_sort_order", "card_type_gathered")
    if sort_o in ("random", "card_type_random", "random_note_card_type"):
        random.shuffle(new_cards_raw)
    # else: card_type_gathered / gathered → keep gather order
    # Per-category override (#1713) wins over the preset's gather order.
    new_cards_raw = reorder_new_cards(new_cards_raw, _leaf_langs(),
                                      _new_order_overrides)

    new_cards = limit_new_cards(new_cards_raw, new_remaining)

    # ── 2. Sort review cards ──────────────────────────────────────────────────
    rev_o = preset.get("review_sort_order", "due_random")
    if rev_o == "due_random":
        review_cards.sort(key=lambda c: c["due"])
        shuffled: list = []
        for _, grp in groupby(review_cards, key=lambda c: c["due"]):
            g = list(grp)
            random.shuffle(g)
            shuffled.extend(g)
        review_cards = shuffled
    elif rev_o == "due_deck":
        review_cards.sort(key=lambda c: (c["due"], c["deck_id"]))
    elif rev_o == "deck_due":
        review_cards.sort(key=lambda c: (c["deck_id"], c["due"]))
    elif rev_o == "ascending_intervals":
        review_cards.sort(key=lambda c: c["interval"])
    elif rev_o == "descending_intervals":
        review_cards.sort(key=lambda c: c["interval"], reverse=True)
    elif rev_o == "ascending_ease":
        review_cards.sort(key=lambda c: c["ease"])
    elif rev_o == "descending_ease":
        review_cards.sort(key=lambda c: c["ease"], reverse=True)
    elif rev_o == "relative_overdueness":
        today_d = date.fromisoformat(today)
        def _overdueness(c: dict) -> float:
            if c["interval"] <= 0:
                return 0.0
            try:
                overdue = (today_d - date.fromisoformat(c["due"][:10])).days
                return overdue / c["interval"]
            except Exception:
                return 0.0
        review_cards.sort(key=_overdueness, reverse=True)

    # ── 3. Learning cards first, then short-interval reviews; each by due ─────
    learning_cards.sort(key=lambda c: (learning_rank(c), c["due"]))

    # ── 4. Assemble queue ─────────────────────────────────────────────────────
    if _cat_override:
        mix = resolve_queue_mix(preset, _leaf_langs().get(deck_id), category)
    else:
        mix = parse_queue_mix(preset.get("queue_mix"))
    if mix is not None:
        cards = apply_queue_mix(
            {"learning": learning_cards, "review": review_cards, "new": new_cards}, mix)
    else:
        il_o = preset.get("interday_learning_review_order", "mixed")
        if il_o == "learning_first":
            lr = learning_cards + review_cards
        elif il_o == "reviews_first":
            lr = review_cards + learning_cards
        else:  # mixed: merge by due time
            lr = sorted(learning_cards + review_cards, key=lambda c: c["due"])

        nr_o = preset.get("new_review_order_override") or preset.get("new_review_order", "mixed")
        if nr_o == "new_first":
            cards = new_cards + lr
        elif nr_o == "reviews_first":
            cards = lr + new_cards
        else:  # mixed: learning first, then interleave new cards evenly among reviews
            cards = learning_cards + _interleave_cards(review_cards, new_cards)

    # ── 5. Sibling suppression (for story word-list building) ─────────────────
    if sibling_suppression and any(resolve_bury_flags(preset)):
        word_ids = {c["word_id"] for c in cards}
        suppressed = _get_virtually_buried_word_ids(word_ids, category, conn, today, now)
        if suppressed:
            cards = [c for c in cards if c["word_id"] not in suppressed]

    if conn is not None:
        conn.close()
    return cards


def get_next_card(deck_id: int, category: str) -> dict | None:
    """Top-priority card for the review session, ordered by today's story position."""
    cards = get_due_cards(deck_id, category)
    if not cards:
        return None

    # Reorder by story sentence position if a story exists for today
    today = anki_today().isoformat()
    # Import here to avoid circular import at module level
    from .stories import get_active_story, get_story_sentences
    story = get_active_story(today, category, deck_id)
    if story:
        sentences = get_story_sentences(story["id"])
        # word_id → story position
        story_pos = {s["word_id"]: s["position"] for s in sentences}
        if cards[0].get("_mix_ordered"):
            # Custom queue mix (#1694): story order only within each group
            cards = remix_with_story(cards, story_pos)
        else:
            cards.sort(key=lambda c: (learning_rank(c), story_sort_key(c, story_pos)))

    return cards[0]


def _get_presets_bulk(deck_ids: list[int], category: str | None = None) -> dict[int, dict]:
    """Batched equivalent of calling get_preset_for_deck(did, category) for each
    deck_id — a fixed number of queries instead of 2 queries per deck
    (issue #513: aggregate decks with 100+ leaves were paying this N+1 on every
    /api/today request). Preset rows are read once per preset, not once per
    deck (#1907)."""
    if not deck_ids:
        return {}
    conn = get_db()
    placeholders = ",".join("?" * len(deck_ids))
    if category:
        # #1372: a (lang, category) binding wins over decks.preset_id
        join_id = effective_preset_id_sql("d", "?")
        params = [category] + list(deck_ids)
    else:
        join_id = "d.preset_id"
        params = list(deck_ids)
    rows = conn.execute(
        f"""SELECT d.id AS deck_id, {join_id} AS preset_id,
                   d.new_review_order_override AS deck_nro_override,
                   d.bury_quick_mode           AS deck_bury_quick_mode
            FROM decks d
            WHERE d.id IN ({placeholders})""",
        params,
    ).fetchall()

    presets: dict = {}
    overrides: dict = {}  # preset_id -> non-null category override values
    preset_ids = list({r["preset_id"] for r in rows if r["preset_id"] is not None})
    if preset_ids:
        ph2 = ",".join("?" * len(preset_ids))
        presets = {r["id"]: dict(r) for r in conn.execute(
            f"SELECT * FROM deck_presets WHERE id IN ({ph2})", preset_ids
        ).fetchall()}
        if category:
            override_rows = conn.execute(
                f"SELECT * FROM preset_category_overrides WHERE category = ? AND preset_id IN ({ph2})",
                [category] + preset_ids,
            ).fetchall()
            overrides = {
                r["preset_id"]: {k: v for k, v in dict(r).items()
                                 if k not in ("id", "preset_id", "category") and v is not None}
                for r in override_rows
            }
    # #1942: a deck's own number wins over the preset's.
    own_limits = effective_new_limits(conn, deck_ids, category) if category else {}
    conn.close()

    result: dict[int, dict] = {}
    for row in rows:
        preset = presets.get(row["preset_id"])
        if preset is None:
            continue
        d = dict(preset)
        if row["deck_nro_override"] is not None:
            d["new_review_order_override"] = row["deck_nro_override"]
        if row["deck_bury_quick_mode"] is not None:
            d["bury_quick_mode"] = row["deck_bury_quick_mode"]
        # Applied last: the category override wins over the deck-level values.
        d.update(overrides.get(row["preset_id"], {}))
        if row["deck_id"] in own_limits:
            d["new_per_day"] = own_limits[row["deck_id"]]
        result[row["deck_id"]] = d
    return result


def _one_new_per_group(rows, group_of: dict) -> list:
    """New rows, counting each sibling group once (#1553: a Spanish verb and
    its form cards are one group, so the badge shows one new card per verb,
    like the queue)."""
    seen, out = set(), []
    for r in rows:
        if r["state"] != "new":
            continue
        key = group_of.get(r["word_id"], r["word_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _count_due_bulk(deck_ids: list[int], category: str) -> dict[int, dict]:
    """Batched equivalent of calling count_due(did, category) for each deck_id.

    Turns the O(N) per-deck queries (due rows / new-introduced-today / learning-
    future / preset, each on its own connection) into a fixed handful of grouped
    queries — this was the dominant cost of /api/today for aggregate decks with
    many leaves (issue #513: ~1300 queries for a 111-leaf deck)."""
    zero = {"new": 0, "learning": 0, "review": 0, "learning_future": 0, "learning_soon": 0,
            "learning_soon_first_min": None, "learning_soon_last_min": None}
    result = {did: dict(zero) for did in deck_ids}
    if not deck_ids:
        return result

    locked = get_locked_deck_ids()
    active_ids = [did for did in deck_ids if did not in locked]
    if not active_ids:
        return result

    today = anki_today().isoformat()
    now_dt = datetime.now()
    now = now_dt.isoformat(timespec="seconds")
    presets = _get_presets_bulk(active_ids, category)

    conn = get_db()
    ph = ",".join("?" * len(active_ids))

    new_today_rows = conn.execute(
        f"""SELECT c.deck_id, COUNT(DISTINCT c.id) AS cnt FROM cards c
            WHERE c.deck_id IN ({ph}) AND c.category = ?
              {ordinary_new_sql(conn)}
              AND EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at >= ? AND rl.reviewed_at < ?
              )
              AND NOT EXISTS (
                SELECT 1 FROM review_log rl
                WHERE rl.card_id = c.id AND rl.reviewed_at < ?
              )
            GROUP BY c.deck_id""",
        active_ids + [category, *_intro_window(today)],
    ).fetchall()
    new_today = {r["deck_id"]: r["cnt"] for r in new_today_rows}

    due_rows = conn.execute(
        f"""SELECT c.id, c.word_id, c.deck_id, c.state, c.due, c.interval FROM cards c
            WHERE c.deck_id IN ({ph}) AND c.category = ?
              AND c.state != 'suspended'
              AND c.deleted_at IS NULL
              AND (c.buried_until IS NULL OR c.buried_until < ?)
              AND (
                (c.state IN ('learning', 'relearn') AND {_learning_due_now_sql()})
                OR (c.state = 'review' AND c.due <= ?)
                OR (c.state = 'new' AND c.due <= ?)
              )""",
        active_ids + [category, today, now, today, today, today],
    ).fetchall()
    by_deck_rows: dict[int, list] = {}
    for r in due_rows:
        by_deck_rows.setdefault(r["deck_id"], []).append(r)

    learning_future_rows = conn.execute(
        f"""SELECT deck_id, COUNT(*) AS cnt FROM cards
            WHERE deck_id IN ({ph}) AND category = ?
              AND state IN ('learning', 'relearn')
              AND NOT {_learning_due_now_sql('')}
              AND deleted_at IS NULL
              AND (buried_until IS NULL OR buried_until < ?)
            GROUP BY deck_id""",
        active_ids + [category, now, today, today],
    ).fetchall()
    learning_future = {r["deck_id"]: r["cnt"] for r in learning_future_rows}

    learning_soon_rows = conn.execute(
        f"""SELECT deck_id, COUNT(*) AS cnt, MIN(due) AS first_due, MAX(due) AS last_due FROM cards
            WHERE deck_id IN ({ph}) AND category = ?
              AND state IN ('learning', 'relearn')
              AND {_learning_due_soon_sql('')}
              AND deleted_at IS NULL
              AND (buried_until IS NULL OR buried_until < ?)
            GROUP BY deck_id""",
        active_ids + [category, now, _tomorrow_cutoff(), today],
    ).fetchall()
    learning_soon = {r["deck_id"]: r["cnt"] for r in learning_soon_rows}
    learning_soon_due = {r["deck_id"]: (r["first_due"], r["last_due"]) for r in learning_soon_rows}
    group_of = sibling_group_map({r["word_id"] for r in due_rows if r["state"] == "new"}, conn)
    # Language-wide total cap (#1599): no single leaf may show more than that.
    langs_of = deck_langs(active_ids, conn)
    lang_rem = lang_new_remaining(category, set(langs_of.values()), conn)
    conn.close()

    for did in active_ids:
        preset = presets.get(did) or {}
        new_limit = preset.get("new_per_day", 20)
        threshold = preset.get("learned_interval", 4)
        new_done_today = new_today.get(did, 0)
        new_remaining = max(0, new_limit - new_done_today)
        if langs_of.get(did) in lang_rem:
            new_remaining = min(new_remaining, lang_rem[langs_of[did]])
        rows = by_deck_rows.get(did, [])

        def _is_learning(r) -> bool:
            return (r["state"] in ("learning", "relearn")
                    or (r["state"] == "review" and (r["interval"] or 0) < threshold))

        learning = sum(1 for r in rows if _is_learning(r))
        review = sum(1 for r in rows if r["state"] == "review" and not _is_learning(r))
        new_avail = len(limit_new_cards(_one_new_per_group(rows, group_of), new_remaining))

        first_due, last_due = learning_soon_due.get(did, (None, None))
        result[did] = {
            "new": new_avail,
            "learning": learning,
            "review": review,
            "learning_future": learning_future.get(did, 0),
            "learning_soon": learning_soon.get(did, 0),
            "learning_soon_first_min": _minutes_until(first_due, now_dt),
            "learning_soon_last_min": _minutes_until(last_due, now_dt),
        }
    return result


def count_due(deck_id: int, category: str) -> dict:
    """Returns {new, learning, review} counts for deck badge display."""
    if deck_id in get_locked_deck_ids():
        return {"new": 0, "learning": 0, "review": 0, "learning_future": 0, "learning_soon": 0,
                "learning_soon_first_min": None, "learning_soon_last_min": None}
    today = anki_today().isoformat()
    now_dt = datetime.now()
    now = now_dt.isoformat(timespec="seconds")
    preset = get_preset_for_deck(deck_id, category)
    new_limit = preset["new_per_day"]

    conn = get_db()
    new_done_today = _count_new_introduced_today(conn, deck_id, category, today)
    new_remaining = max(0, new_limit - new_done_today)
    lg = deck_langs([deck_id], conn).get(deck_id)
    lang_rem = lang_new_remaining(category, [lg], conn) if lg else {}
    if lg in lang_rem:  # language-wide total cap (#1599)
        new_remaining = min(new_remaining, lang_rem[lg])

    rows = conn.execute(
        f"""SELECT c.id, c.word_id, c.state, c.due, c.interval FROM cards c
           WHERE c.deck_id = ? AND c.category = ?
             AND c.state != 'suspended'
             AND c.deleted_at IS NULL
             AND (c.buried_until IS NULL OR c.buried_until < ?)
             AND (
               (c.state IN ('learning', 'relearn') AND {_learning_due_now_sql()})
               OR (c.state = 'review' AND c.due <= ?)
               OR (c.state = 'new' AND c.due <= ?)
             )""",
        (deck_id, category, today, now, today, today, today),
    ).fetchall()

    # A 'review' card whose interval hasn't reached learned_interval is still
    # "learning" for badge purposes (not yet learned/mature).
    threshold = preset.get("learned_interval", 4)
    def _is_learning(r) -> bool:
        return (r["state"] in ("learning", "relearn")
                or (r["state"] == "review" and (r["interval"] or 0) < threshold))

    learning = sum(1 for r in rows if _is_learning(r))
    review   = sum(1 for r in rows if r["state"] == "review" and not _is_learning(r))
    group_of = sibling_group_map({r["word_id"] for r in rows if r["state"] == "new"}, conn)
    new_avail = len(limit_new_cards(_one_new_per_group(rows, group_of), new_remaining))

    learning_future = conn.execute(
        f"""SELECT COUNT(*) FROM cards
           WHERE deck_id = ? AND category = ?
             AND state IN ('learning', 'relearn')
             AND NOT {_learning_due_now_sql('')}
             AND deleted_at IS NULL
             AND (buried_until IS NULL OR buried_until < ?)""",
        (deck_id, category, now, today, today),
    ).fetchone()[0]

    soon_row = conn.execute(
        f"""SELECT COUNT(*) AS cnt, MIN(due) AS first_due, MAX(due) AS last_due FROM cards
           WHERE deck_id = ? AND category = ?
             AND state IN ('learning', 'relearn')
             AND {_learning_due_soon_sql('')}
             AND deleted_at IS NULL
             AND (buried_until IS NULL OR buried_until < ?)""",
        (deck_id, category, now, _tomorrow_cutoff(), today),
    ).fetchone()
    learning_soon = soon_row["cnt"]

    conn.close()
    return {
        "new": new_avail,
        "learning": learning,
        "review": review,
        "learning_future": learning_future,
        "learning_soon": learning_soon,
        "learning_soon_first_min": _minutes_until(soon_row["first_due"], now_dt),
        "learning_soon_last_min": _minutes_until(soon_row["last_due"], now_dt),
    }


def update_word(word_id: int, fields: dict) -> None:
    allowed = {"word_zh", "pinyin", "definition", "pos", "traditional", "definition_zh", "notes",
               "hsk_level", "definition_de", "definition_fr", "etymology"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    conn = get_db()
    sets = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE entries SET {sets} WHERE id=?", (*updates.values(), word_id))
    conn.commit()
    conn.close()


_UNSET = object()


def update_card(card_id: int, *, state: str, due: str,
                step_index: int, interval: int,
                ease: float, repetitions: int, lapses: int,
                learning_again_count: int | None = None,
                probation: int | None = None,
                stability=_UNSET, difficulty=_UNSET, last_review=_UNSET) -> None:
    """Update a card's scheduling state.

    stability/difficulty/last_review are optional: omit them to leave the column
    untouched, or pass an explicit value (including None) to set it. This keeps
    legacy callers working while letting FSRS persist its memory state.
    """
    sets = ["state=?", "due=?", "step_index=?", "interval=?",
            "ease=?", "repetitions=?", "lapses=?"]
    vals = [state, due, step_index, interval, ease, repetitions, lapses]
    if learning_again_count is not None:
        sets.append("learning_again_count=?")
        vals.append(learning_again_count)
    if probation is not None:
        sets.append("probation=?")
        vals.append(probation)
    if stability is not _UNSET:
        sets.append("stability=?")
        vals.append(stability)
    if difficulty is not _UNSET:
        sets.append("difficulty=?")
        vals.append(difficulty)
    if last_review is not _UNSET:
        sets.append("last_review=?")
        vals.append(last_review)
    vals.append(card_id)
    conn = get_db()
    conn.execute(f"UPDATE cards SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    conn.close()


def bury_card(card_id: int) -> None:
    """Bury a card until tomorrow (hidden for the rest of today)."""
    today = anki_today().isoformat()
    conn = get_db()
    conn.execute("UPDATE cards SET buried_until = ? WHERE id = ?", (today, card_id))
    conn.commit()
    conn.close()


def unbury_card(card_id: int) -> None:
    """Remove burial — card becomes available immediately."""
    conn = get_db()
    conn.execute("UPDATE cards SET buried_until = NULL WHERE id = ?", (card_id,))
    conn.commit()
    conn.close()


def set_card_buried_until(card_id: int, buried_until: str | None) -> None:
    """Restore buried_until to an exact value (used by undo)."""
    conn = get_db()
    conn.execute("UPDATE cards SET buried_until = ? WHERE id = ?", (buried_until, card_id))
    conn.commit()
    conn.close()


def get_descendant_leaf_deck_ids(deck_id: int, category: str | None = None, lang: str | None = None) -> list[int]:
    """Return all category-leaf deck IDs under deck_id (depth-first). Optionally filter by category and/or lang."""
    conn = get_db()
    rows = conn.execute("SELECT id, parent_id, category, lang FROM decks WHERE deleted_at IS NULL").fetchall()
    conn.close()

    children_map: dict = {}
    deck_cat: dict = {}
    deck_lang: dict = {}
    for row in rows:
        deck_cat[row["id"]] = row["category"]
        deck_lang[row["id"]] = row["lang"]
        pid = row["parent_id"]
        children_map.setdefault(pid, []).append(row["id"])

    # Pseudo language "multi" (#1378): every enabled language together.
    disabled_langs: set[str] = set()
    if lang == MULTI_LANG:
        from .stories import get_disabled_langs
        disabled_langs = set(get_disabled_langs())

    def _lang_ok(did: int) -> bool:
        if lang is None:
            return True
        if lang == MULTI_LANG:
            return deck_lang.get(did) not in disabled_langs
        return deck_lang.get(did) == lang

    result = []
    stack = [deck_id]
    while stack:
        current = stack.pop()
        cat = deck_cat.get(current)
        kids = children_map.get(current, [])
        if cat is not None:  # category leaf
            if (category is None or cat == category) and _lang_ok(current):
                result.append(current)
        for kid in kids:
            stack.append(kid)
    return result


def get_parent_deck_id(deck_id: int) -> int | None:
    """Return the parent deck ID for a given deck, or None if it's a root deck."""
    conn = get_db()
    row = conn.execute("SELECT parent_id FROM decks WHERE id = ?", (deck_id,)).fetchone()
    conn.close()
    return row["parent_id"] if row else None


_CATEGORY_ENABLED_COLUMN = {
    "reading": "reading_enabled",
    "listening": "listening_enabled",
    "creating": "creating_enabled",
}


def category_disabled_deck_ids(category: str) -> set[int]:
    """IDs of decks whose preset has <category>_enabled = 0.

    Cards of that category in these decks are excluded from mixed/any-cat
    queues, due counts and the unfinished virtual deck. The cards themselves
    are kept untouched so re-enabling the preset flag brings them back.
    """
    col = _CATEGORY_ENABLED_COLUMN[category]
    conn = get_db()
    rows = conn.execute(
        f"""SELECT d.id FROM decks d
           JOIN deck_presets p ON p.id = d.preset_id
           WHERE p.{col} = 0"""
    ).fetchall()
    conn.close()
    return {r["id"] for r in rows}


# SQL fragment matching cards that belong to a category disabled for their
# deck's preset (reading/listening/creating each independently switchable).
_CATEGORY_DISABLED_SQL = (
    "EXISTS (SELECT 1 FROM decks d JOIN deck_presets p ON p.id = d.preset_id "
    "WHERE d.id = deck_id AND ("
    "  (category = 'reading' AND p.reading_enabled = 0)"
    "  OR (category = 'listening' AND p.listening_enabled = 0)"
    "  OR (category = 'creating' AND p.creating_enabled = 0)"
    "))"
)


def _learning_due_now_sql(prefix: str = "c.") -> str:
    """SQL fragment matching learning/relearn cards due RIGHT NOW.

    Takes two params: now (ISO datetime), today (anki_today() ISO date).

    cards.due holds two shapes for learning cards: the minute steps (1m/10m)
    store an ISO datetime, the cross-day steps (1d/3d) store a bare date. A
    bare date means "due when that Anki day starts", so it must be compared
    against anki_today() — never against now. Between midnight and the day
    cutoff (4am) the Anki day is still yesterday, and a plain string comparison
    reads tomorrow's date as already due ('2026-08-16' <= '2026-08-16T03:13'),
    so the deck badges showed dozens of cards the queue refused to hand out —
    Daniel saw "73 due" and an immediate "all done" (#762).
    """
    d = f"{prefix}due"
    return (f"((instr({d}, 'T') > 0 AND {d} <= ?) "
            f" OR (instr({d}, 'T') = 0 AND {d} <= ?))")


def _learning_due_today_sql(prefix: str = "c.") -> str:
    """SQL fragment matching learning/relearn cards due anywhere in the current
    Anki day — the queue's cut, wider than _learning_due_now_sql() because
    queue_manager re-checks each timestamp against `now` when handing cards out.

    Takes two params: _tomorrow_cutoff(), today (anki_today() ISO date).

    Same two due shapes as _learning_due_now_sql(). The old cut was a single
    `due < tomorrow` against a bare date, which between midnight and the cutoff
    dropped every minute-step card of the current Anki day
    ('2026-08-16T03:00' < '2026-08-16' is false) — the other half of #762.
    """
    d = f"{prefix}due"
    return (f"((instr({d}, 'T') > 0 AND {d} < ?) "
            f" OR (instr({d}, 'T') = 0 AND {d} <= ?))")


def _learning_due_soon_sql(prefix: str = "c.") -> str:
    """SQL fragment matching learning/relearn cards that come back LATER TODAY —
    after `now` but before tomorrow's day cutoff.

    Takes two params: now (ISO datetime), _tomorrow_cutoff().

    Only the minute steps (1m/10m) qualify, so this deliberately matches the
    datetime shape of `due` alone. A bare date means "due when that Anki day
    starts": if it is <= today the card is already due now, and if it is later
    it belongs to another day — the 1d/3d steps must never be counted as
    "coming back today" (#844).
    """
    d = f"{prefix}due"
    return f"(instr({d}, 'T') > 0 AND {d} > ? AND {d} < ?)"


def _minutes_until(due_iso: str | None, now: datetime) -> int | None:
    """距 `now` 的整分钟数，向上取整，最小 0；`due_iso` 为 None 时返回 None（#1182）。

    `now` 必须由调用方传入——本模块的 `datetime` 会被测试 monkeypatch 成固定时间，
    这里绝不能自己再调一次 `datetime.now()`，否则冻结时间的测试会读到真实时钟。
    """
    if due_iso is None:
        return None
    due_dt = datetime.fromisoformat(due_iso)
    return max(0, math.ceil((due_dt - now).total_seconds() / 60))


def _combine_soon_minutes(pairs: list[tuple]) -> tuple:
    """把多组 (first_min, last_min) 合并成一组——聚合到父牌组/多牌组求和时用。

    first 取全体非 None 值中的最小，last 取最大；全是 None 就还是 None。
    """
    firsts = [f for f, _ in pairs if f is not None]
    lasts = [l for _, l in pairs if l is not None]
    return (min(firsts) if firsts else None, max(lasts) if lasts else None)


def _tomorrow_cutoff() -> str:
    """The moment the current Anki day ends, as a full ISO datetime."""
    return datetime.combine(
        anki_today() + timedelta(days=1), time(hour=get_day_cutoff_hour())
    ).isoformat(timespec="seconds")


def _leaf_decks_with_category(root_deck_id: int, lang: str | None = None) -> list[tuple[int, str]]:
    """Return [(deck_id, category)] for all category leaves under root_deck_id.

    Leaves whose preset disables their own category are omitted. Optionally
    filter descendant leaves by lang (direct category-leaf decks are never
    filtered — same rule as leaf_ids()).
    """
    disabled = {cat: category_disabled_deck_ids(cat) for cat in _CATEGORY_ENABLED_COLUMN}

    def _keep(deck_id: int, category: str) -> bool:
        return deck_id not in disabled.get(category, ())

    all_leaf_ids = get_descendant_leaf_deck_ids(root_deck_id, lang=lang)
    if not all_leaf_ids:
        deck = get_deck(root_deck_id)
        if deck and deck["category"] and _keep(root_deck_id, deck["category"]):
            return [(root_deck_id, deck["category"])]
        return []
    conn = get_db()
    placeholders = ','.join('?' * len(all_leaf_ids))
    rows = conn.execute(
        f"SELECT id, category FROM decks WHERE id IN ({placeholders})", all_leaf_ids
    ).fetchall()
    conn.close()
    return [(r["id"], r["category"]) for r in rows if r["category"] and _keep(r["id"], r["category"])]


class _DueBatch:
    """Everything the all-categories counts need, loaded lazily, at most once, and
    shared by many scopes (the home page asks for every parent deck, #1907).
    Read-only for its users: the cached lists and card dicts are shared."""

    def __init__(self, leaf_pairs: list, root_ids: list):
        # all_pairs keeps locked leaves: their new cards introduced today still
        # count against a root's cap. They never have due cards.
        self.all_pairs = list(dict.fromkeys(leaf_pairs))
        locked = get_locked_deck_ids()
        self.leaf_pairs = [p for p in self.all_pairs if p[0] not in locked]
        self.ids = sorted({d for d, _ in self.all_pairs})
        self.all_ids = sorted(set(self.ids) | set(root_ids))
        self.cats = sorted({c for _, c in self.all_pairs})
        self.today = anki_today().isoformat()
        self.now_dt = datetime.now()
        self.now = self.now_dt.isoformat(timespec="seconds")

    def _rows_by_pair(self, columns: str, condition: str, params: tuple) -> dict:
        ids = sorted({d for d, _ in self.leaf_pairs})
        if not ids:
            return {}
        wanted = set(self.leaf_pairs)
        conn = get_db()
        rows = conn.execute(
            f"""SELECT c.deck_id, c.category, {columns} FROM cards c
                WHERE c.deck_id IN ({",".join("?" * len(ids))})
                  AND c.deleted_at IS NULL
                  AND (c.buried_until IS NULL OR c.buried_until < ?)
                  AND {condition}""",
            (*ids, self.today, *params),
        ).fetchall()
        conn.close()
        out: dict = {}
        for r in rows:
            key = (r["deck_id"], r["category"])
            if key in wanted:
                out.setdefault(key, []).append(r)
        return out

    @cached_property
    def due_rows(self) -> dict:
        return self._rows_by_pair(
            "c.id, c.word_id, c.state, c.interval",
            f"""c.state != 'suspended' AND (
                  (c.state IN ('learning', 'relearn') AND {_learning_due_now_sql()})
                  OR (c.state = 'review' AND c.due <= ?)
                  OR (c.state = 'new' AND c.due <= ?))""",
            (self.now, self.today, self.today, self.today))

    @cached_property
    def soon_rows(self) -> dict:
        return self._rows_by_pair(
            "c.word_id, c.due",
            f"c.state IN ('learning', 'relearn') AND {_learning_due_soon_sql()}",
            (self.now, _tomorrow_cutoff()))

    @cached_property
    def introduced(self) -> dict:
        return {
            (d, cat): n
            for cat in self.cats
            for d, n in _new_done_today_bulk(
                [d for d, c in self.all_pairs if c == cat], cat).items()
        }

    @cached_property
    def due_cards(self) -> dict:
        """{(deck_id, category): get_due_cards() of that leaf, without mix tags}."""
        out = {}
        if not self.leaf_pairs:
            return out
        # All leaves' rows in one query instead of one per leaf.
        conn = get_db()
        rows_by_pair: dict = {}
        for r in _fetch_due_card_rows(
                conn, sorted({d for d, _ in self.leaf_pairs}), self.cats, self.today):
            rows_by_pair.setdefault((r["deck_id"], r["category"]), []).append(r)
        conn.close()
        # Only visit leaves with due cards (hundreds of dated leaves are empty).
        # Passing _preset skips the per-leaf language cap, which gives the same
        # result because _any_cat_selection() applies it across leaves.
        for deck_id, cat in self.leaf_pairs:
            rows = rows_by_pair.get((deck_id, cat))
            if not rows:
                continue
            # Per-category overrides are ignored in an all-categories session (#1698)
            cards = get_due_cards(
                deck_id, cat,
                _preset=self.cat_presets[cat].get(deck_id),
                _new_done_today=self.introduced.get((deck_id, cat), 0),
                _cat_override=False,
                _new_order_overrides=self.order_overrides,
                _rows=rows,
                _langs=self.langs_of,
            )
            # Each leaf's get_due_cards() tags its cards with its OWN preset's
            # queue mix. The session decides the mix once, so drop those tags:
            # leaves with different presets otherwise left a half-tagged list
            # that crashed the unified story (KeyError '_mix_group', #1708).
            _strip_mix_tags(cards)
            out[(deck_id, cat)] = cards
        return out

    @cached_property
    def langs_of(self) -> dict:
        return deck_langs(self.all_ids)

    @cached_property
    def base_presets(self) -> dict:
        # In bulk: two get_preset_for_deck() calls per leaf were most of the time
        # of the counts with a few hundred daily decks (#1738).
        return _get_presets_bulk(self.all_ids)

    @cached_property
    def cat_presets(self) -> dict:
        return {cat: _get_presets_bulk(self.all_ids, cat) for cat in self.cats}

    def base_preset(self, deck_id: int) -> dict | None:
        return self.base_presets.get(deck_id) or get_preset_for_deck(deck_id)

    def cat_preset(self, deck_id: int, category: str) -> dict | None:
        return (self.cat_presets.get(category, {}).get(deck_id)
                or get_preset_for_deck(deck_id, category))

    @cached_property
    def new_gates(self) -> NewCardGates:
        return NewCardGates()

    @cached_property
    def lang_rem(self) -> dict:
        return {cat: lang_new_remaining(cat) for cat in self.cats}

    def _word_ids(self) -> set:
        """Words of the due rows, plus those of the due cards once loaded (the
        selection loads them first; counting alone must not load them)."""
        words = {r["word_id"] for rows in self.due_rows.values() for r in rows}
        if "due_cards" in self.__dict__:
            words |= {c["word_id"] for cards in self.due_cards.values() for c in cards}
        return words

    @cached_property
    def group_of(self) -> dict:
        conn = get_db()
        out = sibling_group_map(self._word_ids(), conn)  # #1553
        conn.close()
        return out

    @cached_property
    def irregular(self) -> set:
        conn = get_db()
        out = _irregular_verb_word_ids(conn, self._word_ids())
        conn.close()
        return out

    @cached_property
    def ranks(self):
        from .sibling_priority import CategoryRanks
        return CategoryRanks()

    @cached_property
    def auto_ids(self) -> set:
        return daily_target_card_ids()

    @cached_property
    def order_overrides(self) -> dict:
        return _load_new_order_overrides()


def _drop_outranked_siblings(cards: list[dict], batch: _DueBatch) -> list[dict]:
    """All-categories session: of several due cards of one sibling group keep
    only the one with the best sibling rank (database/sibling_priority). The
    others would be buried by bury_siblings() as soon as the first one is
    reviewed anyway - this decides WHICH one that is (default: creating), instead
    of whichever category happened to come first in the queue.

    Only cards the winner's preset would really bury are dropped, and the #1395
    exemption (an irregular verb's creating card survives its own reading /
    listening card) is kept.
    """
    if len(cards) < 2:
        return cards
    from .sibling_priority import sibling_rank
    group_of = batch.group_of
    groups: dict = {}
    for c in cards:
        groups.setdefault(group_of.get(c["word_id"], c["word_id"]), []).append(c)
    drop: set[int] = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        lg = batch.langs_of.get(members[0]["deck_id"], "zh")
        cr = batch.ranks[lg]
        members.sort(key=lambda c: sibling_rank(c["state"], c["category"], c["id"], cr))
        winner = members[0]
        bury_new, bury_review, bury_learning = resolve_bury_flags(
            batch.base_preset(winner["deck_id"]) or {})
        for c in members[1:]:
            st = c["state"]
            if not ((st == "new" and bury_new) or (st == "review" and bury_review)
                    or (st in ("learning", "relearn") and bury_learning)):
                continue
            if (c["category"] == "creating" and c["word_id"] == winner["word_id"]
                    and winner["category"] in ("reading", "listening")):
                if c["word_id"] in batch.irregular:
                    continue
            drop.add(c["id"])
    return [c for c in cards if c["id"] not in drop] if drop else cards


def _any_cat_selection(root_deck_id: int, leaf_pairs: list,
                       batch: _DueBatch | None = None) -> list[dict]:
    """Which cards an all-categories session serves (unordered): every leaf's
    due cards, the new-card caps, and one card per sibling group. Shared by
    get_due_cards_any_cat() and count_due_any_cat() so header and queue agree.
    batch: shared data of several scopes (#1907); its contents are not modified."""
    if batch is None:
        batch = _DueBatch(leaf_pairs, [root_deck_id])
    all_cards = [c for pair in leaf_pairs for c in batch.due_cards.get(pair, ())]
    if not all_cards:
        return []

    # Language-wide total cap per category (#1599)
    langs_of = batch.langs_of
    all_cards = reorder_new_cards(all_cards, langs_of, batch.order_overrides)  # #1713, before the caps
    # The numbers parent decks set for themselves (#1942)
    for cat in {cat for _, cat in leaf_pairs}:
        gates = batch.new_gates.gates(root_deck_id, [d for d, c in leaf_pairs if c == cat], cat)
        if gates:
            kept = {c["id"] for c in cap_new_cards_by_gates(
                [c for c in all_cards if c["category"] == cat], gates)}
            all_cards = [c for c in all_cards if c["category"] != cat or c["id"] in kept]
    for cat in {cat for _, cat in leaf_pairs}:
        lang_rem = batch.lang_rem.get(cat)
        if not lang_rem:
            continue
        cat_cards = [c for c in all_cards if c["category"] == cat]
        kept = {c["id"] for c in cap_new_cards_by_lang(cat_cards, lang_rem, langs_of)}
        all_cards = [c for c in all_cards if c["category"] != cat or c["id"] in kept]
    if not all_cards:
        return []

    # Apply root deck's per-category new cap across all leaf decks combined
    cats_in_tree = {cat for _, cat in leaf_pairs}
    for cat in cats_in_tree:
        # #1736: the root's cap only governs leaves of the root's language
        cat_deck_ids = _root_lang_deck_ids(
            root_deck_id, [did for did, c in leaf_pairs if c == cat], langs_of=langs_of)
        if len(cat_deck_ids) <= 1:
            continue
        root_preset = batch.cat_preset(root_deck_id, cat)
        if not root_preset:
            continue
        # Each card sits in one deck, so the per-leaf numbers add up.
        root_new_done = sum(batch.introduced.get((d, cat), 0) for d in cat_deck_ids)
        root_new_remaining = max(0, root_preset["new_per_day"] - root_new_done)
        root_ids = set(cat_deck_ids)
        cat_new = [c for c in all_cards if c["state"] == "new" and c["category"] == cat
                   and c["deck_id"] in root_ids]
        kept_ids = {c["id"] for c in limit_new_cards(cat_new, root_new_remaining)}
        remove_ids = {c["id"] for c in cat_new if c["id"] not in kept_ids}
        all_cards = [c for c in all_cards if c["id"] not in remove_ids]
    return _drop_outranked_siblings(all_cards, batch)


def get_due_cards_any_cat(root_deck_id: int, lang: str | None = None) -> list[dict]:
    """All due cards across every category under root_deck_id, priority-sorted.

    Cards are ordered so that the highest-priority card is first.  When a story
    exists the order follows its narrative position; otherwise cards are sorted
    by state (learning/relearn → review → new), category order, and due time.
    """
    leaf_pairs = _leaf_decks_with_category(root_deck_id, lang=lang)
    all_cards = _any_cat_selection(root_deck_id, leaf_pairs)
    if not all_cards:
        return []

    # Build category order index from root deck's preset
    preset = get_preset_for_deck(root_deck_id)
    order_str = preset.get("category_order", "listening,reading,creating")
    cat_order = {c.strip(): i for i, c in enumerate(order_str.split(","))}

    # Reorder by story sentence position (same as get_next_card for single-cat)
    today = anki_today().isoformat()
    from .stories import get_active_story, get_story_sentences
    story_pos: dict = {}
    for deck_id, cat in leaf_pairs:
        story = get_active_story(today, cat, deck_id)
        if story:
            for s in get_story_sentences(story["id"]):
                # One sentence can map to several words (token-segmentation):
                # get_story_sentences() exposes word_ids (list), not word_id.
                for wid in s["word_ids"]:
                    story_pos[wid] = s["position"]
    # Unified story is stored as category="unified" on the root deck —
    # the per-category loop above never finds it, so check explicitly.
    if not story_pos:
        # lang-scoped (#1378): otherwise the 🌐 multi story would shadow a
        # language tab's own unified story (and vice versa).
        unified_story = get_active_story(today, "unified", root_deck_id, lang=lang)
        if unified_story:
            for s in get_story_sentences(unified_story["id"]):
                for wid in s["word_ids"]:
                    story_pos[wid] = s["position"]

    # Custom queue mix (#1694): taken from the first LEAF's preset, not the root
    # deck's (the root "All" deck is shared by every language).
    mix = (parse_queue_mix((get_preset_for_deck(leaf_pairs[0][0]) or {}).get("queue_mix"))
           if leaf_pairs else None)
    if mix is not None:
        thresholds = {
            did: (get_preset_for_deck(did) or {}).get("learned_interval", 4)
            for did, _ in leaf_pairs
        }
        def _mlrn(c: dict) -> bool:
            return _still_learning(c, thresholds.get(c["deck_id"], 4))
        if story_pos:
            inner = lambda c: (story_sort_key(c, story_pos), cat_order.get(c["category"], 99))
        else:
            inner = lambda c: (cat_order.get(c["category"], 99), c["due"])
        learning_g = sorted([c for c in all_cards if _mlrn(c)], key=inner)
        review_g = sorted([c for c in all_cards if c["state"] == "review" and not _mlrn(c)], key=inner)
        new_g = sorted([c for c in all_cards if c["state"] == "new"], key=inner)
        return apply_queue_mix({"learning": learning_g, "review": review_g, "new": new_g}, mix)

    if story_pos:
        # Story exists: learning/relearn cards first (#920), then narrative order.
        # Cards the story doesn't cover are grouped by story_sort_key (#732) —
        # learning/review leftovers ahead of it, new cards behind it — instead of
        # all landing behind every new card.
        # Use category_order as tiebreaker so same-word cards respect deck settings.
        all_cards.sort(key=lambda c: (
            learning_rank(c),
            story_sort_key(c, story_pos),
            cat_order.get(c["category"], 99),
        ))
    else:
        # No story: learning-first. Cards actually in the learning steps rank 0;
        # a review card below its deck's learned_interval is still "learning"
        # (rank 1) and comes before learned cards, but after rank 0 (#920).
        thresholds = {
            did: (get_preset_for_deck(did) or {}).get("learned_interval", 4)
            for did, _ in leaf_pairs
        }
        def _rank(c: dict) -> int:
            if learning_rank(c) == 0:
                return 0
            if _still_learning(c, thresholds.get(c["deck_id"], 4)):
                return 1
            return 2 if c["state"] == "review" else 3
        all_cards.sort(key=lambda c: (
            _rank(c),
            cat_order.get(c["category"], 99),
            c["due"],
        ))
    return all_cards


def count_due_any_cat(root_deck_id: int, lang: str | None = None,
                      new_ids: set[int] | None = None, *,
                      leaf_pairs: list | None = None,
                      batch: _DueBatch | None = None) -> dict:
    """Deduplicated due counts across all categories under root_deck_id.

    Each word is counted once (in its highest-priority category). The review
    header and the home page's parent decks both use this (#1907).
    """
    if leaf_pairs is None:
        leaf_pairs = _leaf_decks_with_category(root_deck_id, lang=lang)
    if batch is None:
        batch = _DueBatch(leaf_pairs, [root_deck_id])
    # new_ids: the live review queue already knows which new cards it still
    # serves (it was built from this same selection) - the review routes pass it
    # so the 1-2 s selection below doesn't run after every rating (#1738).
    # New cards: the queue (get_due_cards_any_cat) caps each category on its
    # own, so the header must too (#1608). Word-dedup first and caps second
    # dropped a creating card whenever its word's listening card was over the
    # listening cap — the queue still served it and the number never moved.
    # Since the per-language sibling priority the queue also keeps only one card
    # per word, so count the new cards it really serves (same selection).
    from_selection = new_ids is None
    if from_selection:
        new_ids = {c["id"] for c in _any_cat_selection(root_deck_id, leaf_pairs, batch)
                   if c["state"] == "new"}
    counts = count_due_deduped(leaf_pairs, new_ids, batch)
    # A fresh selection only holds cards that are still new; the live queue's
    # ids may be stale and are checked against the database.
    counts["new"] = len(new_ids) if from_selection else _count_still_new(new_ids)
    return counts


def count_due_any_cat_bulk(scopes: dict) -> dict:
    """count_due_any_cat() for many parent decks sharing one data load (#1907).
    scopes: {key: (root_deck_id, leaf_pairs)}; returns {key: counts}."""
    disabled = {cat: category_disabled_deck_ids(cat) for cat in _CATEGORY_ENABLED_COLUMN}
    # Same leaf filter and order (deck id) as _leaf_decks_with_category(): the
    # order decides which new cards survive a cap.
    kept = {
        key: (root, sorted(p for p in pairs if p[0] not in disabled.get(p[1], ())))
        for key, (root, pairs) in scopes.items()
    }
    batch = _DueBatch([p for _, pairs in kept.values() for p in pairs],
                      [root for root, _ in kept.values()])
    result = {}
    for key, (root, pairs) in kept.items():
        if not any(p in batch.due_rows or p in batch.soon_rows for p in pairs):
            result[key] = {"new": 0, "learning": 0, "review": 0, "learning_soon": 0,
                           "learning_soon_first_min": None, "learning_soon_last_min": None}
            continue
        result[key] = count_due_any_cat(root, leaf_pairs=pairs, batch=batch)
    return result


def _count_still_new(card_ids: set[int]) -> int:
    """How many of these cards are still new, not deleted and not buried."""
    if not card_ids:
        return 0
    conn = get_db()
    ph = ",".join("?" * len(card_ids))
    row = conn.execute(
        f"""SELECT COUNT(*) AS cnt FROM cards
            WHERE id IN ({ph}) AND state = 'new' AND deleted_at IS NULL
              AND (buried_until IS NULL OR buried_until < ?)""",
        (*card_ids, anki_today().isoformat()),
    ).fetchone()
    conn.close()
    return row["cnt"]


def _lang_capped_pair_total(new_by_pair: dict, batch: _DueBatch) -> int:
    """Sum of {(deck_id, category): n} with each bound (lang, category)
    clamped to its total daily budget (#1599)."""
    if not new_by_pair:
        return 0
    total = 0
    for cat in {c for _, c in new_by_pair}:
        sub = {k: n for k, n in new_by_pair.items() if k[1] == cat}
        total += sum(clamp_new_by_lang(sub, batch.lang_rem.get(cat), batch.langs_of).values())
    return total


def _lang_capped_new_total(per_deck: dict, category: str) -> int:
    """Sum of per-leaf new counts, each bound language clamped to its total
    daily budget (#1599)."""
    langs_of = deck_langs(per_deck.keys())
    rem = lang_new_remaining(category, set(langs_of.values()))
    sums: dict[str, int] = {}
    for did, c in per_deck.items():
        lg = langs_of.get(did, "zh")
        sums[lg] = sums.get(lg, 0) + c.get("new", 0)
    return sum(min(n, rem[lg]) if lg in rem else n for lg, n in sums.items())


def _apply_root_new_cap(root_deck_id, deck_ids, category, per_deck, current_new,
                        conn, auto_counts) -> int:
    """Root deck's combined new cap on an already language-capped new total
    (#1736). Only leaves sharing the root's language are clamped; the rest of
    current_new (other languages, already clamped by their own language caps)
    passes through. All leaves in the root's language = the old formula."""
    root_ids = _root_lang_deck_ids(root_deck_id, deck_ids, conn)
    if len(root_ids) <= 1:
        return current_new
    root_preset = get_preset_for_deck(root_deck_id, category)
    if not root_preset:
        return current_new
    today = anki_today().isoformat()
    root_new_done = _count_new_introduced_today_multi(conn, root_ids, category, today)
    root_new_remaining = max(0, root_preset["new_per_day"] - root_new_done)
    root_set = set(root_ids)
    auto_new = sum(n for (did, cat), n in auto_counts.items()
                   if did in root_set and cat == category)
    root_part = _lang_capped_new_total(
        {d: per_deck.get(d, {}) for d in root_ids}, category)
    other = current_new - root_part
    return other + auto_new + min(max(0, root_part - auto_new), root_new_remaining)


def _gate_counts(per_deck: dict, root_deck_id, category: str,
                 gates: NewCardGates | None = None) -> dict:
    """per_deck ({deck_id: counts}) with `new` limited by the parent decks' own
    numbers (#1942)."""
    active = (gates or NewCardGates()).gates(root_deck_id, list(per_deck), category)
    if not active:
        return per_deck
    new = clamp_new_by_gates({d: c.get("new", 0) for d, c in per_deck.items()}, active)
    return {d: {**c, "new": new[d]} for d, c in per_deck.items()}


def count_due_by_category(root_deck_id: int, lang: str | None = None) -> dict:
    """Per-category {new, learning, review} counts for mixed review display."""
    leaf_pairs = _leaf_decks_with_category(root_deck_id, lang=lang)
    ids_by_category: dict[str, list[int]] = {}
    for deck_id, category in leaf_pairs:
        ids_by_category.setdefault(category, []).append(deck_id)

    result: dict[str, dict[str, int]] = {}
    per_deck_by_cat: dict[str, dict] = {}
    gates = NewCardGates()
    for category, cat_deck_ids in ids_by_category.items():
        per_deck = _gate_counts(_count_due_bulk(cat_deck_ids, category),
                                root_deck_id, category, gates)
        per_deck_by_cat[category] = per_deck
        agg = {"new": 0, "learning": 0, "review": 0, "learning_soon": 0}
        soon_pairs = []
        for c in per_deck.values():
            for k in agg:
                agg[k] += c.get(k, 0)
            soon_pairs.append((c.get("learning_soon_first_min"), c.get("learning_soon_last_min")))
        agg["learning_soon_first_min"], agg["learning_soon_last_min"] = _combine_soon_minutes(soon_pairs)
        agg["new"] = _lang_capped_new_total(per_deck, category)
        result[category] = agg

    # Apply root deck's per-category new cap (Anki parent-deck behaviour)
    conn = get_db()
    for category in result:
        cat_deck_ids = [did for did, cat in leaf_pairs if cat == category]
        result[category]["new"] = _apply_root_new_cap(
            root_deck_id, cat_deck_ids, category, per_deck_by_cat[category],
            result[category]["new"], conn, daily_target_new_counts(conn))
    conn.close()

    return result


def get_due_cards_multi(deck_ids: list[int], category: str, *, root_deck_id: int | None = None, sibling_suppression: bool = False) -> list[dict]:
    """Due cards across multiple decks, merged and priority-sorted.

    Learning cards always come first (sorted by due), then review and new cards
    are combined according to new_review_order: "mixed" interleaves new cards
    evenly among review cards; "reviews_first" appends new cards after reviews;
    "new_first" prepends new cards before reviews.

    root_deck_id: if provided, its new_per_day limit acts as a combined cap
    across all leaf decks (Anki parent-deck behaviour).
    """
    # Batch-fetch what get_due_cards() would otherwise look up per deck (issue
    # #513: this was 2 preset queries + 1 new-count query PER deck — for a
    # 111-leaf aggregate deck that's 300+ queries just for these inputs).
    presets_by_cat = _get_presets_bulk(deck_ids, category)
    presets_base = _get_presets_bulk(deck_ids, None)
    new_today_map = _new_done_today_bulk(deck_ids, category)
    order_overrides = _load_new_order_overrides()

    all_cards = []
    for deck_id in deck_ids:
        all_cards.extend(get_due_cards(
            deck_id, category, sibling_suppression=sibling_suppression,
            _preset=presets_by_cat.get(deck_id),
            _new_done_today=new_today_map.get(deck_id, 0),
            _cat_override=False,  # resolved once below for the whole group
            _new_order_overrides=order_overrides,
        ))

    # Each deck may have its own learned_interval; a review card below its deck's
    # threshold is still "learning" and queues with the learning group.
    thresholds = {
        did: (presets_base.get(did) or {}).get("learned_interval", 4)
        for did in deck_ids
    }
    def _lrn(c: dict) -> bool:
        return _still_learning(c, thresholds.get(c["deck_id"], 4))
    learning_cards = [c for c in all_cards if _lrn(c)]
    review_cards   = [c for c in all_cards if c["state"] == "review" and not _lrn(c)]
    new_cards      = [c for c in all_cards if c["state"] == "new"]

    # Language-wide total cap for bound (lang, category) pairs (#1599)
    if deck_ids:
        langs_of = deck_langs(deck_ids)
        # Across leaves, before any cap (#1713): leaves were only sorted inside.
        new_cards = reorder_new_cards(new_cards, langs_of)
        # The numbers parent decks set for themselves (#1942)
        new_cards = cap_new_cards_by_gates(
            new_cards, NewCardGates().gates(root_deck_id, deck_ids, category))
        lang_rem = lang_new_remaining(category, set(langs_of.values()))
        new_cards = cap_new_cards_by_lang(new_cards, lang_rem, langs_of)

    # Apply parent deck's combined new-card cap (Anki-style)
    if root_deck_id is not None and len(deck_ids) > 1:
        root_preset = get_preset_for_deck(root_deck_id, category)
        if root_preset:
            root_new_limit = root_preset["new_per_day"]
            today = anki_today().isoformat()
            conn = get_db()
            # #1736: the root's cap governs only leaves of the root's language
            root_ids = set(_root_lang_deck_ids(root_deck_id, deck_ids, conn))
            root_new_done = _count_new_introduced_today_multi(conn, list(root_ids), category, today) if root_ids else 0
            conn.close()
            root_new_remaining = max(0, root_new_limit - root_new_done)
            if len(root_ids) > 1:
                limited = limit_new_cards(
                    [c for c in new_cards if c["deck_id"] in root_ids], root_new_remaining)
                kept = {c["id"] for c in limited}
                new_cards = [c for c in new_cards
                             if c["deck_id"] not in root_ids or c["id"] in kept]

    learning_cards.sort(key=lambda c: (learning_rank(c), c["due"]))
    review_cards.sort(key=lambda c: c["due"])
    # new_cards keep the per-deck gather/sort order from get_due_cards

    preset = presets_base.get(deck_ids[0], {}) if deck_ids else {}
    mix_lang = deck_langs(deck_ids[:1]).get(deck_ids[0]) if deck_ids else None
    mix = resolve_queue_mix(preset, mix_lang, category)
    if mix is not None:
        return apply_queue_mix(
            {"learning": learning_cards, "review": review_cards, "new": new_cards}, mix)
    # Per-deck get_due_cards may have tagged cards with the preset mix (#1698)
    _strip_mix_tags(all_cards)
    nr_o = preset.get("new_review_order_override") or preset.get("new_review_order", "mixed")

    if nr_o == "new_first":
        review_new = new_cards + review_cards
    elif nr_o == "reviews_first":
        review_new = review_cards + new_cards
    else:  # mixed: interleave new cards evenly among review cards
        review_new = _interleave_cards(review_cards, new_cards)

    return learning_cards + review_new


def count_due_multi(deck_ids: list[int], category: str, *, root_deck_id: int | None = None) -> dict:
    """Aggregate due counts across multiple decks."""
    total = {"new": 0, "learning": 0, "review": 0, "learning_soon": 0}
    per_deck = _gate_counts(_count_due_bulk(deck_ids, category), root_deck_id, category)
    soon_pairs = []
    for deck_id in deck_ids:
        c = per_deck.get(deck_id, {})
        for k in total:
            total[k] += c.get(k, 0)
        soon_pairs.append((c.get("learning_soon_first_min"), c.get("learning_soon_last_min")))
    total["learning_soon_first_min"], total["learning_soon_last_min"] = _combine_soon_minutes(soon_pairs)
    total["new"] = _lang_capped_new_total(per_deck, category)  # #1599

    if root_deck_id is not None and len(deck_ids) > 1:
        conn = get_db()
        try:
            total["new"] = _apply_root_new_cap(
                root_deck_id, deck_ids, category, per_deck, total["new"],
                conn, daily_target_new_counts())
        finally:
            conn.close()

    return total


def count_due_deduped(leaf_pairs: list[tuple[int, str]],
                      new_ids: set[int] | None = None,
                      batch: _DueBatch | None = None) -> dict:
    """Count unique due words across multiple category leaf decks for parent badge display.

    Each word is counted once, in the category of its highest-priority due card
    (database/sibling_priority.sibling_rank: learning first, then the language's
    sibling priority, then review before new).

    Respects the bury_siblings setting. Falls back to a simple sum if disabled.

    new_ids: if given, new cards outside this set (over the caps, so not shown
    today) are ignored before ranking, so they cannot hide a due sibling (#1867).
    """
    # Drop locked (future-dated daily) leaves so they don't inflate parent badges.
    locked = get_locked_deck_ids()
    leaf_pairs = [(d, c) for d, c in leaf_pairs if d not in locked]
    if not leaf_pairs:
        return {"new": 0, "learning": 0, "review": 0, "learning_soon": 0,
                "learning_soon_first_min": None, "learning_soon_last_min": None}

    if batch is None:
        batch = _DueBatch(leaf_pairs, [])

    preset = batch.base_preset(leaf_pairs[0][0])
    if not preset.get("bury_siblings", 1):
        total = {"new": 0, "learning": 0, "review": 0, "learning_soon": 0}
        soon_pairs = []
        new_by_pair: dict[tuple, int] = {}
        for deck_id, cat in leaf_pairs:
            if (deck_id, cat) not in batch.due_rows and (deck_id, cat) not in batch.soon_rows:
                continue
            c = count_due(deck_id, cat)
            for k in total:
                total[k] += c.get(k, 0)
            new_by_pair[(deck_id, cat)] = new_by_pair.get((deck_id, cat), 0) + c.get("new", 0)
            soon_pairs.append((c.get("learning_soon_first_min"), c.get("learning_soon_last_min")))
        total["new"] = _lang_capped_pair_total(new_by_pair, batch)  # #1599
        total["learning_soon_first_min"], total["learning_soon_last_min"] = _combine_soon_minutes(soon_pairs)
        return total

    from .sibling_priority import sibling_rank
    # group key -> (rank, state, deck_id, category, is_lrn, automatic)
    best: dict[int, tuple] = {}
    new_remaining_map: dict[tuple, int] = {}

    for deck_id, category in leaf_pairs:
        rows = batch.due_rows.get((deck_id, category))
        if not rows:
            continue
        threshold = batch.base_preset(deck_id).get("learned_interval", 4)
        # The new-card limit honours per-category preset overrides (#1492),
        # like count_due() and the queue do.
        cat_pr = batch.cat_preset(deck_id, category)
        new_done = batch.introduced.get((deck_id, category), 0)
        new_remaining_map[(deck_id, category)] = max(0, cat_pr["new_per_day"] - new_done)

        group_of = batch.group_of  # #1553
        lg = batch.langs_of.get(deck_id, "zh")
        for r in rows:
            if new_ids is not None and r["state"] == "new" and r["id"] not in new_ids:
                continue
            gkey = group_of[r["word_id"]]
            rank = sibling_rank(r["state"], category, r["id"], batch.ranks[lg])
            # A young 'review' card (interval below learned_interval) is tallied
            # as learning; dedup priority still uses the raw state so which
            # category a word is attributed to is unchanged.
            is_lrn = (r["state"] in ("learning", "relearn")
                      or (r["state"] == "review" and (r["interval"] or 0) < threshold))
            if gkey not in best or rank < best[gkey][0]:
                best[gkey] = (rank, r["state"], deck_id, category, is_lrn,
                              r["id"] in batch.auto_ids)

    # Cards coming back later today (#844). Deduped by word for the same reason
    # the counts above are: one word must not inflate a parent badge three times.
    # (min/max due aren't deduped by word — the earliest/latest timestamp among
    # matching cards doesn't care whether its word also has a sibling card.)
    soon = [r for pair in leaf_pairs for r in batch.soon_rows.get(pair, ())]
    soon_count = len({r["word_id"] for r in soon})
    soon_first_min = _minutes_until(min((r["due"] for r in soon), default=None), batch.now_dt)
    soon_last_min = _minutes_until(max((r["due"] for r in soon), default=None), batch.now_dt)

    learning_count = 0
    review_count = 0
    new_by_deck: dict[tuple, int] = {}

    auto_new_count = 0
    for _rank, state, deck_id, category, is_lrn, automatic in best.values():
        if state == "new" and automatic:
            auto_new_count += 1
            continue
        if state == "new":
            key = (deck_id, category)
            new_by_deck[key] = new_by_deck.get(key, 0) + 1
        elif is_lrn:
            learning_count += 1
        else:
            review_count += 1

    new_count = auto_new_count + _lang_capped_pair_total({
        key: min(count, new_remaining_map.get(key, 0))
        for key, count in new_by_deck.items()
    }, batch)
    return {
        "new": new_count,
        "learning": learning_count,
        "review": review_count,
        "learning_soon": soon_count,
        "learning_soon_first_min": soon_first_min,
        "learning_soon_last_min": soon_last_min,
    }


def _locked_exclusion() -> tuple[str, list]:
    """SQL fragment excluding locked (future-dated daily) decks, plus its params."""
    locked = list(get_locked_deck_ids())
    if not locked:
        return "", []
    placeholders = ",".join("?" * len(locked))
    return f" AND deck_id NOT IN ({placeholders})", locked


def _unfinished_where(scope: str) -> tuple[str, list]:
    """Build the WHERE clause + params for the unfinished virtual deck.

    scope='unfinished' (default): only learning/relearn cards due right now.
    scope='all': every card still due today (new + review + learning/relearn).
    """
    now = datetime.now().isoformat(timespec="seconds")
    lock_clause, lock_params = _locked_exclusion()
    if scope == "all":
        today = anki_today().isoformat()
        clause = (
            "state != 'suspended' AND deleted_at IS NULL "
            "AND (buried_until IS NULL OR buried_until < ?) "
            "AND ("
            f"  (state IN ('learning', 'relearn') AND {_learning_due_today_sql('')})"
            "  OR (state = 'review' AND due <= ?)"
            "  OR (state = 'new' AND due <= ?)"
            ")"
            + lock_clause
            + f" AND NOT {_CATEGORY_DISABLED_SQL}"
        )
        return clause, [today, _tomorrow_cutoff(), today, today, today, *lock_params]
    today = anki_today().isoformat()
    clause = (
        f"state IN ('learning', 'relearn') AND {_learning_due_now_sql('')} "
        "AND deleted_at IS NULL "
        "AND (buried_until IS NULL OR buried_until < date('now'))"
        + lock_clause
        + f" AND NOT {_CATEGORY_DISABLED_SQL}"
    )
    return clause, [now, today, *lock_params]


def _lang_subquery_clause(lang: str | None, params: list) -> tuple[str, list]:
    """Append a 'deck_id IN (...)' lang filter to a cards WHERE clause via subquery
    (avoids column-name ambiguity from a JOIN against decks, which also has
    columns like deleted_at)."""
    if lang is None:
        return "", params
    return " AND deck_id IN (SELECT id FROM decks WHERE lang = ?)", [*params, lang]


def count_unfinished(scope: str = "unfinished", lang: str | None = None) -> dict:
    """Count cards on the unfinished virtual deck, grouped by state. Optionally filter by deck lang."""
    clause, params = _unfinished_where(scope)
    lang_clause, params = _lang_subquery_clause(lang, params)
    conn = get_db()
    rows = conn.execute(
        f"SELECT deck_id, state, interval FROM cards WHERE {clause}{lang_clause}",
        params,
    ).fetchall()
    conn.close()
    # A 'review' card whose interval hasn't reached its deck's learned_interval
    # is still "learning" — same classification as count_due().
    thresholds: dict[int, int] = {}
    counts = {"new": 0, "learning": 0, "review": 0, "learning_soon": 0,
              "learning_soon_first_min": None, "learning_soon_last_min": None}
    for r in rows:
        if r["state"] == "new":
            counts["new"] += 1
            continue
        if r["state"] in ("learning", "relearn"):
            counts["learning"] += 1
            continue
        if r["state"] != "review":
            continue
        did = r["deck_id"]
        if did not in thresholds:
            thresholds[did] = (get_preset_for_deck(did) or {}).get("learned_interval", 4)
        if (r["interval"] or 0) < thresholds[did]:
            counts["learning"] += 1
        else:
            counts["review"] += 1
    # scope='all' already counts the whole Anki day, so its `learning` includes
    # the cards coming back later today — reporting them again would double up
    # (and the two minute fields stay None, same as `learning_soon` staying 0).
    if scope != "all":
        cnt, first_min, last_min = _count_unfinished_learning_soon(lang)
        counts["learning_soon"] = cnt
        counts["learning_soon_first_min"] = first_min
        counts["learning_soon_last_min"] = last_min
    return counts


def _count_unfinished_learning_soon(lang: str | None = None) -> tuple:
    """Learning/relearn cards on the unfinished virtual deck that come back
    later today (#844) — same locked-deck / disabled-category filters as
    _unfinished_where(), which only ever matches cards due right now.

    Returns (count, first_min, last_min) — the latter two straight from
    _minutes_until(), None when count is 0.
    """
    lock_clause, lock_params = _locked_exclusion()
    clause = (
        f"state IN ('learning', 'relearn') AND {_learning_due_soon_sql('')} "
        "AND deleted_at IS NULL "
        "AND (buried_until IS NULL OR buried_until < date('now'))"
        + lock_clause
        + f" AND NOT {_CATEGORY_DISABLED_SQL}"
    )
    now_dt = datetime.now()
    params = [now_dt.isoformat(timespec="seconds"), _tomorrow_cutoff(), *lock_params]
    lang_clause, params = _lang_subquery_clause(lang, params)
    conn = get_db()
    row = conn.execute(
        f"SELECT COUNT(*) AS cnt, MIN(due) AS first_due, MAX(due) AS last_due FROM cards WHERE {clause}{lang_clause}",
        params,
    ).fetchone()
    conn.close()
    return row["cnt"], _minutes_until(row["first_due"], now_dt), _minutes_until(row["last_due"], now_dt)


def get_unfinished_deck_categories(scope: str = "unfinished", lang: str | None = None) -> list[dict]:
    """Return distinct (deck_id, category) pairs that have unfinished cards due now. Optionally filter by deck lang."""
    clause, params = _unfinished_where(scope)
    lang_clause, params = _lang_subquery_clause(lang, params)
    conn = get_db()
    rows = conn.execute(
        f"SELECT DISTINCT deck_id, category FROM cards WHERE {clause}{lang_clause}",
        params,
    ).fetchall()
    conn.close()
    return [{"deck_id": r["deck_id"], "category": r["category"]} for r in rows]


def get_next_unfinished_card(scope: str = "unfinished", lang: str | None = None) -> dict | None:
    """Highest-priority card on the unfinished virtual deck.

    Learning/relearn first (time-sensitive), then review, then new; each by due ASC.
    Optionally filter by deck lang.
    """
    clause, params = _unfinished_where(scope)
    lang_clause, params = _lang_subquery_clause(lang, params)
    conn = get_db()
    row = conn.execute(
        f"""SELECT id FROM cards WHERE {clause}{lang_clause}
           ORDER BY CASE state
                      WHEN 'learning' THEN 0 WHEN 'relearn' THEN 0
                      WHEN 'review' THEN 1 ELSE 2 END,
                    due ASC
           LIMIT 1""",
        params,
    ).fetchone()
    conn.close()
    return get_card(row["id"]) if row else None


def bury_siblings(word_id: int, reviewed_category: str, *,
                  bury_new: bool = False, bury_review: bool = False,
                  bury_learning: bool = False) -> None:
    """Bury the other cards of this word's sibling group (#1553: the other
    categories of the word, and - Spanish - the verb's form cards, including
    form cards of the same category) based on which states should be buried."""
    states = []
    if bury_new:
        states.append("'new'")
    if bury_review:
        states.append("'review'")
    if bury_learning:
        states.extend(["'learning'", "'relearn'"])
    if not states:
        return
    today = anki_today().isoformat()
    conn = get_db()
    group = sorted(sibling_group_members({word_id}, conn)[word_id])
    extra, extra_params = "", ()
    if reviewed_category in ("reading", "listening") and _irregular_verb_word_ids(conn, {word_id}):
        # #1395: irregular verb keeps its own creating card (form cards are not exempt)
        extra, extra_params = " AND NOT (word_id = ? AND category = 'creating')", (word_id,)
    conn.execute(
        f"UPDATE cards SET buried_until = ? WHERE word_id IN ({','.join('?' * len(group))})"
        f" AND NOT (word_id = ? AND category = ?)"
        f" AND state IN ({','.join(states)}){extra}",
        (today, *group, word_id, reviewed_category, *extra_params),
    )
    conn.commit()
    conn.close()


def get_sibling_cards(card_id: int) -> list[dict]:
    """The other cards of the same sibling group: the word's other 2 cards and,
    for Spanish verbs, the form cards of the same verb (#1553)."""
    conn = get_db()
    card = conn.execute("SELECT word_id FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not card:
        conn.close()
        return []
    group = sorted(sibling_group_members({card["word_id"]}, conn)[card["word_id"]])
    rows = conn.execute(
        f"SELECT * FROM cards WHERE word_id IN ({','.join('?' * len(group))}) AND id != ?",
        (*group, card_id),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def apply_sibling_repulsion(card_id: int, new_interval: int,
                            sibling_separation: int, sibling_factor: float = 0.2) -> None:
    """Push sibling due dates that are too close after a review.

    effective_separation = max(sibling_separation, floor(new_interval * sibling_factor))

    Only applied when new_interval exceeds sibling_separation so the initial
    staggered-introduction phase (small intervals) is unaffected.
    Only review/new-state siblings are adjusted (learning/relearn cards use
    datetime-based due values that must not be touched here).
    """
    if new_interval <= sibling_separation:
        logger.debug(
            "[SIBLING REPULSION]  card=#%d  interval=%dd  ≤  threshold=%dd"
            "  →  SKIP (still in early intro phase, repulsion not active yet)",
            card_id, new_interval, sibling_separation,
        )
        return

    effective_sep = max(sibling_separation, int(new_interval * sibling_factor))
    today = anki_today()
    min_due = (today + timedelta(days=effective_sep)).isoformat()

    conn = get_db()
    try:
        card_row = conn.execute(
            """SELECT c.category, e.word_zh
               FROM cards c JOIN entries e ON e.id = c.word_id
               WHERE c.id = ?""",
            (card_id,),
        ).fetchone()
        if not card_row:
            return

        cat_label  = card_row["category"]
        word_label = card_row["word_zh"] or "?"
        factor_val = int(new_interval * sibling_factor)

        logger.debug(
            "[SIBLING REPULSION]  #%d %s 「%s」  interval=%dd"
            "  →  effective_sep = max(%dd, ⌊%d×%.2f⌋=%dd) = %dd  →  min_due=%s",
            card_id, cat_label, word_label, new_interval,
            sibling_separation, new_interval, sibling_factor, factor_val,
            effective_sep, min_due,
        )

        siblings = conn.execute(
            """SELECT id, category, state, due FROM cards
               WHERE word_id = (SELECT word_id FROM cards WHERE id = ?)
                 AND id != ? AND deleted_at IS NULL
                 AND state NOT IN ('suspended', 'learning', 'relearn')""",
            (card_id, card_id),
        ).fetchall()

        pushed = []
        for s in siblings:
            due_date = s["due"][:10]
            if due_date < min_due:
                conn.execute("UPDATE cards SET due = ? WHERE id = ?", (min_due, s["id"]))
                days_pushed = (date.fromisoformat(min_due) - date.fromisoformat(due_date)).days
                pushed.append((s["id"], s["category"], s["due"], min_due, days_pushed))

        if pushed:
            for sid, cat, old_due, new_due, days_pushed in pushed:
                logger.debug(
                    "  →  pushed  #%d %-10s  %s  →  %s  (+%dd)",
                    sid, cat, old_due, new_due, days_pushed,
                )
        else:
            logger.debug("  →  all siblings already beyond min_due=%s, no push needed", min_due)

        conn.commit()
    finally:
        conn.close()


# #1462: the deck menu's "Unsuspend all" may only wake cards that a bulk toggle
# suspended (those carry a pre_suspend_state). That includes cards paused by the
# home-page ⏸ button removed in #1888. Leeches and ★ List cards (decks named
# 'Saved') are suspended for other reasons and must stay so.
_RESUMABLE_BY_TOGGLE_SQL = """
                 AND pre_suspend_state IS NOT NULL
                 AND COALESCE(is_leech, 0) = 0
                 AND deck_id NOT IN (SELECT id FROM decks WHERE name = 'Saved')"""


def _suspension_scope(conn, deck_id: int, lang: str | None) -> list:
    """Deck ids a suspension toggle acts on: `deck_id` plus all descendants.

    `lang` narrows that to one language tree (issue #918). The home page's
    aggregating root 'All' is a single row shown under every language tab, so
    an unfiltered descent from it reaches the Français subtree too: pausing
    Creating under 中文 suspended Daniel's French cards along with it.

    Filtering on `decks.lang` alone is enough — cards only ever live on leaf
    decks, and a leaf always carries its own language. Aggregating ancestors
    are dropped here (unlike routes.decks._filter_tree_by_lang, which keeps
    them so the tree still renders) and that costs nothing: they hold no cards.

    lang=None means "no language tab in play" and keeps the old, unfiltered
    behaviour byte-for-byte.
    """
    rows = conn.execute(
        """WITH RECURSIVE descendants AS (
             SELECT id FROM decks WHERE id = ?
             UNION ALL
             SELECT d.id FROM decks d JOIN descendants p ON d.parent_id = p.id
           )
           SELECT d.id FROM descendants
           JOIN decks d ON d.id = descendants.id
           WHERE ? IS NULL OR COALESCE(d.lang, ?) = ?""",
        (deck_id, lang, DEFAULT_LANG, lang),
    ).fetchall()
    return [r["id"] for r in rows]


def count_due_all_decks() -> dict:
    """Bulk count due cards for ALL decks in 4 queries instead of ~4 per deck.

    Returns {(deck_id, category): {new, learning, review, learning_future, ...}};
    learning_young is the part of `review` below learned_interval (#1907).
    Also returns suspension flags as a second dict:
    {(deck_id, category): all_suspended_bool}.
    """
    today = anki_today().isoformat()
    now_dt = datetime.now()
    now = now_dt.isoformat(timespec="seconds")

    conn = get_db()

    # 1. Due cards grouped by (deck_id, category, state)
    due_rows = conn.execute(
        f"""SELECT c.deck_id, c.category, c.state,
                  CASE WHEN c.state = 'review' THEN COALESCE(c.interval, 0) ELSE 0 END AS iv,
                  COUNT(*) AS cnt
           FROM cards c
           WHERE c.state != 'suspended'
             AND c.deleted_at IS NULL
             AND (c.buried_until IS NULL OR c.buried_until < ?)
             AND (
               (c.state IN ('learning', 'relearn') AND {_learning_due_now_sql()})
               OR (c.state = 'review' AND c.due <= ?)
               OR (c.state = 'new' AND c.due <= ?)
             )
           GROUP BY c.deck_id, c.category, c.state, iv""",
        (today, now, today, today, today),
    ).fetchall()

    # 1b. Due new cards one per sibling group (#1560): a Spanish verb and its
    #     form cards count once, like the queue shows them (#1553).
    new_word_rows = conn.execute(
        """SELECT c.deck_id, c.category, c.word_id FROM cards c
           WHERE c.state = 'new' AND c.deleted_at IS NULL
             AND (c.buried_until IS NULL OR c.buried_until < ?)
             AND c.due <= ?""",
        (today, today),
    ).fetchall()
    _group_of = sibling_group_map({r["word_id"] for r in new_word_rows}, conn)
    new_groups: dict[tuple, set] = {}
    for r in new_word_rows:
        new_groups.setdefault((r["deck_id"], r["category"]), set()).add(_group_of[r["word_id"]])

    # 2. Future learning cards grouped by (deck_id, category)
    #    Mirror of _learning_due_now_sql() — a card that is not due now must
    #    land here, or the 1d/3d steps would vanish from both counts overnight.
    future_rows = conn.execute(
        f"""SELECT deck_id, category, COUNT(*) AS cnt
           FROM cards
           WHERE state IN ('learning', 'relearn')
             AND NOT {_learning_due_now_sql('')}
             AND deleted_at IS NULL
             AND (buried_until IS NULL OR buried_until < ?)
           GROUP BY deck_id, category""",
        (now, today, today),
    ).fetchall()

    # 2b. Of those, the ones coming back before tomorrow's cutoff (#844) — the
    #     Again cards the badge must show, unlike the 1d/3d steps.
    soon_rows = conn.execute(
        f"""SELECT deck_id, category, COUNT(*) AS cnt, MIN(due) AS first_due, MAX(due) AS last_due
           FROM cards
           WHERE state IN ('learning', 'relearn')
             AND {_learning_due_soon_sql('')}
             AND deleted_at IS NULL
             AND (buried_until IS NULL OR buried_until < ?)
           GROUP BY deck_id, category""",
        (now, _tomorrow_cutoff(), today),
    ).fetchall()

    # 3. New cards introduced today grouped by (deck_id, category)
    new_today_rows = conn.execute(
        f"""SELECT c.deck_id, c.category, COUNT(DISTINCT c.id) AS cnt
           FROM cards c
           WHERE 1=1 {ordinary_new_sql(conn)} AND EXISTS (
               SELECT 1 FROM review_log rl
               WHERE rl.card_id = c.id
                 AND rl.reviewed_at >= ?
                 AND rl.reviewed_at < ?
           )
           AND NOT EXISTS (
               SELECT 1 FROM review_log rl
               WHERE rl.card_id = c.id
                 AND rl.reviewed_at < ?
           )
           GROUP BY c.deck_id, c.category""",
        _intro_window(today),
    ).fetchall()

    # 4. new_per_day limit per (deck_id, category) with category overrides
    eff_id = effective_preset_id_sql("d", "d.category")
    limit_rows = conn.execute(
        f"""SELECT d.id AS deck_id, d.category, p.learned_interval,
                  COALESCE(pco.new_per_day, p.new_per_day, 20) AS new_per_day
           FROM decks d
           JOIN deck_presets p ON p.id = {eff_id}
           LEFT JOIN preset_category_overrides pco
             ON pco.preset_id = p.id AND pco.category = d.category
           WHERE d.deleted_at IS NULL""",
    ).fetchall()

    own_limits = {(d, cat): n for cat in _CATEGORY_ENABLED_COLUMN
                  for d, n in effective_new_limits(
                      conn, [r["deck_id"] for r in limit_rows if r["category"] == cat], cat).items()}

    # 5. Suspension flags: all cards suspended per (deck_id, category)?
    susp_rows = conn.execute(
        """SELECT c.deck_id, c.category,
                  COUNT(*) AS total,
                  SUM(CASE WHEN c.state = 'suspended' THEN 1 ELSE 0 END) AS suspended_count
           FROM cards c
           JOIN entries e ON e.id = c.word_id
           WHERE c.deleted_at IS NULL
             AND e.note_type != 'sentence'
           GROUP BY c.deck_id, c.category""",
    ).fetchall()

    conn.close()

    # Build counts dict
    def _new_count_entry() -> dict:
        return {"new_raw": 0, "learning": 0, "review": 0, "learning_young": 0,
                "learning_future": 0, "learning_soon": 0,
                "learning_soon_first_min": None, "learning_soon_last_min": None}

    learned = {(r["deck_id"], r["category"]): r["learned_interval"] for r in limit_rows}

    counts: dict[tuple, dict] = {}
    for row in due_rows:
        key = (row["deck_id"], row["category"])
        if key not in counts:
            counts[key] = _new_count_entry()
        s = row["state"]
        if s in ("learning", "relearn"):
            counts[key]["learning"] += row["cnt"]
        elif s == "review":
            counts[key]["review"] += row["cnt"]
            # Same "young" rule as _count_due_bulk().
            if row["iv"] < learned.get(key, 4):
                counts[key]["learning_young"] += row["cnt"]
        elif s == "new":
            counts[key]["new_raw"] = len(new_groups.get(key, ()))

    for row in future_rows:
        key = (row["deck_id"], row["category"])
        if key not in counts:
            counts[key] = _new_count_entry()
        counts[key]["learning_future"] = row["cnt"]

    for row in soon_rows:
        key = (row["deck_id"], row["category"])
        if key not in counts:
            counts[key] = _new_count_entry()
        counts[key]["learning_soon"] = row["cnt"]
        counts[key]["learning_soon_first_min"] = _minutes_until(row["first_due"], now_dt)
        counts[key]["learning_soon_last_min"] = _minutes_until(row["last_due"], now_dt)

    new_today: dict[tuple, int] = {
        (r["deck_id"], r["category"]): r["cnt"] for r in new_today_rows
    }
    new_limits: dict[tuple, int] = {
        (r["deck_id"], r["category"]): r["new_per_day"] for r in limit_rows
    }
    new_limits.update(own_limits)  # #1942

    auto_new_counts = daily_target_new_counts()

    # Future-dated daily decks are locked: force their counts to zero so they
    # neither display due cards nor contribute to parent aggregation.
    locked = get_locked_deck_ids()

    # Disabled categories count as zero everywhere (deck badges, parent
    # aggregation) without touching the cards themselves.
    cat_disabled = {cat: category_disabled_deck_ids(cat) for cat in _CATEGORY_ENABLED_COLUMN}

    for key, c in counts.items():
        if key[0] in locked or key[0] in cat_disabled.get(key[1], ()):
            c["new_raw"] = 0
            c["learning"] = 0
            c["review"] = 0
            c["learning_young"] = 0
            c["learning_future"] = 0
            c["learning_soon"] = 0
            c["learning_soon_first_min"] = None
            c["learning_soon_last_min"] = None
        limit = new_limits.get(key, 20)
        done = new_today.get(key, 0)
        raw = c.pop("new_raw", 0)
        auto_new = min(raw, auto_new_counts.get(key, 0))
        c["new"] = auto_new + min(raw - auto_new, max(0, limit - done))

    # Language-wide total cap (#1599): no leaf may show more than what is left
    # of its (lang, category) budget. Remaining computed once per category.
    langs_of = deck_langs({k[0] for k in counts})
    rem_by_cat: dict[str, dict[str, int]] = {}
    for key, c in counts.items():
        cat = key[1]
        if cat not in rem_by_cat:
            rem_by_cat[cat] = lang_new_remaining(cat)
        rem = rem_by_cat[cat].get(langs_of.get(key[0], "zh"))
        if rem is not None:
            c["new"] = min(c["new"], rem)

    # Build suspension flags dict
    susp_flags: dict[tuple, bool] = {}
    for row in susp_rows:
        key = (row["deck_id"], row["category"])
        total = row["total"] or 0
        suspended = row["suspended_count"] or 0
        susp_flags[key] = total > 0 and total == suspended

    return counts, susp_flags


def due_notification_status() -> dict:
    """Decide whether today's leftover reviews can be finished in one sitting
    right now — the trigger for the reminder email (issue #701).

    After Daniel clears the queue, the cards he rated Again are still sitting in
    the learning steps (1m 10m 1d 3d) and come back in batches. Notifying on the
    first one to return would just send him back for two cards and another wait,
    so the reminder waits until nothing is pending anymore:

      due_now      learning/relearn cards due right now — the leftovers.
      later_today  learning/relearn cards coming back before tomorrow's day
                   cutoff. Any of these pending means "not yet". Cards on the
                   1d/3d steps are due after the cutoff and are deliberately
                   excluded — they belong to a later day, and waiting for them
                   would mean the reminder never fires.
      other_due    new + review cards still due today. If any are left the queue
                   never actually hit zero, so there is no session to finish.

    Counts reuse count_due_all_decks(), which already applies the new-card daily
    limit and zeroes out locked daily decks and disabled categories — a
    hand-rolled COUNT(*) here would disagree with the badges in the UI.
    """
    counts, _ = count_due_all_decks()
    due_now = sum(c["learning"] for c in counts.values())
    other_due = sum(c["new"] + c["review"] for c in counts.values())

    now = datetime.now().isoformat(timespec="seconds")
    # Tomorrow's cutoff as a full ISO datetime: cards.due holds datetimes for
    # learning cards, so comparing against a bare date string would place
    # everything due between midnight and the cutoff on the wrong day.
    tomorrow_cutoff = _tomorrow_cutoff()

    lock_clause, lock_params = _locked_exclusion()
    conn = get_db()
    row = conn.execute(
        "SELECT COUNT(*) AS cnt, MAX(due) AS last_due FROM cards WHERE "
        # _learning_due_soon_sql(), not a bare `due > ? AND due < ?`: the plain
        # string comparison also matched the 1d/3d steps, whose due is a bare
        # date ('2026-08-17' < '2026-08-17T04:00:00' is true). Those belong to
        # tomorrow — counting them here meant later_today was almost never 0 and
        # the reminder practically never fired (#844).
        f"state IN ('learning', 'relearn') AND {_learning_due_soon_sql('')} "
        "AND deleted_at IS NULL "
        "AND (buried_until IS NULL OR buried_until < date('now'))"
        + lock_clause
        + f" AND NOT {_CATEGORY_DISABLED_SQL}",
        [now, tomorrow_cutoff, *lock_params],
    ).fetchone()
    conn.close()
    later_today = row["cnt"] or 0
    last_due_in_s = None
    if row["last_due"]:
        left = datetime.fromisoformat(row["last_due"]) - datetime.fromisoformat(now)
        last_due_in_s = max(0, math.ceil(left.total_seconds()))

    return {
        "due_now": due_now,
        "later_today": later_today,
        "last_due_in_s": last_due_in_s,
        "other_due": other_due,
        "ready": due_now > 0 and later_today == 0 and other_due == 0,
    }


def toggle_deck_all_suspension(deck_id: int, lang: str | None = None) -> dict:
    """Toggle ALL non-sentence cards in deck and all descendant decks."""
    conn = get_db()
    deck_ids = _suspension_scope(conn, deck_id, lang)
    if not deck_ids:
        conn.close()
        return {"all_suspended": False}
    placeholders = ",".join("?" * len(deck_ids))
    active_row = conn.execute(
        f"""SELECT COUNT(*) as cnt FROM cards c
            JOIN entries w ON w.id = c.word_id
            WHERE c.deck_id IN ({placeholders})
              AND c.state != 'suspended'
              AND c.deleted_at IS NULL
              AND w.note_type != 'sentence'""",
        deck_ids,
    ).fetchone()
    has_active = active_row["cnt"] > 0
    if has_active:
        conn.execute(
            f"""UPDATE cards SET pre_suspend_state=state, state='suspended'
                WHERE deck_id IN ({placeholders})
                  AND state != 'suspended'
                  AND deleted_at IS NULL
                  AND word_id IN (SELECT id FROM entries WHERE note_type != 'sentence')""",
            deck_ids,
        )
    else:
        conn.execute(
            f"""UPDATE cards SET state=pre_suspend_state, pre_suspend_state=NULL
                WHERE deck_id IN ({placeholders})
                  AND state = 'suspended'
                  AND deleted_at IS NULL
                  AND word_id IN (SELECT id FROM entries WHERE note_type != 'sentence')
                  {_RESUMABLE_BY_TOGGLE_SQL}""",
            deck_ids,
        )
    conn.commit()
    conn.close()
    return {"all_suspended": not has_active}


def get_card_calendar_data(card_id: int) -> dict:
    """Return past review history and future due dates for all category cards of the same word."""
    conn = get_db()

    word_row = conn.execute("SELECT word_id FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not word_row:
        conn.close()
        return {"history": [], "future": []}
    word_id = word_row["word_id"]

    history = conn.execute(
        """SELECT DATE(rl.reviewed_at) AS date, rl.rating, c.category
           FROM review_log rl
           JOIN cards c ON c.id = rl.card_id
           WHERE c.word_id = ?
           ORDER BY rl.reviewed_at""",
        (word_id,),
    ).fetchall()

    future = conn.execute(
        """SELECT MAX(DATE(c.due), DATE('now')) AS due, c.category, c.state
           FROM cards c
           WHERE c.word_id = ?
             AND c.state NOT IN ('suspended')
             AND c.deleted_at IS NULL""",
        (word_id,),
    ).fetchall()

    conn.close()
    return {
        "history": [{"date": r["date"], "rating": r["rating"], "category": r["category"]} for r in history],
        "future":  [{"due": r["due"][:10], "category": r["category"], "state": r["state"]} for r in future],
    }


def _parse_step_minutes(steps_str: str) -> list[float]:
    """Parse a learning/relearning step string to minutes.

    Mirrors srs._parse_steps: plain numbers and "m" are minutes, "d" is days
    (×1440). Malformed tokens are skipped; empty input falls back to [1].
    """
    out = []
    for s in str(steps_str).strip().split():
        try:
            if s.endswith("d"):
                out.append(float(s[:-1]) * 1440)
            elif s.endswith("m"):
                out.append(float(s[:-1]))
            else:
                out.append(float(s))
        except ValueError:
            continue
    return out or [1.0]


def _replay_schedule_step(state, step, interval, ease, rating, P):
    """Pure SM-2 replay of one review (no fuzz, no DB).

    Returns (new_state, new_step, new_interval, new_ease, gap_days) where
    gap_days is the scheduled delay until the card's next due — i.e. the
    interval the scheduler assigned. Learning/relearn steps are sub-day
    (minutes/1440); review intervals are whole days.
    """
    ls, rs = P["learning_steps"], P["relearning_steps"]

    if state in ("new", "learning"):
        if rating == 4:                         # Easy → graduate
            return ("review", 0, P["easy_interval"], ease, float(P["easy_interval"]))
        if rating == 1:                         # Again → back to step 0
            return ("learning", 0, interval, ease, ls[0] / 1440)
        if rating == 2:                         # Hard → repeat step
            if step == 0 and len(ls) > 1:
                delay = (ls[0] + ls[1]) / 2
            elif len(ls) == 1:
                delay = ls[0] * 1.5
            else:
                delay = ls[step]
            return ("learning", step, interval, ease, delay / 1440)
        if step >= len(ls) - 1:                 # Good on last step → graduate
            return ("review", 0, P["graduating_interval"], ease, float(P["graduating_interval"]))
        return ("learning", step + 1, interval, ease, ls[step + 1] / 1440)

    if state == "review":
        if rating == 1:                         # Again → lapse + relearn
            ne = max(1.3, ease - 0.20)
            iv = max(P["minimum_interval"], int(interval * 0.5))
            return ("relearn", 0, iv, ne, rs[0] / 1440)
        if rating == 2:                         # Hard
            ne = max(1.3, ease - 0.15)
            iv = max(P["minimum_interval"], int(interval * 1.2))
            return ("review", 0, iv, ne, float(iv))
        if rating == 3:                         # Good
            iv = max(P["minimum_interval"], int(interval * ease))
            return ("review", 0, iv, ease, float(iv))
        ne = ease + 0.15                        # Easy
        iv = max(P["minimum_interval"], int(interval * ne * 1.3))
        return ("review", 0, iv, ne, float(iv))

    if state == "relearn":
        if rating == 1:
            return ("relearn", 0, interval, ease, rs[0] / 1440)
        if rating == 2:
            if step == 0 and len(rs) > 1:
                delay = (rs[0] + rs[1]) / 2
            elif len(rs) == 1:
                delay = rs[0] * 1.5
            else:
                delay = rs[step]
            return ("relearn", step, interval, ease, delay / 1440)
        if rating == 4:                         # Easy → review
            iv = max(P["minimum_interval"], int(interval * ease))
            return ("review", 0, iv, ease, float(iv))
        if step >= len(rs) - 1:                 # Good on last step → review
            iv = max(P["minimum_interval"], interval)
            return ("review", 0, iv, ease, float(iv))
        return ("relearn", step + 1, interval, ease, rs[step + 1] / 1440)

    return (state, step, interval, ease, float(interval))


def _apply_real_review_gaps(rows, points, final_state, card_interval):
    """Overwrite replayed gaps of review-state points with real intervals.

    review_log.last_interval is the interval *before* a review, so the interval
    review i produced is rows[i+1]["last_interval"]; for the last review it is
    the card's current interval. NULL/0 values keep the replayed gap.
    """
    for i, p in enumerate(points):
        if p["state"] != "review":
            continue
        if i + 1 < len(rows):
            real = rows[i + 1]["last_interval"]
        elif final_state == "review":
            real = card_interval
        else:
            continue
        if real is not None and real > 0:
            p["gap"] = float(real)


def get_card_timeline_data(card_id: int) -> dict:
    """Per-card interval timeline for all category cards of the same word.

    The y-value of each point is the *scheduled* SRS interval the card was
    given after that review (whole days for review cards, sub-day for
    learning/relearn steps), reconstructed by replaying the full SM-2
    scheduler over the rating history (review_log stores ratings, not
    intervals). This is what Anki's card-info graph shows and — unlike the
    raw elapsed time between reviews — diverges per card by ease/rating even
    when several cards are studied together on the same days.

    Recorded review_log.state values recalibrate the replayed state, and the
    card's current state pins the end. Each card gets a final dashed point at
    its real due date with the current interval.

    Points in review state use the real recorded intervals (the next row's
    review_log.last_interval, or cards.interval for the last review); the SM-2
    replay is only the fallback for learning steps and legacy rows without
    last_interval (real scheduling is FSRS, so replayed intervals drift).
    """
    from .stats import _EVOLUTION_STATES

    conn = get_db()
    word_row = conn.execute("SELECT word_id FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not word_row:
        conn.close()
        return {"cards": []}

    cards = conn.execute(
        """SELECT c.id, c.deck_id, c.category, c.state, c.pre_suspend_state,
                  c.interval, c.due
           FROM cards c
           WHERE c.word_id = ? AND c.deleted_at IS NULL
           ORDER BY c.category""",
        (word_row["word_id"],),
    ).fetchall()

    result = []
    for c in cards:
        rows = conn.execute(
            """SELECT datetime(reviewed_at, 'localtime') AS at, rating, state,
                      last_interval
               FROM review_log WHERE card_id = ? ORDER BY reviewed_at""",
            (c["id"],),
        ).fetchall()

        preset = get_preset_for_deck(c["deck_id"], c["category"]) or {}
        P = {
            "learning_steps":      _parse_step_minutes(preset.get("learning_steps", "1 10")),
            "relearning_steps":    _parse_step_minutes(preset.get("relearning_steps", "10")),
            "graduating_interval": preset.get("graduating_interval", 1),
            "easy_interval":       preset.get("easy_interval", 4),
            "minimum_interval":    preset.get("minimum_interval", 1),
        }

        final = c["state"]
        if final == "suspended":
            final = c["pre_suspend_state"]

        points = []
        state, step, interval, ease = "new", 0, 0, 2.5
        for r in rows:
            if r["state"] in _EVOLUTION_STATES and r["state"] != state:
                state, step = r["state"], 0  # recalibrate from recorded truth
            state, step, interval, ease, gap = _replay_schedule_step(
                state, step, interval, ease, r["rating"], P)
            points.append({
                "at": r["at"],
                "gap": round(gap, 3),
                "rating": r["rating"],
                "state": state,
            })
        if points and final in _EVOLUTION_STATES:
            points[-1]["state"] = final  # pin the end to the card's real state
        _apply_real_review_gaps(rows, points, final, c["interval"])

        # Final dashed point: the card's real current interval, plotted at its due date
        scheduled = None
        if points and c["state"] in ("learning", "relearn", "review"):
            due_raw = c["due"]
            due_dt = datetime.fromisoformat(due_raw) if len(due_raw) > 10 \
                else datetime.fromisoformat(due_raw + "T04:00:00")
            if c["state"] == "review":
                gap = float(c["interval"])
            else:
                last_dt = datetime.fromisoformat(rows[-1]["at"])
                gap = max(0.0, (due_dt - last_dt).total_seconds() / 86400)
            scheduled = {
                "at": due_dt.isoformat(sep=" "),
                "gap": round(gap, 3),
                "state": c["state"],
            }

        result.append({
            "card_id": c["id"],
            "category": c["category"],
            "state": c["state"],
            "interval": c["interval"],
            "due": c["due"],
            "points": points,
            "scheduled": scheduled,
        })

    conn.close()
    return {"cards": result}
