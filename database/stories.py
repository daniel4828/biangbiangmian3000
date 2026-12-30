import json
import logging
from datetime import date, datetime, timedelta
from .core import get_db


# ---------------------------------------------------------------------------
# Stories & sentences
# ---------------------------------------------------------------------------

def get_active_story(date_str: str, category: str, deck_id: int, lang: str | None = None) -> dict | None:
    """Latest story for (date, category, deck_id) or None.

    When `lang` is given, only stories matching that lang are considered (a NULL
    lang column — a legacy row from before issue #436 — counts as 'zh'). This
    stops zh/fr stories on the same aggregate deck from shadowing each other.
    """
    conn = get_db()
    lang_clause = ""
    params = [date_str, category, deck_id]
    if lang is not None:
        lang_clause = " AND (lang = ? OR (lang IS NULL AND ? = 'zh'))"
        params += [lang, lang]
    row = conn.execute(
        f"""SELECT * FROM stories
           WHERE date = ? AND category = ? AND deck_id = ?{lang_clause}
           ORDER BY generated_at DESC LIMIT 1""",
        params,
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def has_story_history(deck_id: int, category: str) -> bool:
    """Return True if any story exists for this deck+category."""
    conn = get_db()
    row = conn.execute(
        "SELECT 1 FROM stories WHERE deck_id = ? AND category = ? LIMIT 1",
        (deck_id, category),
    ).fetchone()
    conn.close()
    return row is not None


def get_latest_story(deck_id: int, category: str, lang: str | None = None) -> dict | None:
    """Most recent story for (deck_id, category), regardless of date.

    See get_active_story() for the lang-matching rule (NULL lang == 'zh').
    """
    conn = get_db()
    lang_clause = ""
    params = [deck_id, category]
    if lang is not None:
        lang_clause = " AND (lang = ? OR (lang IS NULL AND ? = 'zh'))"
        params += [lang, lang]
    row = conn.execute(
        f"""SELECT * FROM stories WHERE deck_id = ? AND category = ?{lang_clause}
           ORDER BY generated_at DESC LIMIT 1""",
        params,
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def create_story(date_str: str, category: str, deck_id: int,
                 sentences: list[dict], prompt_text: str | None = None,
                 topic: str | None = None, gen_params: dict | None = None,
                 lang: str | None = None) -> int:
    """Always inserts a new story row. Returns story_id.

    Each sentence dict must have: position, sentence_zh, word_ids (list of entry IDs).
    Optional: sentence_en, sentence_de, sentence_fr.
    gen_params: the generation settings (mode/model/grammar/…) stored as JSON so the
    "Again" regeneration can reproduce the deck's style instead of a plain story.
    lang: target language of this story (issue #436); None is stored as-is (legacy
    behavior — callers that know the lang should always pass it).
    """
    conn = get_db()
    gen_params_json = json.dumps(gen_params, ensure_ascii=False) if gen_params else None
    cur = conn.execute(
        "INSERT INTO stories (date, category, deck_id, prompt_text, topic, gen_params, lang) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (date_str, category, deck_id, prompt_text, topic, gen_params_json, lang),
    )
    story_id = cur.lastrowid
    for s in sentences:
        tokens_json = json.dumps(s["tokens"], ensure_ascii=False) if s.get("tokens") else None
        sent_cur = conn.execute(
            """INSERT INTO story_sentences
               (story_id, position, sentence_zh, sentence_en, sentence_de, sentence_fr, tokens, concept_en, concept_zh, reasoning_zh, source_url, context_de, source_title, source_name, verb_slot, grammar_hint, lang, tense_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (story_id, s["position"], s["sentence_zh"],
             s.get("sentence_en", ""), s.get("sentence_de"), s.get("sentence_fr"), tokens_json,
             s.get("concept_en"), s.get("concept_zh"), s.get("reasoning_zh"), s.get("source_url"),
             s.get("context_de"), s.get("source_title"), s.get("source_name"),
             s.get("verb_slot"), s.get("grammar_hint"), s.get("lang"),
             s.get("tense_reason")),
        )
        sentence_id = sent_cur.lastrowid
        for word_id in s.get("word_ids", []):
            conn.execute(
                "INSERT INTO story_sentence_words (sentence_id, word_id) VALUES (?, ?)",
                (sentence_id, word_id),
            )
    conn.commit()
    conn.close()
    return story_id


def verb_slot_usage(lang: str) -> dict[str, tuple[int, str | None]]:
    """How often each verb slot has been drilled in `lang` stories (#1295).

    {"ind_pret:3s": (count, last_generated_at)} over every story sentence with a
    verb_slot — the whole history is the rotation's memory, no extra table."""
    conn = get_db()
    rows = conn.execute(
        """SELECT ss.verb_slot AS slot, COUNT(*) AS n, MAX(s.generated_at) AS last
           FROM story_sentences ss JOIN stories s ON s.id = ss.story_id
           WHERE ss.verb_slot IS NOT NULL AND COALESCE(ss.lang, s.lang) = ?
           GROUP BY ss.verb_slot""",
        (lang,),
    ).fetchall()
    conn.close()
    return {r["slot"]: (r["n"], r["last"]) for r in rows}


def verb_slot_usage_by_word(word_ids: list[int]) -> dict[int, dict[str, tuple[int, str | None]]]:
    """Per-word slot history: {word_id: {"ind_pret:3s": (count, last_generated_at)}}.

    Counts main sentences (story_sentence_words) and the legacy Folgesätze rows
    of the removed feature (#1536; story_sentences.followup_word_id, which have
    no story_sentence_words rows) that carry a verb_slot — they are real
    practice history. Words without history are absent. The story history
    is the only memory, nothing is stored (Zeit des Tages rotation, #1440)."""
    ids = sorted({int(w) for w in word_ids or []})
    if not ids:
        return {}
    out: dict[int, dict[str, tuple[int, str | None]]] = {}
    conn = get_db()
    try:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"""SELECT sw.word_id AS wid, ss.verb_slot AS slot, COUNT(*) AS n,
                           MAX(s.generated_at) AS last
                    FROM story_sentence_words sw
                    JOIN story_sentences ss ON ss.id = sw.sentence_id
                    JOIN stories s ON s.id = ss.story_id
                    WHERE sw.word_id IN ({marks}) AND ss.verb_slot IS NOT NULL
                    GROUP BY sw.word_id, ss.verb_slot""",
                chunk,
            ).fetchall()
            rows += conn.execute(
                f"""SELECT ss.followup_word_id AS wid, ss.verb_slot AS slot, COUNT(*) AS n,
                           MAX(s.generated_at) AS last
                    FROM story_sentences ss
                    JOIN stories s ON s.id = ss.story_id
                    WHERE ss.followup_word_id IN ({marks}) AND ss.verb_slot IS NOT NULL
                    GROUP BY ss.followup_word_id, ss.verb_slot""",
                chunk,
            ).fetchall()
            for r in rows:
                slots = out.setdefault(r["wid"], {})
                n, last = slots.get(r["slot"], (0, None))
                new_last = max([x for x in (last, r["last"]) if x is not None], default=None)
                slots[r["slot"]] = (n + r["n"], new_last)
    finally:
        conn.close()
    return out


def _attach_conj_pattern(d: dict, lang: str | None) -> None:
    """Verb-slot sentences (es, fr): attach the conjugation pattern the slot
    follows (#1395) as conj_pattern / conj_pattern_label / conj_rating (whether
    the UI should ask for a conjugation rating). Never raises."""
    try:
        slot = d.get("verb_slot")
        import verb_grammar
        if not slot or not verb_grammar.has(lang):
            return
        import conj_patterns
        for w in d.get("words") or []:
            pat = conj_patterns.slot_pattern(w["word_zh"], slot, lang)
            if pat:
                d["conj_pattern"] = pat["key"]
                d["conj_pattern_label"] = pat["label"]
                d["conj_rating"] = bool(conj_patterns.settings(lang)["enabled"])
                return
    except Exception as e:
        logging.getLogger(__name__).warning("conj pattern for sentence %s failed — %s",
                                            d.get("id"), e)


def _drop_echoed_translation(d: dict, lang: str | None) -> None:
    """Old rows can hold the original sentence as its "German translation";
    read those as untranslated."""
    if not d.get("sentence_de"):
        return
    import languages
    import translator
    # None, "multi" and unknown codes fall back to zh.
    source = languages.get_lang_config(lang)["translator_source"]
    if translator.looks_untranslated(d["sentence_zh"], d["sentence_de"], source, "de"):
        d["sentence_de"] = ""


def set_sentence_translation(sentence_id: int, sentence_de: str) -> None:
    """Store the German translation of one story sentence."""
    conn = get_db()
    conn.execute("UPDATE story_sentences SET sentence_de = ? WHERE id = ?",
                 (sentence_de, sentence_id))
    conn.commit()
    conn.close()


def get_story_sentence(sentence_id: int) -> dict | None:
    """One story sentence (hydrated like get_story_sentences entries) with the
    effective language in `lang` (own lang, else the story's); None if missing."""
    conn = get_db()
    row = conn.execute(
        """SELECT ss.*, s.lang AS story_lang FROM story_sentences ss
           JOIN stories s ON s.id = ss.story_id WHERE ss.id = ?""",
        (sentence_id,),
    ).fetchone()
    if row is None:
        conn.close()
        return None
    d = _hydrate_sentence(conn, row)
    conn.close()
    d["lang"] = d.get("lang") or d.get("story_lang")
    return d


def _hydrate_sentence(conn, sent_row) -> dict:
    """Attach word_ids / words / tokens to a raw story_sentences row.

    Produces the same shape as get_story_sentences() entries, so the result
    carries German/French translations and tokens too.
    """
    word_rows = conn.execute(
        """SELECT e.id AS word_id, e.word_zh, e.definition
           FROM story_sentence_words sw
           JOIN entries e ON e.id = sw.word_id
           WHERE sw.sentence_id = ?
           ORDER BY sw.id""",
        (sent_row["id"],),
    ).fetchall()

    wlist = [{"word_id": w["word_id"], "word_zh": w["word_zh"], "definition": w["definition"]}
             for w in word_rows]
    d = dict(sent_row)
    d["word_ids"] = [w["word_id"] for w in wlist]
    d["words"] = wlist
    if wlist:
        d["word_zh"] = wlist[0]["word_zh"]
        d["definition"] = wlist[0]["definition"]
    raw_tokens = d.get("tokens")
    d["tokens"] = json.loads(raw_tokens) if raw_tokens else []
    lang = d.get("lang") or d.get("story_lang")
    if not lang and (d.get("verb_slot") or d.get("sentence_de")):
        story = conn.execute("SELECT lang FROM stories WHERE id = ?",
                             (d.get("story_id"),)).fetchone()
        lang = story["lang"] if story else None
    _drop_echoed_translation(d, lang)
    if d.get("verb_slot"):
        _attach_conj_pattern(d, lang)
    return d


# ---------------------------------------------------------------------------
# Starred sentences (#692) — sentences Daniel marked as good during review, kept
# as positive examples to learn from when tuning the generation prompts.
# ---------------------------------------------------------------------------

def _set_sentence_flag(sentence_id: int, column: str, ts_column: str, value: bool) -> dict | None:
    """Shared implementation for starring/unstarring and flagging/unflagging one
    sentence — both are the same shape of operation on a different boolean column.
    Returns the new state, or None if no such sentence.

    Works for regenerated "Again" sentences too — those are ordinary
    story_sentences rows under the AGAIN_CATEGORY sentinel (see store_again_sentence).
    """
    conn = get_db()
    ts = datetime.now().isoformat(timespec="seconds") if value else None
    cur = conn.execute(
        f"UPDATE story_sentences SET {column} = ?, {ts_column} = ? WHERE id = ?",
        (1 if value else 0, ts, sentence_id),
    )
    conn.commit()
    if cur.rowcount == 0:
        conn.close()
        return None
    conn.close()
    return {"id": sentence_id, column: 1 if value else 0, ts_column: ts}


def _get_sentences_by_flag(column: str, ts_column: str, lang: str | None, limit: int) -> list[dict]:
    """Shared implementation behind get_starred_sentences()/get_flagged_sentences():
    all sentences with `column` set, newest-flagged first, with the context needed
    to judge them.

    Each row carries its story's generation settings (mode / model / episode_id via
    gen_params) and deck name on top of the usual sentence shape — that context is the
    whole point: a starred/flagged sentence is only informative if you know which
    prompt made it.
    """
    conn = get_db()
    lang_clause = ""
    params: list = []
    if lang:
        # NULL lang = legacy row from before #436, treated as 'zh'.
        lang_clause = " AND (s.lang = ? OR (s.lang IS NULL AND ? = 'zh'))"
        params = [lang, lang]
    rows = conn.execute(
        # has_prompt, not the prompt itself (#697): a knowledge prompt embeds up to
        # 15000 chars of transcript, so inlining it would make this list response
        # tens of MB. The full text is fetched per sentence via get_story_prompt().
        f"""SELECT ss.*, s.lang AS story_lang, s.date AS story_date, s.category AS story_category,
                   s.gen_params, s.topic, d.name AS deck_name,
                   s.id AS story_id,
                   (s.prompt_text IS NOT NULL AND s.prompt_text != '') AS has_prompt
            FROM story_sentences ss
            JOIN stories s ON s.id = ss.story_id
            LEFT JOIN decks d ON d.id = s.deck_id
            WHERE ss.{column} = 1{lang_clause}
            ORDER BY ss.{ts_column} DESC, ss.id DESC
            LIMIT ?""",
        (*params, limit),
    ).fetchall()

    result = []
    for row in rows:
        d = _hydrate_sentence(conn, row)
        gp = d.pop("gen_params", None)
        try:
            params_dict = json.loads(gp) if gp else {}
        except (ValueError, TypeError):
            params_dict = {}
        d["mode"] = params_dict.get("mode") or "story"
        d["model"] = params_dict.get("model")
        d["episode_id"] = params_dict.get("episode_id")
        result.append(d)
    conn.close()
    return result


def set_sentence_starred(sentence_id: int, starred: bool) -> dict | None:
    """Star or unstar one story sentence. Returns the new state, or None if no such sentence."""
    return _set_sentence_flag(sentence_id, "starred", "starred_at", starred)


def get_starred_sentences(lang: str | None = None, limit: int = 500) -> list[dict]:
    """All starred sentences, newest star first — positive examples for prompt tuning (#692)."""
    return _get_sentences_by_flag("starred", "starred_at", lang, limit)


def set_sentence_flagged(sentence_id: int, flagged: bool) -> dict | None:
    """Flag or unflag one story sentence. Returns the new state, or None if no such sentence.

    Mirror of set_sentence_starred() (#854): a flagged sentence is a bad example
    (grammar mistake, awkward phrasing) worth reading back when tuning prompts.
    Independent of starred — a sentence can be neither, either, or (in principle,
    though pointless) both.
    """
    return _set_sentence_flag(sentence_id, "flagged", "flagged_at", flagged)


def get_flagged_sentences(lang: str | None = None, limit: int = 500) -> list[dict]:
    """All flagged sentences, newest flag first — negative examples for prompt tuning (#854)."""
    return _get_sentences_by_flag("flagged", "flagged_at", lang, limit)


def get_story_prompt(story_id: int) -> dict | None:
    """The full prompt that generated one story, for reading back when tuning it (#697).

    `prompt` can legitimately be empty: legacy stories predate the column, and the
    offline snapshot deliberately clears it (scripts/offline_sync_server.py). Callers
    must say so rather than showing a blank box — None here means no such story.
    """
    conn = get_db()
    row = conn.execute(
        "SELECT id, prompt_text, date, category, gen_params FROM stories WHERE id = ?",
        (story_id,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    try:
        gp = json.loads(row["gen_params"]) if row["gen_params"] else {}
    except (ValueError, TypeError):
        gp = {}
    return {
        "story_id": row["id"],
        "prompt": row["prompt_text"] or "",
        "date": row["date"],
        "category": row["category"],
        "mode": gp.get("mode") or "story",
        "model": gp.get("model"),
    }


def get_latest_sentence_for_word(word_id: int) -> dict | None:
    """Return the most recent sentence (across all stories) that contains word_id.

    Used as a fallback in mixed/"All" review when a cross-day card's word is not in
    the currently loaded story. The returned dict matches get_story_sentences() shape
    (word_ids, words, tokens), so it carries German/French translations too.
    """
    conn = get_db()
    sent_row = conn.execute(
        """SELECT ss.*, s.date AS story_date, s.lang AS story_lang FROM story_sentences ss
           JOIN story_sentence_words sw ON sw.sentence_id = ss.id
           JOIN stories s ON s.id = ss.story_id
           WHERE sw.word_id = ? AND ss.followup_word_id IS NULL
           ORDER BY s.generated_at DESC, ss.id DESC
           LIMIT 1""",
        (word_id,),
    ).fetchone()
    if sent_row is None:
        conn.close()
        return None
    d = _hydrate_sentence(conn, sent_row)
    d["story_date"] = sent_row["story_date"]
    conn.close()
    return d


def get_latest_sentences_for_words(word_ids) -> dict[int, dict]:
    """get_latest_sentence_for_word() for many words at once: {word_id: sentence}.

    One connection and one ranking query instead of one connection + query per
    word; each sentence is hydrated once even when it covers several words.
    Words without a sentence are absent. Same pick as the single version:
    newest story first, then the highest sentence id.
    """
    ids = sorted({int(w) for w in word_ids if w is not None})
    if not ids:
        return {}
    conn = get_db()
    try:
        rows = conn.execute(
            """SELECT * FROM (
                   SELECT ss.*, s.date AS story_date, s.lang AS story_lang,
                          sw.word_id AS _for_word,
                          ROW_NUMBER() OVER (PARTITION BY sw.word_id
                                             ORDER BY s.generated_at DESC, ss.id DESC) AS _rank
                   FROM story_sentence_words sw
                   JOIN story_sentences ss ON ss.id = sw.sentence_id
                   JOIN stories s ON s.id = ss.story_id
                   WHERE sw.word_id IN (SELECT value FROM json_each(?))
                     AND ss.followup_word_id IS NULL)
               WHERE _rank = 1""",
            (json.dumps(ids),)).fetchall()
        hydrated: dict[int, dict] = {}
        result: dict[int, dict] = {}
        for r in rows:
            sid = r["id"]
            if sid not in hydrated:
                d = {k: r[k] for k in r.keys() if k not in ("_for_word", "_rank")}
                h = _hydrate_sentence(conn, d)
                h["story_date"] = r["story_date"]
                hydrated[sid] = h
            # Each word gets its own copy: callers change the dict (lang, position).
            result[r["_for_word"]] = dict(hydrated[sid])
        return result
    finally:
        conn.close()


def count_words_with_sentence_on(word_ids, date_str: str) -> int:
    """How many distinct words of word_ids have a sentence in a story dated date_str (#1817)."""
    ids = sorted({int(w) for w in word_ids if w is not None})
    if not ids:
        return 0
    conn = get_db()
    try:
        row = conn.execute(
            """SELECT COUNT(DISTINCT sw.word_id)
               FROM story_sentence_words sw
               JOIN story_sentences ss ON ss.id = sw.sentence_id
               JOIN stories s ON s.id = ss.story_id
               WHERE sw.word_id IN (SELECT value FROM json_each(?))
                 AND ss.followup_word_id IS NULL
                 AND s.date = ?""",
            (json.dumps(ids), date_str)).fetchone()
        return int(row[0])
    finally:
        conn.close()


def get_today_story_gen_params(date_str: str, lang: str | None) -> dict | None:
    """gen_params of the newest real (non-'again') story of `date_str` in `lang`.

    For cards whose word is not in any of today's stories (#1655): the fresh
    sentence generated for them should still follow today's topic/mode."""
    conn = get_db()
    lang_clause = ""
    params = [date_str, AGAIN_CATEGORY]
    if lang:
        lang_clause = " AND (lang = ? OR (lang IS NULL AND ? = 'zh'))"
        params += [lang, lang]
    row = conn.execute(
        f"""SELECT gen_params FROM stories
           WHERE date = ? AND category != ?{lang_clause}
           ORDER BY generated_at DESC LIMIT 1""", params).fetchone()
    conn.close()
    if not row or not row["gen_params"]:
        return None
    try:
        return json.loads(row["gen_params"])
    except (ValueError, TypeError):
        return None


# Sentinel category for single-sentence regenerations triggered by an "Again" rating.
# Stored as a story so it reuses story_sentences/translations/tokens, but kept under
# this category so get_active_story()/has_story_history() (which filter by the real
# category) never pick it up — it only surfaces via get_again_sentence_for_word().
AGAIN_CATEGORY = "again"


def store_again_sentence(deck_id: int, word_id: int, sentence: dict,
                         date_str: str) -> int:
    """Store one freshly-regenerated sentence for a word that was rated Again.

    `sentence` is a dict from ai.generate_story() (sentence_zh, sentence_en,
    sentence_de, tokens, …). Returns the new story id.
    """
    s = dict(sentence)
    s["position"] = 0
    s["word_ids"] = [word_id]
    return create_story(date_str, AGAIN_CATEGORY, deck_id, [s])


def get_again_sentence_for_word(word_id: int, date_str: str) -> dict | None:
    """Return the latest Again-regenerated sentence for this word on `date_str`, or None.

    Same shape as get_latest_sentence_for_word(). Scoped to one day so a fresh
    sentence is only reused within the day it was generated.
    """
    conn = get_db()
    sent_row = conn.execute(
        """SELECT ss.* FROM story_sentences ss
           JOIN story_sentence_words sw ON sw.sentence_id = ss.id
           JOIN stories s ON s.id = ss.story_id
           WHERE sw.word_id = ? AND s.date = ? AND s.category = ?
           ORDER BY s.generated_at DESC, ss.id DESC
           LIMIT 1""",
        (word_id, date_str, AGAIN_CATEGORY),
    ).fetchone()
    if sent_row is None:
        conn.close()
        return None
    d = _hydrate_sentence(conn, sent_row)
    conn.close()
    return d


def get_story_gen_params_for_word(word_id: int, date_str: str) -> dict | None:
    """Return the generation settings (gen_params) of the most recent real story
    today that contains this word, or None. Excludes the 'again' sentinel stories.

    Used by the Again regeneration to reproduce the deck story's style. Works for
    both per-category and unified stories because it matches by word, not deck.
    """
    conn = get_db()
    row = conn.execute(
        """SELECT s.gen_params FROM stories s
           JOIN story_sentences ss ON ss.story_id = s.id
           JOIN story_sentence_words sw ON sw.sentence_id = ss.id
           WHERE sw.word_id = ? AND s.date = ? AND s.category != ?
           ORDER BY s.generated_at DESC
           LIMIT 1""",
        (word_id, date_str, AGAIN_CATEGORY),
    ).fetchone()
    conn.close()
    if not row or not row["gen_params"]:
        return None
    try:
        return json.loads(row["gen_params"])
    except (ValueError, TypeError):
        return None


def get_story_sentences(story_id: int) -> list[dict]:
    """Return all sentences for a story, each with word_ids and words list.

    Rows with followup_word_id set are legacy Folgesätze of the removed feature
    (#1401, removed #1536). They stay in old databases but must never become a
    card's sentence, so they are always filtered out here."""
    conn = get_db()
    sent_rows = conn.execute(
        "SELECT * FROM story_sentences WHERE story_id = ? AND followup_word_id IS NULL ORDER BY position",
        (story_id,),
    ).fetchall()

    word_rows = conn.execute(
        """SELECT sw.sentence_id, e.id AS word_id, e.word_zh, e.definition
           FROM story_sentence_words sw
           JOIN story_sentences ss ON ss.id = sw.sentence_id
           JOIN entries e ON e.id = sw.word_id
           WHERE ss.story_id = ?
           ORDER BY sw.sentence_id, sw.id""",
        (story_id,),
    ).fetchall()
    story_row = conn.execute("SELECT lang FROM stories WHERE id = ?", (story_id,)).fetchone()
    story_lang = story_row["lang"] if story_row else None
    conn.close()

    words_by_sentence: dict[int, list] = {}
    for w in word_rows:
        words_by_sentence.setdefault(w["sentence_id"], []).append({
            "word_id": w["word_id"],
            "word_zh": w["word_zh"],
            "definition": w["definition"],
        })

    result = []
    for s in sent_rows:
        d = dict(s)
        wlist = words_by_sentence.get(s["id"], [])
        d["word_ids"] = [w["word_id"] for w in wlist]
        d["words"] = wlist
        # Legacy compat: expose word_zh / definition of first word for callers that still use them
        if wlist:
            d["word_zh"] = wlist[0]["word_zh"]
            d["definition"] = wlist[0]["definition"]
        raw_tokens = d.get("tokens")
        d["tokens"] = json.loads(raw_tokens) if raw_tokens else []
        _drop_echoed_translation(d, d.get("lang") or story_lang)
        if d.get("verb_slot"):
            _attach_conj_pattern(d, d.get("lang") or story_lang)
        result.append(d)
    return result


def get_story_position_map(deck_id: int, category: str, date_str: str,
                            lang: str | None = None) -> dict[int, int]:
    """Map word_id → story_sentences.position for today's active News-flow-style
    story (contextsummary/paste, plus historical briefing/news — issue #454),
    used to order the review queue to
    match the summary's reading order. Returns {} when there is no active story
    or its gen_params.mode isn't one of those (e.g. plain story/kahneman
    modes, which don't have a meaningful "reading order" for review purposes).
    """
    story = get_active_story(date_str, category, deck_id, lang)
    if not story:
        return {}
    gen_params = story.get("gen_params")
    if not gen_params:
        return {}
    try:
        mode = json.loads(gen_params).get("mode")
    except (ValueError, TypeError):
        return {}
    if mode not in ("contextsummary", "briefing", "news", "paste"):
        return {}

    conn = get_db()
    rows = conn.execute(
        """SELECT sw.word_id, ss.position
           FROM story_sentence_words sw
           JOIN story_sentences ss ON ss.id = sw.sentence_id
           WHERE ss.story_id = ?""",
        (story["id"],),
    ).fetchall()
    conn.close()
    return {r["word_id"]: r["position"] for r in rows}


def get_recent_story_keys(before_date: str, max_lookback_days: int = 14) -> list[dict]:
    """Morning pregen (issue #458): find the most recent day before `before_date`
    (looking back up to `max_lookback_days`) that had "real" stories, and return
    the one active (deck_id, category, lang) key per story that day, each with its
    parsed gen_params — so today's pregen can reproduce yesterday's actual usage
    instead of blindly generating for every leaf deck.

    "Real" story = gen_params is non-empty AND it has >= 2 sentences — this
    excludes the single-sentence "again" regeneration rows (see AGAIN_CATEGORY)
    without needing to special-case that category by name.

    Stories whose gen_params has origin == "pregen" are skipped everywhere —
    both when picking the target day and when collecting its keys. Otherwise
    pregen's own output becomes the next day's input and one accidental batch
    (or one accidental mode) self-perpetuates forever (issue #468). Only
    user-initiated generations are reproduced.

    Returns [] if no matching day is found in the lookback window.
    """
    before = date.fromisoformat(before_date)
    earliest = before - timedelta(days=max_lookback_days)

    conn = get_db()
    rows = conn.execute(
        """SELECT * FROM stories s
           WHERE s.date < ? AND s.date >= ? AND s.gen_params IS NOT NULL
             AND (SELECT COUNT(*) FROM story_sentences ss WHERE ss.story_id = s.id) >= 2
           ORDER BY s.date DESC, s.generated_at DESC""",
        (before_date, earliest.isoformat()),
    ).fetchall()
    conn.close()

    target_date = None
    seen: set[tuple] = set()
    result: list[dict] = []
    for row in rows:
        try:
            gen_params = json.loads(row["gen_params"])
        except (ValueError, TypeError):
            continue
        if gen_params.get("origin") == "pregen":
            continue
        # Legacy rows (pre-#469) have no "origin" key at all. The morning pregen
        # cron runs at 06:0x Beijing = 22:0x UTC the previous day, so a story
        # generated (UTC) before its own anki date can only be pregen output —
        # user generations happen during the day with both on the same date.
        # Without this, the untagged 07-08/07-09 leaf-deck batches keep getting
        # reproduced until they age out of the lookback window (issue #471).
        if "origin" not in gen_params and (row["generated_at"] or "")[:10] < row["date"]:
            continue
        if target_date is None:
            target_date = row["date"]  # most recent day with a user-initiated story
        elif row["date"] != target_date:
            break  # rows are date DESC — we're past the target day
        key = (row["deck_id"], row["category"], row["lang"])
        if key in seen:
            continue  # keep only the latest generated_at per key (rows are DESC-ordered)
        seen.add(key)
        result.append({
            "deck_id": row["deck_id"],
            "category": row["category"],
            "lang": row["lang"],
            "gen_params": gen_params,
        })
    return result


def get_pregen_config() -> list[dict]:
    """All morning-pregen config rows (issue #473). Each row fixes the story
    mode the 06:00 pregen uses for one (deck, category, lang) — independent of
    whatever was regenerated during the day."""
    conn = get_db()
    rows = conn.execute(
        "SELECT deck_id, category, lang, mode, max_hsk FROM pregen_config "
        "ORDER BY deck_id, category"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_app_setting(key: str, default: str | None = None) -> str | None:
    """Read one generic app_settings value (issue #528), or `default` if the
    key isn't present."""
    conn = get_db()
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (key,)
    ).fetchone()
    conn.close()
    return row["value"] if row else default


def get_legacy_notify_email() -> str:
    """Fallback recipient for the review reminder (mailer.py) when
    NOTIFY_EMAIL_TO is not set: app_settings key 'notify_email_to'. The old
    podcast_config.email_to value is copied there by the one-time cleanup
    script (#1752) before that table is dropped. '' when not set."""
    return (get_app_setting("notify_email_to", "") or "").strip()


def set_app_setting(key: str, value: str) -> None:
    """Insert or update one generic app_settings value (issue #528)."""
    conn = get_db()
    conn.execute(
        "INSERT INTO app_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value))
    conn.commit()
    conn.close()


DEFAULT_DISABLED_LANGS = ["fr"]


def get_disabled_langs() -> list[str]:
    """Languages switched off in Settings (#1252). Missing key -> defaults
    (French is off until enabled). zh can never be disabled."""
    raw = get_app_setting("disabled_langs")
    if raw is None:
        langs = list(DEFAULT_DISABLED_LANGS)
    else:
        try:
            langs = json.loads(raw)
            if not isinstance(langs, list):
                raise ValueError("not a list")
        except ValueError:
            logging.getLogger(__name__).warning(
                "app_settings.disabled_langs is not a JSON list (%r); "
                "using defaults", raw)
            langs = list(DEFAULT_DISABLED_LANGS)
    return [l for l in langs if l != "zh"]


def set_lang_enabled(lang: str, enabled: bool) -> list[str]:
    """Enable/disable one language (#1252); returns the new disabled list."""
    if lang == "zh" and not enabled:
        raise ValueError("zh cannot be disabled")
    disabled = set(get_disabled_langs())
    if enabled:
        disabled.discard(lang)
    else:
        disabled.add(lang)
    result = sorted(disabled)
    set_app_setting("disabled_langs", json.dumps(result))
    return result


def set_pregen_config(deck_id: int, entries: list[dict]) -> None:
    """Replace the pregen config rows for one deck. entries: [{category, mode,
    max_hsk, lang?}] — categories omitted from the list are removed (mode
    'off' in the UI simply isn't sent)."""
    conn = get_db()
    conn.execute("DELETE FROM pregen_config WHERE deck_id = ?", (deck_id,))
    for e in entries:
        conn.execute(
            """INSERT INTO pregen_config (deck_id, category, lang, mode, max_hsk)
               VALUES (?, ?, ?, ?, ?)""",
            (deck_id, e["category"], e.get("lang") or "zh",
             e["mode"], int(e.get("max_hsk") or 3)))
    conn.commit()
    conn.close()


def get_due_cards_unified(deck_id: int, lang: str | None = None) -> list[dict]:
    """Collect due cards from all 3 categories for a unified story, deduplicated by word_id.
    Order matches review priority (state → category → due) so story sentence positions
    align with the order cards will be presented during the review session.
    `lang` restricts aggregation to leaf decks of that language (language tabs)."""
    from .cards import get_due_cards_any_cat, get_preset_for_deck

    # The card set comes from the review queue's own selection (#1657). This
    # used to gather per category via get_due_cards_multi(), which walks the
    # leaf decks in a different order than the queue (depth-first stack =
    # newest deck first vs. the queue's id order = oldest first). With a daily
    # new-card cap the two then cut DIFFERENT new cards: production 2026-11-30
    # had 30 listening-new cards in the story and 30 in the queue, none shared,
    # so those cards fell back to old stories' sentences (#1655). One selection
    # function means the story covers exactly what the queue will serve —
    # including disabled categories (#871) and the new-card caps (#883, #1599).
    preset = get_preset_for_deck(deck_id)
    order_str = preset.get("category_order", "listening,reading,creating")
    cat_order = {c.strip(): i for i, c in enumerate(order_str.split(","))}

    # Dedup by word keeps the first category in listening → reading → creating
    # order, as before; the queue's own order is kept within a category.
    _cat_seq = {"listening": 0, "reading": 1, "creating": 2}
    queue_cards = sorted(get_due_cards_any_cat(deck_id, lang=lang),
                         key=lambda c: _cat_seq.get(c.get("category"), 9))
    seen: set[int] = set()
    result: list[dict] = []
    for c in queue_cards:
        if c.get("note_type") == "sentence":
            continue
        if c["word_id"] not in seen:
            seen.add(c["word_id"])
            result.append(c)

    # Custom queue mix (#1694): the queue already carries the mix it was built
    # with (taken from the first leaf's preset); reuse that spec so the story
    # order matches the session order.
    if result and all(c.get("_mix_ordered") for c in result):
        from .cards import apply_queue_mix
        spec = next(c["_mix_spec"] for c in result if c.get("_mix_ordered"))
        groups: dict[str, list] = {"learning": [], "review": [], "new": []}
        for c in result:
            groups[c["_mix_group"]].append(c)
        for g in groups.values():
            g.sort(key=lambda c: (cat_order.get(c["category"], 99), c["due"]))
        return apply_queue_mix(groups, spec)

    # Match review order: state priority → category order → due time
    result.sort(key=lambda c: (
        0 if c["state"] in ("learning", "relearn") else
        1 if c["state"] == "review" else 2,
        cat_order.get(c["category"], 99),
        c["due"],
    ))

    # Apply new_review_order so new cards are interleaved (or placed first/last)
    # to match the order the review session will present them.
    from .cards import _interleave_cards
    nr_o = preset.get("new_review_order_override") or preset.get("new_review_order", "mixed")
    lr_cards  = [c for c in result if c["state"] != "new"]
    new_cards = [c for c in result if c["state"] == "new"]
    if new_cards and lr_cards:
        if nr_o == "new_first":
            result = new_cards + lr_cards
        elif nr_o == "reviews_first":
            result = lr_cards + new_cards
        else:  # mixed
            result = _interleave_cards(lr_cards, new_cards)

    return result


def list_stories(lang: str | None = None, limit: int = 300) -> list[dict]:
    """Every story ever generated, newest first — the archive view (#1023).

    The 'again' sentinel category is excluded: those rows are single-sentence
    regenerations, not stories anyone reads back. A NULL lang column is a legacy
    row and counts as 'zh', same rule as get_active_story().
    """
    conn = get_db()
    where = "s.category != 'again'"
    params: list = []
    if lang is not None:
        if lang == "zh":
            where += " AND (s.lang IS NULL OR s.lang = 'zh')"
        else:
            where += " AND s.lang = ?"
            params.append(lang)
    rows = conn.execute(
        f"""SELECT s.id, s.date, s.category, s.deck_id, s.generated_at, s.topic,
                   s.gen_params, s.lang,
                   d.name AS deck_name,
                   (s.prompt_text IS NOT NULL AND s.prompt_text != '') AS has_prompt,
                   (SELECT COUNT(*) FROM story_sentences ss
                     WHERE ss.story_id = s.id AND ss.followup_word_id IS NULL) AS sentence_count
            FROM stories s
            LEFT JOIN decks d ON d.id = s.deck_id
            WHERE {where}
            ORDER BY s.generated_at DESC
            LIMIT ?""",
        params + [limit],
    ).fetchall()
    conn.close()

    out = []
    for r in rows:
        try:
            gp = json.loads(r["gen_params"]) if r["gen_params"] else {}
        except (ValueError, TypeError):
            gp = {}
        out.append({
            "id": r["id"],
            "date": r["date"],
            "category": r["category"],
            "deck_id": r["deck_id"],
            "deck_name": r["deck_name"],
            "generated_at": r["generated_at"],
            "topic": r["topic"],
            "mode": gp.get("mode") or "story",
            "model": gp.get("model"),
            "lang": r["lang"] or "zh",
            "has_prompt": bool(r["has_prompt"]),
            "sentence_count": r["sentence_count"],
        })
    return out


def get_story_detail(story_id: int) -> dict | None:
    """One story's metadata + all its sentences (#1023). None when it doesn't exist."""
    conn = get_db()
    row = conn.execute(
        """SELECT s.*, d.name AS deck_name FROM stories s
           LEFT JOIN decks d ON d.id = s.deck_id WHERE s.id = ?""",
        (story_id,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    try:
        gp = json.loads(row["gen_params"]) if row["gen_params"] else {}
    except (ValueError, TypeError):
        gp = {}
    return {
        "id": row["id"],
        "date": row["date"],
        "category": row["category"],
        "deck_id": row["deck_id"],
        "deck_name": row["deck_name"],
        "generated_at": row["generated_at"],
        "topic": row["topic"],
        "mode": gp.get("mode") or "story",
        "model": gp.get("model"),
        "lang": row["lang"] or "zh",
        "has_prompt": bool(row["prompt_text"]),
        "sentences": get_story_sentences(story_id),
    }
