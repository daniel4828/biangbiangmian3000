import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

import account_context
import account_state
import ai
import database
import review_notify
import srs
import tts
import web_auth
from . import tasks
from .utils import leaf_ids, queue_mgr as _queue_mgr, ai_disabled

logger = logging.getLogger(__name__)
router = APIRouter()

# Client-made identifiers (#1748, T21): op_id names one rating (retry protection),
# client_session one browser tab (scope of Undo).
_OP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_CLIENT_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


# ---------------------------------------------------------------------------
# "Again" → background single-sentence regeneration
# ---------------------------------------------------------------------------

def _attach_again_sentence(card: dict | None) -> dict | None:
    """If a fresh sentence was regenerated for this word today (from a previous
    Again, or the "new sentence" requeue button), attach it as
    card["again_sentence"] so the frontend shows it instead of the old story one.

    Not gated on card state: the requeue button leaves scheduling untouched, so
    the card can be in any state when it reappears with its new sentence.

    Also stamps card["version"] (database.card_version): every card served for
    review passes here, so this is the one place the version is computed. The
    client sends it back as `card_version` to detect a card changed elsewhere."""
    if card:
        card["version"] = database.card_version(card)
    # Every served review card passes here: fix form-card glosses once (#1444).
    if card:
        database.form_card_view(card)
    if (card and card.get("note_type") != "sentence" and card.get("word_id")):
        today = database.anki_today().isoformat()
        again = database.get_again_sentence_for_word(card["word_id"], today)
        if again:
            card["again_sentence"] = again
            logger.debug("again-regen  HIT word=%s — showing regenerated sentence",
                         card.get("word_zh"))
    return card


def _serve_card(card: dict | None) -> dict | None:
    """Add what the review screen needs to a card fetched with get_card()."""
    if card:
        card["intervals"] = srs.preview_intervals(card)
        card["fsrs"] = srs.explain_card(card)
        _attach_again_sentence(card)
    return card


def again_regen_enabled() -> bool:
    """User switch for the Again → regenerate behaviour (issue #714). Default on,
    so an untouched install keeps the behaviour it always had.

    Only the *automatic* trigger on a rating is gated. The "New sentence" button
    (`/api/review/requeue`) asks for a regeneration explicitly and must keep
    working regardless — a button silently swallowed by a global switch is a
    broken button."""
    return database.get_app_setting("again_regen_enabled", "1") == "1"


# word_ids with an Again regeneration currently running (no triple copies)
_again_inflight = account_state.ScopedSet()  # per account (#1748, T40)
_again_inflight_lock = threading.Lock()


def _spawn_again_regen(card: dict) -> None:
    """Fire-and-forget: regenerate one fresh sentence for this word in the
    background so the card shows something new when it reappears (~1-10 min)."""
    if ai_disabled() or card.get("note_type") == "sentence" or not card.get("word_id"):
        return
    # All three vocab categories use story sentences (listening audio, reading text,
    # creating cloze/word-bank), so regenerate a fresh sentence for any of them.
    if card.get("category") not in ("listening", "reading", "creating"):
        return

    word_id = card["word_id"]
    with _again_inflight_lock:
        if word_id in _again_inflight:
            logger.info("again-regen  SKIP word_id=%s — regeneration already in flight",
                        word_id)
            return
        _again_inflight.add(word_id)

    logger.info("again-regen  TRIGGER word_id=%s cat=%s — scheduling background regen",
                word_id, card.get("category"))

    # Visible in the header task indicator (#821) — this is the one background
    # job in the app that publishes no progress state of its own.
    task_id = f"sentence:{card['word_id']}:{card['category']}"
    tasks.register(task_id, "sentence",
                   f"New sentence · {card.get('word_zh') or card['word_id']}")

    def _run() -> None:
        try:
            from .story import generate_sentence_for_word
            today = database.anki_today().isoformat()
            # Reuse the deck story's generation settings (mode/topic/grammar/model;
            # a random chapter for kahneman) so the new sentence matches its style
            # instead of always being a plain story sentence.
            gen_params = database.get_story_gen_params_for_word(card["word_id"], today)
            if gen_params is None:  # word only got a top-up sentence (#1655)
                gen_params = database.get_today_story_gen_params(
                    today, database.get_deck_lang(card["deck_id"]))
            if (gen_params or {}).get("mode") == "briefing":
                # briefing sentences are part of a connected news summary — a
                # standalone regenerated sentence would break that context, and
                # the queue-ordering feature (issue #454) means the card still
                # reappears at its original position in the summary anyway.
                logger.info("again-regen  word_id=%s mode=briefing — skipping regen "
                            "(briefing cards keep their original summary sentence)",
                            word_id)
                return
            sentence = generate_sentence_for_word(card, gen_params)
            if not sentence:
                return
            database.store_again_sentence(card["deck_id"], card["word_id"], sentence, today)
            logger.info("again-regen  word_id=%s mode=%s → new sentence stored",
                        word_id, (gen_params or {}).get("mode", "story"))
            try:
                tts.preload(sentence.get("sentence_zh", ""), lang=database.get_deck_lang(card["deck_id"]))
            except Exception:
                pass
        except Exception as e:
            # str(e) can quote generated content: only the type goes to INFO+.
            logger.warning("again-regen failed for word_id=%s: %s", word_id, type(e).__name__)
            logger.debug("again-regen failure detail: %s", e)
        finally:
            tasks.finish(task_id)
            with _again_inflight_lock:
                _again_inflight.discard(word_id)

    account_context.spawn(_run)  # carries the account into the thread (#1748, T11)


# ---------------------------------------------------------------------------
# Queue key / build-function helpers
# ---------------------------------------------------------------------------

def _order_by_story(cards: list[dict], story_deck_id: int | None,
                    story_category: str | None, lang: str | None) -> list[dict]:
    """Reorder due cards to match today's News-flow-style story (briefing/news/
    paste — issue #454): word_id → story_sentences.position, via
    database.get_story_position_map(). `sorted` is stable, so cards whose word
    isn't in the story keep their existing interleaved order within their group.
    database.learning_rank() comes first, so cards still in the learning steps
    lead the session whether or not the story covers them (#920 — Daniel would
    rather finish what he is learning than read the story end to end);
    database.story_sort_key() then decides the groups — learning/review leftovers the
    story doesn't cover come first, new cards it doesn't cover come last (#732).
    Without that split, a story regenerated mid-session (it only covers the words
    due at generation time) pushed every leftover behind all new cards.

    Single-category sessions that don't find a per-category story also try the
    'unified' story — a unified story (from a mixed/"All" review session)
    drives ordering for per-category sessions too, since it covers every word
    due that day regardless of category.
    """
    if not story_deck_id or not story_category or not cards:
        return cards
    today = database.anki_today().isoformat()
    pos = database.get_story_position_map(story_deck_id, story_category, today, lang)
    if not pos and story_category != "unified":
        pos = database.get_story_position_map(story_deck_id, "unified", today, lang)
    if not pos:
        return cards
    if cards[0].get("_mix_ordered"):
        # Custom queue mix (#1694): story order only within each group
        ordered = database.remix_with_story(cards, pos)
    else:
        ordered = sorted(
            cards,
            key=lambda c: (database.learning_rank(c), database.story_sort_key(c, pos)),
        )
    # Mark the result so QueueManager._build() knows story order is in effect:
    # already-due intraday learning cards must NOT jump ahead of it (issue #462).
    for c in ordered:
        c["_story_ordered"] = True
    return ordered


def _key_and_build(
    *,
    ids: list[int] | None = None,
    category: str | None = None,
    root_deck_id: int | None = None,
    deck_id: int | None = None,
    parent_for_multi: int | None = None,
    lang: str | None = None,
):
    """Return (queue_key, build_fn) for the given review context.

    `lang` is appended to every key tuple so 'All zh' and 'All fr' (or any other
    lang split of the same deck/id set) never share a cached in-memory queue.

    build_fn's output is reordered to match the active News-flow story's
    sentence order (issue #454, see _order_by_story) — this only runs once per
    Anki day / queue invalidation, so the extra position-map lookup is cheap.
    """
    if root_deck_id:
        key = ("any_cat", root_deck_id, lang)

        def build_fn():
            cards = database.get_due_cards_any_cat(root_deck_id, lang=lang)
            return _order_by_story(cards, root_deck_id, "unified", lang)
    elif ids and (len(ids) > 1 or database.has_new_gates(parent_for_multi, ids, category)):
        # The root belongs to the key: it decides which parent limits apply (#1942).
        key = ("multi", tuple(sorted(ids)), category, lang, parent_for_multi)
        _root = parent_for_multi

        def build_fn():
            cards = database.get_due_cards_multi(ids, category, root_deck_id=_root)
            return _order_by_story(cards, _root, category, lang)
    else:
        actual = (ids[0] if ids else deck_id)
        key = ("single", actual, category, lang)

        def build_fn():
            cards = database.get_due_cards(actual, category)
            return _order_by_story(cards, actual, category, lang)
    return key, build_fn


def _next_card_from_queue(key, build_fn, mgr=None) -> dict | None:
    """Ask the queue manager for the next card ID, then fetch the full card.

    Queues are built once per Anki day, so a card can be buried/suspended/
    deleted in the DB after the queue was built (e.g. bury_siblings from a
    review in another category, issue #573).  Such stale entries are dropped
    here instead of being served.

    `mgr` (default: the live queues) lets /api/review/peek run this on a queue
    snapshot, inside a transaction that is rolled back (#1940).
    """
    mgr = _queue_mgr if mgr is None else mgr
    today = database.anki_today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    while True:
        card_id = mgr.get_next(key, build_fn, today, now)
        if card_id is None:
            return None
        card = database.get_card(card_id)
        if (card is None or card["state"] == "suspended"
                or (card.get("buried_until") or "") >= today):
            logger.debug(
                "[review] skipping stale queue entry #%s (%s)",
                card_id,
                "deleted" if card is None else
                f"state={card['state']} buried_until={card.get('buried_until')}",
            )
            mgr.discard_everywhere([card_id])
            continue
        return _serve_card(card)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/api/today/{deck_id}/{category}")
def get_today(deck_id: int, category: str, lang: str | None = None):
    if database.ensure_daily_targets(lang):
        _queue_mgr.invalidate()
    ids = leaf_ids(deck_id, category, lang=lang)
    key, build_fn = _key_and_build(ids=ids, category=category, parent_for_multi=deck_id, lang=lang)

    card = _next_card_from_queue(key, build_fn)

    if len(ids) == 1 and not database.has_new_gates(deck_id, ids, category):
        counts = database.count_due(ids[0], category)
    else:
        counts = database.count_due_multi(ids, category, root_deck_id=deck_id)

    _attach_by_cat(counts, deck_id, lang)
    return {"card": card, "counts": counts}


@router.get("/api/today-unfinished")
def get_today_unfinished(scope: str = "unfinished", lang: str | None = None):
    if database.ensure_daily_targets(lang):
        _queue_mgr.invalidate()
    card = _serve_card(database.get_next_unfinished_card(scope, lang=lang))
    return {"card": card, "counts": database.count_unfinished(scope, lang=lang)}


@router.get("/api/today-unfinished-decks")
def get_today_unfinished_decks(scope: str = "unfinished", lang: str | None = None):
    if database.ensure_daily_targets(lang):
        _queue_mgr.invalidate()
    return database.get_unfinished_deck_categories(scope, lang=lang)


def _any_cat_counts(root_deck_id: int, lang: str | None, key: tuple | None,
                    mgr=None) -> dict:
    """count_due_any_cat() with the new cards taken from the live queue (#1738),
    or from `mgr` (a queue snapshot: the peek, inside a rolled back transaction)."""
    mgr = _queue_mgr if mgr is None else mgr
    new_ids = mgr.new_ids(key) if key is not None else None
    return database.count_due_any_cat(root_deck_id, lang=lang, new_ids=new_ids)


def _counts_scope(deck_id: int) -> int:
    """Deck whose per-category counts are sent: a category leaf counts as its parent."""
    if database.get_deck(deck_id)["category"] is None:
        return deck_id
    return database.get_parent_deck_id(deck_id) or deck_id


def _attach_by_cat(counts: dict, deck_id: int, lang: str | None) -> None:
    """Add the per-category numbers to a single-category session's counts."""
    counts["by_cat"] = database.count_due_by_category(_counts_scope(deck_id), lang=lang)


@router.get("/api/today-mixed/{deck_id}")
def get_today_mixed(deck_id: int, lang: str | None = None):
    if database.ensure_daily_targets(lang):
        _queue_mgr.invalidate()
    key, build_fn = _key_and_build(root_deck_id=deck_id, lang=lang)
    card = _next_card_from_queue(key, build_fn)
    counts = _any_cat_counts(deck_id, lang, key)
    counts["by_cat"] = database.count_due_by_category(deck_id, lang=lang)
    return {"card": card, "counts": counts}


def _advance(card_id: int, deck_id: int, cat: str, *, root_deck_id: int | None,
             parent_deck_id: int | None, unfinished_mode: bool, unfinished_scope: str,
             lang: str | None, after: tuple | None = None,
             mgr=None) -> tuple[dict | None, dict]:
    """The next card and the counts for a review context. `after` =
    (updated_card, newly_buried_ids) of a review that just committed: the
    in-memory queue is updated with it first. With the live queues (mgr=None) it
    runs only after the database transaction of the review has committed.
    /api/review/peek calls it inside a transaction that is rolled back, with a
    queue snapshot as `mgr` (#1940)."""
    mgr = _queue_mgr if mgr is None else mgr
    if unfinished_mode:
        next_card = _serve_card(database.get_next_unfinished_card(unfinished_scope, lang=lang))
        return next_card, database.count_unfinished(unfinished_scope, lang=lang)

    if root_deck_id:
        queue_key, build_fn = _key_and_build(root_deck_id=root_deck_id, lang=lang)
    elif parent_deck_id:
        ids = leaf_ids(parent_deck_id, cat, lang=lang)
        queue_key, build_fn = _key_and_build(ids=ids, category=cat,
                                             parent_for_multi=parent_deck_id, lang=lang)
    else:
        queue_key, build_fn = _key_and_build(deck_id=deck_id, category=cat, lang=lang)

    if after is not None:
        mgr.after_review(queue_key, card_id, after[0], after[1])
    next_card = _next_card_from_queue(queue_key, build_fn, mgr)

    if root_deck_id:
        counts = _any_cat_counts(root_deck_id, lang, queue_key, mgr)
        counts["by_cat"] = database.count_due_by_category(root_deck_id, lang=lang)
    elif parent_deck_id:
        counts = database.count_due_multi(ids, cat, root_deck_id=parent_deck_id)
        _attach_by_cat(counts, parent_deck_id, lang)
    else:
        counts = database.count_due(deck_id, cat)
        _attach_by_cat(counts, deck_id, lang)
    return next_card, counts


def _check_client_ids(op_id: str | None, client_session: str | None) -> None:
    if op_id is not None and not _OP_ID_RE.match(op_id):
        raise HTTPException(status_code=400, detail="op_id must be 8-64 characters of A-Z a-z 0-9 _ -")
    if client_session is not None and not _CLIENT_SESSION_RE.match(client_session):
        raise HTTPException(status_code=400,
                            detail="client_session must be 1-64 characters of A-Z a-z 0-9 _ -")


def _review_writes(card_id: int, rating: int, card_before: dict, *,
                   user_response: str | None, duration_ms: int | None,
                   next_note: str | None, conj_ok: int | None,
                   sentence_id: int | None) -> dict:
    """Every database write of one review. Must run inside database.transaction():
    either all of it is stored or none. No in-memory queue changes and no
    background work in here: those happen after the commit."""
    row_before = database.get_card_row(card_id)
    # Sibling state BEFORE anything below touches it: Undo restores from this.
    siblings_before = database.get_sibling_cards(card_id)

    # Persist the free-text "note for next time" the user left on this card
    # (None means "leave the existing note untouched"; "" clears it).
    if next_note is not None:
        database.set_card_note(card_id, next_note)
    updated, log_id = srs.apply_review(card_id, rating, user_response=user_response,
                                       duration_ms=duration_ms)
    deck_id = updated["deck_id"]
    cat     = updated["category"]

    # Conjugation rating (#1395): separate scheduler, never allowed to fail the
    # vocabulary rating that was just saved. It runs in a SAVEPOINT: if it fails,
    # only its own partial writes are rolled back and the review is kept.
    conj_result, conj_undo, conj_error = None, None, None
    if conj_ok is not None and sentence_id is not None:
        try:
            with database.savepoint():
                rec = _record_conjugation(card_before, bool(conj_ok), sentence_id)
            if rec:
                conj_undo = rec.pop("undo")
                conj_result = rec
        except Exception as e:
            logger.exception("conjugation rating failed (card=#%d sentence=#%s)",
                             card_id, sentence_id)
            conj_error = str(e)

    # Apply sibling repulsion: push sibling due dates that are too close to today.
    # Only kicks in when the reviewed card has a long enough interval (> sibling_separation),
    # leaving the initial staggered-introduction phase unaffected.
    preset = database.get_preset_for_deck(deck_id)
    sibling_sep    = preset.get("sibling_separation", 3)
    sibling_factor = preset.get("sibling_factor", 0.2)
    new_interval   = updated.get("interval", 0)
    logger.debug(
        "[sibling_repulsion] triggering for card=#%d  new_interval=%d  sep=%d  factor=%.2f",
        card_id, new_interval, sibling_sep, sibling_factor,
    )
    database.apply_sibling_repulsion(card_id, new_interval, sibling_sep, sibling_factor)

    bury_new, bury_review, bury_learning = database.resolve_bury_flags(preset)
    logger.debug(
        "[preset] deck=%d  bury_quick_mode=%s → new=%s review=%s learning=%s\n"
        "  new_per_day=%d  reviews_per_day=%d  learning_steps=%r\n"
        "  graduating_interval=%d  easy_interval=%d  relearning_steps=%r\n"
        "  new_review_order=%s  new_gather_order=%s  new_sort_order=%s\n"
        "  interday_learning_review_order=%s  review_sort_order=%s\n"
        "  leech_threshold=%d  leech_action=%s  category_order=%s",
        deck_id,
        preset.get("bury_quick_mode"), bury_new, bury_review, bury_learning,
        preset.get("new_per_day", 0), preset.get("reviews_per_day", 0), preset.get("learning_steps", ""),
        preset.get("graduating_interval", 0), preset.get("easy_interval", 0), preset.get("relearning_steps", ""),
        preset.get("new_review_order"), preset.get("new_gather_order"), preset.get("new_sort_order"),
        preset.get("interday_learning_review_order"), preset.get("review_sort_order"),
        preset.get("leech_threshold", 0), preset.get("leech_action"), preset.get("category_order"),
    )
    database.bury_siblings(
        updated["word_id"], cat,
        bury_new=bury_new,
        bury_review=bury_review,
        bury_learning=bury_learning,
    )

    # IDs that bury_siblings() just newly buried — needed to purge them from
    # the in-memory queue so the queue stays consistent with the DB.
    today_str = database.anki_today().isoformat()
    was_buried = {s["id"] for s in siblings_before
                  if s.get("buried_until") is not None and s.get("buried_until") >= today_str}
    siblings_after = database.get_sibling_cards(card_id)
    newly_buried = [
        s["id"] for s in siblings_after
        if s.get("buried_until") == today_str and s["id"] not in was_buried
    ]
    logger.debug(
        "[review] submit card=#%d word=%s cat=%s state=%s→%s\n"
        "  bury_flags: new=%s review=%s learning=%s\n"
        "  siblings_before: %s\n"
        "  siblings_after:  %s\n"
        "  newly_buried:    %s",
        card_id, card_before.get("word_zh"), cat,
        card_before.get("state"), updated.get("state"),
        bury_new, bury_review, bury_learning,
        [(s["id"], s.get("category"), s.get("buried_until")) for s in siblings_before],
        [(s["id"], s.get("category"), s.get("buried_until")) for s in siblings_after],
        newly_buried,
    )

    # Siblings this review changed (repulsion moves due, burying sets buried_until):
    # the pre-review values go into the Undo record.
    after_by_id = {s["id"]: s for s in siblings_after}
    siblings_changed = []
    for s in siblings_before:
        a = after_by_id.get(s["id"])
        if a is None:
            continue
        if a.get("due") != s.get("due") or a.get("buried_until") != s.get("buried_until"):
            siblings_changed.append({
                "id": s["id"],
                "due_before": s.get("due"), "due_after": a.get("due"),
                "buried_before": s.get("buried_until"), "buried_after": a.get("buried_until"),
            })

    state_from = card_before["state"]
    state_to   = updated["state"]
    # A card only counts as "learned" once its interval reaches learned_interval;
    # graduating to 'review' with a shorter interval is still learning.
    learned_threshold = updated.get("learned_interval", 4)
    is_learned = state_to == "review" and (updated.get("interval") or 0) >= learned_threshold
    transition = {
        "from":    state_from,
        "to":      state_to,
        "changed": state_from != state_to,
        "leech":   bool(updated.get("is_leech")) and state_to == "suspended",
        "learned": is_learned,
    }
    result = {"transition": transition, "conj": conj_result}
    if conj_error:
        result["conj_error"] = conj_error

    return {
        "updated": updated, "log_id": log_id, "deck_id": deck_id, "cat": cat,
        "newly_buried": newly_buried, "result": result,
        "undo": {
            "card_row":    row_before,
            "log_id":      log_id,
            "conj_undo":   conj_undo,
            "siblings":    siblings_changed,
            # state right after all writes to this card: Undo refuses when the
            # card was changed since (suspend, reset, newer review)
            "card_row_after": database.get_card_row(card_id),
        },
    }


def _commit_review(card_id: int, rating: int, *, user_response: str | None,
                   duration_ms: int | None, next_note: str | None,
                   conj_ok: int | None, sentence_id: int | None, op_id: str | None,
                   card_version: str | None, client_session: str | None,
                   queue: dict) -> tuple[dict | None, dict | None, dict | None]:
    """The transaction of one rating, shared by /api/review and the MCP server.

    Returns (replay, stale_card, done); exactly one of them is set: the stored
    operation of this op_id, the card when card_version is outdated, or the
    result of _review_writes() plus "card_before". `queue` is the queue context
    kept for Undo (deck_id and category are filled in here). Raises 404 for an
    unknown card."""
    replay = None
    stale_card = None
    done = None
    with database.transaction():
        if op_id:
            replay = database.get_review_operation(op_id)
        if replay is None:
            card_before = database.get_card(card_id)
            if card_before is None:
                raise HTTPException(status_code=404, detail="Card not found")
            if card_version and card_version != database.card_version(card_before):
                stale_card = card_before
            else:
                done = _review_writes(
                    card_id, rating, card_before,
                    user_response=user_response, duration_ms=duration_ms,
                    next_note=next_note, conj_ok=conj_ok, sentence_id=sentence_id)
                done["card_before"] = card_before
                if not op_id:
                    # No op_id (scripts, offline sync): the review is still
                    # undoable, under a server-made id nobody can replay.
                    op_id = "srv_" + datetime.now().strftime("%Y%m%d%H%M%S%f")
                undo = {**done["undo"], "rating": rating, "queue": {
                    **queue, "deck_id": done["deck_id"], "category": done["cat"]}}
                database.insert_review_operation(
                    op_id, card_id, done["log_id"], client_session,
                    done["result"], undo)
    return replay, stale_card, done


class _PeekRollback(Exception):
    """Raised on purpose to roll back the trial review of peek_review()."""


@router.get("/api/review/peek")
def peek_review(card_id: int, rating: int = 3, root_deck_id: int | None = None,
                unfinished_mode: bool = False, parent_deck_id: int | None = None,
                unfinished_scope: str = "unfinished", lang: str | None = None,
                card_version: str | None = None):
    """What /api/review would answer for this rating, without storing it (#1940):
    the frontend loads the card after "Good" in the background.

    The review is played through for real in a transaction that is always rolled
    back, with a copy of the queues. No background work, no review operation. The
    transaction holds the write lock until the rollback (a few milliseconds).
    Interval fuzz is random, so intervals may differ slightly from the real
    rating. 409 stale_card when card_version is outdated."""
    _t0 = time.perf_counter()
    if rating not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="rating must be 1-4")
    mgr = _queue_mgr.snapshot()
    try:
        with database.transaction():
            card_before = database.get_card(card_id)
            if card_before is None:
                raise HTTPException(status_code=404, detail="Card not found")
            if card_version and card_version != database.card_version(card_before):
                raise HTTPException(status_code=409, detail="stale_card")
            done = _review_writes(
                card_id, rating, card_before, user_response=None, duration_ms=None,
                next_note=None, conj_ok=None, sentence_id=None)
            next_card, counts = _advance(
                card_id, done["deck_id"], done["cat"], root_deck_id=root_deck_id,
                parent_deck_id=parent_deck_id, unfinished_mode=unfinished_mode,
                unfinished_scope=unfinished_scope, lang=lang,
                after=(done["updated"], done["newly_buried"]), mgr=mgr)
            raise _PeekRollback
    except _PeekRollback:
        pass
    logger.debug("peek_review: %.0f ms (card=#%d)",
                 (time.perf_counter() - _t0) * 1000, card_id)
    return {"next_card": next_card, "counts": counts,
            "transition": done["result"]["transition"]}


@router.post("/api/review")
def submit_review(card_id: int, rating: int, user_response: str | None = None,
                  root_deck_id: int | None = None, unfinished_mode: bool = False,
                  parent_deck_id: int | None = None, duration_ms: int | None = None,
                  next_note: str | None = None, unfinished_scope: str = "unfinished",
                  lang: str | None = None, conj_ok: int | None = None,
                  sentence_id: int | None = None, op_id: str | None = None,
                  card_version: str | None = None, client_session: str | None = None):
    """Rate a card. All database writes of one review are one transaction (#1748).

    op_id (optional, client UUID): the same op_id again does not review again, it
    answers with the stored result and "replayed": true. The same op_id for a
    different card/rating is a 409 (op_id_conflict).
    card_version (optional): the `version` the client was served; if the card
    changed since, 409 {"detail": "stale_card", "card": <current card>}.
    client_session (optional): the browser tab, scopes Undo."""
    _t0 = time.perf_counter()
    _check_client_ids(op_id, client_session)

    replay, stale_card, done = _commit_review(
        card_id, rating, user_response=user_response, duration_ms=duration_ms,
        next_note=next_note, conj_ok=conj_ok, sentence_id=sentence_id, op_id=op_id,
        card_version=card_version, client_session=client_session,
        queue={"root_deck_id": root_deck_id, "parent_deck_id": parent_deck_id,
               "unfinished_mode": unfinished_mode,
               "unfinished_scope": unfinished_scope, "lang": lang})

    # ---- after the transaction -------------------------------------------------
    if replay is not None:
        stored_undo = json.loads(replay["undo_json"])
        if replay["card_id"] != card_id or stored_undo.get("rating") != rating:
            raise HTTPException(status_code=409, detail="op_id_conflict")
        if replay["undone_at"] and replay.get("undo_outcome") != "skipped":
            # The review was reverted: no review is stored, so "replayed" would lie.
            raise HTTPException(status_code=409, detail="op_undone")
        q = stored_undo.get("queue") or {}
        card_now = database.get_card(card_id)
        next_card, counts = _advance(
            card_id,
            q.get("deck_id") or (card_now or {}).get("deck_id"),
            q.get("category") or (card_now or {}).get("category"),
            root_deck_id=root_deck_id, parent_deck_id=parent_deck_id,
            unfinished_mode=unfinished_mode, unfinished_scope=unfinished_scope, lang=lang)
        logger.info("review replay: card=#%d answered from the stored result", card_id)
        return {"next_card": next_card, "counts": counts,
                **json.loads(replay["response_json"]), "replayed": True}

    if stale_card is not None:
        logger.info("review stale: card=#%d version mismatch, current card returned", card_id)
        return JSONResponse(
            status_code=409,
            content=jsonable_encoder({"detail": "stale_card", "card": _serve_card(stale_card)}))

    updated = done["updated"]
    deck_id = done["deck_id"]
    cat = done["cat"]
    card_before = done["card_before"]

    # Rated Again → regenerate a fresh sentence for this word in the background,
    # so it shows something new when the card reappears in a few minutes.
    # Switchable (issue #714): off means the card keeps its original sentence,
    # which is what you want when the sentence was fine and only the recall failed.
    if rating == 1:
        if again_regen_enabled():
            _spawn_again_regen(card_before)
        else:
            logger.debug("again-regen  word=%s — skipped, switch off",
                         (card_before or {}).get("word_zh"))

    next_card, counts = _advance(
        card_id, deck_id, cat, root_deck_id=root_deck_id, parent_deck_id=parent_deck_id,
        unfinished_mode=unfinished_mode, unfinished_scope=unfinished_scope, lang=lang,
        after=(updated, done["newly_buried"]))

    rating_label = {1: "Again", 2: "Hard", 3: "Good", 4: "Easy"}.get(rating, str(rating))
    ivl = updated["interval"]
    ivl_str = f"{ivl}d" if ivl >= 1 else f"{round(ivl * 1440)}m"
    # Privacy (T71): card id and scheduling only, never the word or its pinyin.
    logger.info(
        "Card #%d  %s → %s  %s  due=%s  ivl=%s  ease=%.2f  lapses=%d",
        card_before["id"],
        card_before["state"], updated["state"],
        rating_label, updated["due"], ivl_str,
        updated["ease"], updated["lapses"],
    )
    # The per-category totals below cost three extra count_due queries per review
    # purely for this log line — only compute them when DEBUG logging is on so a
    # normal review submit stays fast (issue #452).
    if logger.isEnabledFor(logging.DEBUG):
        cat_totals = {
            c: sum(v for v in database.count_due(deck_id, c).values() if isinstance(v, int))
            for c in ("listening", "reading", "creating")
        }
        logger.info(
            "Queue: %d lrn  %d rev  %d new  │ 听=%d  读=%d  创=%d",
            counts["learning"], counts["review"], counts["new"],
            cat_totals["listening"], cat_totals["reading"], cat_totals["creating"],
        )
    else:
        logger.info(
            "Queue: %d lrn  %d rev  %d new",
            counts["learning"], counts["review"], counts["new"],
        )
    if updated.get("state") == "suspended":
        logger.warning(
            "Card #%d SUSPENDED (lapses=%d)",
            card_before["id"], updated["lapses"],
        )
    _elapsed_ms = (time.perf_counter() - _t0) * 1000
    if _elapsed_ms > 300:
        logger.warning("submit_review SLOW: %.0f ms (card=#%d)", _elapsed_ms, card_id)
    else:
        logger.info("submit_review: %.0f ms", _elapsed_ms)
    return {"next_card": next_card, "counts": counts, **done["result"]}


def _record_conjugation(card_before: dict, ok: bool, sentence_id: int) -> dict | None:
    """Rate the conjugation pattern of the sentence the card was shown with
    (#1395). None (with an info log) when there is nothing to rate: no card of a
    language with a verb grammar, switched off, no verb slot, or no pattern for it."""
    import conj_patterns
    import verb_slots

    import verb_grammar
    lang = card_before.get("word_lang") or "zh"
    if not verb_grammar.has(lang):
        logger.info("conj rating skipped: no verb grammar for %s", lang)
        return None
    if not conj_patterns.settings(lang)["enabled"]:
        logger.info("conj rating skipped: switched off")
        return None
    sentence = database.get_story_sentence(sentence_id)
    slot = (sentence or {}).get("verb_slot")
    if not slot:
        logger.info("conj rating skipped: sentence #%s has no verb slot", sentence_id)
        return None
    word = card_before.get("word_zh")
    lemma = verb_slots._slot_lemma(word, lang)
    pat = conj_patterns.slot_pattern(word, slot, lang)
    if not lemma or not pat:
        logger.info("conj rating skipped: no pattern for card #%s / %s",
                    card_before.get("id"), slot)
        return None
    tense, _, person = slot.partition(":")
    return conj_patterns.record(
        lang, pat["key"], conj_patterns.mode_for_category(card_before.get("category")), ok,
        card_id=card_before["id"], sentence_id=sentence_id, slot=slot, lemma=lemma,
        form=verb_slots.target_form(lemma, tense, person, lang))


@router.get("/api/again-regen-enabled")
def get_again_regen_enabled():
    """Whether rating Again auto-regenerates the card's sentence (issue #714)."""
    return {"enabled": again_regen_enabled()}


@router.put("/api/again-regen-enabled")
def put_again_regen_enabled(body: dict):
    """Set the Again → regenerate switch (issue #714). body: {"enabled": bool}.
    Stored server-side because the regeneration itself runs there — a browser-only
    preference would leave the other devices (and the phone) doing something else."""
    enabled = bool(body.get("enabled"))
    database.set_app_setting("again_regen_enabled", "1" if enabled else "0")
    logger.info("again-regen-enabled  set to %s", enabled)
    return {"ok": True, "enabled": enabled}


@router.post("/api/review/requeue")
def requeue_card(card_id: int, root_deck_id: int | None = None,
                 parent_deck_id: int | None = None, unfinished_mode: bool = False,
                 unfinished_scope: str = "unfinished", delay_seconds: int = 60,
                 lang: str | None = None):
    """"New sentence" button: re-show this card ~delay_seconds later WITHOUT any
    scheduling change, and regenerate its sentence in the background.

    Unlike a rating this touches no SRS state (ease/interval/state/lapses/today's
    review count are all untouched). It mirrors /api/review's queue context so the
    card lands back in the same session queue. Returns {next_card, counts} so the
    frontend advances exactly as it does after a rating."""
    card = database.get_card(card_id)
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    deck_id = card["deck_id"]
    cat = card["category"]

    # Background: regenerate one fresh sentence for this word (reuses Again infra).
    _spawn_again_regen(card)

    due = (datetime.now() + timedelta(seconds=delay_seconds)).isoformat(timespec="seconds")

    if unfinished_mode:
        # The unfinished virtual deck isn't backed by an in-memory queue, so there
        # is nothing to soft-requeue into; just advance (regen still happens).
        next_card = _serve_card(database.get_next_unfinished_card(unfinished_scope, lang=lang))
        counts = database.count_unfinished(unfinished_scope, lang=lang)
    elif root_deck_id:
        key, build_fn = _key_and_build(root_deck_id=root_deck_id, lang=lang)
        _queue_mgr.soft_requeue(key, card_id, due)
        next_card = _next_card_from_queue(key, build_fn)
        counts = _any_cat_counts(root_deck_id, lang, key)
        counts["by_cat"] = database.count_due_by_category(root_deck_id, lang=lang)
    elif parent_deck_id:
        ids = leaf_ids(parent_deck_id, cat, lang=lang)
        key, build_fn = _key_and_build(ids=ids, category=cat, parent_for_multi=parent_deck_id, lang=lang)
        _queue_mgr.soft_requeue(key, card_id, due)
        next_card = _next_card_from_queue(key, build_fn)
        counts = database.count_due_multi(ids, cat, root_deck_id=parent_deck_id)
        _attach_by_cat(counts, parent_deck_id, lang)
    else:
        key, build_fn = _key_and_build(deck_id=deck_id, category=cat, lang=lang)
        _queue_mgr.soft_requeue(key, card_id, due)
        next_card = _next_card_from_queue(key, build_fn)
        counts = database.count_due(deck_id, cat)
        _attach_by_cat(counts, deck_id, lang)

    logger.info("requeue  card=#%d cat=%s → re-show at %s (no scheduling change)",
                card_id, cat, due)
    return {"next_card": next_card, "counts": counts}


@router.post("/api/review/undo")
def undo_review(client_session: str | None = None):
    """Undo the newest review that was not undone yet: of this browser session
    (`client_session`), or of the whole account when none is given. The Undo
    record is persisted with the review operation, so it survives a restart.
    404 when there is nothing to undo; 409 card_changed when the card has been
    reviewed again since (undoing would silently drop that newer review)."""
    _check_client_ids(None, client_session)

    gone = False
    changed = False
    with database.transaction():
        op = database.get_latest_undoable_operation(client_session)
        if op is None:
            raise HTTPException(status_code=404, detail="Nothing to undo")
        undo = json.loads(op["undo_json"])
        card_id = op["card_id"]

        card_now = database.get_card_row(card_id)
        if card_now is None:
            # The card was deleted since: nothing to restore. Close the operation
            # so it cannot block the Undo of older ones, and tell the client.
            database.mark_review_operation_undone(op["op_id"], "card_deleted")
            gone = True
        else:
            newest = database.get_newest_review_log_id(card_id)
            after = undo.get("card_row_after")
            if (newest is not None and op["log_id"] is not None and newest > op["log_id"]) or \
               (after is not None and any(card_now.get(c) != after.get(c)
                                          for c in database.REVIEW_CARD_COLUMNS if c in after)):
                # Reviewed again, or changed by another action (suspend, reset)
                # since: nothing is reverted. Close the operation without
                # reverting so it cannot block older Undos forever.
                database.mark_review_operation_undone(op["op_id"], "skipped")
                changed = True
        if not gone and not changed:
            # Restore the card to its pre-review state (incl. learning_again_count,
            # leech markers and the "note for next time")
            database.restore_card_fields(card_id, undo["card_row"])
            if op["log_id"] is not None:
                database.delete_review_log(op["log_id"])
            if undo.get("conj_undo"):
                import conj_patterns
                conj_patterns.undo_record(undo["conj_undo"])

            # Restore what the review did to siblings (due moved by repulsion,
            # buried_until set by burying)
            for sib in undo.get("siblings", []):
                database.restore_sibling_schedule(
                    sib["id"], due_before=sib["due_before"], due_after=sib["due_after"],
                    buried_before=sib["buried_before"], buried_after=sib["buried_after"])
            database.mark_review_operation_undone(op["op_id"])
        remaining = database.count_undoable_operations(client_session)

    # Invalidate ALL queues: the restored card belongs to this queue, but the
    # un-buried siblings may sit in queues of other categories (issue #573).
    _queue_mgr.invalidate()

    if gone:
        raise HTTPException(status_code=409, detail="card_deleted")
    if changed:
        raise HTTPException(status_code=409, detail="card_changed")

    # Return the restored card so the frontend can show it
    restored = _serve_card(database.get_card(card_id))

    q = undo.get("queue") or {}
    deck_id         = q.get("deck_id") or restored["deck_id"]
    cat             = q.get("category") or restored["category"]
    unfinished_mode = q.get("unfinished_mode", False)
    root_deck_id    = q.get("root_deck_id")
    parent_deck_id  = q.get("parent_deck_id")
    lang            = q.get("lang")

    if unfinished_mode:
        counts = database.count_unfinished(q.get("unfinished_scope", "unfinished"), lang=lang)
    elif root_deck_id:
        counts = database.count_due_any_cat(root_deck_id, lang=lang)
        counts["by_cat"] = database.count_due_by_category(root_deck_id, lang=lang)
    elif parent_deck_id:
        ids    = leaf_ids(parent_deck_id, cat, lang=lang)
        counts = database.count_due_multi(ids, cat, root_deck_id=parent_deck_id)
        _attach_by_cat(counts, parent_deck_id, lang)
    else:
        counts = database.count_due(deck_id, cat)
        _attach_by_cat(counts, deck_id, lang)

    logger.info("undo review for card #%s, restored state=%s (stack_size=%d)",
                restored.get("id"), restored["state"], remaining)
    return {"card": restored, "counts": counts, "stack_size": remaining}


@router.post("/api/cards/{card_id}/bury")
def bury_card(card_id: int):
    database.bury_card(card_id)
    return {"ok": True}


@router.post("/api/cards/{card_id}/unbury")
def unbury_card(card_id: int):
    database.unbury_card(card_id)
    return {"ok": True}


@router.get("/api/cards/{card_id}/calendar")
def get_card_calendar(card_id: int):
    return database.get_card_calendar_data(card_id)


@router.get("/api/cards/{card_id}/timeline")
def get_card_timeline(card_id: int):
    return database.get_card_timeline_data(card_id)


# Owner only (#1748, review finding): the reminder mail goes to the owner's
# address (NOTIFY_EMAIL_TO); a member calling it with force=true could flood it.
# The cron job (scripts/due_check.py) authenticates as the owner.
@router.post("/api/review/due-notify-check", dependencies=[Depends(web_auth.require_owner)])
def due_notify_check(force: bool = False):
    """Run one review-reminder check (issue #701). Called by cron every few
    minutes; sends the mail only when today's leftovers are all due at once and
    nothing was sent yet today. Returns the verdict either way — a check that
    decides not to send is a normal outcome, not an error."""
    return review_notify.check_and_notify(force=force)


@router.get("/api/review/due-status")
def due_status():
    """Read-only reminder status, polled by the Android app (#1917). Sends no
    mail and changes nothing; `day` is the Anki day, for the app's dedup."""
    return {**database.due_notification_status(), "day": database.anki_today().isoformat()}


@router.get("/api/sessions")
def list_sessions(lang: str | None = None, limit: int = 60):
    """Recent study sessions, newest first (#1023).

    Derived from review_log by splitting on pauses (database.SESSION_GAP_MINUTES) —
    there is no session table, and inventing one would mean a second bookkeeping
    that drifts from the log the stats already read.
    """
    return {"sessions": database.get_study_sessions(lang=lang, limit=limit)}


@router.post("/api/sentence-question")
def sentence_question(body: dict):
    """Chat with AI about the sentence on a card's back (#853, #1362).

    Body: {sentence_zh, messages?, question?, word_zh?, lang?, template?}.
    `messages` is the chat history (last one from the user); a bare `question`
    is a one-message history. `template` overrides the stored prompt template
    (used by the Settings test with unsaved text).
    """
    sentence_zh = (body.get("sentence_zh") or "").strip()
    if not sentence_zh:
        raise HTTPException(400, "sentence_zh required")
    if ai_disabled():
        raise HTTPException(400, "AI is disabled")

    messages = body.get("messages") or None
    question = (body.get("question") or "").strip()
    if not messages and not question:
        raise HTTPException(400, "question required")
    word_zh = body.get("word_zh")
    lang = body.get("lang") or "zh"
    template = body.get("template")
    if template is not None and not isinstance(template, str):
        raise HTTPException(400, "template must be a string")

    try:
        answer = ai.ask_about_sentence(sentence_zh, messages=messages, question=question,
                                       word_zh=word_zh, lang=lang, template=template)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.error("sentence_question failed (%d chars): %s", len(sentence_zh or ""),
                     type(e).__name__)
        logger.debug("sentence_question failure detail: %s", e)
        raise HTTPException(500, str(e))

    return {"answer": answer}


def _sentence_prompt_payload() -> dict:
    current = ai.get_sentence_question_template()
    return {
        "template": current,
        "default": ai.DEFAULT_SENTENCE_QUESTION_TEMPLATE,
        "is_custom": current != ai.DEFAULT_SENTENCE_QUESTION_TEMPLATE,
        "variables": ["{language}", "{sentence}", "{word}"],
    }


@router.get("/api/sentence-question/prompt")
def get_sentence_question_prompt():
    return _sentence_prompt_payload()


@router.put("/api/sentence-question/prompt")
def put_sentence_question_prompt(body: dict):
    template = body.get("template")
    if not isinstance(template, str) or not template.strip():
        raise HTTPException(400, "template required")
    database.set_app_setting(ai.SENTENCE_QUESTION_SETTING, template)
    return _sentence_prompt_payload()


@router.delete("/api/sentence-question/prompt")
def delete_sentence_question_prompt():
    # Empty value = built-in default (there is no delete helper in database/)
    database.set_app_setting(ai.SENTENCE_QUESTION_SETTING, "")
    return _sentence_prompt_payload()
