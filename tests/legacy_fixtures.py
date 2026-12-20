"""Synthetic legacy single-user database for the fictional experienced learner "Alice".

Built with the REAL schema (database.init_db() with database.core.DB_PATH pointed
at the given temp file) and real database functions where practical; rows whose
exact values matter (cards, review log) are inserted directly so every state and
FSRS field is controlled. Deterministic: fixed seed, fixed anchor date.
Never touches data/srs.db: the builder switches to the target's directory while
it runs (init_db creates a relative "data" directory in the working directory).
"""
import contextlib
import os
import random
import sqlite3
from datetime import date, datetime, timedelta

ANCHOR = date(2026, 6, 1)   # fixed "today" of the history; not the real today

LANGS = {"zh": 40, "es": 25, "fr": 25}
CATEGORIES = ("listening", "reading", "creating")


@contextlib.contextmanager
def _isolated(path):
    import account_context
    from database import core
    old_path, old_cwd = core.DB_PATH, os.getcwd()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    core.DB_PATH = path
    os.chdir(os.path.dirname(path))
    try:
        with account_context.use(None):
            yield core
    finally:
        os.chdir(old_cwd)
        core.DB_PATH = old_path


def _card_row(rng, state_kind, n):
    """(columns dict) for one card of the given kind."""
    day = timedelta(days=1)
    row = dict(state="new", due=ANCHOR.isoformat(), step_index=0, interval=0, ease=2.5,
               repetitions=0, lapses=0, stability=None, difficulty=None, last_review=None,
               learning_again_count=0, is_leech=0, leeched_at=None, buried_until=None,
               pre_suspend_state=None, probation=0)
    if state_kind == "new":
        return row
    stab = round(rng.uniform(1.0, 120.0), 4)
    diff = round(rng.uniform(2.0, 9.5), 4)
    last = ANCHOR - rng.randint(1, 60) * day
    if state_kind == "learning":
        row.update(state="learning", step_index=rng.randint(0, 1),
                   due=datetime(2026, 6, 1, rng.randint(6, 22), rng.randint(0, 59)).isoformat(),
                   learning_again_count=rng.randint(0, 3), repetitions=rng.randint(0, 2),
                   stability=stab, difficulty=diff, last_review=last.isoformat())
    elif state_kind == "relearn":
        row.update(state="relearn", step_index=0, interval=rng.randint(1, 5), lapses=rng.randint(1, 3),
                   due=datetime(2026, 6, 1, rng.randint(6, 22), rng.randint(0, 59)).isoformat(),
                   repetitions=rng.randint(3, 12), stability=stab, difficulty=diff,
                   last_review=last.isoformat(), probation=rng.randint(0, 1))
    elif state_kind == "suspended":
        row.update(state="suspended", pre_suspend_state="review", interval=int(stab),
                   repetitions=rng.randint(2, 10), stability=stab, difficulty=diff,
                   last_review=last.isoformat(), due=(ANCHOR + rng.randint(1, 40) * day).isoformat())
    elif state_kind == "leech":
        row.update(state="suspended", pre_suspend_state="review", is_leech=1,
                   leeched_at=(ANCHOR - 3 * day).isoformat(), lapses=rng.randint(6, 12),
                   interval=2, repetitions=rng.randint(10, 25), stability=round(rng.uniform(0.5, 3), 4),
                   difficulty=round(rng.uniform(8, 10), 4), last_review=last.isoformat(),
                   due=(ANCHOR + 2 * day).isoformat())
    else:  # review / buried
        row.update(state="review", interval=int(stab), lapses=rng.randint(0, 2),
                   repetitions=rng.randint(2, 30), stability=stab, difficulty=diff,
                   last_review=last.isoformat(),
                   due=(ANCHOR + rng.randint(-5, 60) * day).isoformat())
        if state_kind == "buried":
            row["buried_until"] = (ANCHOR + day).isoformat()
    return row


def build_legacy_db(path, seed=20260101) -> dict:
    """Create Alice's legacy database at `path`; return a dict of facts about it."""
    path = os.path.abspath(str(path))
    rng = random.Random(seed)
    facts = {"path": path, "entries": 0, "cards": 0, "reviews": 0, "stories": 0}
    kinds = (["new"] * 20 + ["learning"] * 10 + ["review"] * 40 + ["relearn"] * 8
             + ["suspended"] * 6 + ["leech"] * 4 + ["buried"] * 6)

    with _isolated(path) as core:
        import database
        from languages import deck_root
        core.init_db()

        # Decks: one theme per language, three category leaf decks each.
        leaf = {}   # lang -> {category: deck_id}
        for lang in LANGS:
            parent = database.get_or_create_deck_path(f"{deck_root(lang)}::Daily", lang=lang)
            leaf[lang] = database.get_or_create_category_decks(parent, "Daily")

        conn = core.get_db()
        try:
            # A custom, non-default preset configuration like production preset 2.
            conn.execute(
                "UPDATE deck_presets SET desired_retention = 0.92, learning_steps = '1 10 60', "
                "new_per_day = 15, reviews_per_day = 300 WHERE is_default = 1")

            for lang, count in LANGS.items():
                for i in range(count):
                    word = {"zh": f"字词{i:02d}", "es": f"palabra{i:02d}", "fr": f"mot{i:02d}"}[lang]
                    cur = conn.execute(
                        "INSERT INTO entries (word_zh, lang, pinyin, definition, pos, hsk_level, "
                        "definition_zh, definition_de, notes, note_type, source, date_added) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (word, lang, f"pin{i}", f"meaning {word}", "n", rng.randint(1, 6),
                         f"释义{i}", f"Bedeutung {i}", f"note {i}",
                         "vocabulary" if i % 7 else "sentence", "kouyu",
                         (datetime(2026, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")))
                    word_id = cur.lastrowid
                    facts["entries"] += 1
                    for cat in CATEGORIES:
                        kind = rng.choice(kinds)
                        c = _card_row(rng, kind, i)
                        c.update(word_id=word_id, deck_id=leaf[lang][cat], category=cat)
                        cols = list(c)
                        cur = conn.execute(
                            f"INSERT INTO cards ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                            [c[k] for k in cols])
                        card_id = cur.lastrowid
                        facts["cards"] += 1
                        if kind == "new":
                            continue
                        # Review history for this card over several months.
                        t = datetime(2026, 1, 5) + timedelta(days=rng.randint(0, 20))
                        state = "learning"
                        for _ in range(rng.randint(2, 9)):
                            rating = rng.choices([1, 2, 3, 4], weights=[10, 15, 60, 15])[0]
                            conn.execute(
                                "INSERT INTO review_log (card_id, reviewed_at, rating, user_response, "
                                "duration_ms, state, last_interval) VALUES (?,?,?,?,?,?,?)",
                                (card_id, t.strftime("%Y-%m-%d %H:%M:%S"), rating,
                                 "answer" if cat == "creating" else None,
                                 rng.randint(1500, 20000), state, rng.randint(0, 40)))
                            facts["reviews"] += 1
                            t += timedelta(days=rng.randint(1, 20), minutes=rng.randint(0, 600))
                            state = "review"
            # Media references (archived feature, data stays): one file exists, one is gone.
            # init_db() no longer creates the table (#1752); an old production DB still has it.
            conn.execute(
                "CREATE TABLE IF NOT EXISTS audio_tracks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "owner_kind TEXT, owner_id INTEGER, lang TEXT, audio_path TEXT, "
                "cues_json TEXT, source TEXT)")
            for n, rel in enumerate(("audio/present.mp3", "audio/gone.mp3")):
                conn.execute(
                    "INSERT INTO audio_tracks (owner_kind, owner_id, lang, audio_path, cues_json, source) "
                    "VALUES ('episode', ?, 'zh', ?, '[]', 'tts')", (n + 1, rel))
            conn.commit()
            word_ids = {lang: [r[0] for r in conn.execute(
                "SELECT id FROM entries WHERE lang = ? ORDER BY id", (lang,))] for lang in LANGS}
        finally:
            conn.close()

        # Stories with sentences linked to entries (real function).
        for lang in LANGS:
            for s in range(2):
                ids = word_ids[lang][s * 3:s * 3 + 3]
                database.create_story(
                    (ANCHOR - timedelta(days=s)).isoformat(), "reading", leaf[lang]["reading"],
                    [{"position": p, "sentence_zh": f"句子 {lang}{s}{p}", "sentence_en": f"sentence {p}",
                      "word_ids": [wid]} for p, wid in enumerate(ids)],
                    topic=f"topic {s}", lang=lang)
                facts["stories"] += 1

        # Settings and known words.
        database.set_app_setting("day_cutoff_hour", "4")
        database.set_app_setting("alice_custom_setting", "kept")
        for w in ("你好", "谢谢", "再见"):
            database.add_known_word(w, "zh")
        database.add_known_word("hola", "es")

        files = os.path.join(os.path.dirname(path), "audio")
        os.makedirs(files, exist_ok=True)
        with open(os.path.join(files, "present.mp3"), "wb") as f:
            f.write(b"ID3fake")
        facts["media_present"] = "audio/present.mp3"
        facts["media_missing"] = "audio/gone.mp3"

    # Make the file's journal state boring and the data durable.
    raw = sqlite3.connect(path)
    try:
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        raw.close()
    return facts
