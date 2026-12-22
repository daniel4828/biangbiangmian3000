import os

import account_context
import database
from offline import is_offline
from .queue_manager import QueueManager

# Set DISABLE_AI=1 in run.dev.sh to skip story generation during development.
_DISABLE_AI_ENV = os.getenv("DISABLE_AI", "").lower() in ("1", "true", "yes")


def ai_disabled() -> bool:
    """True when no AI call may be made.

    A function rather than a constant because LOCAL_MODE decides this at
    request time: the laptop has AI while the Wi-Fi is up and loses it when
    the network goes away, with no restart in between (#625).
    """
    return _DISABLE_AI_ENV or is_offline()

# Pseudo language of the cross-language "🌐 Languages" session (#1378): every
# enabled language reviewed together with one story. Travels as the `lang`
# query param. Same literal as database.cards.MULTI_LANG.
MULTI_LANG = "multi"

class _AccountQueueManager:
    """Thin proxy with the QueueManager API: every call goes to the QueueManager
    of the CURRENT account (#1748, T40). Queue keys contain deck ids and card
    ids, which are per database and collide between accounts, so one shared
    QueueManager would serve Alice's cards to Ben. invalidate() therefore only
    discards the current account's queues. In multi-user mode without an
    account every call raises NoAccountError (fail closed)."""

    def __init__(self) -> None:
        self._managers = account_context.AccountScoped(QueueManager)

    def get_next(self, key, build_fn, today, now):
        return self._managers.get().get_next(key, build_fn, today, now)

    def after_review(self, key, card_id, updated, buried_sibling_ids=None):
        return self._managers.get().after_review(key, card_id, updated, buried_sibling_ids)

    def discard_everywhere(self, card_ids):
        return self._managers.get().discard_everywhere(card_ids)

    def soft_requeue(self, key, card_id, due):
        return self._managers.get().soft_requeue(key, card_id, due)

    def count_new(self, key):
        return self._managers.get().count_new(key)

    def new_ids(self, key):
        return self._managers.get().new_ids(key)

    def ensure_new_ids(self, key, build_fn, today, now):
        return self._managers.get().ensure_new_ids(key, build_fn, today, now)

    def invalidate(self, key=None):
        return self._managers.get().invalidate(key)

    def clear_all(self) -> None:
        """Drop every account's queues (tests, shutdown)."""
        self._managers.clear_all()


# Shared proxy — imported by review.py and browse.py; keeps the old public name.
queue_mgr = _AccountQueueManager()


def leaf_ids(deck_id: int, category: str, lang: str | None = None) -> list[int]:
    """If deck is a parent (no category), return descendant leaf IDs (optionally lang-filtered); else [deck_id].

    Lang filtering only applies to descendant expansion — a direct category-leaf deck
    is always returned as-is even if its own lang differs from the requested lang.
    """
    deck = database.get_deck(deck_id)
    if deck["category"] is None:
        return database.get_descendant_leaf_deck_ids(deck_id, category, lang=lang)
    return [deck_id]
