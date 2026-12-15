"""Which card of a word wins when several of its cards are due on the same day.

Siblings (the word's listening/reading/creating cards and - Spanish/French -
the verb's form cards, see database/siblings.py) bury each other: the card that
is reviewed first keeps its day, the others move to tomorrow. Until now the
winner was fixed: listening, then reading, then creating. Daniel wants creating
to win in every language and to be able to change it per language.

Setting: app_settings['sibling_priority'] = {"zh": "creating,listening,reading", ...}
Missing language / broken value = DEFAULT_ORDER.

The rank a card gets (lower wins):
  1. learning/relearn before everything (a card in its learning steps is never
     pushed away by a sibling - unchanged from before)
  2. category in the language's priority order
  3. review before new
  4. card id
"""
import json

from .stories import get_app_setting, set_app_setting

CATEGORIES = ("creating", "listening", "reading")
DEFAULT_ORDER = ("creating", "listening", "reading")
_KEY = "sibling_priority"

__all__ = ["DEFAULT_ORDER", "get_sibling_priority", "set_sibling_priority",
           "sibling_category_ranks", "sibling_rank", "CategoryRanks"]


def _parse(raw) -> tuple[str, ...] | None:
    if isinstance(raw, str):
        raw = [p.strip() for p in raw.split(",")]
    if not isinstance(raw, (list, tuple)):
        return None
    order = tuple(raw)
    if sorted(order) != sorted(CATEGORIES):
        return None
    return order


def _load_all() -> dict:
    try:
        data = json.loads(get_app_setting(_KEY) or "{}")
    except Exception:  # broken JSON / no table yet: defaults, never break the queue
        return {}
    return data if isinstance(data, dict) else {}


def get_sibling_priority(lang: str | None) -> tuple[str, ...]:
    """Category order for `lang` (first = wins)."""
    return _parse(_load_all().get(lang or "zh")) or DEFAULT_ORDER


def set_sibling_priority(lang: str, order) -> tuple[str, ...]:
    """Store the order for one language. ValueError on anything but a
    permutation of the three categories."""
    parsed = _parse(order)
    if parsed is None:
        raise ValueError("order must list creating, listening and reading once each")
    data = _load_all()
    data[lang] = ",".join(parsed)
    set_app_setting(_KEY, json.dumps(data))
    return parsed


def sibling_category_ranks(lang: str | None) -> dict[str, int]:
    return {c: i for i, c in enumerate(get_sibling_priority(lang))}


class CategoryRanks(dict):
    """lang -> sibling_category_ranks(lang), read from app_settings once per lang.

    The callers loop over hundreds of cards. They used to write
    `ranks.setdefault(lg, sibling_category_ranks(lg))`, but setdefault evaluates
    its argument every time - one app_settings query per card, which made every
    review submit ~0.4 s slower."""

    def __missing__(self, lang):
        ranks = self[lang] = sibling_category_ranks(lang)
        return ranks


def sibling_rank(state: str, category: str, card_id: int, cat_ranks: dict) -> tuple:
    """Sort key: the sibling with the smallest key keeps its day."""
    learning = 0 if state in ("learning", "relearn") else 1
    review_new = 0 if state in ("learning", "relearn", "review") else 1
    return (learning, cat_ranks.get(category, 9), review_new, card_id)
