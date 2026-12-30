import json
import logging
import os
import re
import threading
import time
import uuid
from datetime import timedelta
from typing import Annotated, Literal

import account_context
import account_state
import ai
import database
import importer
import irregular_cards
import verb_grammar
import web_auth
from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from languages import DEFAULT_LANG, get_lang_config, is_valid_lang

from .utils import ai_disabled, queue_mgr

logger = logging.getLogger(__name__)
router = APIRouter()

# ---------------------------------------------------------------------------
# Background import jobs (issue #458) — the previous /api/import/upload ran
# the AI-heavy import synchronously, blocking the browser for 1-2 minutes.
# Now the request just kicks off a daemon thread and returns a job id; the
# frontend polls /api/import/progress/{job_id} for status.
# ---------------------------------------------------------------------------
_import_jobs = account_state.ScopedDict()  # per account (#1748, T40): foreign job id -> 404
_import_jobs_lock = threading.Lock()
_MAX_IMPORT_JOBS = 10


def _prune_import_jobs() -> None:
    """Keep at most _MAX_IMPORT_JOBS entries, oldest-first, never evicting a
    job that's still running."""
    with _import_jobs_lock:
        if len(_import_jobs) <= _MAX_IMPORT_JOBS:
            return
        for job_id in list(_import_jobs.keys()):
            if len(_import_jobs) <= _MAX_IMPORT_JOBS:
                break
            if _import_jobs[job_id]["status"] == "running":
                continue
            del _import_jobs[job_id]


@router.post("/api/import/preview")
async def preview_import(file: UploadFile):
    """Parse a YAML file and return a preview without writing to the DB."""
    content = (await file.read()).decode("utf-8")
    return importer.preview_yaml_content(content)


@router.post("/api/import/upload")
async def upload_import(
    file: UploadFile,
    deck_id: int | None = Form(None),
    deck_path: str | None = Form(None),
    deck_name: str | None = Form(None),
    resolutions: str | None = Form(None),    # JSON: {"word_zh": "keep"|"update"|"custom"}
    card_configs: str | None = Form(None),   # JSON: {word_zh: {include, deck_path, suspended, ai_fill}}
    custom_fields: str | None = Form(None),  # JSON: {word_zh: {pinyin, definition, traditional}}
):
    """Import a YAML file into a deck.

    Deck resolution order:
      1. deck_id   — existing deck id
      2. deck_path — Anki-style 'Parent::Child' path (creates hierarchy if needed)
      3. deck_name — creates a new top-level deck with this name
    """
    if deck_id is None and not deck_path and not deck_name:
        raise HTTPException(status_code=400, detail="Provide deck_id, deck_path, or deck_name")

    content = (await file.read()).decode("utf-8")

    if deck_id is None:
        if deck_path:
            try:
                deck_id = database.get_or_create_deck_path(deck_path)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        else:
            all_id = database.get_all_deck_id()
            preset_id = database.get_preset_for_deck(all_id)["id"]
            deck_id = database.insert_deck(deck_name, parent_id=all_id, preset_id=preset_id)

    if deck_id == database.get_all_deck_id():
        raise HTTPException(status_code=400, detail="Cannot import directly into 'All' — select a specific sub-deck")

    resolution_map: dict = {}
    if resolutions:
        try:
            resolution_map = json.loads(resolutions)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="resolutions must be valid JSON")

    card_configs_map: dict = {}
    if card_configs:
        try:
            card_configs_map = json.loads(card_configs)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="card_configs must be valid JSON")

    custom_fields_map: dict = {}
    if custom_fields:
        try:
            custom_fields_map = json.loads(custom_fields)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="custom_fields must be valid JSON")

    job_id = uuid.uuid4().hex[:8]
    with _import_jobs_lock:
        _import_jobs[job_id] = {
            "status": "running",
            "message": "Importing…",
            "started_at": time.time(),
        }
    _prune_import_jobs()

    def _run_import():
        try:
            result = importer.import_yaml_content(
                content, deck_id,
                resolutions=resolution_map,
                card_configs=card_configs_map,
                custom_fields=custom_fields_map,
            )
            with _import_jobs_lock:
                started_at = _import_jobs[job_id]["started_at"]
                _import_jobs[job_id] = {
                    "status": "done",
                    "message": "Import complete",
                    "summary": {"deck_id": deck_id, **result},
                    "started_at": started_at,
                }
        except Exception as e:
            logger.exception("Unhandled error during import (deck_id=%s): %s",
                             deck_id, type(e).__name__)
            with _import_jobs_lock:
                started_at = _import_jobs.get(job_id, {}).get("started_at", time.time())
                _import_jobs[job_id] = {
                    "status": "error",
                    "message": "Import failed",
                    "error": str(e),
                    "started_at": started_at,
                }

    account_context.spawn(_run_import)
    return {"job_id": job_id}


@router.get("/api/import/progress/{job_id}")
def import_progress(job_id: str):
    """Poll status for a background import job started by /api/import/upload."""
    job = _import_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id")
    return job


# Access class owner (T41): reads an arbitrary directory of the server's host
# (imports_dir comes from the client), so it is bound to the owner's setup.
@router.post("/api/import/directory", dependencies=[Depends(web_auth.require_owner)])
async def import_from_directory(
    deck_id: int | None = Form(None),
    deck_path: str | None = Form(None),
    deck_name: str | None = Form(None),
    imports_dir: str = Form("imports"),
):
    """Scan the imports/ directory recursively and import all YAML files.

    Deck resolution order:
      1. deck_id   — existing deck id
      2. deck_path — Anki-style 'Parent::Child' path (creates hierarchy if needed)
      3. deck_name — creates a new top-level deck with this name
    """
    if deck_id is None and not deck_path and not deck_name:
        raise HTTPException(status_code=400, detail="Provide deck_id, deck_path, or deck_name")

    if deck_id is None:
        if deck_path:
            try:
                deck_id = database.get_or_create_deck_path(deck_path)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        else:
            all_id = database.get_all_deck_id()
            preset_id = database.get_preset_for_deck(all_id)["id"]
            deck_id = database.insert_deck(deck_name, parent_id=all_id, preset_id=preset_id)

    if deck_id == database.get_all_deck_id():
        raise HTTPException(status_code=400, detail="Cannot import directly into 'All' — select a specific sub-deck")

    # Collect all YAML files
    yaml_files = []
    if os.path.isdir(imports_dir):
        for dirpath, dirnames, filenames in os.walk(imports_dir):
            dirnames.sort()
            for fn in sorted(f for f in filenames if f.endswith((".yaml", ".yml"))):
                yaml_files.append(os.path.join(dirpath, fn))

    if not yaml_files:
        raise HTTPException(status_code=404, detail=f"No YAML files found in {imports_dir}/")

    total_imported = 0
    total_duplicate = 0
    total_invalid = 0
    errors = []

    for filepath in yaml_files:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError as e:
            errors.append({"file": os.path.basename(filepath), "problem": str(e)})
            continue

        result = importer.import_yaml_content(content, deck_id)
        if result.get("yaml_error"):
            err = result["yaml_error"]
            err["file"] = os.path.relpath(filepath, imports_dir)
            errors.append(err)
            continue

        total_imported += result.get("imported", 0)
        total_duplicate += result.get("skipped_duplicate", 0)
        total_invalid += result.get("skipped_invalid", 0)

    return {
        "deck_id": deck_id,
        "imported": total_imported,
        "skipped_duplicate": total_duplicate,
        "skipped_invalid": total_invalid,
        "errors": errors,
        "files_processed": len(yaml_files),
    }


# ---------------------------------------------------------------------------
# In-app "add a word" (issue #627) — one button, one Chinese word, a full
# de-zh-bot style entry in today's Daily deck.
#
# Everything downstream is the ordinary import path: importer._create_cards
# dues cards at database.anki_today() and importer._make_leaf_decks builds the
# very same '<date> · Listening/Reading/Creating' children that
# database.get_or_create_category_decks does. So handing the generated YAML to
# import_yaml_content() with today's Daily deck yields cards indistinguishable
# from a hand-imported entry — no special-case card creation here.
# ---------------------------------------------------------------------------


_CATEGORIES = ("creating", "listening", "reading")


def _requested_categories(body: dict) -> list[str] | None:
    """Which cards a reset should touch (#1923); None = all of them."""
    categories = body.get("categories")
    if categories is None:
        return None
    if (not isinstance(categories, list) or not categories
            or any(c not in _CATEGORIES for c in categories)):
        raise HTTPException(
            status_code=400,
            detail="categories must be a non-empty list of 'listening', 'reading', 'creating'")
    return categories


def _category_filter(categories: list[str] | None) -> tuple[str, tuple]:
    if categories is None:
        return "", ()
    return f" AND category IN ({','.join('?' * len(categories))})", tuple(categories)


def _card_deck_ids(entry_id: int, categories: list[str] | None = None) -> set[int]:
    """Deck ids holding this entry's live cards."""
    clause, params = _category_filter(categories)
    conn = database.get_db()
    rows = conn.execute(
        "SELECT DISTINCT deck_id FROM cards WHERE word_id = ? AND deleted_at IS NULL" + clause,
        (entry_id, *params),
    ).fetchall()
    conn.close()
    return {r["deck_id"] for r in rows}


def _deck_names(deck_ids: set[int]) -> list[str]:
    return sorted((database.get_deck(d) or {}).get("name") or f"deck {d}" for d in deck_ids)


def _total_repetitions(entry_id: int, categories: list[str] | None = None) -> int:
    """How many reviews this word's cards have accumulated — reported back when
    a reset throws that progress away (#675)."""
    clause, params = _category_filter(categories)
    conn = database.get_db()
    row = conn.execute(
        "SELECT COALESCE(SUM(repetitions), 0) AS n FROM cards "
        "WHERE word_id = ? AND deleted_at IS NULL" + clause,
        (entry_id, *params),
    ).fetchone()
    conn.close()
    return row["n"]


def _reset_choices(entry_id: int, lang: str) -> list[dict]:
    """The cards the confirm dialog offers to reset (#1923): live cards of the
    categories switched on for the language (all of them if none is)."""
    conn = database.get_db()
    rows = conn.execute(
        "SELECT category, deck_id, repetitions FROM cards "
        "WHERE word_id = ? AND deleted_at IS NULL",
        (entry_id,),
    ).fetchall()
    conn.close()
    switches = database.get_lang_category_switches(lang)
    rows = [r for r in rows if switches.get(f"{r['category']}_enabled", 1)] or rows
    return [
        {"category": r["category"], "deck": _deck_names({r["deck_id"]})[0],
         "repetitions": r["repetitions"]}
        for r in sorted(rows, key=lambda r: _CATEGORIES.index(r["category"]))
    ]


_HAN_RE = re.compile(r"[一-鿿]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ÿ]")


def _word_script_error(word: str, lang: str) -> str | None:
    """Reject input that plainly isn't the language the caller asked for.

    The add-word box takes no follow-up questions (unlike the de-zh-bot /
    de-fr-bot skills, which ask which meaning is wanted), so a German word
    typed under the French tab would silently become a wrong entry. Checking
    the script is the one cheap guard available: it can't tell French from
    German, but it does stop 生态 from being sent to the French prompt and
    séjour from being sent to the Chinese one.

    Returns the error message, or None when the script looks right. Split out
    from _validate_word_for_lang (which raises HTTPException) so non-HTTP
    callers such as the Signal word inbox (#1041) can turn it into a plain
    ValueError instead.
    """
    if lang == "zh":
        if not _HAN_RE.search(word):
            return "Please enter the word in Chinese characters"
        return None
    if _HAN_RE.search(word):
        return "That looks like Chinese — switch the language first"
    if not _LATIN_RE.search(word):
        lang_name = get_lang_config(lang)["name_en"]
        return f"Please enter the word in {lang_name}"
    return None


def _validate_word_for_lang(word: str, lang: str) -> None:
    error = _word_script_error(word, lang)
    if error:
        raise HTTPException(status_code=400, detail=error)


def _generate_and_import_word(word_zh: str, lang: str, deck_id: int,
                              due_offset_days: int, to_list: bool) -> dict:
    """Generate a full AI entry for word_zh and import it — the one code path
    behind the /api/add-word-ai background job (the Signal word inbox, #1041,
    was removed in #1748). Raises on failure; never writes a
    partial/garbage entry.
    """
    yaml_text = ai.generate_word_entry_yaml(word_zh, lang=lang)
    result = importer.import_yaml_content(yaml_text, deck_id,
                                          due_offset_days=due_offset_days)
    if result.get("yaml_error"):
        raise ValueError(
            f"AI returned invalid YAML: {result['yaml_error'].get('problem', 'parse error')}")
    # The headword actually written can differ from what Daniel typed:
    # the fr/es prompts normalise an inflected input to the lemma
    # (#924). Looking the entry up by the typed string would find
    # nothing and leave the cards behind in the daily deck.
    imported_words = result.get("imported_words") or []
    stored_word = imported_words[0] if imported_words else word_zh
    # The entry's id goes back in the summary (#1149): the tap-a-word popup
    # opens the freshly generated entry as soon as it lands, and looking it
    # up client-side by the typed string would miss a normalised headword.
    entry = database.get_word_by_zh(stored_word, lang) if result.get("imported") else None
    if to_list and entry:
        # Only now do the freshly created cards exist to move (#677).
        database.stage_word_in_saved(
            entry["id"], database.get_or_create_saved_deck(lang))
    form_cards: list[str] = []
    if entry and not to_list:
        # Irregular tenses of a new verb get their form cards (#1539); they
        # copy the verb's deck/due. Not for ★ List (#1639): a word parked
        # there is one row; its form cards appear when it is promoted.
        form_cards = irregular_cards.create_cards_for_verb(entry["id"])
    if result.get("imported") and not to_list:
        # New cards due today must reach queues built earlier (#728).
        queue_mgr.invalidate()
    return {**result, "word_zh": stored_word,
            "word_id": entry["id"] if entry else None,
            "form_cards": form_cards}


@router.post("/api/add-word-ai")
def add_word_ai(body: dict):
    """Add one word with an AI-generated entry.

    Body: { word_zh, day?: "today"|"tomorrow"|"list", lang?: "zh"|"fr",
            confirm?: bool, categories?: ["listening"|"reading"|"creating"] }
      categories (#1923) → existing word, today/tomorrow only: reset just these
                       cards, the others keep deck and progress; omitted = all.
                       The needs_confirmation reply lists what can be chosen in
                       `choices`. A word without any card gets them created
                       (status "added").
      today/tomorrow → cards go into that day's daily deck, due then.
      list (#677)    → the entry is generated in full but its cards are parked
                       suspended in the Saved deck, so the word enters no review
                       queue until it is promoted from Browse.
      lang (#726)    → which language's prompt and deck tree to use; every
                       language owns a parallel tree ('Daily::…' for zh,
                       'Français::…' for fr) because the app's language filters
                       key off decks.lang.
      confirm (#888) → when the word already exists, re-adding it mutates real
                       state (moves cards, and for today/tomorrow irreversibly
                       wipes FSRS memory). Daniel wants a chance to see what is
                       about to move before that happens, so the first call for
                       an existing word (unless it's a no-op already_listed)
                       does no writes at all and instead reports what WOULD
                       happen; the caller re-POSTs with confirm=true to commit.
    Returns either {job_id, deck_path} — generation runs in the background,
    poll /api/add-word-ai/progress/{job_id} — or, when the word is already in
    the database, a finished {status, ...} with no AI call at all (status is
    "needs_confirmation" on the first call, unless already_listed).
    """
    word_zh = (body.get("word_zh") or "").strip()
    if not word_zh:
        raise HTTPException(status_code=400, detail="word_zh is required")

    lang = (body.get("lang") or DEFAULT_LANG).strip()
    if not is_valid_lang(lang):
        raise HTTPException(status_code=400, detail=f"Unknown language: {lang!r}")

    day = (body.get("day") or "today").strip()
    if day not in ("today", "tomorrow", "list"):
        raise HTTPException(status_code=400,
                            detail="day must be 'today', 'tomorrow' or 'list'")
    # 'list' (#677) = generate the full entry now but park it in the Saved deck
    # as suspended cards, so the word enters no queue until it is promoted from
    # Browse. The import itself still runs against today's Daily deck — that is
    # the one code path that builds a complete entry — and the cards are moved
    # afterwards. Importing straight into Saved would create Saved::listening
    # etc. leaf decks, and Browse's saved filter matches on deck_name == 'Saved'.
    to_list = day == "list"
    categories = _requested_categories(body)
    if to_list:
        categories = None
    # A daily deck dated in the future is locked until its date arrives
    # (database.parse_daily_deck_date), which is exactly the "stage it for
    # tomorrow" semantics — the cards just have to be due then too (#636).
    due_offset_days = 1 if day == "tomorrow" else 0
    # anki_today(), not date.today() (#851): the due dates importer._create_cards
    # writes and the future-deck lock in parse_daily_deck_date both run on the
    # Anki day (5am boundary). Between midnight and the cutoff the two disagree,
    # and the card lands due-today inside a deck dated tomorrow — locked shut.
    target_day = (database.anki_today() + timedelta(days=due_offset_days)).isoformat()

    # Known word → don't pay for a second generation; the importer would skip
    # it as a duplicate anyway. `cards` has UNIQUE(word_id, category), so a word
    # owns exactly one card per category for its whole lifetime — there is no
    # "also add it to today", only moving the cards it already has.
    #
    # Daniel asked (2026-08-10, #675) for re-adding a known word to reset it to
    # new and pull it into today's/tomorrow's deck, whatever its progress. That
    # discards the word's FSRS memory (stability/difficulty/interval/lapses)
    # irreversibly, so the response says exactly what was thrown away rather
    # than reporting a bland success.
    existing = database.get_word_by_zh(word_zh, lang)
    if existing is None and lang != "zh":
        # Typed an inflected form of a word already in the database (#924):
        # "mangeons" has to reach the existing `manger` entry. Without this the
        # word gets generated a second time under a second headword —
        # UNIQUE(word_zh, lang) does not catch it, the two spellings differ.
        # Exact match against entry_forms only, no stemming: a wrong guess here
        # would move some other word's cards.
        existing = database.get_word_by_form(word_zh, lang)
    if existing:
        # Act on and report the entry's own headword, not what was typed.
        word_zh = existing["word_zh"]
        # An existing word moves inside its OWN language's tree, whatever the
        # request said (#726): word_zh is globally unique, so a mistyped lang
        # would otherwise scatter one word's cards across two language trees
        # and make it invisible under both tabs.
        lang = existing["lang"] or DEFAULT_LANG
    else:
        _validate_word_for_lang(word_zh, lang)

    daily_deck_id, daily_path = database.get_or_create_daily_deck(target_day, lang)
    deck_id = daily_deck_id
    deck_path = "Saved" if to_list else daily_path

    if existing:
        card_decks = _card_deck_ids(existing["id"], categories)
        if not to_list and not card_decks:
            if not _card_deck_ids(existing["id"]):
                # No card at all (e.g. only a component of another word):
                # there is nothing to reset, so create them (#1923).
                return word_to_day(existing["id"], {"day": day})
            raise HTTPException(status_code=400,
                                detail="This word has no cards in the selected categories")
        saved_deck_id = database.get_or_create_saved_deck(lang)
        was_only_saved = bool(card_decks) and card_decks <= {saved_deck_id}
        # Count the progress about to be dropped *before* anything writes —
        # needed both for the real move and for the needs_confirmation preview.
        reps = _total_repetitions(existing["id"], categories)
        deck_names = _deck_names(card_decks)
        if to_list:
            status = "already_listed" if was_only_saved else "listed"
        else:
            # Saved cards carry no progress, so that move is a promotion, not a
            # reset — the frontend words them differently.
            status = "promoted" if was_only_saved else "reset"

        # already_listed is a no-op (cards are already parked in Saved), so it
        # never needs a confirmation round-trip. Everything else mutates real
        # state — moves cards, and for reset/promoted wipes FSRS memory
        # irreversibly — so Daniel gets to see the preview first (#888).
        if status != "already_listed" and not body.get("confirm"):
            return {
                "status": "needs_confirmation",
                "action": status,
                "word_zh": word_zh, "entry_id": existing["id"],
                "deck_path": deck_path, "deck_id": deck_id,
                "previous_decks": deck_names,
                "reviews_discarded": 0 if to_list else reps,
                "choices": [] if to_list else _reset_choices(existing["id"], lang),
            }

        if to_list:
            # Parking suspends the cards but leaves their scheduling alone, so
            # nothing is discarded here — promoting later is what resets them.
            moved = database.stage_word_in_saved(existing["id"], saved_deck_id)
            reps = 0
        else:
            leaf_decks = database.get_or_create_category_decks(deck_id, target_day)
            if categories is not None:
                leaf_decks = {c: d for c, d in leaf_decks.items() if c in categories}
            moved = database.reset_word_to_new(existing["id"], leaf_decks, target_day)
        # Same in-memory-queue staleness as promote_saved (#728): a card moved
        # into today has to reach a queue that may already have been built.
        queue_mgr.invalidate()
        return {
            "status": status,
            "word_zh": word_zh, "entry_id": existing["id"],
            "deck_path": deck_path, "deck_id": deck_id,
            "cards_moved": moved, "previous_decks": deck_names,
            "reviews_discarded": reps,
        }

    if ai_disabled():
        raise HTTPException(status_code=503,
                            detail="AI is disabled (offline mode) — cannot generate a new entry")

    job_id = uuid.uuid4().hex[:8]
    with _import_jobs_lock:
        _import_jobs[job_id] = {
            "status": "running",
            "message": f"Generating entry for {word_zh}…",
            "started_at": time.time(),
        }
    _prune_import_jobs()

    def _run():
        try:
            result = _generate_and_import_word(word_zh, lang, deck_id,
                                              due_offset_days, to_list)
            with _import_jobs_lock:
                started_at = _import_jobs[job_id]["started_at"]
                _import_jobs[job_id] = {
                    "status": "done",
                    "message": "Entry added",
                    "summary": {"deck_id": deck_id, "deck_path": deck_path, **result},
                    "started_at": started_at,
                }
        except Exception as e:
            logger.exception("add_word_ai failed (%d chars): %s",
                             len(word_zh or ""), type(e).__name__)
            with _import_jobs_lock:
                started_at = _import_jobs.get(job_id, {}).get("started_at", time.time())
                _import_jobs[job_id] = {
                    "status": "error",
                    "message": "Failed to add word",
                    "error": str(e),
                    "started_at": started_at,
                }

    account_context.spawn(_run)
    return {"job_id": job_id, "deck_path": deck_path}


def add_word_to_list(word_zh: str, lang: str = "zh") -> dict:
    """Synchronous day='list' add, for non-HTTP callers (#1041): the Signal
    word inbox runs as a one-shot cron process, so it can't spawn a
    background thread and poll a job id like the HTTP route does — the
    process would exit and the thread would be killed mid-generation.

    Always day='list' (★ List), which is never destructive: an already-known
    word is just parked back in Saved (database.stage_word_in_saved), never
    reset to new, so unlike the HTTP route's day='today'/'tomorrow' this
    needs no #888 confirm round-trip.

    Raises ValueError (or whatever the AI/importer raised) on failure —
    callers decide how to report it.
    """
    word_zh = (word_zh or "").strip()
    if not word_zh:
        raise ValueError("word is empty")
    if not is_valid_lang(lang):
        raise ValueError(f"Unknown language: {lang!r}")

    existing = database.get_word_by_zh(word_zh, lang)
    if existing is None and lang != "zh":
        # Same inflected-form lookup as add_word_ai (#924).
        existing = database.get_word_by_form(word_zh, lang)
    if existing:
        word_zh = existing["word_zh"]
        lang = existing["lang"] or DEFAULT_LANG
    else:
        error = _word_script_error(word_zh, lang)
        if error:
            raise ValueError(error)

    if existing:
        card_decks = _card_deck_ids(existing["id"])
        saved_deck_id = database.get_or_create_saved_deck(lang)
        was_only_saved = bool(card_decks) and card_decks <= {saved_deck_id}
        moved = database.stage_word_in_saved(existing["id"], saved_deck_id)
        return {
            "status": "already_listed" if was_only_saved else "listed",
            "word_zh": word_zh,
            "entry_id": existing["id"],
            "cards_moved": moved,
        }

    if ai_disabled():
        raise ValueError("AI is disabled (offline mode) — cannot generate a new entry")

    target_day = database.anki_today().isoformat()
    daily_deck_id, _ = database.get_or_create_daily_deck(target_day, lang)
    result = _generate_and_import_word(word_zh, lang, daily_deck_id,
                                      due_offset_days=0, to_list=True)
    if not result.get("imported"):
        # Never claim success over a garbage/empty AI response.
        raise ValueError("AI returned no entry")
    stored_word = result["word_zh"]
    entry = database.get_word_by_zh(stored_word, lang)
    return {
        "status": "added",
        "word_zh": stored_word,
        "entry_id": entry["id"] if entry else None,
    }


def seed_irregular_form_cards(activate: bool = False, lang: str = "es") -> dict:
    """Create the irregular-verb form cards of `lang` (#1296, #1539) that the
    verbs in the collection are missing.

    For every verb entry, one form card per tense in which it has an
    irregular form (verb_slots.irregular_card_plan()) — "traer · Presente".
    Each new card copies the deck and due date of the verb's earliest existing
    form card, else of the verb's own creating card, and stays parked
    (suspended) when that card is parked in Saved. Never calls the AI.
    Idempotent. This runs only the `create` part of
    irregular_cards.plan_migration(): it never deletes or renames a card (the
    migration script scripts/migrate_irregular_form_cards.py does that).

    activate=True (#1438) additionally moves every form card still parked in
    the language's Saved deck into today's Daily `creating` deck as a
    fresh new card (database.promote_saved_word, same as Browse's promote).

    Returns {"created": [word_zh], "skipped": [word_zh], "errors": [str],
    "activated": [word_zh]}; "skipped" = cards that could not be created
    (nothing to copy deck/due from).
    """
    activated: list[str] = []
    saved_deck_id = database.get_or_create_saved_deck(lang)
    plan = irregular_cards.plan_migration(database.anki_today().isoformat(), lang)
    applied = irregular_cards.apply_migration({"create": plan["create"]}, lang)
    created: list[str] = applied["created_words"]
    skipped: list[str] = [s["word_zh"] for s in plan["skipped"]]
    errors: list[str] = list(applied["errors"])
    if activate:
        target_day = database.anki_today().isoformat()
        daily_deck_id, _ = database.get_or_create_daily_deck(target_day, lang)
        leaf_decks = database.get_or_create_category_decks(daily_deck_id, target_day)
        rows = database.saved_form_cards(saved_deck_id, lang)
        for r in rows:
            try:
                if database.promote_saved_word(
                        r["id"], {"creating": leaf_decks["creating"]}, saved_deck_id, target_day):
                    activated.append(r["word_zh"])
            except Exception as e:
                logger.exception("activating form card (entry #%s) failed: %s",
                                 r["id"], type(e).__name__)
                errors.append(f"{r['word_zh']}: {e}")
    return {"created": created, "skipped": skipped, "errors": errors, "activated": activated}


def _sync_form_pause_and_invalidate() -> None:
    """Pause/restore off-tense form cards (#1438) and drop the cached queues if
    anything changed."""
    import tense_focus
    changed = tense_focus.sync_form_cards()
    if _sync_irregular_vocab_and_invalidate("es", invalidate=False):
        changed = True
    if changed:
        queue_mgr.invalidate()


def _sync_irregular_vocab_and_invalidate(lang: str, invalidate: bool = True) -> int:
    """Hide/restore the normal creating card of irregular verbs with form cards
    (#1552) per the setting; drops the cached queues if anything changed."""
    import conj_patterns
    changed = database.sync_irregular_vocab_pause(
        not conj_patterns.vocab_creating_visible(lang), lang)
    if changed and invalidate:
        queue_mgr.invalidate()
    return changed


def _verb_lang(lang: str) -> str:
    """Path parameter of the /api/{lang}/… verb endpoints: a language with a
    verb grammar, else 404."""
    if not verb_grammar.has(lang):
        raise HTTPException(status_code=404, detail=f"No verb grammar for '{lang}'")
    return lang


@router.post("/api/{lang}/irregular-form-cards")
def create_irregular_form_cards(lang: str, body: dict | None = None):
    """Create the missing irregular-verb form cards of a language (#1296, #1717).
    Optional JSON body {"activate": true} also moves them into today's deck (#1438)."""
    import lexicon
    activate = (body or {}).get("activate", False)
    if not isinstance(activate, bool):
        raise HTTPException(status_code=400, detail="'activate' must be true or false")
    _verb_lang(lang)
    if not lexicon.available(lang):
        raise HTTPException(status_code=400, detail=f"No lexicon for '{lang}'")
    result = seed_irregular_form_cards(activate=activate, lang=lang)
    if activate:
        if lang == "es":
            _sync_form_pause_and_invalidate()
        else:
            _sync_irregular_vocab_and_invalidate(lang, invalidate=False)
        queue_mgr.invalidate()
    return result


def _tts_voices_payload() -> dict:
    """Wählbare + aktuelle TTS-Stimmen je Sprache (Einstellungen → Voices)."""
    import languages
    import tts
    out = {}
    for lang, opts in tts.VOICE_OPTIONS.items():
        out[lang] = {"current": tts.voice_for(lang),
                     "default": languages.get_lang_config(lang)["tts_voice"],
                     "options": [{"voice": v, "label": l} for v, l in opts]}
    return {"langs": out}


@router.get("/api/tts-voices")
def get_tts_voices():
    return _tts_voices_payload()


@router.put("/api/tts-voices")
def put_tts_voice(body: dict):
    """body {lang, voice}; voice leer = Standard."""
    import tts
    lang = (body or {}).get("lang")
    voice = (body or {}).get("voice") or ""
    if lang not in tts.VOICE_OPTIONS:
        raise HTTPException(status_code=400, detail="unknown lang")
    if voice and voice not in {v for v, _ in tts.VOICE_OPTIONS[lang]}:
        raise HTTPException(status_code=400, detail="unknown voice")
    database.set_app_setting(tts.voice_setting_key(lang), voice)
    return _tts_voices_payload()


def _verb_slot_weights_payload(lang: str) -> dict:
    """Shared response of the verb-slot-weights endpoints (#1306)."""
    import verb_slots
    from verb_grammar import common, labels
    defaults = verb_slots.default_weights(lang)
    if not defaults:
        raise HTTPException(status_code=400, detail="Verb slot weights are not available")
    out_labels = {"tenses": {t: labels.tense(t, lang) for t in defaults["tenses"]},
                  "persons": {p: common.PERSON_DE.get(p, p) for p in defaults["persons"]}}
    if "imp_persons" in defaults:
        # who is addressed in the imperative (#1605)
        imp_names = {"es": {"2s": "tú", "3s": "usted", "1p": "nosotros",
                            "2p": "vosotros", "3p": "ustedes"},
                     "fr": {"2s": "tu", "1p": "nous", "2p": "vous"}}.get(lang, {})
        out_labels["imp_persons"] = {p: imp_names.get(p, common.PERSON_DE.get(p, p))
                                     for p in defaults["imp_persons"]}
    return {"weights": verb_slots.weights(lang), "defaults": defaults,
            "labels": out_labels}


@router.get("/api/{lang}/verb-slot-weights")
def get_verb_slot_weights(lang: str):
    """Effective + default weights of the verb slot rotation (#1306)."""
    return _verb_slot_weights_payload(_verb_lang(lang))


@router.put("/api/{lang}/verb-slot-weights")
def put_verb_slot_weights(lang: str, body: dict):
    """Store a weight override, body {"tenses": {...}, "persons": {...}} (#1306)."""
    import verb_slots
    try:
        clean = verb_slots.validate_weights(_verb_lang(lang), body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    database.set_app_setting(verb_slots.setting_key(lang), json.dumps(clean))
    return _verb_slot_weights_payload(lang)


@router.delete("/api/{lang}/verb-slot-weights")
def reset_verb_slot_weights(lang: str):
    """Drop the override: back to the configured defaults (#1306)."""
    import verb_slots
    database.set_app_setting(verb_slots.setting_key(_verb_lang(lang)), "")
    return _verb_slot_weights_payload(lang)


def _tense_focus_payload() -> dict:
    """Shared response of the tense-focus endpoints (#1434)."""
    import tense_focus
    return {"settings": tense_focus.settings(), "current": tense_focus.current(),
            "available": tense_focus.available()}


@router.get("/api/es/tense-focus")
def get_es_tense_focus():
    """Zeit des Tages: setting, today's tense and the selectable tenses (#1434)."""
    return _tense_focus_payload()


@router.put("/api/es/tense-focus")
def put_es_tense_focus(body: dict):
    """Partial update {enabled?, tenses?, days?} (#1434)."""
    import tense_focus
    try:
        clean = tense_focus.validate(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    tense_focus.save(clean)
    _sync_form_pause_and_invalidate()
    return _tense_focus_payload()


@router.post("/api/es/tense-focus/step")
def step_es_tense_focus(body: dict):
    """Jump to the previous/next tense, body {"delta": 1|-1} (#1434)."""
    import tense_focus
    delta = body.get("delta") if isinstance(body, dict) else None
    if isinstance(delta, bool) or delta not in (1, -1):
        raise HTTPException(status_code=400, detail="'delta' must be 1 or -1")
    try:
        tense_focus.step(delta)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _sync_form_pause_and_invalidate()
    return _tense_focus_payload()


@router.get("/api/{lang}/conj-settings")
def get_conj_settings(lang: str):
    """Conjugation pattern scheduler settings (#1395)."""
    import conj_patterns
    return conj_patterns.settings(_verb_lang(lang))


@router.put("/api/{lang}/conj-settings")
def put_conj_settings(lang: str, body: dict):
    """Partial update {enabled?, desired_retention?, pull_per_day?,
    irregular_creating_unburied?, tense_cues?} (#1395)."""
    import conj_patterns
    _verb_lang(lang)
    try:
        clean = conj_patterns.validate_settings(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    conj_patterns.save_settings(clean, lang)
    if "irregular_vocab_creating_visible" in clean:
        _sync_irregular_vocab_and_invalidate(lang)
    return conj_patterns.settings(_verb_lang(lang))


@router.get("/api/{lang}/conj-patterns")
def get_conj_patterns(lang: str):
    """Every conjugation pattern (catalog + everything in the DB) with its
    recognition / production status (#1395)."""
    import conj_patterns
    _verb_lang(lang)
    states = database.get_conj_states(lang)
    stats = database.conj_log_stats(lang)
    today = database.anki_today().isoformat()
    items = {p["key"]: p for p in conj_patterns.catalog(lang)}
    for key, _mode in list(states) + list(stats):
        if key not in items:
            parts = key.split(":")
            items[key] = {"key": key, "label": conj_patterns.label_for_key(key, lang),
                          "kind": {"reg": "regular", "irr": "group"}.get(parts[0], "verb"),
                          "tense": parts[1] if len(parts) > 1 else ""}
    patterns = []
    for p in items.values():
        patterns.append({
            **p,
            "recog": conj_patterns.pattern_status(lang, p["key"], "recog", states, stats, today),
            "prod": conj_patterns.pattern_status(lang, p["key"], "prod", states, stats, today),
        })
    return {"patterns": patterns, "today": today}


@router.get("/api/add-word-ai/progress/{job_id}")
def add_word_ai_progress(job_id: str):
    """Poll status for a background add-word job started by /api/add-word-ai."""
    job = _import_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id")
    return job


# /api/quick-add-word was removed in #643. It only had the AI fill four fields
# (definition/definition_zh/definition_de/pos) — no examples, character
# breakdown, measure words or synonyms — and its "added_to_deck" branch claimed
# success while cards' UNIQUE(word_id, category) silently dropped every insert
# for a word already studied elsewhere. Both callers now use /api/add-word-ai.


@router.post("/api/save-word")
def save_word(body: dict):
    """Stage a compound word in the fixed 'Saved' deck as suspended cards.

    Unlike /api/add-word-ai this does NOT call the AI and does NOT activate
    the cards — content is generated later on demand, and the word only enters
    the study algorithm when promoted to a Daily deck (see /api/saved/{id}/promote).

    Body: { word_zh, pinyin?, meaning?, lang? }
    Returns: { status: "saved"|"already_saved"|"exists_elsewhere", entry_id, saved_deck_id }
    """
    word_zh = (body.get("word_zh") or "").strip()
    if not word_zh:
        raise HTTPException(status_code=400, detail="word_zh is required")

    pinyin = (body.get("pinyin") or "").strip()
    meaning = (body.get("meaning") or "").strip()
    # The word was picked out of a card, so it carries that card's language
    # (#726) — staging a French word in the Chinese Saved deck would hide it
    # under the fr tab and promote it into the Chinese daily deck later.
    lang = (body.get("lang") or DEFAULT_LANG).strip()
    if not is_valid_lang(lang):
        raise HTTPException(status_code=400, detail=f"Unknown language: {lang!r}")

    saved_deck_id = database.get_or_create_saved_deck(lang)

    existing = database.get_word_by_zh(word_zh, lang)
    if existing is None and lang != "zh":
        # Same lemma resolution as /api/add-word-ai (#924): a conjugated form
        # of a known word must not become a second, contentless entry.
        existing = database.get_word_by_form(word_zh, lang)
    if existing:
        entry_id = existing["id"]
        conn = database.get_db()
        deck_ids = {
            r["deck_id"] for r in conn.execute(
                "SELECT deck_id FROM cards WHERE word_id=? AND deleted_at IS NULL",
                (entry_id,),
            ).fetchall()
        }
        conn.close()
        if saved_deck_id in deck_ids:
            return {"status": "already_saved", "entry_id": entry_id, "saved_deck_id": saved_deck_id}
        if deck_ids:
            # Word already lives in a real deck — nothing to stage.
            return {"status": "exists_elsewhere", "entry_id": entry_id, "saved_deck_id": saved_deck_id}
    else:
        entry_id = database.insert_word({
            "word_zh": word_zh,
            "pinyin": pinyin,
            "definition": meaning,
            "note_type": "vocabulary",
            "lang": lang,
        })

    for category in ("listening", "reading", "creating"):
        database.insert_card(entry_id, category, saved_deck_id, state="suspended")

    return {"status": "saved", "entry_id": entry_id, "saved_deck_id": saved_deck_id}


@router.post("/api/words/{word_id}/to-day")
def word_to_day(word_id: int, body: dict | None = None):
    """Alle Karten eines Wortes in den heutigen/morgigen Daily-Stapel holen.

    Body: {day: "today"|"tomorrow", confirm?: bool, categories?: [...]}.
    categories (#1923) begrenzt die Operation auf diese Kartenarten; die übrigen
    behalten Stapel und Fortschritt. Ein Wort ganz ohne Karten bekommt sie neu
    angelegt (status "added"). Für das Wortdetail-Fenster und das Antipp-Panel:
    liegen die Karten nur in ★ List (Saved), ist das eine Beförderung; sind sie
    schon aktiv, werden sie als neue Karten zurückgesetzt – dieselbe Operation
    wie das erneute Hinzufügen eines bekannten Wortes (#675). Der Reset löscht
    das FSRS-Gedächtnis unwiderruflich, deshalb meldet der erste Aufruf ohne
    confirm nur, was passieren würde (wie #888), und schreibt nichts.
    """
    body = body or {}
    day = (body.get("day") or "today").strip()
    if day not in ("today", "tomorrow"):
        raise HTTPException(status_code=400, detail="day must be 'today' or 'tomorrow'")
    categories = _requested_categories(body)
    entry = database.get_word(word_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Word not found")
    lang = entry.get("lang") or DEFAULT_LANG

    # Deck und Fälligkeit wandern immer gemeinsam, sonst liegt eine heute
    # fällige Karte in einem gesperrten Zukunftsstapel (#636).
    due_offset_days = 1 if day == "tomorrow" else 0
    target_day = (database.anki_today() + timedelta(days=due_offset_days)).isoformat()
    daily_deck_id, deck_path = database.get_or_create_daily_deck(target_day, lang)

    if not _card_deck_ids(word_id):
        leaf_decks = database.get_or_create_category_decks(daily_deck_id, target_day)
        importer._create_cards(word_id, leaf_decks, word_zh=entry["word_zh"],
                               due_offset_days=due_offset_days)
        conn = database.get_db()
        created = conn.execute(
            "SELECT COUNT(*) AS n FROM cards WHERE word_id = ? AND deleted_at IS NULL",
            (word_id,),
        ).fetchone()["n"]
        conn.close()
        if not created:
            # UNIQUE(word_id, category) swallowed the inserts.
            raise HTTPException(status_code=409, detail="This word's cards are in the trash")
        queue_mgr.invalidate()
        return {
            "status": "added", "word_zh": entry["word_zh"], "entry_id": word_id,
            "deck_path": deck_path, "deck_id": daily_deck_id,
            "cards_moved": created, "previous_decks": [], "reviews_discarded": 0,
        }

    card_decks = _card_deck_ids(word_id, categories)
    if not card_decks:
        raise HTTPException(status_code=400,
                            detail="This word has no cards in the selected categories")
    saved_deck_id = database.get_or_create_saved_deck(lang)
    status = "promoted" if card_decks <= {saved_deck_id} else "reset"
    reps = _total_repetitions(word_id, categories)
    previous_decks = _deck_names(card_decks)
    if status == "reset" and not body.get("confirm"):
        return {
            "status": "needs_confirmation", "action": status,
            "word_zh": entry["word_zh"], "entry_id": word_id,
            "deck_path": deck_path, "previous_decks": previous_decks,
            "reviews_discarded": reps, "choices": _reset_choices(word_id, lang),
        }

    leaf_decks = database.get_or_create_category_decks(daily_deck_id, target_day)
    targets = {c: d for c, d in leaf_decks.items() if categories is None or c in categories}
    moved = database.reset_word_to_new(word_id, targets, target_day)
    if verb_grammar.has(lang) and "creating" in targets:
        _bring_form_cards(entry, leaf_decks, saved_deck_id, target_day)
    queue_mgr.invalidate()
    return {
        "status": status, "word_zh": entry["word_zh"], "entry_id": word_id,
        "deck_path": deck_path, "deck_id": daily_deck_id,
        "cards_moved": moved, "previous_decks": previous_decks,
        "reviews_discarded": reps if status == "reset" else 0,
    }


def _bring_form_cards(entry: dict, leaf_decks: dict, saved_deck_id: int,
                      target_day: str) -> None:
    """A verb leaving ★ List brings its form cards along (#1539, #1639):
    first the ones still parked in Saved, then any that do not exist yet — new
    verbs get no form cards while they sit in the list. The created ones copy
    the verb's creating card, which has just landed in the Daily deck. Both
    helpers never raise."""
    irregular_cards.promote_form_cards(
        entry["word_zh"], leaf_decks["creating"], saved_deck_id, target_day, entry["lang"])
    irregular_cards.create_cards_for_verb(entry["id"])


@router.post("/api/saved/{word_id}/promote")
def promote_saved(word_id: int, day: str = "today"):
    """Move a saved word's suspended cards into a daily deck as active new cards.

    Defaults to *today* (#728): ★ List is the "keep it for later" staging area
    (#715), so clicking promote means "I want to study this now" — landing the
    cards in tomorrow's deck instead hid them behind the future-daily-deck lock
    (parse_daily_deck_date) for the rest of the day. `day='tomorrow'` keeps the
    old behaviour; as everywhere else, the deck and the due date have to move
    together or a card sits due-today inside a locked deck (#636).

    Both decks are the ones belonging to the word's own language (#726) — the
    word knows its language, the caller doesn't have to.
    """
    entry = database.get_word(word_id)
    lang = (entry or {}).get("lang") or DEFAULT_LANG
    saved_deck_id = database.get_or_create_saved_deck(lang)
    target_day = (database.anki_today() + timedelta(days=1 if day == "tomorrow" else 0)).isoformat()
    daily_deck_id, deck_path = database.get_or_create_daily_deck(target_day, lang)
    leaf_decks = database.get_or_create_category_decks(daily_deck_id, target_day)

    count = database.promote_saved_word(word_id, leaf_decks, saved_deck_id, target_day)
    if not count:
        raise HTTPException(status_code=404, detail="No saved cards found for this word")
    if entry and verb_grammar.has(lang):
        _bring_form_cards(entry, leaf_decks, saved_deck_id, target_day)
    # Session queues are built once per Anki day and kept in memory, so a card
    # that becomes due today after the build would not be served until tomorrow
    # (#728). Landing in a future deck used to make this moot.
    queue_mgr.invalidate()

    return {"status": "promoted", "count": count, "deck_path": deck_path, "deck_id": daily_deck_id}


# Reviewed lists share the standard card scheduler. Never regenerate edited text.

Native = Literal["de", "en"]
Target = Literal["zh", "fr", "es", "en"]
CardText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class NativeLanguage(BaseModel):
    native: Native


class ListRequest(BaseModel):
    lang: Target
    text: str = Field(max_length=4000)


class Draft(BaseModel):
    model_config = ConfigDict(strict=True)
    target: CardText
    translation: CardText
    sentence: bool = False
    pinyin: str = Field(default="", max_length=2000)


class ReviewedList(NativeLanguage):
    lang: Target
    day: Literal["list", "today", "tomorrow"]
    cards: list[Draft] = Field(min_length=1, max_length=30)


# Separate from both the translation language and the languages being studied.
class UiLanguage(BaseModel):
    language: Literal["de", "en"]


@router.get("/api/ui-language")
def ui_language():
    return {"language": database.get_app_setting("ui_language", "de")}


@router.put("/api/ui-language")
def set_ui_language(body: UiLanguage):
    database.set_app_setting("ui_language", body.language)
    return body


@router.get("/api/native-language")
def native_language():
    return {"native": database.get_app_setting("native_language", "de")}


@router.put("/api/native-language")
def set_native_language(body: NativeLanguage):
    database.set_app_setting("native_language", body.native)
    return body


@router.post("/api/word-list/preview")
def preview_list(body: ListRequest):
    lines = list(dict.fromkeys(s.strip() for s in body.text.splitlines() if s.strip()))
    if not 1 <= len(lines) <= 30 or any(len(s) > 500 for s in lines):
        raise HTTPException(400, "Enter 1–30 lines with up to 500 characters each.")
    if ai_disabled():
        raise HTTPException(400, "AI is disabled")
    native = native_language()["native"]
    if native == body.lang:
        raise HTTPException(400, "Choose a target different from your native language in Settings → Languages.")
    try:
        rows = ai.dictionary_drafts(lines, body.lang, native)
        cards = [Draft.model_validate(row) for row in rows]
    except ValueError as exc:
        raise HTTPException(502, "Incomplete AI response. Please retry.") from exc
    unique = {}
    for card in cards:
        unique.setdefault(card.target, card)
    return {"native": native, "cards": list(unique.values())}


@router.post("/api/word-list/save")
def save_list(body: ReviewedList):
    for card in body.cards:
        if any("<" in field for field in (card.target, card.translation, card.pinyin)):
            raise HTTPException(400, "Use plain text without markup.")
        _validate_word_for_lang(card.target, body.lang)
    due = (database.anki_today() + timedelta(days=int(body.day == "tomorrow"))).isoformat()
    saved = body.day == "list"
    added = 0
    with database.transaction():
        if saved:
            deck = database.get_or_create_saved_deck(body.lang)
            decks = dict.fromkeys(("reading", "listening", "creating"), deck)
        else:
            deck, _ = database.get_or_create_daily_deck(due, body.lang)
            decks = database.get_or_create_category_decks(deck, due)
        for card in body.cards:
            if database.get_word_by_zh(card.target, body.lang):
                continue
            word_id = database.insert_word({
                "word_zh": card.target, "lang": body.lang, "source": "dictionary",
                "note_type": "sentence" if card.sentence else "vocabulary",
                "source_sentence": card.translation if card.sentence else None,
                "definition": card.translation if card.sentence or body.native == "en" else None,
                "definition_de": card.translation if body.native == "de" else None,
                "pinyin": card.pinyin if body.lang == "zh" else None,
            })
            importer._create_cards(word_id, decks, {k: True for k in decks} if saved else None,
                                   card.target, int(body.day == "tomorrow"))
            added += 1
    if added and not saved:
        queue_mgr.invalidate()
    return {"added": added, "skipped": len(body.cards) - added}
