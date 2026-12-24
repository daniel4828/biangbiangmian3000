"""New cards per day with three scopes (#1942), like Anki's Daily Limits.

"All decks" is the preset's new_per_day (unchanged). On top of it every deck and
every language row of the home page can have, per category:

    deck_limit   "This deck"   stays until it is cleared
    today_limit  "Today only"  counts only while today_date is the Anki day

The effective number is today ?? deck ?? preset. A parent deck is a gate: a
session opened from it hands out at most its number, and never more than the
decks inside give.

Scopes: 'deck:<id>' and 'lang:<code>' (the home page's language rows are the
shared root All filtered by language, not decks of their own). A category leaf
("X · Listening") is only shown as a pill of its parent X, so it takes X's number.
"""
from functools import cached_property

from .core import get_db, anki_today

__all__ = ["load_new_limits", "effective_new_limits", "NewCardGates", "clamp_new_by_gates",
           "cap_new_cards_by_gates", "has_new_gates", "get_new_limits", "set_new_limit"]

_CATEGORIES = ("listening", "reading", "creating")
_MAX = 9999


def load_new_limits(conn=None) -> dict[tuple[str, str], int]:
    """{(scope, category): number} of everything set and valid today."""
    own = conn is None
    if own:
        conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM new_card_limits").fetchall()
    finally:
        if own:
            conn.close()
    if not rows:
        return {}
    today = anki_today().isoformat()
    out = {}
    for r in rows:
        value = r["deck_limit"]
        if r["today_limit"] is not None and r["today_date"] == today:
            value = r["today_limit"]
        if value is not None:
            out[(r["scope"], r["category"])] = value
    return out


def _is_all(deck) -> bool:
    return deck["parent_id"] is None and deck["name"] == "All"


def _scopes(conn, deck_ids) -> dict[int, str]:
    """{deck_id: scope whose number replaces the deck's preset number}."""
    ids = list(deck_ids)
    if not ids:
        return {}
    rows = conn.execute(
        f"""SELECT d.id, d.name, d.parent_id, d.category, COALESCE(d.lang, 'zh') AS lang,
                   p.name AS parent_name, p.parent_id AS grandparent_id
            FROM decks d LEFT JOIN decks p ON p.id = d.parent_id
            WHERE d.id IN ({",".join("?" * len(ids))})""", ids).fetchall()
    out = {}
    for r in rows:
        under_all = r["parent_name"] == "All" and r["grandparent_id"] is None
        if _is_all(r):
            out[r["id"]] = f"lang:{r['lang']}"
        elif r["category"] and r["parent_id"] and not under_all:
            out[r["id"]] = f"deck:{r['parent_id']}"
        else:
            out[r["id"]] = f"deck:{r['id']}"
    return out


def effective_new_limits(conn, deck_ids, category: str) -> dict[int, int]:
    """{deck_id: number} for the decks whose preset number is replaced."""
    limits = {scope: n for (scope, cat), n in load_new_limits(conn).items() if cat == category}
    if not limits:
        return {}
    return {d: limits[s] for d, s in _scopes(conn, deck_ids).items() if s in limits}


class NewCardGates:
    """The gates between a session's root deck and its leaves. One instance per
    request: the home page asks for every parent deck, so all data is read once."""

    def __init__(self):
        self._done: dict[tuple[int, str], int] = {}

    @cached_property
    def limits(self) -> dict:
        return load_new_limits()

    @cached_property
    def _decks(self) -> dict:
        conn = get_db()
        rows = conn.execute(
            "SELECT id, name, parent_id, COALESCE(lang, 'zh') AS lang FROM decks").fetchall()
        conn.close()
        return {r["id"]: r for r in rows}

    def _introduced(self, leaf_ids, category: str) -> int:
        from .cards import _new_done_today_bulk
        missing = [d for d in leaf_ids if (d, category) not in self._done]
        if missing:
            found = _new_done_today_bulk(missing, category)
            for d in missing:
                self._done[(d, category)] = found.get(d, 0)
        return sum(self._done[(d, category)] for d in leaf_ids)

    def _members(self, root_id, leaf_ids, category: str) -> dict[str, tuple[int, list]]:
        """{scope: (levels above the root, member leaves)}."""
        out: dict[str, tuple[int, list]] = {}
        if root_id is None or not any(cat == category for _, cat in self.limits):
            return out
        for leaf in leaf_ids:
            path, cur, seen = [], self._decks.get(leaf), set()
            while cur is not None and cur["id"] != root_id and cur["id"] not in seen:
                seen.add(cur["id"])
                cur = self._decks.get(cur["parent_id"])
                if cur is not None:
                    path.append(cur)
            if not path or path[-1]["id"] != root_id:
                continue
            for i, deck in enumerate(path):
                scope = (f"lang:{self._decks[leaf]['lang']}" if _is_all(deck)
                         else f"deck:{deck['id']}")
                if (scope, category) in self.limits:
                    out.setdefault(scope, (len(path) - i, []))[1].append(leaf)
        return out

    def gates(self, root_id, leaf_ids, category: str) -> list[tuple[frozenset, int]]:
        """[(member leaves, new cards still allowed today)], innermost first."""
        members = self._members(root_id, leaf_ids, category)
        return [(frozenset(ids),
                 max(0, self.limits[(scope, category)] - self._introduced(ids, category)))
                for scope, (_, ids) in sorted(members.items(), key=lambda m: -m[1][0])]


def clamp_new_by_gates(per_deck: dict, gates: list) -> dict:
    """{deck_id: new cards} after the gates; same total as cap_new_cards_by_gates()."""
    out = dict(per_deck)
    for ids, remaining in gates:
        for d in out:
            if d in ids:
                out[d] = min(out[d], remaining)
                remaining -= out[d]
    return out


def cap_new_cards_by_gates(cards: list, gates: list) -> list:
    """Keep new cards in order while every gate above them has room. The gates
    are nested, so taking greedily also gives the largest possible number."""
    if not gates:
        return cards
    left = [n for _, n in gates]
    out = []
    for c in cards:
        if c["state"] == "new":
            mine = [i for i, (ids, _) in enumerate(gates) if c["deck_id"] in ids]
            if any(left[i] <= 0 for i in mine):
                continue
            for i in mine:
                left[i] -= 1
        out.append(c)
    return out


def has_new_gates(root_id, leaf_ids, category: str) -> bool:
    """Is there a gate above the leaves' own number? A session with a single leaf
    otherwise skips everything its parents say."""
    g = NewCardGates()
    members = g._members(root_id, leaf_ids, category)
    if not members:
        return False
    conn = get_db()
    own = set(_scopes(conn, leaf_ids).values())
    conn.close()
    return bool(set(members) - own)


# ── Reading and writing the table in the options dialog ─────────────────────

def _resolve(conn, deck_id, lang) -> tuple[str, int, str]:
    """(scope, deck the preset number comes from, language)."""
    if (deck_id is None) == (lang is None):
        raise ValueError("Give either deck_id or lang")
    if lang is None:
        scope = _scopes(conn, [deck_id]).get(deck_id)
        if scope is None:
            raise LookupError("Deck not found")
        if scope.startswith("deck:"):
            own = int(scope[5:])
            row = conn.execute("SELECT COALESCE(lang, 'zh') AS lang FROM decks WHERE id = ?",
                               (own,)).fetchone()
            return scope, own, row["lang"]
        lang = scope[5:]
    root = conn.execute("SELECT id FROM decks WHERE name = 'All' AND parent_id IS NULL "
                        "AND deleted_at IS NULL").fetchone()
    if root is None:
        raise LookupError("No decks yet")
    return f"lang:{lang}", root["id"], lang


def _preset_number(conn, scope: str, deck_id: int, lang: str, category: str,
                   create: bool = False) -> tuple[int, int, int, str]:
    """(preset id, number for this category, the preset's own number, preset name)."""
    from languages import DEFAULT_LANG
    from .presets import (effective_preset_id_sql, get_category_binding,
                          get_lang_preset, get_default_preset)
    if scope.startswith("lang:") and lang != DEFAULT_LANG:
        # Same source as get_lang_new_per_day(): the binding, else the language's preset.
        pid = get_category_binding(lang, category)
        if pid is None:
            pid = (get_lang_preset(lang, create=create) or get_default_preset())["id"]
    else:
        pid = conn.execute(
            f"SELECT {effective_preset_id_sql('d', '?')} AS pid FROM decks d WHERE d.id = ?",
            (category, deck_id)).fetchone()["pid"]
    row = conn.execute(
        """SELECT p.name, p.new_per_day AS base, o.new_per_day AS ov FROM deck_presets p
           LEFT JOIN preset_category_overrides o ON o.preset_id = p.id AND o.category = ?
           WHERE p.id = ?""", (category, pid)).fetchone()
    return pid, row["ov"] if row["ov"] is not None else row["base"], row["base"], row["name"]


def get_new_limits(deck_id: int | None = None, lang: str | None = None) -> dict:
    """The table of one deck or language row: a line per enabled category."""
    from .cards import _leaf_decks_with_category
    from .sibling_priority import get_sibling_priority
    conn = get_db()
    try:
        scope, root, lang = _resolve(conn, deck_id, lang)
        leaves = _leaf_decks_with_category(root, lang=lang if scope.startswith("lang:") else None)
        used = {cat for _, cat in leaves}
        stored = {r["category"]: r for r in conn.execute(
            "SELECT * FROM new_card_limits WHERE scope = ?", (scope,))}
        today = anki_today().isoformat()
        rows = []
        for cat in get_sibling_priority(lang):
            if cat not in used:
                continue
            _, preset, _, name = _preset_number(conn, scope, root, lang, cat)
            r = stored.get(cat)
            deck_n = r["deck_limit"] if r else None
            today_n = r["today_limit"] if r and r["today_date"] == today else None
            rows.append({"category": cat, "preset": preset, "preset_name": name,
                         "deck": deck_n, "today": today_n,
                         "effective": next(n for n in (today_n, deck_n, preset) if n is not None)})
        return {"scope": scope, "lang": lang, "rows": rows}
    finally:
        conn.close()


def set_new_limit(category: str, kind: str, value: int | None,
                  deck_id: int | None = None, lang: str | None = None) -> None:
    """kind: 'preset' (every deck using it), 'deck' or 'today'. None clears."""
    if category not in _CATEGORIES:
        raise ValueError("Invalid category")
    if kind not in ("preset", "deck", "today"):
        raise ValueError("Invalid scope")
    if value is None:
        if kind == "preset":
            raise ValueError("The preset needs a number")
    elif type(value) is not int or not 0 <= value <= _MAX:
        raise ValueError(f"value must be a whole number from 0 to {_MAX}")
    conn = get_db()
    try:
        scope, root, lang = _resolve(conn, deck_id, lang)
        if kind == "preset":
            from .presets import set_category_override
            pid, _, base, _ = _preset_number(conn, scope, root, lang, category, create=True)
            # Only this category changes; other languages and categories keep the base.
            set_category_override(pid, category, {"new_per_day": None if value == base else value})
            return
        conn.execute("INSERT OR IGNORE INTO new_card_limits (scope, category) VALUES (?, ?)",
                     (scope, category))
        if kind == "deck":
            conn.execute("UPDATE new_card_limits SET deck_limit = ? WHERE scope = ? AND category = ?",
                         (value, scope, category))
        else:
            conn.execute("UPDATE new_card_limits SET today_limit = ?, today_date = ? "
                         "WHERE scope = ? AND category = ?",
                         (value, None if value is None else anki_today().isoformat(),
                          scope, category))
        conn.execute("DELETE FROM new_card_limits WHERE deck_limit IS NULL AND today_limit IS NULL")
        conn.commit()
    finally:
        conn.close()
