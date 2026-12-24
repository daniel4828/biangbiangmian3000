import logging

import database
import languages
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from offline import LOCAL_MODE, OFFLINE_MODE, is_offline
from .utils import queue_mgr

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _flatten(tree: list) -> list:
    result = []
    for node in tree:
        result.append(node)
        result.extend(_flatten(node.get("children", [])))
    return result


def _leaf_pairs(deck: dict) -> list[tuple[int, str]]:
    """All (id, category) tuples for leaf descendants that have a category.

    Leaves are skipped when their preset disables their own category, so
    parent badges and all-suspended flags ignore the hidden category.
    """
    result = []
    for child in deck.get("children", []):
        if not child.get("children"):
            cat = child.get("category")
            if cat and child.get(f"{cat}_enabled", 1):
                result.append((child["id"], cat))
        else:
            result.extend(_leaf_pairs(child))
    return result


def _filter_tree_by_lang(tree: list, lang: str) -> list:
    """Recursively keep decks whose own lang matches, or that have a matching
    descendant (so aggregating parents like 'All' survive when they contain a
    matching child, even though the parent row's own lang column is 'zh')."""
    result = []
    for node in tree:
        children = _filter_tree_by_lang(node.get("children", []), lang)
        own_match = (node.get("lang") or "zh") == lang
        if own_match or children:
            new_node = {**node, "children": children}
            result.append(new_node)
    return result


# The three category switches (issue #898). They live on a deck preset, but the
# aggregating root 'All' is a *single* deck row that every language tab shows
# (see _filter_tree_by_lang above), so its preset's switches would otherwise be
# shared: turning Creating on under Français turned it on under 中文 too.
# Under a language tab they are read from / written to that language's own
# preset instead (#806 gave every non-zh tree one). Deliberately only these
# three: they answer "which review modes does this language have", a view
# question. The scheduling fields stay on the deck's own preset — see #629 in
# CLAUDE.md for what editing the wrong preset costs.
_CATEGORY_SWITCHES = ("reading_enabled", "listening_enabled", "creating_enabled")


def _lang_switch_preset(deck_id: int, lang: str | None, create: bool = False) -> dict | None:
    """Preset owning this deck's category switches while viewed under `lang`.

    None means "the deck's own preset", and that is Chinese only: every zh deck
    hangs off preset id=2, which is also what the untabbed (lang=None) view
    edits, so its behavior stays byte-identical.

    Every other language reads and writes these three switches on its *own*
    preset regardless of what the deck happens to be bound to (#915). #898
    routed by `get_deck_lang(deck_id) != lang`, which only covered the shared
    aggregating root 'All' — the decks inside the Français tree matched their
    tab and therefore fell through to their own preset, and in production that
    preset is still id=2 (`_ensure_lang_preset` from #806 only fires when a
    deck is *created*, so everything predating it was never migrated). Result:
    flipping Creating under 中文 flipped it under Français too, the exact bug
    #898 was meant to kill. Routing by language alone cannot regress that way.
    """
    if not lang or lang == languages.DEFAULT_LANG:
        return None
    return database.get_lang_preset(lang, create=create)


def _attach_counts(flat_decks: list) -> None:
    """Compute due counts for all decks using bulk queries (O(1) DB round-trips)."""
    all_counts, susp_flags = database.count_due_all_decks()
    # The review header counts a young review card as learning (#1907).
    for c in all_counts.values():
        young = c.pop("learning_young", 0)
        c["review"] -= young
        c["learning"] += young
    empty = {"new": 0, "learning": 0, "review": 0, "learning_future": 0, "learning_soon": 0,
             "learning_soon_first_min": None, "learning_soon_last_min": None}
    # These two are minute-offsets, not counts — summing them across leaves is
    # meaningless, they get combined separately (min of firsts, max of lasts).
    sum_keys = ("new", "learning", "review", "learning_future", "learning_soon")

    # Language-wide new budget per category (#1599), computed once per request.
    # Every deck shown, parents included: asked once instead of per parent
    # deck and category (#1771, 370 ms of the home page with 120 dated decks).
    langs_of = database.deck_langs({k[0] for k in all_counts} | {d["id"] for d in flat_decks})
    lang_rem_cache: dict = {}
    gates = database.NewCardGates()  # shared by all parent decks (#1942)

    def _lang_rem(cat: str) -> dict:
        if cat not in lang_rem_cache:
            lang_rem_cache[cat] = database.lang_new_remaining(cat)
        return lang_rem_cache[cat]

    def _capped_cat_counts(deck_id: int, pairs_: list) -> dict:
        """{category: counts} for the given leaf pairs with the language cap
        and then the parent deck's cap applied to `new`."""
        cat_counts: dict = {}
        cat_ids: dict = {}
        new_by_lang: dict = {}
        for did, cat in pairs_:
            cc = cat_counts.setdefault(cat, {k: 0 for k in sum_keys})
            c = all_counts.get((did, cat), empty)
            for k in sum_keys:
                cc[k] += c.get(k, 0)
            cat_ids.setdefault(cat, {})[did] = c.get("new", 0)
        for cat, per_deck in cat_ids.items():
            per_deck = database.clamp_new_by_gates(
                per_deck, gates.gates(deck_id, list(per_deck), cat))
            d = new_by_lang.setdefault(cat, {})
            for did, n in per_deck.items():
                lg = langs_of.get(did, "zh")
                d[lg] = d.get(lg, 0) + n
        for cat, cc in cat_counts.items():
            rem = _lang_rem(cat)
            per_lang = {lg: (min(n, rem[lg]) if lg in rem else n)
                        for lg, n in new_by_lang[cat].items()}
            remaining = database.parent_new_remaining(deck_id, list(cat_ids[cat]), cat,
                                                      langs_of=langs_of)
            if remaining is not None:
                # #1736: the parent's cap only clamps its own language's part
                root_lang = langs_of.get(deck_id, "zh")
                if root_lang in per_lang and per_lang[root_lang] > remaining:
                    per_lang[root_lang] = remaining
            cc["new"] = sum(per_lang.values())
        return cat_counts

    for deck in flat_decks:
        if not deck.get("children"):
            cat = deck.get("category")
            if cat:
                deck["counts"] = all_counts.get((deck["id"], cat), dict(empty))
                if cat in ("creating", "listening", "reading"):
                    deck["all_suspended"] = susp_flags.get((deck["id"], cat), False)
            else:
                deck["counts"] = dict(empty)

    # Parent totals use the same algorithm as the mixed review header (#1907),
    # collected here and computed in one batch below.
    scopes: dict = {}
    disabled_langs = set(database.get_disabled_langs())

    for deck in reversed(flat_decks):
        if deck.get("children"):
            pairs = _leaf_pairs(deck)
            if pairs:
                merged: dict = dict(empty)
                soon_pairs = []
                for did, cat in pairs:
                    c = all_counts.get((did, cat), empty)
                    for k in sum_keys:
                        merged[k] += c.get(k, 0)
                    soon_pairs.append((c.get("learning_soon_first_min"), c.get("learning_soon_last_min")))
                firsts = [f for f, _ in soon_pairs if f is not None]
                lasts = [l for _, l in soon_pairs if l is not None]
                merged["learning_soon_first_min"] = min(firsts) if firsts else None
                merged["learning_soon_last_min"] = max(lasts) if lasts else None
                # Caps per category, like the queue: language-wide total cap
                # (#1599), then the parent cap (#1595). The pills of an
                # aggregating deck read cat_counts instead of summing leaves.
                cat_counts = _capped_cat_counts(deck["id"], pairs)
                merged["new"] = sum(cc["new"] for cc in cat_counts.values())
                deck["cat_counts"] = cat_counts
                # Same numbers restricted to one language's leaves: the home
                # language rows start a review scoped to that language.
                lang_cat_counts: dict = {}
                pair_langs = sorted({langs_of.get(did, "zh") for did, _ in pairs})
                for lg in pair_langs:
                    if len(pair_langs) == 1:  # same pairs as above
                        lang_cat_counts[lg] = cat_counts
                        break
                    lg_pairs = [(d, c) for d, c in pairs if langs_of.get(d, "zh") == lg]
                    lang_cat_counts[lg] = _capped_cat_counts(deck["id"], lg_pairs)
                deck["lang_cat_counts"] = lang_cat_counts
                deck["counts"] = merged
                if deck.get("parent_id") is None and deck.get("name") == "All":
                    # The mixed session over All leaves out disabled languages.
                    on = [(d, c) for d, c in pairs
                          if langs_of.get(d, "zh") not in disabled_langs]
                    scopes[("deck", deck["id"])] = (deck["id"], on)
                    for lg in {langs_of.get(d, "zh") for d, _ in on}:
                        scopes[("lang", deck["id"], lg)] = (
                            deck["id"], [(d, c) for d, c in on if langs_of.get(d, "zh") == lg])
                else:
                    scopes[("deck", deck["id"])] = (deck["id"], pairs)
                # all_suspended = every leaf's category is fully suspended
                deck["deck_all_suspended"] = all(
                    susp_flags.get((did, cat), False) for did, cat in pairs
                )
            else:
                deck["counts"] = dict(empty)
                deck["deck_all_suspended"] = False

    totals = database.count_due_any_cat_bulk(scopes)
    by_id = {d["id"]: d for d in flat_decks}
    for key, counts in totals.items():
        deck = by_id[key[1]]
        if key[0] == "deck":
            deck["counts"].update(counts)  # learning_future stays the leaf sum
        else:
            deck.setdefault("lang_counts", {})[key[2]] = counts


# ---------------------------------------------------------------------------
# Deck routes
# ---------------------------------------------------------------------------

@router.get("/api/mode")
def get_mode():
    """Runtime flags the frontend needs to know about (issues #612, #625).

    offline=True means no outbound call can be made right now: the UI hides
    everything that would trigger an AI call and shows the offline banner.
    In LOCAL_MODE this flips by itself as the network comes and goes, so the
    frontend re-polls this endpoint periodically.

    local=True marks a laptop instance, which is what makes the sync button
    appear; hard_offline=True additionally means the flag was forced for a
    flight, so no probing happens at all.
    """
    return {"offline": is_offline(), "local": LOCAL_MODE or OFFLINE_MODE,
            "hard_offline": OFFLINE_MODE}


@router.get("/api/langs")
def get_langs(available: bool = False):
    """Distinct languages currently in use across decks. Frontend shows the
    tab bar only when more than one language is returned.

    available=1 returns every language registered in languages.py instead
    (#805). The home tab bar wants "in use" — showing a tab for a language
    with no cards would be noise. The /add and /dict pages want "registered":
    they are where a language *starts*, and a brand-new language has no decks
    yet, so filtering by usage there would make it impossible to add its very
    first word.

    Without available=1, languages switched off in Settings are left out
    (#1252; French is off by default). Never returns an empty list.
    """
    if available:
        return list(languages.LANGUAGES.keys())
    disabled = set(database.get_disabled_langs())
    result = [l for l in database.get_available_langs() if l not in disabled]
    return result or ["zh"]


def _lang_settings_payload() -> dict:
    disabled = set(database.get_disabled_langs())
    in_use = database.get_available_langs()
    return {
        "langs": [{"code": code, "enabled": code not in disabled,
                   "in_use": code in in_use}
                  for code in languages.LANGUAGES],
        "in_use": in_use,
    }


@router.get("/api/lang-settings")
def get_lang_settings():
    """Per-language on/off switches for Settings (#1252)."""
    return _lang_settings_payload()


@router.put("/api/lang-settings")
def put_lang_settings(body: dict):
    """body: {"lang": "fr", "enabled": bool} (#1252)."""
    lang = body.get("lang")
    if lang not in languages.LANGUAGES:
        raise HTTPException(400, f"Unknown language: {lang!r}")
    try:
        database.set_lang_enabled(lang, bool(body.get("enabled")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _lang_settings_payload()


@router.get("/api/daily-target")
def get_daily_target(lang: str = "zh"):
    try:
        return database.get_daily_target_settings(lang)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.put("/api/daily-target")
def put_daily_target(body: dict):
    try:
        result = database.set_daily_target_settings(
            body.get("lang") or "zh", enabled=body.get("enabled"), target=body.get("target"),
            **({"creating_pct": body["creating_pct"]} if "creating_pct" in body else {}))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return result


@router.get("/api/sibling-priority")
def get_sibling_priority():
    """Per language: which card of a word keeps its day when several are due."""
    return {"orders": {lg: list(database.get_sibling_priority(lg)) for lg in languages.LANGUAGES},
            "default": list(database.DEFAULT_ORDER)}


@router.put("/api/sibling-priority")
def put_sibling_priority(body: dict):
    lang = body.get("lang")
    if lang not in languages.LANGUAGES:
        raise HTTPException(400, f"Unknown language: {lang!r}")
    try:
        database.set_sibling_priority(lang, body.get("order"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    queue_mgr.invalidate()
    return get_sibling_priority()


@router.get("/api/decks")
def get_decks(unfinished_scope: str = "unfinished", lang: str | None = None):
    if database.ensure_daily_targets(lang):
        queue_mgr.invalidate()
    tree = database.get_deck_tree()
    if lang:
        tree = _filter_tree_by_lang(tree, lang)
    flat = _flatten(tree)
    # Attach preset-derived fields first — _attach_counts needs the
    # *_enabled flags to skip disabled category leaves in parent aggregation
    presets = {p["id"]: p for p in database.list_presets()}
    lang_preset = database.get_lang_preset(lang) if lang else None
    locked = database.get_locked_deck_ids()
    for deck in flat:
        pid = deck.get("preset_id")
        p = presets.get(pid, {})
        # #898/#915: under a non-Chinese tab *every* row — the shared
        # aggregating root 'All' and the language's own decks alike — takes its
        # category switches from that language's preset, whatever preset the
        # deck itself is bound to (see _lang_switch_preset, which the read and
        # write endpoints route through the same way). Chinese keeps reading
        # the deck's own preset.
        sp = lang_preset if (lang_preset and lang != languages.DEFAULT_LANG) else p
        deck["new_review_order_override"] = deck.get("new_review_order_override")
        deck["category_order"] = p.get("category_order", "listening,reading,creating")
        deck["reading_enabled"] = 1 if sp.get("reading_enabled") else 0
        deck["listening_enabled"] = 1 if sp.get("listening_enabled", 1) else 0
        deck["creating_enabled"] = 1 if sp.get("creating_enabled", 1) else 0
    _attach_counts(flat)
    for deck in flat:
        # Future-dated daily decks are locked until their date — flag for the UI.
        if deck.get("id") in locked:
            deck["locked"] = True
            deck["unlock_date"] = locked[deck["id"]]
    unfinished = database.count_unfinished(unfinished_scope, lang=lang)
    # #1182 起 counts 里多了两个分钟偏移量（可能是 None），求和只看整数计数。
    if sum(v for v in unfinished.values() if isinstance(v, int)) > 0:
        tree.insert(0, {
            "id": "unfinished",
            "name": "Unfinished Cards",
            "virtual": True,
            "counts": unfinished,
            "children": [],
        })
    return tree


@router.post("/api/decks")
def create_deck(name: str, parent_id: int | None = None, category: str | None = None,
                lang: str | None = None):
    if lang is not None and not languages.is_valid_lang(lang):
        raise HTTPException(400, f"unknown lang: {lang!r}")
    # Support Anki-style 'Parent::Child' hierarchy in name
    if "::" in name:
        deck_id = database.get_or_create_deck_path(name, lang=lang)
        return database.get_deck(deck_id)
    if parent_id is None:
        parent_id = database.get_all_deck_id()
    preset_id = database.get_preset_for_deck(parent_id)["id"]
    # lang=None inherits the parent deck's language (database._resolve_deck_lang)
    deck_id = database.insert_deck(name, parent_id, preset_id, category, lang=lang)
    return database.get_deck(deck_id)


@router.delete("/api/decks/{deck_id}")
def delete_deck(deck_id: int):
    database.delete_deck(deck_id)
    return {"ok": True}


@router.delete("/api/decks/{deck_id}/cards")
def clear_deck_cards(deck_id: int):
    """Soft-delete all cards in a filtered deck (and its children)."""
    count = database.delete_all_deck_cards(deck_id)
    return {"ok": True, "deleted": count}


@router.get("/api/trash")
def get_trash():
    return {"decks": database.get_trash(), "cards": database.get_trashed_cards()}


@router.post("/api/trash/{deck_id}/restore")
def restore_deck(deck_id: int):
    database.restore_deck(deck_id)
    return {"ok": True}


@router.delete("/api/trash/{deck_id}")
def purge_deck(deck_id: int):
    database.purge_deck(deck_id)
    return {"ok": True}


# `lang` scopes this toggle to the active language tab (#918). Without it the
# recursive descent from the shared root 'All' reaches every language tree, so
# suspending under 中文 also suspended the French cards. Omitting the
# parameter keeps the old, unfiltered behaviour — see database._suspension_scope.

def _checked_lang(lang: str | None) -> str | None:
    """An unknown language would match no deck and quietly suspend nothing —
    a button that reports success and does nothing is worse than an error."""
    if lang is not None and not languages.is_valid_lang(lang):
        raise HTTPException(400, f"unknown lang: {lang!r}")
    return lang


@router.post("/api/decks/{deck_id}/toggle-all-suspension")
def toggle_deck_all_suspension(deck_id: int, lang: str | None = None):
    return database.toggle_deck_all_suspension(deck_id, lang=_checked_lang(lang))


@router.post("/api/trash/cards/{card_id}/restore")
def restore_trashed_card(card_id: int):
    database.restore_card(card_id)
    return {"ok": True}


@router.delete("/api/trash/cards/{card_id}")
def purge_trashed_card(card_id: int):
    database.purge_card(card_id)
    return {"ok": True}


@router.delete("/api/trash/{deck_id}/cards")
def purge_all_cards_from_trash_deck(deck_id: int):
    count = database.purge_all_cards_from_deck(deck_id)
    return {"ok": True, "deleted": count}


@router.delete("/api/trash/{deck_id}/cards/{card_id}")
def purge_card_from_trash_deck(deck_id: int, card_id: int):
    database.purge_card_from_deck(card_id)
    return {"ok": True}


@router.delete("/api/trash")
def empty_trash():
    count = database.purge_all_trash()
    return {"ok": True, "deleted": count}


class DeckUpdate(BaseModel):
    name: str | None = None

@router.put("/api/decks/{deck_id}")
def update_deck(deck_id: int, body: DeckUpdate):
    if body.name:
        database.rename_deck(deck_id, body.name)
    return database.get_deck(deck_id)


# ---------------------------------------------------------------------------
# Preset routes
# ---------------------------------------------------------------------------

@router.get("/api/presets")
def list_presets():
    return database.list_presets()


def _checked_preset_name(name, exclude_id: int | None = None) -> str:
    """400 for an empty name, 409 for one that is taken."""
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(status_code=400, detail="Preset name cannot be empty")
    try:
        return database.check_preset_name(name, exclude_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/api/presets")
def create_preset(name: str, clone_from_id: int | None = None):
    name = _checked_preset_name(name)
    if clone_from_id is None:
        new_id = database.insert_preset({**database.default_preset(), "name": name})
    else:
        if not database.get_preset(clone_from_id):
            raise HTTPException(status_code=404, detail="Preset not found")
        new_id = database.clone_preset(clone_from_id, name)
    return database.get_preset(new_id)


@router.post("/api/presets/apply")
def apply_to_presets(body: dict):
    """Write just the changed settings into other presets too (#1924)."""
    preset_ids, fields = body.get("preset_ids"), body.get("fields")
    if not isinstance(preset_ids, list) or not all(
            isinstance(i, int) and not isinstance(i, bool) for i in preset_ids):
        raise HTTPException(status_code=400, detail="preset_ids must be a list of integers")
    if not isinstance(fields, dict):
        raise HTTPException(status_code=400, detail="fields must be an object")
    try:
        database.apply_to_presets(preset_ids, fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    queue_mgr.invalidate()
    return {"ok": True, "count": len(set(preset_ids))}


@router.put("/api/presets/{preset_id}")
def update_preset(preset_id: int, fields: dict):
    if not database.get_preset(preset_id):
        raise HTTPException(status_code=404, detail="Preset not found")
    if "name" in fields:
        fields = {**fields, "name": _checked_preset_name(fields["name"], preset_id)}
    try:
        database.update_preset(preset_id, fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    queue_mgr.invalidate()
    return database.get_preset(preset_id)


@router.delete("/api/presets/{preset_id}")
def delete_preset(preset_id: int, replacement_id: int | None = None):
    if not database.get_preset(preset_id):
        raise HTTPException(status_code=404, detail="Preset not found")
    try:
        database.delete_preset(preset_id, replacement_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    queue_mgr.invalidate()
    return {"ok": True}


@router.get("/api/decks/{deck_id}/preset")
def get_deck_preset(deck_id: int, category: str | None = None, lang: str | None = None):
    preset = database.get_preset_for_deck(deck_id, category)
    preset["category_overrides"] = database.get_category_overrides(preset["id"])
    switch_preset = _lang_switch_preset(deck_id, lang)
    if switch_preset:
        preset.update({k: switch_preset.get(k) for k in _CATEGORY_SWITCHES})
    return preset


@router.put("/api/decks/{deck_id}/preset")
def update_deck_preset(deck_id: int, fields: dict, lang: str | None = None):
    deck = database.get_deck(deck_id)
    if "queue_mix" in fields:
        # Validate before any write (#1694): the switch preset is written first below
        try:
            database.normalize_queue_mix(fields["queue_mix"])
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    switch_preset = _lang_switch_preset(deck_id, lang, create=True)
    if switch_preset:
        switches = {k: fields.pop(k) for k in _CATEGORY_SWITCHES if k in fields}
        if switches:
            database.update_preset(switch_preset["id"], switches)
    database.update_preset(deck["preset_id"], fields)
    queue_mgr.invalidate()
    result = database.get_preset(deck["preset_id"])
    if switch_preset:
        result.update({k: database.get_preset(switch_preset["id"]).get(k)
                       for k in _CATEGORY_SWITCHES})
    return result


@router.put("/api/decks/{deck_id}/preset/assign")
def assign_preset_to_deck(deck_id: int, preset_id: int):
    database.assign_preset_to_deck(deck_id, preset_id)
    return database.get_preset(preset_id)


@router.post("/api/decks/{deck_id}/preset/toggle-mix")
def toggle_new_review_order(deck_id: int):
    deck = database.get_deck(deck_id)
    if not deck:
        raise HTTPException(status_code=404, detail="Deck not found")
    current = deck.get("new_review_order_override")
    cycle = {None: "mixed", "mixed": "reviews_first", "reviews_first": "new_first", "new_first": None}
    next_order = cycle.get(current, "mixed")
    database.set_deck_new_review_order_override(deck_id, next_order)
    return {"new_review_order_override": next_order}


@router.post("/api/decks/{deck_id}/preset/set-default")
def set_deck_preset_as_default(deck_id: int):
    deck = database.get_deck(deck_id)
    database.set_default_preset(deck["preset_id"])
    return database.get_preset(deck["preset_id"])


# ---------------------------------------------------------------------------
# Category-level scheduling overrides
# ---------------------------------------------------------------------------

VALID_CATEGORIES = {"listening", "reading", "creating"}


@router.get("/api/presets/{preset_id}/categories")
def get_preset_category_overrides(preset_id: int):
    return database.get_category_overrides(preset_id)


@router.get("/api/presets/{preset_id}/categories/{category}")
def get_preset_category_override(preset_id: int, category: str):
    if category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    overrides = database.get_category_overrides(preset_id)
    return overrides.get(category, {})


@router.put("/api/presets/{preset_id}/categories/{category}")
def set_preset_category_override(preset_id: int, category: str, fields: dict):
    if category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    database.set_category_override(preset_id, category, fields)
    queue_mgr.invalidate()
    overrides = database.get_category_overrides(preset_id)
    return overrides.get(category, {})


@router.delete("/api/presets/{preset_id}/categories/{category}")
def delete_preset_category_override(preset_id: int, category: str):
    if category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    database.delete_category_override(preset_id, category)
    queue_mgr.invalidate()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Per-(language, category) preset binding (#1372)
# ---------------------------------------------------------------------------

def _category_preset_payload(lang: str, category: str) -> dict:
    preset, bound = database.get_category_preset(lang, category)
    if not preset:
        # language tree has no preset of its own yet: show the default one (read-only view)
        preset = database.get_default_preset()
    if not preset:
        raise HTTPException(status_code=404, detail="No preset found")
    result = dict(preset)
    result["category_overrides"] = database.get_category_overrides(preset["id"])
    result["bound"] = bound
    result["lang"] = lang
    result["category"] = category
    return result


@router.get("/api/category-preset")
def get_category_preset(category: str, lang: str | None = None, deck_id: int | None = None):
    if category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    if not lang:
        lang = database.get_deck_lang(deck_id) if deck_id else languages.DEFAULT_LANG
    return _category_preset_payload(lang, category)


def _checked_lang_with_decks(lang: str) -> None:
    if not languages.is_valid_lang(lang):
        raise HTTPException(status_code=400, detail="Invalid language")
    if not database.lang_preset_ids(lang):
        raise HTTPException(status_code=404, detail="No decks for this language")


@router.get("/api/lang-queue-mix")
def get_lang_queue_mix(lang: str):
    """Queue mix of a language's preset(s) (#1696)."""
    _checked_lang_with_decks(lang)
    return database.get_lang_queue_mix(lang)


@router.put("/api/lang-queue-mix")
def put_lang_queue_mix(lang: str, body: dict):
    """body: {"queue_mix": obj|null, "switches": {...}}, both optional.
    queue_mix goes to every preset of the language (#1696), the category
    switches to the presets the home page reads them from (#1711)."""
    _checked_lang_with_decks(lang)
    try:
        # Validate both before writing either.
        if "queue_mix" in body:
            database.normalize_queue_mix(body["queue_mix"])
        switches = body.get("switches")
        if switches is not None:
            if not isinstance(switches, dict):
                raise ValueError("switches must be an object")
            bad = [k for k, v in switches.items()
                   if k not in database.LANG_CATEGORY_SWITCHES or v not in (0, 1, True, False)]
            if bad:
                raise ValueError(f"invalid switch: {bad[0]}")
        if "queue_mix" in body:
            database.set_lang_queue_mix(lang, body["queue_mix"])
        if switches:
            database.set_lang_category_switches(lang, switches)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    queue_mgr.invalidate()
    return database.get_lang_queue_mix(lang)


def _checked_lang_category(lang: str, category: str) -> None:
    if not languages.is_valid_lang(lang):
        raise HTTPException(status_code=400, detail="Invalid language")
    if category not in ("reading", "listening", "creating"):
        raise HTTPException(status_code=400, detail="Invalid category")


@router.get("/api/category-reset")
def get_category_reset(lang: str, category: str):
    """How many cards a reset of (lang, category) would touch (#1715)."""
    _checked_lang_category(lang, category)
    return database.category_reset_preview(lang, category)


@router.post("/api/category-reset")
def post_category_reset(lang: str, category: str, body: dict):
    """body: {"expected": N}; N must match the current count, else 409 (#1715)."""
    _checked_lang_category(lang, category)
    expected = body.get("expected")
    if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
        raise HTTPException(status_code=400, detail="expected must be a non-negative integer")
    try:
        result = database.reset_category_to_new(lang, category, expected)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    queue_mgr.invalidate()
    return result


def _new_limits_target(deck_id, lang) -> dict:
    if (deck_id is None) == (lang is None):
        raise HTTPException(status_code=400, detail="Give either deck_id or lang")
    if lang is not None and not languages.is_valid_lang(lang):
        raise HTTPException(status_code=400, detail="Invalid language")
    if deck_id is not None and (type(deck_id) is not int or not database.get_deck(deck_id)):
        raise HTTPException(status_code=404, detail="Deck not found")
    return {"deck_id": deck_id, "lang": lang}


def _new_limits_payload(target: dict) -> dict:
    try:
        return database.get_new_limits(**target)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/api/new-limits")
def get_new_limits(deck_id: int | None = None, lang: str | None = None):
    """New cards per day of one deck or language row, in three scopes (#1942)."""
    return _new_limits_payload(_new_limits_target(deck_id, lang))


@router.put("/api/new-limits")
def put_new_limits(body: dict):
    """body: {deck_id | lang, category, scope: "preset"|"deck"|"today", value: int|null}."""
    target = _new_limits_target(body.get("deck_id"), body.get("lang"))
    try:
        database.set_new_limit(body.get("category"), body.get("scope"), body.get("value"), **target)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    queue_mgr.invalidate()
    return _new_limits_payload(target)


@router.get("/api/category-new-order")
def get_category_new_order(lang: str, category: str):
    """Per-(language, category) new card order (#1713)."""
    _checked_lang_category(lang, category)
    return database.get_category_new_order(lang, category)


@router.put("/api/category-new-order")
def put_category_new_order(lang: str, category: str, body: dict):
    """body: {"order": inherit|oldest|newest|random} (#1713)."""
    _checked_lang_category(lang, category)
    try:
        result = database.set_category_new_order(lang, category, body.get("order"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    queue_mgr.invalidate()
    return result


@router.get("/api/category-queue-mix")
def get_category_queue_mix(lang: str, category: str):
    """Per-(language, category) queue mix override (#1698)."""
    _checked_lang_category(lang, category)
    return database.get_category_queue_mix(lang, category)


@router.put("/api/category-queue-mix")
def put_category_queue_mix(lang: str, category: str, body: dict):
    """body: {"mode": inherit|off|custom, "queue_mix": obj|null} (#1698)."""
    _checked_lang_category(lang, category)
    try:
        result = database.set_category_queue_mix(
            lang, category, body.get("mode"), body.get("queue_mix"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    queue_mgr.invalidate()
    return result


class CategoryPresetBody(BaseModel):
    lang: str
    category: str
    preset_id: int | None = None


@router.put("/api/category-preset")
def put_category_preset(body: CategoryPresetBody):
    if body.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    if not languages.is_valid_lang(body.lang):
        raise HTTPException(status_code=400, detail="Invalid language")
    if body.preset_id is not None and not database.get_preset(body.preset_id):
        raise HTTPException(status_code=404, detail="Preset not found")
    database.set_category_preset(body.lang, body.category, body.preset_id)
    queue_mgr.invalidate()
    return _category_preset_payload(body.lang, body.category)
