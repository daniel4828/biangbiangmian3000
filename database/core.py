import app_tz  # noqa: F401  (sets the process time zone, #1456)
import contextvars
import json
import logging
import os
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta

import account_context
from languages import DEFAULT_LANG, deck_root, is_valid_lang

logger = logging.getLogger(__name__)

DB_PATH = os.environ.get("DB_PATH", "data/srs.db")
SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "schema.sql")

DEFAULT_DAY_CUTOFF_HOUR = 5  # New day starts at 5am by default (issue #588)

# Cached day-cutoff hour. anki_today() runs dozens of times per request, so we
# must not open a DB connection each call. This module-level cache is refreshed
# by refresh_day_cutoff_hour() at the end of init_db() and whenever the setting
# is changed via the API. (issue #588)
_day_cutoff_hour = DEFAULT_DAY_CUTOFF_HOUR  # single-user scope (no account); tests patch this

# Multi-account: one cached cutoff per account id (T10, #1748). The module global
# above stays the value for the "" scope (accounts off, no account set).
_day_cutoff_by_account: dict = {}
_day_cutoff_lock = threading.Lock()


class AccountDatabaseMissingError(RuntimeError):
    """An account is set but its database file does not exist (and we are not in
    init_db()). get_db() never silently creates account databases."""


# Private switch: only init_db() may create a missing account database file.
_allow_db_create: contextvars.ContextVar = contextvars.ContextVar(
    "_allow_db_create", default=False
)


def _read_cutoff_from_db() -> int | None:
    """Read day_cutoff_hour from the current database; None if unset/invalid."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'day_cutoff_hour'"
        ).fetchone()
    finally:
        conn.close()
    if row is not None:
        h = int(row["value"])
        if 0 <= h <= 23:
            return h
    return None


def get_day_cutoff_hour() -> int:
    """Hour (0-23) at which a new Anki day begins. Reads the cached value; the
    cache is seeded/refreshed by refresh_day_cutoff_hour(). With an account the
    value is cached per account and loaded lazily once. (issue #588)"""
    key = account_context.scope_key()
    if key == "":
        return _day_cutoff_hour
    with _day_cutoff_lock:
        cached = _day_cutoff_by_account.get(key)
    if cached is not None:
        return cached
    # Lazy load. The account file may not exist yet (inside init_db) or have no
    # app_settings table yet: then use the default WITHOUT caching it.
    try:
        h = _read_cutoff_from_db()
    except (AccountDatabaseMissingError, sqlite3.OperationalError):
        return DEFAULT_DAY_CUTOFF_HOUR
    if h is None:
        h = DEFAULT_DAY_CUTOFF_HOUR
    with _day_cutoff_lock:
        _day_cutoff_by_account[key] = h
    return h


def refresh_day_cutoff_hour() -> int:
    """Reload the day-cutoff hour from app_settings into the cache (module
    global without an account, per-account dict with one) and return it. Called
    at init and after the setting is updated. Falls back to the default on any
    error or invalid value. (issue #588)"""
    global _day_cutoff_hour
    key = account_context.scope_key()  # raises in multi-user mode without account
    try:
        h = _read_cutoff_from_db()
        if h is not None:
            if key == "":
                _day_cutoff_hour = h
            else:
                with _day_cutoff_lock:
                    _day_cutoff_by_account[key] = h
    except Exception:
        pass
    if key == "":
        return _day_cutoff_hour
    with _day_cutoff_lock:
        return _day_cutoff_by_account.get(key, DEFAULT_DAY_CUTOFF_HOUR)


def anki_today() -> date:
    """Return today's date using the configurable day boundary (default 5am,
    like Anki's 4am; issue #588).

    Between midnight and the cutoff hour, returns yesterday's date so that
    late-night review sessions still count as the previous calendar day.
    """
    now = datetime.now()
    if now.hour < get_day_cutoff_hour():
        return (now - timedelta(days=1)).date()
    return now.date()


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def current_db_path() -> str:
    """Database file for the current context: the account's file when an account
    is set, the module global DB_PATH when multi-user is off, otherwise raise
    NoAccountError (fail closed: never the owner's database by accident)."""
    account = account_context.current()
    if account is not None:
        return account.db_path
    if account_context.multi_user_enabled():
        raise account_context.NoAccountError(
            "Database access without an account in multi-user mode"
        )
    return DB_PATH


def get_db() -> sqlite3.Connection:
    path = current_db_path()
    if (account_context.current() is not None
            and not _allow_db_create.get()
            and not os.path.exists(path)):
        raise AccountDatabaseMissingError(
            f"Account database does not exist: {path}"
        )
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _existing_tables(conn) -> set:
    return {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}


def init_db() -> None:
    """Create/migrate the database of the current context. The only place that
    may create a missing account database file."""
    os.makedirs("data", exist_ok=True)
    parent = os.path.dirname(current_db_path())
    if parent:
        os.makedirs(parent, exist_ok=True)
    token = _allow_db_create.set(True)
    try:
        _init_db_impl()
    finally:
        _allow_db_create.reset(token)


def _init_db_impl() -> None:
    with open(SCHEMA_PATH, "r") as f:
        schema = f.read()
    conn = get_db()

    # ── Phase 1: rename legacy tables BEFORE running schema.sql ────────────────
    # (schema.sql uses CREATE TABLE IF NOT EXISTS, so pre-existing tables survive)
    existing = _existing_tables(conn)

    _TABLE_RENAMES = [
        ("words",             "entries"),
        ("word_examples",     "entry_examples"),
        ("word_characters",   "entry_characters"),
        ("word_measure_words","entry_measure_words"),
        ("word_relations",    "entry_relations"),
        ("note_components",   "entry_components"),
        ("sentences",         "story_sentences"),
    ]
    for old, new in _TABLE_RENAMES:
        if old in existing and new not in existing:
            conn.execute(f"ALTER TABLE {old} RENAME TO {new}")
    conn.commit()

    # ── Phase 2: run schema.sql (creates any tables that don't exist yet) ───────
    conn.executescript(schema)
    conn.commit()

    # ── Phase 3: column migrations on existing databases ────────────────────────
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(entries)").fetchall()}
    if "notes" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN notes TEXT")
    if "note_type" not in cols:
        conn.execute(
            "ALTER TABLE entries ADD COLUMN note_type TEXT NOT NULL DEFAULT 'vocabulary'"
        )
    if "register" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN register TEXT CHECK(register IN ('spoken', 'written', 'both', 'spoken_colloquial', 'spoken_neutral', 'neutral', 'formal_written', 'literary'))")
    else:
        # Fix old 3-value CHECK constraint → 6-value (SQLite requires table recreation)
        entries_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='entries'"
        ).fetchone()["sql"]
        if entries_sql and "spoken_neutral" not in entries_sql:
            # SQLite FK tracking: renaming 'entries' makes child tables reference the
            # renamed name.  Instead: create new table, copy data, drop old, rename new.
            col_names = [r["name"] for r in conn.execute("PRAGMA table_info(entries)").fetchall()]
            cols_csv = ", ".join(col_names)
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.commit()
            conn.execute("""CREATE TABLE _entries_new (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    word_zh         TEXT NOT NULL UNIQUE,
                    pinyin          TEXT,
                    definition      TEXT,
                    pos             TEXT,
                    hsk_level       INTEGER,
                    traditional     TEXT,
                    definition_zh   TEXT,
                    date_added      TEXT NOT NULL DEFAULT (datetime('now')),
                    source          TEXT NOT NULL DEFAULT 'kouyu',
                    notes           TEXT,
                    note_type       TEXT NOT NULL DEFAULT 'vocabulary',
                    source_sentence TEXT,
                    grammar_notes   TEXT,
                    register        TEXT CHECK(register IN ('spoken', 'written', 'both', 'spoken_colloquial', 'spoken_neutral', 'neutral', 'formal_written', 'literary'))
                )""")
            conn.execute(f"INSERT INTO _entries_new ({cols_csv}) SELECT {cols_csv} FROM entries")
            conn.execute("DROP TABLE entries")
            conn.execute("ALTER TABLE _entries_new RENAME TO entries")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.commit()

    if "date_yaml" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN date_yaml TEXT")
    if "definition_de" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN definition_de TEXT")
    if "definition_fr" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN definition_fr TEXT")
    if "source_sentence" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN source_sentence TEXT")
    if "lang" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN lang TEXT NOT NULL DEFAULT 'zh'")
    if "grammar_notes" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN grammar_notes TEXT")
    if "gender" not in cols:
        conn.execute("ALTER TABLE entries ADD COLUMN gender TEXT")
    if "etymology" not in cols:
        # Entry-level word origin for Romance languages (issue #906) — distinct
        # from characters.etymology, which is per Chinese character.
        conn.execute("ALTER TABLE entries ADD COLUMN etymology TEXT")

    # One-time table rebuild (#803): UNIQUE(word_zh) -> UNIQUE(word_zh, lang).
    # French and Spanish share many identical surface forms (capital, animal,
    # total, region...) — a global unique constraint would either reject a
    # genuinely new word or silently collide with an unrelated language's
    # entry. Detected via the stored CREATE TABLE sql text (same approach as
    # the register-CHECK migration above), so this only fires once, on
    # databases created before #803.
    entries_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='entries'"
    ).fetchone()["sql"]
    if entries_sql and "UNIQUE(word_zh, lang)" not in entries_sql:
        col_names = [r["name"] for r in conn.execute("PRAGMA table_info(entries)").fetchall()]
        cols_csv = ", ".join(col_names)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.commit()
        conn.execute("""CREATE TABLE _entries_new (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                word_zh         TEXT NOT NULL,
                lang            TEXT NOT NULL DEFAULT 'zh',
                pinyin          TEXT,
                definition      TEXT,
                pos             TEXT,
                hsk_level       INTEGER,
                traditional     TEXT,
                definition_zh   TEXT,
                date_added      TEXT NOT NULL DEFAULT (datetime('now')),
                date_yaml       TEXT,
                source          TEXT NOT NULL DEFAULT 'kouyu',
                notes           TEXT,
                source_sentence TEXT,
                grammar_notes   TEXT,
                definition_de   TEXT,
                definition_fr   TEXT,
                note_type       TEXT NOT NULL DEFAULT 'vocabulary',
                register        TEXT CHECK(register IN ('spoken', 'written', 'both', 'spoken_colloquial', 'spoken_neutral', 'neutral', 'formal_written', 'literary')),
                gender          TEXT,
                UNIQUE(word_zh, lang)
            )""")
        conn.execute(f"INSERT INTO _entries_new ({cols_csv}) SELECT {cols_csv} FROM entries")
        conn.execute("DROP TABLE entries")
        conn.execute("ALTER TABLE _entries_new RENAME TO entries")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.commit()

    # One-time table rebuild (#803): known_words gains a `lang` column and its
    # primary key becomes (word_zh, lang) — see entries' UNIQUE(word_zh, lang)
    # rebuild above for the same reasoning (French/Spanish surface-form
    # collisions). Existing rows are all Chinese (known_words predates #803's
    # multi-language morphology work), so they backfill lang='zh'.
    kw_cols = {r["name"] for r in conn.execute("PRAGMA table_info(known_words)").fetchall()}
    if "lang" not in kw_cols:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.commit()
        conn.execute("""CREATE TABLE known_words_new (
                word_zh  TEXT NOT NULL,
                lang     TEXT NOT NULL DEFAULT 'zh',
                added_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (word_zh, lang)
            )""")
        conn.execute(
            "INSERT INTO known_words_new (word_zh, lang, added_at) "
            "SELECT word_zh, 'zh', added_at FROM known_words"
        )
        conn.execute("DROP TABLE known_words")
        conn.execute("ALTER TABLE known_words_new RENAME TO known_words")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.commit()

    ex_cols = {r["name"] for r in conn.execute("PRAGMA table_info(entry_examples)").fetchall()}
    if "example_type" not in ex_cols:
        conn.execute("ALTER TABLE entry_examples ADD COLUMN example_type TEXT NOT NULL DEFAULT 'example'")
    if "example_en" not in ex_cols:
        conn.execute("ALTER TABLE entry_examples ADD COLUMN example_en TEXT")

    # Remove duplicate examples (keep lowest id per word+text pair)
    conn.execute("""DELETE FROM entry_examples WHERE id NOT IN (
        SELECT MIN(id) FROM entry_examples GROUP BY word_id, example_zh
    )""")

    # Migrate compounds from JSON column → character_compounds relational table
    import json as _json_local
    chars_with_json = conn.execute(
        "SELECT id, compounds FROM characters WHERE compounds IS NOT NULL AND compounds != ''"
    ).fetchall()
    for ch in chars_with_json:
        try:
            clist = _json_local.loads(ch["compounds"])
            for pos, c in enumerate(clist):
                zh = (c.get("simplified") or c.get("zh") or c.get("compound") or "").strip()
                if zh:
                    conn.execute(
                        """INSERT OR IGNORE INTO character_compounds
                           (char_id, compound_zh, pinyin, meaning, position)
                           VALUES (?, ?, ?, ?, ?)""",
                        (ch["id"], zh, c.get("pinyin"), c.get("meaning"), pos),
                    )
        except Exception:
            pass

    conn.execute("""CREATE TABLE IF NOT EXISTS api_call_log (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        called_at     TEXT NOT NULL DEFAULT (datetime('now')),
        model         TEXT NOT NULL,
        input_tokens  INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        purpose       TEXT NOT NULL DEFAULT 'story'
    )""")
    api_call_log_cols = {r["name"] for r in conn.execute("PRAGMA table_info(api_call_log)").fetchall()}
    if "cached_input_tokens" not in api_call_log_cols:
        conn.execute("ALTER TABLE api_call_log ADD COLUMN cached_input_tokens INTEGER NOT NULL DEFAULT 0")
    if "action_id" not in api_call_log_cols:
        conn.execute("ALTER TABLE api_call_log ADD COLUMN action_id TEXT")
    if "action_label" not in api_call_log_cols:
        conn.execute("ALTER TABLE api_call_log ADD COLUMN action_label TEXT")
    if "prompt" not in api_call_log_cols:
        conn.execute("ALTER TABLE api_call_log ADD COLUMN prompt TEXT")
    if "response" not in api_call_log_cols:
        conn.execute("ALTER TABLE api_call_log ADD COLUMN response TEXT")

    story_cols = {r["name"] for r in conn.execute("PRAGMA table_info(stories)").fetchall()}
    if "prompt_text" not in story_cols:
        conn.execute("ALTER TABLE stories ADD COLUMN prompt_text TEXT")
    if "topic" not in story_cols:
        conn.execute("ALTER TABLE stories ADD COLUMN topic TEXT")
    if "gen_params" not in story_cols:
        conn.execute("ALTER TABLE stories ADD COLUMN gen_params TEXT")
    if "lang" not in story_cols:
        # NULL = legacy row generated before multi-language support (issue #436);
        # treated as 'zh' everywhere stories are looked up by lang.
        conn.execute("ALTER TABLE stories ADD COLUMN lang TEXT")
    _migrate_stories_category(conn)
    ss_cols = {r["name"] for r in conn.execute("PRAGMA table_info(story_sentences)").fetchall()}
    if "sentence_de" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN sentence_de TEXT")
    if "sentence_fr" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN sentence_fr TEXT")
    if "tokens" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN tokens TEXT")
    if "concept_en" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN concept_en TEXT")
    if "concept_zh" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN concept_zh TEXT")
    if "reasoning_zh" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN reasoning_zh TEXT")
    if "source_url" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN source_url TEXT")
    if "context_de" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN context_de TEXT")
    # Verb slot rotation: which (tense, person) the sentence drills (#1295).
    if "verb_slot" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN verb_slot TEXT")
    if "grammar_hint" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN grammar_hint TEXT")
    # Why this tense (#1485): written with the LLM translation, shown by the
    # card's "Warum diese Zeitform?" button without another AI request.
    if "tense_reason" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN tense_reason TEXT")
    # Legacy, feature removed (#1536; was Folgesatz #1401): old rows are filtered
    # out (followup_word_id IS NULL), nothing writes the column any more.
    if "followup_word_id" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN followup_word_id INTEGER")
    # Per-sentence language for the multi-language story (#1378).
    if "lang" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN lang TEXT")
    if "source_title" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN source_title TEXT")
    if "source_name" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN source_name TEXT")
    # Sentences Daniel starred during review as good examples for prompt tuning (#692).
    if "starred" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN starred INTEGER NOT NULL DEFAULT 0")
    if "starred_at" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN starred_at TEXT")
    # Sentences Daniel flagged during review as bad examples — mirror of starred (#854).
    if "flagged" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN flagged INTEGER NOT NULL DEFAULT 0")
    if "flagged_at" not in ss_cols:
        conn.execute("ALTER TABLE story_sentences ADD COLUMN flagged_at TEXT")
    if "word_id" in ss_cols:
        _migrate_story_sentences_multi_word(conn)
    existing_tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}
    if "story_sentence_words" not in existing_tables:
        conn.execute("""CREATE TABLE story_sentence_words (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sentence_id INTEGER NOT NULL REFERENCES story_sentences(id) ON DELETE CASCADE,
            word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            UNIQUE(sentence_id, word_id)
        )""")
        conn.commit()

    deck_cols = {r["name"] for r in conn.execute("PRAGMA table_info(decks)").fetchall()}
    if "deleted_at" not in deck_cols:
        conn.execute("ALTER TABLE decks ADD COLUMN deleted_at TEXT")
    if "new_review_order_override" not in deck_cols:
        conn.execute("ALTER TABLE decks ADD COLUMN new_review_order_override TEXT")
    if "bury_quick_mode" not in deck_cols:
        conn.execute("ALTER TABLE decks ADD COLUMN bury_quick_mode TEXT NOT NULL DEFAULT 'all'")
    if "lang" not in deck_cols:
        conn.execute("ALTER TABLE decks ADD COLUMN lang TEXT NOT NULL DEFAULT 'zh'")
    card_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cards)").fetchall()}
    if "deleted_at" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN deleted_at TEXT")
    if "pre_suspend_state" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN pre_suspend_state TEXT")
    # Leech tracking: Again presses during learning, + a flag marking leech suspends.
    # Absence of is_leech signals a fresh install of this feature → run the one-time
    # historical backfill below (after preset thresholds are migrated).
    need_leech_backfill = "is_leech" not in card_cols
    if "learning_again_count" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN learning_again_count INTEGER NOT NULL DEFAULT 0")
    if "is_leech" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN is_leech INTEGER NOT NULL DEFAULT 0")
    if "leeched_at" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN leeched_at TEXT")

    # FSRS memory state. Absence of `stability` signals a pre-FSRS database →
    # seed existing review/relearn cards from their SM-2 interval/ease below.
    need_fsrs_seed = "stability" not in card_cols
    if "stability" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN stability REAL")
    if "difficulty" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN difficulty REAL")
    if "last_review" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN last_review TEXT")
    if "next_note" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN next_note TEXT")
    # Graduation probation: learning/relearn cards that finished their steps
    # stay in that state (probation=1) until they survive an interval of
    # >= learned_interval days; only then do they become 'review' cards.
    # Absence of the column signals a fresh install of this feature → run the
    # one-time backfill below that pulls existing "young review" cards
    # (interval below learned_interval) back into probation.
    need_probation_backfill = "probation" not in card_cols
    if "probation" not in card_cols:
        conn.execute("ALTER TABLE cards ADD COLUMN probation INTEGER NOT NULL DEFAULT 0")

    # review_log: per-review timing + card state at review time (for calendar heatmap stats)
    rl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(review_log)").fetchall()}
    if "duration_ms" not in rl_cols:
        conn.execute("ALTER TABLE review_log ADD COLUMN duration_ms INTEGER")
    if "state" not in rl_cols:
        conn.execute("ALTER TABLE review_log ADD COLUMN state TEXT")
    if "last_interval" not in rl_cols:
        conn.execute("ALTER TABLE review_log ADD COLUMN last_interval INTEGER")

    preset_cols = {r["name"] for r in conn.execute("PRAGMA table_info(deck_presets)").fetchall()}
    if "new_gather_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN new_gather_order TEXT NOT NULL DEFAULT 'ascending_position'")
        # Map legacy insertion_order: random → random_cards, sequential → ascending_position
        if "insertion_order" in preset_cols:
            conn.execute("""UPDATE deck_presets SET new_gather_order =
                CASE insertion_order WHEN 'random' THEN 'random_cards' ELSE 'ascending_position' END""")
    if "new_sort_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN new_sort_order TEXT NOT NULL DEFAULT 'card_type_gathered'")
    if "new_review_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN new_review_order TEXT NOT NULL DEFAULT 'mixed'")
    if "interday_learning_review_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN interday_learning_review_order TEXT NOT NULL DEFAULT 'mixed'")
    if "review_sort_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN review_sort_order TEXT NOT NULL DEFAULT 'due_random'")
    if "bury_new_siblings" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN bury_new_siblings INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE deck_presets ADD COLUMN bury_review_siblings INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE deck_presets ADD COLUMN bury_interday_siblings INTEGER NOT NULL DEFAULT 0")
        # Migrate from legacy bury_siblings
        if "bury_siblings" in preset_cols:
            conn.execute("""UPDATE deck_presets SET
                bury_new_siblings      = bury_siblings,
                bury_review_siblings   = bury_siblings,
                bury_interday_siblings = bury_siblings""")
    if "bury_quick_mode" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN bury_quick_mode TEXT NOT NULL DEFAULT 'all'")
    if "category_order" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN category_order TEXT NOT NULL DEFAULT 'listening,reading,creating'")
    if "queue_mix" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN queue_mix TEXT")
    if "new_review_order_override" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN new_review_order_override TEXT")
    if "sibling_separation" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN sibling_separation INTEGER NOT NULL DEFAULT 3")
    if "sibling_factor" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN sibling_factor REAL NOT NULL DEFAULT 0.2")
    if "learning_leech_threshold" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learning_leech_threshold INTEGER NOT NULL DEFAULT 6")
        # Lower the review-leech threshold from the legacy default (8) to the new
        # default (3) for presets that never tuned it away from 8.
        conn.execute("UPDATE deck_presets SET leech_threshold = 3 WHERE leech_threshold = 8")
    if "enable_learning_leech" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN enable_learning_leech INTEGER NOT NULL DEFAULT 1")
    if "desired_retention" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN desired_retention REAL NOT NULL DEFAULT 0.9")
    if "maximum_interval" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN maximum_interval INTEGER NOT NULL DEFAULT 36500")
    if "fsrs_weights" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN fsrs_weights TEXT")
    if "enable_fsrs" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN enable_fsrs INTEGER NOT NULL DEFAULT 1")
    if "learning_hard_1d" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learning_hard_1d INTEGER NOT NULL DEFAULT 1")
    if "learning_hard_days" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learning_hard_days REAL NOT NULL DEFAULT 1")
    if "learning_good_compromise" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learning_good_compromise INTEGER NOT NULL DEFAULT 1")
    if "learning_good_compromise_pct" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learning_good_compromise_pct REAL NOT NULL DEFAULT 35")
    if "learned_interval" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN learned_interval INTEGER NOT NULL DEFAULT 4")
    if "enable_probation" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN enable_probation INTEGER NOT NULL DEFAULT 1")
    if "reading_enabled" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN reading_enabled INTEGER NOT NULL DEFAULT 0")
    if "listening_enabled" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN listening_enabled INTEGER NOT NULL DEFAULT 1")
    if "creating_enabled" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN creating_enabled INTEGER NOT NULL DEFAULT 1")
    if "autoplay_delay_ms" not in preset_cols:
        conn.execute("ALTER TABLE deck_presets ADD COLUMN autoplay_delay_ms INTEGER NOT NULL DEFAULT 1000")

    conn.execute("""CREATE TABLE IF NOT EXISTS preset_category_overrides (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        preset_id           INTEGER NOT NULL REFERENCES deck_presets(id) ON DELETE CASCADE,
        category            TEXT NOT NULL CHECK(category IN ('listening', 'reading', 'creating')),
        new_per_day         INTEGER,
        reviews_per_day     INTEGER,
        learning_steps      TEXT,
        graduating_interval INTEGER,
        easy_interval       INTEGER,
        relearning_steps    TEXT,
        minimum_interval    INTEGER,
        leech_threshold     INTEGER,
        learning_leech_threshold INTEGER,
        leech_action        TEXT CHECK(leech_action IN ('suspend', 'tag')),
        UNIQUE(preset_id, category)
    )""")
    override_cols = {r["name"] for r in conn.execute("PRAGMA table_info(preset_category_overrides)").fetchall()}
    if "learning_leech_threshold" not in override_cols:
        conn.execute("ALTER TABLE preset_category_overrides ADD COLUMN learning_leech_threshold INTEGER")

    # (language, category) -> preset binding (#1372); decks.preset_id is untouched
    conn.execute("""CREATE TABLE IF NOT EXISTS category_presets (
        lang      TEXT NOT NULL,
        category  TEXT NOT NULL CHECK (category IN ('listening','reading','creating')),
        preset_id INTEGER NOT NULL REFERENCES deck_presets(id),
        PRIMARY KEY (lang, category)
    )""")

    # ── One-time historical leech backfill ─────────────────────────────────────
    # Retroactively flag cards that already exceed their deck's leech thresholds,
    # so past Again presses count too. Runs once, when is_leech is first added.
    if need_leech_backfill:
        # Reconstruct learning Again presses from the review log (rating=1 while the
        # card was in new/learning/relearn). Logs with NULL state can't be classified
        # and are skipped — review-state lapses are already tracked in cards.lapses.
        conn.execute(
            """UPDATE cards SET learning_again_count = (
                   SELECT COUNT(*) FROM review_log r
                   WHERE r.card_id = cards.id AND r.rating = 1
                     AND r.state IN ('new', 'learning', 'relearn')
               )"""
        )
        # Suspend + flag every active card already over either threshold.
        conn.execute(
            """UPDATE cards
                  SET pre_suspend_state = state, state = 'suspended', is_leech = 1
                WHERE state != 'suspended' AND deleted_at IS NULL
                  AND id IN (
                      SELECT c.id FROM cards c
                      JOIN decks d ON d.id = c.deck_id
                      JOIN deck_presets p ON p.id = d.preset_id
                      WHERE c.lapses >= p.leech_threshold
                         OR c.learning_again_count >= p.learning_leech_threshold
                  )"""
        )

    # ── One-time graduation-probation backfill ────────────────────────────────
    # Before probation existed, cards graduated to 'review' immediately, so many
    # "young" review cards sit below their deck's learned_interval without ever
    # having survived such an interval. Pull them back into probation (relearn +
    # probation=1) so they follow the new rule: they only truly graduate — and
    # only start counting Again as a lapse — after surviving a >= learned_interval
    # gap. Interval / FSRS memory / lapses are preserved; only state changes.
    if need_probation_backfill:
        conn.execute(
            """UPDATE cards
                  SET state = 'relearn', probation = 1, step_index = 0
                WHERE state = 'review' AND deleted_at IS NULL
                  AND id IN (
                      SELECT c.id FROM cards c
                      JOIN decks d ON d.id = c.deck_id
                      JOIN deck_presets p ON p.id = d.preset_id
                      WHERE c.interval < p.learned_interval
                  )"""
        )

    # ── One-time FSRS seeding ──────────────────────────────────────────────────
    # Convert existing SM-2 state into FSRS memory state so no progress is lost:
    #   stability  ← current interval (already ≈ days-to-90%-retention)
    #   difficulty ← mapped from ease (low ease = hard card = high difficulty)
    # last_review stays NULL; the first FSRS review then assumes an on-time
    # elapsed (= interval) and self-corrects from there.
    if need_fsrs_seed:
        conn.execute(
            """UPDATE cards
               SET stability  = MAX(interval, 0.5),
                   difficulty = MAX(1.0, MIN(10.0, 11.0 - (ease - 1.3) * 6.5))
               WHERE state IN ('review', 'relearn') AND stability IS NULL"""
        )

    # Normalize legacy due values: learning/relearn cards whose due datetime
    # falls on a future Anki day should store just the date (no time component).
    # This matches the new _smart_due() rule in srs.py.
    today_str = anki_today().isoformat()
    conn.execute(
        """UPDATE cards
           SET due = substr(due, 1, 10)
           WHERE state IN ('learning', 'relearn')
             AND due LIKE '%T%'
             AND substr(due, 1, 10) > ?""",
        (today_str,),
    )

    conn.commit()

    # Ensure presets + default deck exist
    _ensure_presets(conn)
    preset_id = conn.execute("SELECT id FROM deck_presets WHERE is_default = 1 LIMIT 1").fetchone()["id"]
    all_id = _ensure_deck(conn, "All", parent_id=None, preset_id=preset_id)
    # Migrate any pre-existing root decks (other than "All") to be children of "All".
    # Done one-by-one to handle cases where a same-named deck already exists under "All"
    # (which would cause a UNIQUE(name, parent_id) violation on a bulk UPDATE).
    root_decks = conn.execute(
        "SELECT id, name FROM decks WHERE parent_id IS NULL AND id != ? AND deleted_at IS NULL",
        (all_id,),
    ).fetchall()
    for deck in root_decks:
        already_child = conn.execute(
            "SELECT id FROM decks WHERE name = ? AND parent_id = ?",
            (deck["name"], all_id),
        ).fetchone()
        if already_child:
            # A deck with the same name already lives under "All" — re-point any cards
            # that reference this orphaned root deck, then delete it.
            conn.execute(
                "UPDATE cards SET deck_id = ? WHERE deck_id = ?",
                (already_child["id"], deck["id"]),
            )
            conn.execute("DELETE FROM decks WHERE id = ?", (deck["id"],))
        else:
            conn.execute(
                "UPDATE decks SET parent_id = ? WHERE id = ?",
                (all_id, deck["id"]),
            )
    # Remove the unused "Default" deck if it exists and has no cards
    default_row = conn.execute("SELECT id FROM decks WHERE name = 'Default'").fetchone()
    if default_row:
        has_cards = conn.execute(
            "SELECT 1 FROM cards WHERE deck_id = ? LIMIT 1", (default_row["id"],)
        ).fetchone()
        if not has_cards:
            conn.execute("DELETE FROM decks WHERE id = ?", (default_row["id"],))
    conn.commit()

    # Remove the legacy "Sentences" deck tree if it holds no cards (issue #394)
    _drop_sentences_decks(conn)
    conn.commit()

    # pregen_config seeding (issue #473) was removed with the news auto-fetch
    # (issue #1011): it seeded mode='briefing' (News flow) for the aggregate
    # "All" deck, and that mode no longer exists — its successor
    # (contextsummary) needs a hand-picked knowledge item and is deliberately
    # not pre-generatable. A fresh install now starts with no explicit pregen
    # rows and falls back to database.get_recent_story_keys(), i.e. whatever
    # was actually reviewed most recently.

    # podcast_config seeding (issue #479): when the table is first created,
    # seed the settings Daniel asked for so the crawler works out of the box
    # without a settings UI (that's a follow-up issue). channel_url was the
    # original (now-retired, #497) YouTube source.
    if "podcast_config" not in existing:
        seed = {
            "email_to": "u82g@outlook.com",
            "detail_level": "detailed",
            "enabled": "1",
        }
        for k, v in seed.items():
            conn.execute(
                "INSERT OR IGNORE INTO podcast_config (key, value) VALUES (?, ?)", (k, v))
        conn.commit()

    # whisper_fallback seeding (issue #485): added after podcast_config already
    # existed in production, so it can't rely on the "table just created"
    # branch above — INSERT OR IGNORE unconditionally on every startup so
    # existing installs (including production) pick it up without a migration.
    conn.execute(
        "INSERT OR IGNORE INTO podcast_config (key, value) VALUES ('whisper_fallback', '1')")
    conn.commit()

    # transcriber (#486) / whisper_max_minutes (#495) seeding: same pattern as
    # whisper_fallback above — unconditional INSERT OR IGNORE so existing
    # installs pick the new keys up without a migration. 'auto' means
    # NotebookLM (free) first, then Whisper (paid) as fallback; see
    # podcast._resolve_transcriber. whisper_max_minutes gates the paid
    # Whisper path to short episodes (Daniel only pays for the 10-15min
    # 早咖啡-style dailies; it replaced the never-matching title filter).
    conn.execute(
        "INSERT OR IGNORE INTO podcast_config (key, value) VALUES ('transcriber', 'auto')")
    conn.execute(
        "INSERT OR IGNORE INTO podcast_config (key, value) VALUES ('whisper_max_minutes', '30')")
    conn.commit()

    # summarizer (#510) seeding: same unconditional INSERT OR IGNORE pattern.
    # 'auto' means the free NotebookLM chat.ask summary is tried first (when
    # credentials are present), falling back to the gpt/DeepSeek API chain;
    # see podcast.summarize.
    conn.execute(
        "INSERT OR IGNORE INTO podcast_config (key, value) VALUES ('summarizer', 'auto')")
    conn.commit()

    # pregen_enabled seeding (issue #528): the master switch for morning
    # pre-generation. Unconditional INSERT OR IGNORE (same pattern as the
    # podcast_config keys above) so existing installs — including production —
    # pick the default '1' (enabled) up without a migration.
    conn.execute(
        "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('pregen_enabled', '1')")
    conn.commit()

    # day_cutoff_hour seeding (issue #588): the hour a new Anki day begins.
    # Default 5 (Daniel reviews past midnight and doesn't want the next day's
    # cards appearing before 5am). Same unconditional INSERT OR IGNORE pattern;
    # existing installs pick up the default on next startup without a migration.
    conn.execute(
        "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('day_cutoff_hour', '5')")
    conn.commit()

    # feeds (#497) seeding: RSS direct-link sources replacing the dead
    # YouTube channel_url (YouTube started bot-verifying the server's IP with
    # no Cookie fix that stuck, #491/#497). Same unconditional INSERT OR
    # IGNORE pattern as the keys above, seeded once with Daniel's two
    # subscriptions; existing installs pick it up on next startup without a
    # data migration.
    conn.execute(
        "INSERT OR IGNORE INTO podcast_config (key, value) VALUES ('feeds', ?)",
        (json.dumps([
            "https://www.ximalaya.com/album/51076156.xml",
            "https://feeds.fireside.fm/shengdongjixi/rss",
        ]),),
    )
    conn.commit()

    # podcast_feeds migration (issue #502): one-time move of the JSON array
    # in podcast_config.feeds into the new per-feed table (per-feed
    # auto_process toggle). Idempotent: only runs while podcast_feeds is
    # still empty, so it never re-inserts/duplicates on later startups (and
    # never overwrites feeds added/edited via the UI afterwards). Daniel's
    # existing 声动早咖啡 subscription (ximalaya) keeps its current
    # fully-automatic behavior; any other legacy feed defaults to manual.
    # title is left NULL here (no network request at startup) — the next
    # crawl (fetch_new_videos) backfills it from the RSS channel <title>.
    feeds_row_count = conn.execute("SELECT COUNT(*) FROM podcast_feeds").fetchone()[0]
    if feeds_row_count == 0:
        try:
            legacy_feeds = json.loads(conn.execute(
                "SELECT value FROM podcast_config WHERE key = 'feeds'"
            ).fetchone()[0])
        except (TypeError, ValueError, AttributeError):
            legacy_feeds = []
        for url in legacy_feeds:
            auto_process = 1 if "ximalaya" in url else 0
            conn.execute(
                "INSERT OR IGNORE INTO podcast_feeds (url, auto_process) VALUES (?, ?)",
                (url, auto_process),
            )
        conn.commit()

    # podcast_episodes column migrations (issue #486 transcript_source; #497
    # audio_url/duration_seconds for the RSS-direct pipeline).
    if "podcast_episodes" in existing:
        pe_cols = {r["name"] for r in conn.execute("PRAGMA table_info(podcast_episodes)").fetchall()}
        if "transcript_source" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN transcript_source TEXT")
        if "audio_url" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN audio_url TEXT")
        if "duration_seconds" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN duration_seconds INTEGER")
        if "transcript_de" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN transcript_de TEXT")
        if "processing_started_at" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN processing_started_at TEXT")
        if "summary_zh" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN summary_zh TEXT")
        if "kind" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN kind TEXT NOT NULL DEFAULT 'podcast'")
        if "title_en" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN title_en TEXT")
        if "china_critical" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN "
                         "china_critical INTEGER NOT NULL DEFAULT 0")
        # #935 (umbrella #934): metadata the unified material list sorts and
        # filters on. See schema.sql for what each one means.
        for _col, _decl in (("processed_at", "TEXT"), ("author", "TEXT"),
                            ("platform", "TEXT"), ("manual_fields", "TEXT"),
                            ("archived_at", "TEXT")):
            if _col not in pe_cols:
                conn.execute(f"ALTER TABLE podcast_episodes ADD COLUMN {_col} {_decl}")
        # #960: which mail this row was ingested from, so the mailbox list
        # can mark rows "already processed" from the envelope alone.
        if "mail_message_id" not in pe_cols:
            conn.execute("ALTER TABLE podcast_episodes ADD COLUMN mail_message_id TEXT")
        conn.commit()
    conn.execute("CREATE INDEX IF NOT EXISTS idx_episodes_mail_message_id "
                 "ON podcast_episodes(mail_message_id)")

    # #968: blocked senders. mail_senders is younger than the app, but a
    # database created between #960 and #968 already has the table without
    # this column.
    if "mail_senders" in existing:
        ms_cols = {r["name"] for r in conn.execute("PRAGMA table_info(mail_senders)").fetchall()}
        if "blocked" not in ms_cols:
            conn.execute("ALTER TABLE mail_senders ADD COLUMN "
                         "blocked INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        # #997: when the switch was turned on. Left NULL on existing rows —
        # there is no honest value to backfill, and NULL already means
        # "no lower bound from the subscription itself", which is what the
        # already-subscribed senders were effectively running under.
        if "auto_since" not in ms_cols:
            conn.execute("ALTER TABLE mail_senders ADD COLUMN auto_since TEXT")
            conn.commit()

    # #960: seed the sender switch table from knowledge/newsletter.py's
    # registry, so retiring KNOWLEDGE_MAIL_ALLOWED_SENDERS doesn't silently
    # stop the F.A.Z. Frühdenker mail Daniel gets every morning (#925).
    # INSERT OR IGNORE, not an update: once he flips a switch off in the UI,
    # every restart afterwards (production restarts every ~2 minutes, see
    # deploy/deploy.sh) must not turn it back on.
    try:
        import knowledge.newsletter
        for _addr in knowledge.newsletter.known_sender_addresses():
            conn.execute(
                "INSERT OR IGNORE INTO mail_senders (address, name, auto_process) "
                "VALUES (?, ?, 1)",
                (_addr, knowledge.newsletter.source_name(_addr)),
            )
        conn.commit()
    except Exception as e:
        # A seeding failure must not take the whole app down at startup —
        # the mailbox UI still works, that sender just starts out manual.
        logger.warning("mail_senders seeding failed: %s", e)

    # The processed_at index lives here, not in schema.sql: schema.sql runs in
    # phase 2, before the ALTER TABLE above, so on a pre-existing database the
    # column doesn't exist yet at that point and the CREATE INDEX would fail.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_episodes_processed_at "
                 "ON podcast_episodes(processed_at)")

    # Backfill the #935 columns for rows that predate them. Written to be
    # idempotent rather than marker-guarded (every statement is restricted to
    # rows where the target column is still NULL), because init_db() re-runs on
    # every production restart — every ~2 minutes, see deploy/deploy.sh. Rows
    # Daniel later edits by hand keep their values: they are no longer NULL.
    #
    #   processed_at: email_sent_at is the closest existing stamp for "the
    #     summary finished" (the notification goes out right after); rows that
    #     were never mailed fall back to created_at. Only 'summarized' rows get
    #     one — anything else genuinely has not been processed yet.
    #   platform: inferred from kind + URL. author is deliberately NOT
    #     backfilled — channel_id holds a domain as often as a name, and a wrong
    #     author is worse than an empty one; #937/#938 fill it going forward.
    conn.execute(
        "UPDATE podcast_episodes SET processed_at = COALESCE(email_sent_at, created_at) "
        "WHERE status = 'summarized' AND processed_at IS NULL")
    conn.execute(
        "UPDATE podcast_episodes SET platform = CASE "
        "  WHEN kind = 'podcast' THEN 'podcast' "
        "  WHEN youtube_url LIKE '%youtube.com%' OR youtube_url LIKE '%youtu.be%' THEN 'youtube' "
        "  WHEN youtube_url LIKE '%instagram.com%' THEN 'instagram' "
        "  WHEN transcript_source = 'pasted' AND (youtube_url IS NULL OR youtube_url = '') THEN 'paste' "
        "  ELSE 'web' END "
        "WHERE platform IS NULL")

    # One-time full index build (#939). Marker-guarded, not idempotent-by-
    # construction: this reads every transcript in the library, and production
    # re-runs init_db() on every restart — every ~2 minutes (deploy/deploy.sh).
    # From here on the index is maintained incrementally by
    # database.search.reindex_episode() at each point that changes an
    # episode's text.
    already_indexed = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'knowledge_fts_built'").fetchone()
    if not already_indexed:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('knowledge_fts_built', '1')")
        conn.commit()
        # Imported here, not at module scope: database.search imports from
        # .core, and a top-level import would be circular.
        from .search import reindex_all
        n = reindex_all()
        logger.info("init_db: built the knowledge search index over %d items", n)

    # The one built-in list (#940). Guarded on "a built-in list already exists"
    # rather than on the name: if Daniel renames it, that rename must stick
    # instead of a second 'Read Later' reappearing on the next restart.
    if not conn.execute("SELECT 1 FROM knowledge_lists WHERE is_builtin = 1").fetchone():
        conn.execute(
            "INSERT OR IGNORE INTO knowledge_lists (name, icon, is_builtin, position) "
            "VALUES ('Read Later', ?, 1, 0)", ("\N{OPEN BOOK}",))
    conn.commit()


    # Purge stale legacy YouTube rows (#497): yt-dlp is retired, so any row
    # that never got a transcript is now permanently stuck (it can never be
    # retried successfully) and would just keep eating the auto-retry pass's
    # budget forever. YouTube video ids are always exactly 11 chars of
    # [A-Za-z0-9_-]; RSS guids never match that (ximalaya uses
    # "xmly_track_<digits>", fireside uses UUIDs) so this is a safe, precise
    # filter. Summarized rows are always kept — they have a real transcript
    # worth preserving even though the source is dead. These episodes will
    # re-enter cleanly via the new RSS feeds.
    #
    # TWO guards, both added in #688 after this deleted Daniel's freshly added
    # videos: the knowledge base (#651) writes the very same 11-char YouTube
    # video_id, so every newly ingested video sat in this filter's crosshairs
    # until it reached 'summarized' — and since NotebookLM transcription takes
    # minutes while production redeploys (and thus restarts, and thus re-runs
    # init_db) every 2 minutes, they were reliably deleted mid-processing.
    #   1. kind = 'podcast' — the legacy rows all predate the kind column and
    #      carry its 'podcast' default; video/article rows are never touched.
    #   2. a one-shot marker — a data-destroying cleanup has no business
    #      running on every single startup forever.
    # Deliberately outside the "podcast_episodes existed before" migration
    # block above: a brand-new database must set the marker too, so the
    # cleanup can never fire on rows created later in its life.
    already_purged = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'purged_legacy_youtube_rows'"
    ).fetchone()
    if not already_purged:
        stale = conn.execute(
            "SELECT id, video_id FROM podcast_episodes WHERE status != 'summarized' AND kind = 'podcast'"
        ).fetchall()
        stale_ids = [r["id"] for r in stale if re.fullmatch(r"[A-Za-z0-9_-]{11}", r["video_id"] or "")]
        if stale_ids:
            conn.executemany(
                "DELETE FROM podcast_episodes WHERE id = ?", [(i,) for i in stale_ids])
            # knowledge_fts is a virtual table with no foreign keys (#939), so
            # its rows would otherwise outlive the episode and keep showing up
            # as hits for material that no longer exists.
            conn.executemany(
                "DELETE FROM knowledge_fts WHERE episode_id = ?", [(i,) for i in stale_ids])
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('purged_legacy_youtube_rows', '1')")
        conn.commit()

    # One-time migration (#803): entry_conjugations -> entry_forms. entry_forms
    # generalizes the old tense x person grid to also cover noun/adjective
    # inflection (kind='inflection'), which entry_conjugations has no columns
    # for. The old table is left in place (not dropped) so this is safe to
    # roll back; going forward it is never read or written by application
    # code — entry_forms is the single source of truth. Marker-guarded
    # (production redeploys re-run init_db() every ~2 minutes via deploy.sh)
    # so re-running this doesn't reprocess rows that were already migrated
    # and then possibly edited independently in entry_forms.
    already_migrated_forms = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'migrated_entry_conjugations'"
    ).fetchone()
    if not already_migrated_forms:
        conj_rows = conn.execute(
            "SELECT word_id, tense, person, form, position FROM entry_conjugations"
        ).fetchall()
        for r in conj_rows:
            conn.execute(
                """INSERT OR IGNORE INTO entry_forms
                   (word_id, kind, paradigm, slot, form, position)
                   VALUES (?, 'conjugation', ?, ?, ?, ?)""",
                (r["word_id"], r["tense"], r["person"], r["form"], r["position"]),
            )
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('migrated_entry_conjugations', '1')")
        conn.commit()

    # One-time backfill of cards.leeched_at (#773): the column is new, so
    # existing leech cards have no timestamp to sort the Leeched browse view
    # by. Approximate it with last_review — mark_leech_suspend() is always
    # called right after the review that tripped the threshold, so the two
    # are effectively the same moment. Marker-guarded like
    # purged_legacy_youtube_rows above (same reasoning: production redeploys
    # and re-runs init_db every 2 minutes, so an unguarded UPDATE would
    # re-stamp leeched_at on every startup, clobbering the real value written
    # later by mark_leech_suspend()). Deliberately outside the "table already
    # existed" migration block above so a brand-new database sets the marker
    # too and the backfill can never fire on rows created later in its life.
    already_backfilled_leeched_at = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'backfilled_leeched_at'"
    ).fetchone()
    if not already_backfilled_leeched_at:
        conn.execute(
            "UPDATE cards SET leeched_at = COALESCE(last_review, date('now')) "
            "WHERE is_leech = 1 AND leeched_at IS NULL")
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('backfilled_leeched_at', '1')")
        conn.commit()

    # One-time cache flush (#1001): renditions, full texts and book pages
    # generated before #1001 have the vocabulary glosses baked into their
    # text ("mot (Bedeutung)", "词（pīnyīn - Gloss）"). Nothing writes those
    # any more — the reader glosses words on demand instead (#967/#996) — but
    # the stored copies would keep showing them forever.
    #
    # Dropped rather than rewritten: three storage formats and two languages
    # families' annotation shapes would each need their own regex, and every
    # one of these rows is a pure cache — Google Translate rebuilds it for
    # free the next time the page is opened. Marker-guarded like every other
    # destructive step in here (#688): production re-runs init_db() every two
    # minutes, and without the marker this would wipe the caches forever.
    already_flushed_glosses = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'flushed_inline_gloss_caches'"
    ).fetchone()
    if not already_flushed_glosses:
        for table in ("knowledge_renditions", "knowledge_fulltexts", "book_renditions"):
            try:
                conn.execute(f"DELETE FROM {table}")
            except sqlite3.OperationalError:
                pass   # table not created yet on a database this old
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) "
            "VALUES ('flushed_inline_gloss_caches', '1')")
        conn.commit()

    # One-time transcript normalization (#500): NotebookLM ASR output stored
    # before the fix is Traditional Chinese with per-character spacing —
    # rewrite existing rows with the same cleanup podcast._normalize_transcript
    # now applies on ingest (logic duplicated here because core.py must not
    # import podcast.py — podcast.py imports database). Idempotent: already
    # clean rows rewrite to themselves and are skipped.
    import re as _re
    try:
        from zhconv import convert as _zh_convert
    except ImportError:
        _zh_convert = None
    rows = conn.execute(
        "SELECT id, transcript_zh FROM podcast_episodes "
        "WHERE transcript_zh IS NOT NULL AND transcript_zh != ''"
    ).fetchall()
    for row in rows:
        cleaned = _re.sub(r"(?<=[一-鿿　-〿＀-￯])\s+|\s+(?=[一-鿿　-〿＀-￯])", "", row["transcript_zh"])
        if _zh_convert is not None:
            cleaned = _zh_convert(cleaned, "zh-cn")
        if cleaned != row["transcript_zh"]:
            conn.execute("UPDATE podcast_episodes SET transcript_zh = ? WHERE id = ?",
                         (cleaned, row["id"]))
    conn.commit()

    # One-time migration (#610): the old prompt_templates table held at most one
    # custom template per mode; the new prompt_presets table supports several
    # named versions per mode. Migrate any existing prompt_templates rows into
    # a preset named "Saved", marked active, but only if that mode doesn't
    # already have presets — this keeps init_db() idempotent across restarts.
    # The old table is left untouched (not dropped) so this is safe to roll back.
    old_rows = conn.execute("SELECT mode, template FROM prompt_templates").fetchall()
    for row in old_rows:
        mode = row["mode"]
        already = conn.execute(
            "SELECT 1 FROM prompt_presets WHERE mode = ?", (mode,)
        ).fetchone()
        if already:
            continue
        conn.execute(
            """INSERT INTO prompt_presets (mode, name, template, is_active, updated_at)
               VALUES (?, 'Saved', ?, 1, datetime('now'))""",
            (mode, row["template"]),
        )
    conn.commit()

    # One-time migration (issue #654): the story mode identifier "podcast" was
    # renamed to "knowledge" (episodes now cover podcast/video/article sources).
    # Rename any saved prompt_presets rows so Daniel's custom podcast-mode
    # templates keep applying under the new mode name. Idempotent: after the
    # first run there are no more mode='podcast' rows left to rename, so this
    # is a no-op on every subsequent init_db() call (deploy.sh runs it every
    # ~2 minutes on the server).
    conn.execute("UPDATE prompt_presets SET mode = 'knowledge' WHERE mode = 'podcast'")
    conn.commit()

    # One-time migration (#1049, phase 2 of the #1047 read-along umbrella):
    # audio_tracks needs the plain source text used as the alignment anchor
    # so the frontend can map cue char_start/char_end onto the rendered,
    # annotated HTML it actually displays. Idempotent (PRAGMA table_info
    # check) — deploy.sh runs init_db() every ~2 minutes on the server.
    audio_tracks_cols = {r["name"] for r in conn.execute("PRAGMA table_info(audio_tracks)").fetchall()}
    if "source_text" not in audio_tracks_cols:
        conn.execute("ALTER TABLE audio_tracks ADD COLUMN source_text TEXT")
        conn.commit()

    # Recover audio_jobs left 'running' by a process that died mid-job (#1053):
    # whisper.cpp can take hours, and production restarts every ~2 minutes
    # (deploy/deploy.sh) — a job that was genuinely running when that happened
    # is now an orphan no worker will ever come back to finish. Naturally
    # idempotent (not marker-guarded): once no row is left in 'running', this
    # is a no-op on every subsequent restart, same as podcast_episodes'
    # processing_started_at recovery (#598) this mirrors.
    conn.execute("UPDATE audio_jobs SET status = 'pending', started_at = NULL WHERE status = 'running'")
    conn.commit()

    conn.close()

    # One-time cleanup (#1706): Imperativo form cards now only ask the tú form.
    # Cards of verbs whose tú imperative is regular (trae, conoce) are retired.
    try:
        from .cards import retire_tu_regular_imperative_cards
        retire_tu_regular_imperative_cards()
    except Exception as e:
        logger.warning("retire_tu_regular_imperative_cards failed — %s", e)

    # Seed the day-cutoff cache now that app_settings is guaranteed present
    # (issue #588). Every anki_today() thereafter reads the cache, not the DB.
    refresh_day_cutoff_hour()


def _migrate_story_sentences_multi_word(conn: sqlite3.Connection) -> None:
    """Rebuild story_sentences to remove word_id column, create story_sentence_words."""
    conn.executescript("""
        PRAGMA foreign_keys=OFF;

        CREATE TABLE story_sentences_new (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            story_id    INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
            position    INTEGER NOT NULL,
            sentence_zh TEXT NOT NULL,
            sentence_en TEXT NOT NULL DEFAULT '',
            sentence_de TEXT,
            sentence_fr TEXT,
            UNIQUE(story_id, position)
        );

        INSERT INTO story_sentences_new (id, story_id, position, sentence_zh, sentence_en, sentence_de, sentence_fr)
        SELECT id, story_id, position, sentence_zh, sentence_en, sentence_de, sentence_fr
        FROM story_sentences;

        CREATE TABLE IF NOT EXISTS story_sentence_words (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sentence_id INTEGER NOT NULL REFERENCES story_sentences(id) ON DELETE CASCADE,
            word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            UNIQUE(sentence_id, word_id)
        );

        INSERT INTO story_sentence_words (sentence_id, word_id)
        SELECT id, word_id FROM story_sentences;

        DROP TABLE story_sentences;
        ALTER TABLE story_sentences_new RENAME TO story_sentences;

        PRAGMA foreign_keys=ON;
    """)
    conn.commit()


def _migrate_stories_category(conn: sqlite3.Connection) -> None:
    """Extend stories.category CHECK constraint to include 'unified' and 'again'."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='stories'"
    ).fetchone()
    sql = row["sql"] if row else ""
    if row and ("'unified'" not in (sql or "") or "'again'" not in (sql or "")):
        col_names = [r["name"] for r in conn.execute("PRAGMA table_info(stories)").fetchall()]
        cols_csv = ", ".join(col_names)
        conn.executescript(f"""
            PRAGMA foreign_keys=OFF;
            CREATE TABLE _stories_new (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                date            TEXT NOT NULL,
                category        TEXT NOT NULL
                    CHECK(category IN ('listening', 'reading', 'creating', 'unified', 'again')),
                deck_id         INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
                generated_at    TEXT NOT NULL DEFAULT (datetime('now')),
                prompt_text     TEXT,
                topic           TEXT,
                gen_params      TEXT
            );
            INSERT INTO _stories_new ({cols_csv}) SELECT {cols_csv} FROM stories;
            DROP TABLE stories;
            ALTER TABLE _stories_new RENAME TO stories;
            PRAGMA foreign_keys=ON;
        """)
        conn.commit()


def _drop_sentences_decks(conn: sqlite3.Connection) -> None:
    """One-time migration: delete the legacy Sentences deck tree (issue #394).

    Only deletes when the tree holds no cards, so a database that still has
    sentence cards parked there is left untouched.
    """
    sent = conn.execute(
        "SELECT id FROM decks WHERE name = 'Sentences' AND parent_id IN "
        "(SELECT id FROM decks WHERE parent_id IS NULL) LIMIT 1"
    ).fetchone()
    if not sent:
        return
    deck_ids = [sent["id"]] + [
        r["id"] for r in conn.execute(
            "SELECT id FROM decks WHERE parent_id = ?", (sent["id"],)
        ).fetchall()
    ]
    placeholders = ",".join("?" * len(deck_ids))
    has_cards = conn.execute(
        f"SELECT 1 FROM cards WHERE deck_id IN ({placeholders}) LIMIT 1", deck_ids
    ).fetchone()
    if has_cards:
        return
    conn.execute(f"DELETE FROM decks WHERE id IN ({placeholders})", deck_ids)


def _ensure_presets(conn: sqlite3.Connection) -> None:
    """Seed the two built-in presets if they don't exist yet."""
    existing = {r["name"] for r in conn.execute("SELECT name FROM deck_presets").fetchall()}

    if "Default" not in existing:
        conn.execute(
            """INSERT INTO deck_presets (name, is_default) VALUES ('Default', 0)"""
        )

    if "Anki Default" not in existing:
        conn.execute(
            """INSERT INTO deck_presets
               (name, new_per_day, reviews_per_day,
                learning_steps, graduating_interval, easy_interval,
                relearning_steps, minimum_interval, insertion_order,
                bury_siblings, randomize_story_order, leech_threshold, leech_action, is_default)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            ("Anki Default", 9999, 9999, "11m 10m", 4, 9, "10", 1, "sequential", 1, 0, 8, "suspend"),
        )

    # Guarantee exactly one default
    if not conn.execute("SELECT id FROM deck_presets WHERE is_default = 1").fetchone():
        conn.execute("UPDATE deck_presets SET is_default = 1 WHERE name = 'Anki Default'")


def _ensure_default_preset(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM deck_presets WHERE is_default = 1 LIMIT 1").fetchone()
    if row:
        return row["id"]
    _ensure_presets(conn)
    return conn.execute("SELECT id FROM deck_presets WHERE is_default = 1 LIMIT 1").fetchone()["id"]


def _ensure_lang_preset(conn: sqlite3.Connection, lang: str) -> int:
    """Per-language scheduling preset (issue #806): every non-Chinese language
    tree gets its own preset — named after its deck root ('Français',
    'Español') — cloned from the current default preset the first time a deck
    is created for that language, so Daniel can retune fr/es scheduling
    without touching preset id=2 ("Anki Default"), which every Chinese deck is
    bound to. See CLAUDE.md's #629 postmortem: editing the wrong preset once
    already wasted three weeks of tuning, so zh's preset assignment must never
    be reachable through this path — callers only call this for lang != 'zh'.

    Looked up / created by name; reused on every later deck under that tree.
    """
    preset_name = deck_root(lang)
    row = conn.execute("SELECT id FROM deck_presets WHERE name = ?", (preset_name,)).fetchone()
    if row:
        return row["id"]
    default_id = _ensure_default_preset(conn)
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(deck_presets)").fetchall()
            if r["name"] not in ("id", "name", "is_default")]
    col_list = ", ".join(cols)
    conn.execute(
        f"INSERT INTO deck_presets (name, is_default, {col_list}) "
        f"SELECT ?, 0, {col_list} FROM deck_presets WHERE id = ?",
        (preset_name, default_id),
    )
    conn.commit()
    return conn.execute("SELECT id FROM deck_presets WHERE name = ?", (preset_name,)).fetchone()["id"]


def _ensure_deck(conn: sqlite3.Connection, name: str,
                 parent_id: int | None, preset_id: int,
                 category: str | None = None) -> int:
    row = conn.execute("SELECT id FROM decks WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO decks (name, parent_id, preset_id, category) VALUES (?, ?, ?, ?)",
        (name, parent_id, preset_id, category),
    )
    return cur.lastrowid
