"""Persistent per-session card queues — Anki v3-style two-queue architecture.

Without this module the interleaving computed by _interleave_cards() is
discarded after every card review because get_due_cards() is called fresh each
time.  That means new cards always end up behind all review cards and
new_review_order="mixed" is silently broken.

This module fixes the problem by building the queue ONCE per session day and
keeping it in memory:

  main          — deque of card IDs in pre-interleaved order
                  (interday learning + review + new, mixed at build time)
  intraday_learning — deque of {id, due} for learning/relearn cards that are
                  due today (identified by an ISO datetime with "T" in due).
                  These are checked by timestamp before every card.

After each review:
  - If the card became learning/relearn with a same-day due → pop from main /
    intraday, re-insert into intraday sorted by due.
  - Otherwise → popleft from main, remove from intraday if it was there.

The queue is invalidated (rebuilt on next access) when:
  - The Anki day changes (built_date != anki_today()).
  - An undo operation restores a card to a previous state.
  - The queue is exhausted (main is empty and intraday has nothing due).
"""

from __future__ import annotations

import logging
from collections import deque

logger = logging.getLogger(__name__)


class SessionQueue:
    def __init__(
        self,
        main_ids: list[int],
        intraday: list[dict],
        built_date: str,
        new_ids: set[int] | None = None,
    ) -> None:
        self.main = deque(main_ids)          # card IDs, pre-interleaved
        self.intraday = deque(intraday)      # [{id, due}, ...], sorted by due
        # Soft requeues from the "new sentence" button: re-show a card at a
        # timestamp WITHOUT touching its DB scheduling state. Purely in-memory.
        self.requeued = deque()              # [{id, due}, ...], sorted by due
        self.built_date = built_date
        # Cards that were still new when the queue was built and that the queue
        # will still serve (#1738). The header's "new" count reads this instead
        # of re-running the whole any-cat selection after every review, which
        # took 1-2 s with a few hundred daily decks.
        self.new_ids = set(new_ids or ())


class QueueManager:
    """Manages per-session queues keyed by (mode, deck/ids, category)."""

    def __init__(self) -> None:
        self._queues: dict[tuple, SessionQueue] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def snapshot(self) -> "QueueManager":
        """Independent copy of all queues (#1940): the Good peek plays a review
        through on it, so the real queues stay untouched."""
        copy = QueueManager()
        # list() first: another request may add or drop a queue while we copy.
        for key, q in list(self._queues.items()):
            dup = SessionQueue(list(q.main), [dict(e) for e in q.intraday],
                               q.built_date, new_ids=set(q.new_ids))
            dup.requeued = deque(dict(e) for e in q.requeued)
            copy._queues[key] = dup
        return copy

    def get_next(
        self,
        key: tuple,
        build_fn,
        today: str,
        now: str,
    ) -> int | None:
        """Return the ID of the highest-priority card.

        Builds (or rebuilds) the queue if stale.  Checks intraday_learning
        first; if nothing is due right now, returns main[0].
        """
        rebuilt = False
        if key not in self._queues or self._queues[key].built_date != today:
            self._build(key, build_fn, today, now)
            rebuilt = True

        q = self._queues[key]

        # Intraday learning card due right now?
        due_now = next(
            (e for e in q.intraday if e["due"] <= now),
            None,
        )
        # Soft-requeued card (from the "new sentence" button) due right now?
        requeue_now = next(
            (e for e in q.requeued if e["due"] <= now),
            None,
        )

        if due_now:
            result = due_now["id"]
            source = "intraday"
        elif requeue_now:
            result = requeue_now["id"]
            source = "requeued"
        elif q.main:
            result = q.main[0]
            source = "main"
        elif q.requeued:
            # Nothing else to show, but a soft-requeued card is still pending.
            # Show the soonest one now (rather than ending the session) so the
            # requeue isn't lost when it was the last remaining card.
            result = q.requeued[0]["id"]
            source = "requeued_early"
        else:
            result = None
            source = "empty"
            # Invalidate so the next access rebuilds — intraday learning cards
            # reviewed earlier may have become due again since the queue drained.
            self._queues.pop(key, None)

        logger.debug(
            "=== [QueueMgr] 取下一张卡 (get_next) ===\n"
            "  key=%s  rebuilt=%s  → 发出 #%s (来源: %s)\n"
            "  [主队列头部 main[0:8]] = %s\n"
            "  [日内学习队列 intraday（已到期的插队卡，仅前4条）] = %s\n"
            "  now=%s",
            key, rebuilt, result, source,
            list(q.main)[:8],
            [{"id": e["id"], "due": e["due"]} for e in list(q.intraday)[:4]],
            now,
        )
        return result

    def after_review(
        self,
        key: tuple,
        card_id: int,
        updated: dict,
        buried_sibling_ids: list[int] | None = None,
    ) -> None:
        """Update the queue after a card has been reviewed.

        - If the card entered learning/relearn with a same-day timestamp,
          remove it from main (if present) and (re)insert into intraday.
        - Otherwise pop it from the front of main (it was just answered) and
          remove it from intraday if it happened to be there.
        - buried_sibling_ids: card IDs that bury_siblings() just buried in the
          DB.  Burying is global state, so they are removed from ALL cached
          queues — not just this one — or a queue built earlier for another
          category would still serve them (issue #573).
        """
        if buried_sibling_ids:
            self.discard_everywhere(buried_sibling_ids)

        if key not in self._queues:
            logger.debug("[QueueMgr] after_review key=%s — queue not found, skipping", key)
            return

        q = self._queues[key]
        q.new_ids.discard(card_id)   # answered: no longer a new card
        new_state = updated.get("state", "")
        new_due   = updated.get("due", "")
        becomes_intraday = new_state in ("learning", "relearn") and "T" in new_due

        main_before = list(q.main)[:10]

        # Remove from main front if this was the card we just answered
        if q.main and q.main[0] == card_id:
            q.main.popleft()
            removed_from = "main[0]"
        else:
            new_main = deque(cid for cid in q.main if cid != card_id)
            removed_from = f"main[deeper] (was at pos {list(q.main).index(card_id) if card_id in q.main else 'not found'})"
            q.main = new_main

        # Remove from intraday
        intraday_before = [e["id"] for e in q.intraday]
        q.intraday = deque(e for e in q.intraday if e["id"] != card_id)

        # A real review supersedes any pending soft requeue for this card.
        q.requeued = deque(e for e in q.requeued if e["id"] != card_id)

        # Re-insert into intraday if it became a same-day learning card
        if becomes_intraday:
            entries = list(q.intraday) + [{"id": card_id, "due": new_due}]
            q.intraday = deque(sorted(entries, key=lambda e: e["due"]))

        logger.debug(
            "[QueueMgr] after_review key=%s card=#%d → state=%s due=%s\n"
            "  removed_from: %s   becomes_intraday=%s\n"
            "  buried_sibling_ids=%s (removed from ALL queues)\n"
            "  main before[0:10]=%s\n"
            "  main after [0:8] =%s\n"
            "  intraday before=%s\n"
            "  intraday after =%s",
            key, card_id, new_state, new_due,
            removed_from, becomes_intraday,
            buried_sibling_ids,
            main_before,
            list(q.main)[:8],
            intraday_before,
            [e["id"] for e in q.intraday],
        )

    def discard_everywhere(self, card_ids) -> None:
        """Remove the given card IDs from every cached queue.

        Used for state changes that are global rather than per-session —
        e.g. a card buried/suspended in the DB must stop being served by
        every queue that was built before the change (issue #573).
        """
        remove_set = set(card_ids)
        if not remove_set:
            return
        for key, q in self._queues.items():
            removed = [cid for cid in q.main if cid in remove_set] + \
                      [e["id"] for e in q.intraday if e["id"] in remove_set] + \
                      [e["id"] for e in q.requeued if e["id"] in remove_set]
            if not removed:
                continue
            q.main = deque(cid for cid in q.main if cid not in remove_set)
            q.intraday = deque(e for e in q.intraday if e["id"] not in remove_set)
            q.requeued = deque(e for e in q.requeued if e["id"] not in remove_set)
            q.new_ids -= remove_set
            logger.debug(
                "[QueueMgr] discard_everywhere key=%s removed=%s", key, removed,
            )

    def soft_requeue(self, key: tuple, card_id: int, due: str) -> bool:
        """Re-show a card at `due` WITHOUT changing its DB scheduling state.

        Backs the "new sentence" button: the card is pulled from its current
        position and parked in the in-memory `requeued` deque (sorted by due), so
        it reappears around `due` while the user reviews other cards meanwhile.
        Returns False if there is no live queue for this key (nothing to do).
        """
        if key not in self._queues:
            logger.debug("[QueueMgr] soft_requeue key=%s — queue not found, skipping", key)
            return False
        q = self._queues[key]
        # Pull the card out of wherever it currently sits.
        q.main = deque(cid for cid in q.main if cid != card_id)
        q.intraday = deque(e for e in q.intraday if e["id"] != card_id)
        q.requeued = deque(e for e in q.requeued if e["id"] != card_id)
        # Park it in requeued, kept sorted by due so requeued[0] is the soonest.
        entries = list(q.requeued) + [{"id": card_id, "due": due}]
        q.requeued = deque(sorted(entries, key=lambda e: e["due"]))
        logger.debug(
            "[QueueMgr] soft_requeue key=%s card=#%d due=%s → requeued=%s",
            key, card_id, due, [(e["id"], e["due"]) for e in q.requeued],
        )
        return True

    def count_new(self, key: tuple) -> int | None:
        """New cards this queue will still serve, or None without a live queue
        for `key` (caller falls back to counting from the database)."""
        ids = self.new_ids(key)
        return None if ids is None else len(ids)

    def new_ids(self, key: tuple) -> set[int] | None:
        """IDs of the new cards this queue will still serve, or None without a
        live queue for `key`."""
        q = self._queues.get(key)
        if q is None:
            return None
        live = set(q.main) | {e["id"] for e in q.intraday} | {e["id"] for e in q.requeued}
        return q.new_ids & live

    def invalidate(self, key: tuple | None = None) -> None:
        """Discard one queue (or all queues) so the next access rebuilds."""
        if key is not None:
            logger.debug("[QueueMgr] invalidate key=%s", key)
            self._queues.pop(key, None)
        else:
            logger.debug("[QueueMgr] invalidate ALL queues (%d)", len(self._queues))
            self._queues.clear()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build(self, key: tuple, build_fn, today: str, now: str = "") -> None:
        """Call build_fn() and split the result into intraday / main.

        When build_fn's output is story-ordered (News-flow session, issue #462),
        learning cards whose timestamp has already passed stay in main at their
        story position instead of jumping the queue — only future timestamps
        (e.g. the 10-minute re-show after Again) go intraday.
        """
        cards = build_fn()
        story_ordered = any(c.get("_story_ordered") for c in cards)
        mix_ordered = any(c.get("_mix_ordered") for c in cards)  # #1694

        def _is_intraday(c: dict) -> bool:
            if c["state"] not in ("learning", "relearn") or "T" not in c.get("due", ""):
                return False
            if (story_ordered or mix_ordered) and now and c["due"] <= now:
                return False
            return True

        intraday = [
            {"id": c["id"], "due": c["due"]}
            for c in cards
            if _is_intraday(c)
        ]
        main_ids = [c["id"] for c in cards if not _is_intraday(c)]

        self._queues[key] = SessionQueue(
            main_ids, intraday, today,
            new_ids={c["id"] for c in cards if c.get("state") == "new"})

        logger.debug(
            "=== [QueueMgr] 队列构建 (_build) ===\n"
            "  key=%s  today=%s  共 %d 张卡\n"
            "  [主队列 main — 交错排列后，埋藏卡已排除] (%d 张，仅显示前20): %s\n"
            "  [日内学习队列 intraday — 今日内有具体时间戳、需插队的卡] (%d 张): %s\n"
            "  [完整排序顺序 — 状态→类别→due，new/learning已交错] (id, state, cat, due):\n%s",
            key, today, len(cards),
            len(main_ids), main_ids[:20],
            len(intraday), [(e["id"], e["due"]) for e in intraday],
            "\n".join(
                f"    #{c['id']:5d}  {c['state']:8s}  {c.get('category','?'):10s}  "
                f"{c.get('due','?')}  {c.get('word_zh','')}"
                for c in cards[:30]
            ),
        )
