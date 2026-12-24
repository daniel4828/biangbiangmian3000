from .core import get_db


# ---------------------------------------------------------------------------
# Deck presets
# ---------------------------------------------------------------------------

# Custom scheduling rules whose starting value follows the account's default
# preset (#1750): the owner keeps today's values, a member gets classic ones.
_RULE_DEFAULT_FIELDS = (
    "learning_hard_1d", "learning_good_compromise",
    "leech_threshold", "learning_leech_threshold",
)


def _rule_defaults() -> dict:
    """Hard-coded values, overridden by the account's default preset if there is one."""
    values = {
        "learning_hard_1d": 1,
        "learning_good_compromise": 1,
        "leech_threshold": 3,
        "learning_leech_threshold": 6,
    }
    current = get_default_preset()
    if current:
        for field in _RULE_DEFAULT_FIELDS:
            if current.get(field) is not None:
                values[field] = current[field]
    return values


def default_preset() -> dict:
    return {**_base_default_preset(), **_rule_defaults()}


def _base_default_preset() -> dict:
    return {
        "name": "Default",
        "new_per_day": 20,
        "reviews_per_day": 100,
        "learning_steps": "1m 10m",
        "graduating_interval": 1,
        "easy_interval": 4,
        "relearning_steps": "10",
        "minimum_interval": 1,
        "learned_interval": 4,
        "insertion_order": "sequential",
        "bury_siblings": 1,
        "randomize_story_order": 0,
        "leech_threshold": 3,
        "learning_leech_threshold": 6,
        "enable_learning_leech": 1,
        "leech_action": "suspend",
        "desired_retention": 0.9,
        "maximum_interval": 36500,
        "fsrs_weights": None,
        "enable_fsrs": 1,
        "learning_hard_1d": 1,
        "learning_hard_days": 1,
        "learning_good_compromise": 1,
        "learning_good_compromise_pct": 35,
        "new_gather_order": "ascending_position",
        "new_sort_order": "card_type_gathered",
        "new_review_order": "mixed",
        "interday_learning_review_order": "mixed",
        "queue_mix": None,
        "review_sort_order": "due_random",
        "bury_new_siblings": 0,
        "bury_review_siblings": 0,
        "bury_interday_siblings": 0,
        "bury_quick_mode": "all",
        "category_order": "listening,reading,creating",
        "sibling_separation": 3,
        "sibling_factor": 0.2,
        "reading_enabled": 0,
        "listening_enabled": 1,
        "creating_enabled": 1,
        "autoplay_delay_ms": 1000,
    }


def get_default_preset() -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM deck_presets WHERE is_default = 1 LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else None


BEGINNER_NEW_PER_DAY = 10
BEGINNER_REVIEWS_PER_DAY = 100
BEGINNER_LEARNING_STEPS = "1m 10m"
_SEEDED_NEW_PER_DAY = 9999  # what core._ensure_presets seeds for "Anki Default"


def ensure_beginner_defaults() -> bool:
    """Gentle scheduling for a brand-new account database (R8, #1748).

    Only acts on a freshly created database: no entries, cards or review log
    rows, and a default preset that still has the seeded values. Anything else
    (an adopted or already used database) is left untouched. Returns True when
    the default preset was changed."""
    conn = get_db()
    try:
        for table in ("entries", "cards", "review_log"):
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                return False
        row = conn.execute(
            "SELECT id, new_per_day FROM deck_presets WHERE is_default = 1 LIMIT 1"
        ).fetchone()
        if row is None or row["new_per_day"] != _SEEDED_NEW_PER_DAY:
            return False
        conn.execute(
            "UPDATE deck_presets SET new_per_day = ?, reviews_per_day = ?, "
            "learning_steps = ? WHERE id = ?",
            (BEGINNER_NEW_PER_DAY, BEGINNER_REVIEWS_PER_DAY,
             BEGINNER_LEARNING_STEPS, row["id"]),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def set_default_preset(preset_id: int) -> None:
    conn = get_db()
    conn.execute("UPDATE deck_presets SET is_default = 0")
    conn.execute("UPDATE deck_presets SET is_default = 1 WHERE id = ?", (preset_id,))
    conn.commit()
    conn.close()


def list_presets() -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        """SELECT p.*, COUNT(d.id) AS deck_count
           FROM deck_presets p
           LEFT JOIN decks d ON d.preset_id = p.id
           GROUP BY p.id
           ORDER BY p.is_default DESC, p.name"""
    ).fetchall()
    bound_rows = conn.execute(
        "SELECT preset_id, lang, category FROM category_presets ORDER BY lang, category"
    ).fetchall()
    default_rows = conn.execute(
        "SELECT preset_id, lang FROM lang_presets ORDER BY lang"
    ).fetchall()
    conn.close()
    bindings: dict[int, list[dict]] = {}
    for b in bound_rows:
        bindings.setdefault(b["preset_id"], []).append(
            {"lang": b["lang"], "category": b["category"]})
    lang_defaults: dict[int, list[str]] = {}
    for d in default_rows:
        lang_defaults.setdefault(d["preset_id"], []).append(d["lang"])
    return [{**dict(r), "bindings": bindings.get(r["id"], []),
             "lang_defaults": lang_defaults.get(r["id"], [])} for r in rows]


def check_preset_name(name: str, exclude_id: int | None = None) -> str:
    """Return the stripped preset name, or raise ValueError when it cannot be used.
    exclude_id is the preset being renamed (None when creating one)."""
    clean = (name or "").strip()
    if not clean:
        raise ValueError("Preset name cannot be empty")
    conn = get_db()
    rows = conn.execute("SELECT id, name FROM deck_presets").fetchall()
    conn.close()
    current = next((r["name"] for r in rows if r["id"] == exclude_id), None)
    if clean == current:
        return clean
    folded = clean.casefold()
    if any(r["id"] != exclude_id and r["name"].casefold() == folded for r in rows):
        raise ValueError(f'A preset named "{clean}" already exists')
    return clean


def clone_preset(src_id: int, name: str) -> int:
    """Complete copy of a preset: every column except id/name/is_default, plus
    its category overrides, in one transaction (#1885)."""
    conn = get_db()
    try:
        cols = ", ".join(
            r["name"] for r in conn.execute("PRAGMA table_info(deck_presets)").fetchall()
            if r["name"] not in ("id", "name", "is_default"))
        cur = conn.execute(
            f"INSERT INTO deck_presets (name, is_default, {cols}) "
            f"SELECT ?, 0, {cols} FROM deck_presets WHERE id = ?",
            (name, src_id),
        )
        if cur.rowcount != 1:
            raise ValueError(f"Preset {src_id} does not exist")
        new_id = cur.lastrowid
        override_cols = ", ".join(
            r["name"] for r in
            conn.execute("PRAGMA table_info(preset_category_overrides)").fetchall()
            if r["name"] not in ("id", "preset_id"))
        conn.execute(
            f"INSERT INTO preset_category_overrides (preset_id, {override_cols}) "
            f"SELECT ?, {override_cols} FROM preset_category_overrides WHERE preset_id = ?",
            (new_id, src_id),
        )
        conn.commit()
        return new_id
    finally:
        conn.close()


def delete_preset(preset_id: int, replacement_id: int | None = None) -> None:
    """Delete a preset in one transaction (#1900). A preset that is in use (any
    deck, trashed ones included, the default flag or a language default) needs a
    replacement that takes all of that over. Category bindings to the deleted
    preset are always dropped: those categories fall back to the language
    default. Unknown preset_id: nothing happens. ValueError: nothing written."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT is_default FROM deck_presets WHERE id = ?", (preset_id,)
        ).fetchone()
        if row is None:
            return
        if conn.execute("SELECT COUNT(*) FROM deck_presets").fetchone()[0] <= 1:
            raise ValueError("The last preset cannot be deleted")
        in_use = row["is_default"] or conn.execute(
            "SELECT 1 FROM decks WHERE preset_id = ? "
            "UNION ALL SELECT 1 FROM lang_presets WHERE preset_id = ? LIMIT 1",
            (preset_id, preset_id),
        ).fetchone()
        if replacement_id is None:
            if in_use:
                raise ValueError("Preset is still in use: choose a replacement")
        else:
            if replacement_id == preset_id:
                raise ValueError("A preset cannot replace itself")
            if not conn.execute(
                "SELECT 1 FROM deck_presets WHERE id = ?", (replacement_id,)
            ).fetchone():
                raise ValueError(f"Preset {replacement_id} does not exist")
            conn.execute("UPDATE decks SET preset_id = ? WHERE preset_id = ?",
                         (replacement_id, preset_id))
            conn.execute("UPDATE lang_presets SET preset_id = ? WHERE preset_id = ?",
                         (replacement_id, preset_id))
            if row["is_default"]:
                conn.execute("UPDATE deck_presets SET is_default = 1 WHERE id = ?",
                             (replacement_id,))
        conn.execute("DELETE FROM category_presets WHERE preset_id = ?", (preset_id,))
        conn.execute("DELETE FROM preset_category_overrides WHERE preset_id = ?", (preset_id,))
        conn.execute("DELETE FROM deck_presets WHERE id = ?", (preset_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def assign_preset_to_deck(deck_id: int, preset_id: int) -> None:
    conn = get_db()
    conn.execute("UPDATE decks SET preset_id = ? WHERE id = ?", (preset_id, deck_id))
    conn.commit()
    conn.close()


def get_preset(preset_id: int) -> dict:
    conn = get_db()
    row = conn.execute("SELECT * FROM deck_presets WHERE id = ?", (preset_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def effective_preset_id_sql(deck_alias: str, category_expr: str) -> str:
    """SQL fragment: the preset id that governs scheduling for a deck/card of
    the given category (#1372). A (lang, category) binding in category_presets
    wins; otherwise the deck's own preset_id (unchanged legacy behaviour)."""
    return (
        "COALESCE((SELECT cp.preset_id FROM category_presets cp "
        f"WHERE cp.lang = COALESCE({deck_alias}.lang, 'zh') "
        f"AND cp.category = {category_expr}), {deck_alias}.preset_id)"
    )


_VALID_BINDING_CATEGORIES = ("listening", "reading", "creating")


def get_category_binding(lang: str, category: str) -> int | None:
    conn = get_db()
    row = conn.execute(
        "SELECT preset_id FROM category_presets WHERE lang = ? AND category = ?",
        (lang, category),
    ).fetchone()
    conn.close()
    return row["preset_id"] if row else None


def get_bound_new_per_day(lang: str, category: str) -> int | None:
    """Effective new_per_day of the preset bound to (lang, category), including
    that preset's category override (#1599). None = no binding."""
    conn = get_db()
    try:
        row = conn.execute(
            """SELECT p.new_per_day AS base, o.new_per_day AS ov
               FROM category_presets cp
               JOIN deck_presets p ON p.id = cp.preset_id
               LEFT JOIN preset_category_overrides o
                      ON o.preset_id = p.id AND o.category = cp.category
               WHERE cp.lang = ? AND cp.category = ?""",
            (lang, category),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return row["ov"] if row["ov"] is not None else row["base"]


def get_lang_new_per_day(lang: str, category: str) -> int | None:
    """Language-wide new/day for (lang, category) (#1736): the bound preset
    wins (get_bound_new_per_day); otherwise, for non-default languages, the
    language preset (the one the ⚙ shows) incl. its category override.
    None = no language-wide cap (default language unbound, or no lang preset)."""
    from languages import DEFAULT_LANG

    bound = get_bound_new_per_day(lang, category)
    if bound is not None:
        return bound
    if not lang or lang == DEFAULT_LANG:
        return None
    preset = get_lang_preset(lang)
    if not preset:
        return None
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT new_per_day FROM preset_category_overrides "
            "WHERE preset_id = ? AND category = ?",
            (preset["id"], category),
        ).fetchone()
    finally:
        conn.close()
    if row and row["new_per_day"] is not None:
        return row["new_per_day"]
    return preset["new_per_day"]


def set_category_preset(lang: str, category: str, preset_id: int | None) -> None:
    """Bind (lang, category) to a preset; preset_id=None removes the binding."""
    if category not in _VALID_BINDING_CATEGORIES:
        raise ValueError(f"Invalid category: {category!r}")
    conn = get_db()
    try:
        if preset_id is None:
            conn.execute(
                "DELETE FROM category_presets WHERE lang = ? AND category = ?",
                (lang, category),
            )
        else:
            exists = conn.execute(
                "SELECT 1 FROM deck_presets WHERE id = ?", (preset_id,)
            ).fetchone()
            if not exists:
                raise ValueError(f"Preset {preset_id} does not exist")
            conn.execute(
                "INSERT OR REPLACE INTO category_presets (lang, category, preset_id) VALUES (?, ?, ?)",
                (lang, category, preset_id),
            )
        conn.commit()
    finally:
        conn.close()


def get_category_preset(lang: str, category: str) -> tuple[dict | None, bool]:
    """Preset to show in the UI for (lang, category): (preset, bound)."""
    bound_id = get_category_binding(lang, category)
    if bound_id is not None:
        preset = get_preset(bound_id)
        if preset:
            return preset, True
    return get_lang_preset(lang), False


def get_preset_for_deck(deck_id: int, category: str | None = None) -> dict:
    conn = get_db()
    if category:
        join_id = effective_preset_id_sql("d", "?")
        row = conn.execute(
            f"""SELECT p.*,
                      d.new_review_order_override AS deck_nro_override,
                      d.bury_quick_mode           AS deck_bury_quick_mode
               FROM decks d JOIN deck_presets p ON p.id = {join_id} WHERE d.id = ?""",
            (category, deck_id),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT p.*,
                      d.new_review_order_override AS deck_nro_override,
                      d.bury_quick_mode           AS deck_bury_quick_mode
               FROM deck_presets p JOIN decks d ON d.preset_id = p.id WHERE d.id = ?""",
            (deck_id,),
        ).fetchone()
    if not row:
        conn.close()
        return None
    preset = dict(row)
    deck_nro = preset.pop("deck_nro_override", None)
    if deck_nro is not None:
        preset["new_review_order_override"] = deck_nro
    deck_bury = preset.pop("deck_bury_quick_mode", None)
    if deck_bury is not None:
        preset["bury_quick_mode"] = deck_bury

    if category:
        override_row = conn.execute(
            "SELECT * FROM preset_category_overrides WHERE preset_id = ? AND category = ?",
            (preset["id"], category),
        ).fetchone()
        if override_row:
            for key, val in dict(override_row).items():
                if key not in ("id", "preset_id", "category") and val is not None:
                    preset[key] = val
        # #1942: the deck's own number wins over the preset's.
        from .new_limits import effective_new_limits
        own = effective_new_limits(conn, [deck_id], category)
        if deck_id in own:
            preset["new_per_day"] = own[deck_id]

    conn.close()
    return preset


# ---------------------------------------------------------------------------
# Category overrides
# ---------------------------------------------------------------------------

_OVERRIDE_FIELDS = {
    "new_per_day", "reviews_per_day", "learning_steps",
    "graduating_interval", "easy_interval", "relearning_steps",
    "minimum_interval", "leech_threshold", "learning_leech_threshold", "leech_action",
}


def get_category_overrides(preset_id: int) -> dict:
    """Return {category: {field: value, ...}} for all overrides of a preset."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM preset_category_overrides WHERE preset_id = ?", (preset_id,)
    ).fetchall()
    conn.close()
    result = {}
    for r in rows:
        d = dict(r)
        cat = d.pop("category")
        d.pop("id", None)
        d.pop("preset_id", None)
        result[cat] = {k: v for k, v in d.items() if v is not None}
    return result


def set_category_override(preset_id: int, category: str, fields: dict) -> None:
    """Upsert category-level scheduling overrides. Pass None values to clear a field."""
    allowed = {k: fields[k] for k in fields if k in _OVERRIDE_FIELDS}
    if not allowed:
        return
    conn = get_db()
    existing = conn.execute(
        "SELECT id FROM preset_category_overrides WHERE preset_id = ? AND category = ?",
        (preset_id, category),
    ).fetchone()
    if existing:
        set_clause = ", ".join(f"{k} = :{k}" for k in allowed)
        allowed["_pid"] = preset_id
        allowed["_cat"] = category
        conn.execute(
            f"UPDATE preset_category_overrides SET {set_clause} WHERE preset_id = :_pid AND category = :_cat",
            allowed,
        )
    else:
        cols = ", ".join(["preset_id", "category"] + list(allowed.keys()))
        placeholders = ", ".join([":preset_id", ":category"] + [f":{k}" for k in allowed])
        allowed["preset_id"] = preset_id
        allowed["category"] = category
        conn.execute(
            f"INSERT INTO preset_category_overrides ({cols}) VALUES ({placeholders})", allowed
        )
    conn.commit()
    conn.close()


def delete_category_override(preset_id: int, category: str) -> None:
    conn = get_db()
    conn.execute(
        "DELETE FROM preset_category_overrides WHERE preset_id = ? AND category = ?",
        (preset_id, category),
    )
    conn.commit()
    conn.close()


def insert_preset(preset: dict) -> int:
    preset.setdefault("desired_retention", 0.9)
    preset.setdefault("maximum_interval", 36500)
    preset.setdefault("fsrs_weights", None)
    preset.setdefault("enable_fsrs", 1)
    for field, value in _rule_defaults().items():
        preset.setdefault(field, value)
    preset.setdefault("learning_hard_days", 1)
    preset.setdefault("learning_good_compromise_pct", 35)
    preset.setdefault("learned_interval", 4)
    preset.setdefault("reading_enabled", 0)
    preset.setdefault("listening_enabled", 1)
    preset.setdefault("creating_enabled", 1)
    preset.setdefault("autoplay_delay_ms", 1000)
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO deck_presets
           (name, new_per_day, reviews_per_day,
            learning_steps, graduating_interval, easy_interval,
            relearning_steps, minimum_interval, learned_interval,
            insertion_order,
            bury_siblings, randomize_story_order, leech_threshold, learning_leech_threshold, enable_learning_leech, leech_action,
            desired_retention, maximum_interval, fsrs_weights, enable_fsrs, learning_hard_1d, learning_hard_days,
            learning_good_compromise, learning_good_compromise_pct,
            new_gather_order, new_sort_order, new_review_order,
            interday_learning_review_order, review_sort_order,
            bury_new_siblings, bury_review_siblings, bury_interday_siblings,
            bury_quick_mode, category_order, sibling_separation, sibling_factor,
            reading_enabled, listening_enabled, creating_enabled, autoplay_delay_ms)
           VALUES (:name, :new_per_day, :reviews_per_day,
                   :learning_steps, :graduating_interval, :easy_interval,
                   :relearning_steps, :minimum_interval, :learned_interval,
                   :insertion_order,
                   :bury_siblings, :randomize_story_order, :leech_threshold, :learning_leech_threshold, :enable_learning_leech, :leech_action,
                   :desired_retention, :maximum_interval, :fsrs_weights, :enable_fsrs, :learning_hard_1d, :learning_hard_days,
                   :learning_good_compromise, :learning_good_compromise_pct,
                   :new_gather_order, :new_sort_order, :new_review_order,
                   :interday_learning_review_order, :review_sort_order,
                   :bury_new_siblings, :bury_review_siblings, :bury_interday_siblings,
                   :bury_quick_mode, :category_order, :sibling_separation, :sibling_factor,
                   :reading_enabled, :listening_enabled, :creating_enabled, :autoplay_delay_ms)""",
        preset,
    )
    conn.commit()
    preset_id = cur.lastrowid
    conn.close()
    return preset_id


_PRESET_FIELDS = {
    "name", "new_per_day", "reviews_per_day",
    "learning_steps", "graduating_interval", "easy_interval",
    "relearning_steps", "minimum_interval", "learned_interval",
    "insertion_order",
    "bury_siblings", "randomize_story_order", "leech_threshold", "learning_leech_threshold", "enable_learning_leech", "leech_action",
    "desired_retention", "maximum_interval", "fsrs_weights", "enable_fsrs", "learning_hard_1d", "learning_hard_days",
    "learning_good_compromise", "learning_good_compromise_pct",
    "new_gather_order", "new_sort_order", "new_review_order",
    "interday_learning_review_order", "review_sort_order",
    "bury_new_siblings", "bury_review_siblings", "bury_interday_siblings",
    "bury_quick_mode", "category_order", "new_review_order_override",
    "sibling_separation", "sibling_factor", "reading_enabled",
    "listening_enabled", "creating_enabled",
    "autoplay_delay_ms", "queue_mix",
}


def update_preset(preset_id: int, fields: dict) -> None:
    updates = {k: v for k, v in fields.items() if k in _PRESET_FIELDS}
    if not updates:
        return
    if "queue_mix" in updates:
        from .cards import normalize_queue_mix  # cards imports presets: avoid a cycle
        updates["queue_mix"] = normalize_queue_mix(updates["queue_mix"])  # ValueError propagates
    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    updates["_id"] = preset_id
    conn = get_db()
    conn.execute(f"UPDATE deck_presets SET {set_clause} WHERE id = :_id", updates)
    conn.commit()
    conn.close()


def apply_to_presets(preset_ids: list[int], fields: dict) -> None:
    """Write the same field values into several presets in one transaction
    (#1924). Category overrides of those fields are cleared, otherwise they
    would hide the new value. ValueError (bad input) or LookupError (unknown
    preset): nothing written."""
    if not preset_ids:
        raise ValueError("No presets given")
    if not fields:
        raise ValueError("No fields given")
    bad = sorted(set(fields) - (_PRESET_FIELDS - {"name"}))
    if bad:
        raise ValueError(f"Fields cannot be applied: {', '.join(bad)}")
    updates = dict(fields)
    if "queue_mix" in updates:
        from .cards import normalize_queue_mix  # cards imports presets: avoid a cycle
        updates["queue_mix"] = normalize_queue_mix(updates["queue_mix"])  # ValueError propagates
    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    override_clause = ", ".join(f"{k} = NULL" for k in updates if k in _OVERRIDE_FIELDS)
    ids = list(dict.fromkeys(preset_ids))
    conn = get_db()
    try:
        for preset_id in ids:
            if not conn.execute(
                "SELECT 1 FROM deck_presets WHERE id = ?", (preset_id,)
            ).fetchone():
                raise LookupError(f"Preset {preset_id} does not exist")
        for preset_id in ids:
            conn.execute(f"UPDATE deck_presets SET {set_clause} WHERE id = :_id",
                         {**updates, "_id": preset_id})
            if override_clause:
                conn.execute(
                    f"UPDATE preset_category_overrides SET {override_clause} WHERE preset_id = ?",
                    (preset_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def lang_preset_ids(lang: str) -> list[int]:
    """Distinct preset ids of the (non-deleted) decks of a language, most-used first (#1696)."""
    conn = get_db()
    try:
        rows = conn.execute(
            """SELECT preset_id, COUNT(*) AS n FROM decks
               WHERE lang = ? AND deleted_at IS NULL AND preset_id IS NOT NULL
               GROUP BY preset_id ORDER BY n DESC, preset_id""",
            (lang,),
        ).fetchall()
    finally:
        conn.close()
    return [r["preset_id"] for r in rows]


LANG_CATEGORY_SWITCHES = ("reading_enabled", "listening_enabled", "creating_enabled")


def lang_switch_preset_ids(lang: str, create: bool = False) -> list[int]:
    """Presets holding a language's category switches (#1711), same rule as the
    home page reads them (#898): Chinese decks use their own presets; every
    other language only its language preset. Never the decks' own presets
    there: a Spanish deck bound to the default preset would switch Chinese."""
    from languages import DEFAULT_LANG
    if not lang or lang == DEFAULT_LANG:
        return lang_preset_ids(DEFAULT_LANG)
    preset = get_lang_preset(lang, create=create)
    return [preset["id"]] if preset else []


def get_lang_category_switches(lang: str) -> dict:
    """On when any of the language's switch presets has it on (as the home row)."""
    presets = [p for p in (get_preset(i) for i in lang_switch_preset_ids(lang)) if p]
    if not presets:
        return {k: 1 for k in LANG_CATEGORY_SWITCHES}
    return {k: 1 if any(p.get(k, 1) for p in presets) else 0
            for k in LANG_CATEGORY_SWITCHES}


def set_lang_category_switches(lang: str, switches: dict) -> dict:
    """Validates first: an unknown key or a non-0/1 value (ValueError) writes nothing."""
    if not isinstance(switches, dict):
        raise ValueError("switches must be an object")
    clean = {}
    for k, v in switches.items():
        if k not in LANG_CATEGORY_SWITCHES:
            raise ValueError(f"unknown switch: {k}")
        if v not in (0, 1, True, False):
            raise ValueError(f"{k} must be 0 or 1")
        clean[k] = 1 if v else 0
    if clean:
        for pid in lang_switch_preset_ids(lang, create=True):
            update_preset(pid, clean)
    return get_lang_category_switches(lang)


def get_lang_queue_mix(lang: str) -> dict:
    ids = lang_preset_ids(lang)
    presets = [get_preset(i) for i in ids]
    presets = [p for p in presets if p]
    return {
        "lang": lang,
        "queue_mix": presets[0]["queue_mix"] if presets else None,
        "presets": [{"id": p["id"], "name": p["name"]} for p in presets],
        "switches": get_lang_category_switches(lang),
    }


def set_lang_queue_mix(lang: str, value) -> dict:
    """Write one queue mix onto every preset used by the language's decks (#1696).
    Validates first: an invalid value (ValueError) writes nothing."""
    from .cards import normalize_queue_mix  # cards imports presets: avoid a cycle
    normalize_queue_mix(value)
    for pid in lang_preset_ids(lang):
        update_preset(pid, {"queue_mix": value})
    return get_lang_queue_mix(lang)


def get_lang_preset(lang: str | None, create: bool = False) -> dict | None:
    """The preset a language tree's decks are bound to (issue #806).

    Chinese decks hang off the default preset (id=2 in production); every other
    language has its own default in lang_presets (#1900), whatever that preset
    is called. Read-only by default.

    Pass create=True on write paths (#898): silently falling back to the
    default preset there would write one language's settings onto Chinese —
    an unused extra preset row is the cheaper mistake by far.
    """
    from languages import DEFAULT_LANG
    from .core import _ensure_lang_preset

    conn = get_db()
    if not lang or lang == DEFAULT_LANG:
        row = conn.execute("SELECT * FROM deck_presets WHERE is_default = 1 LIMIT 1").fetchone()
        conn.close()
        return dict(row) if row else None

    query = ("SELECT p.* FROM lang_presets lp JOIN deck_presets p ON p.id = lp.preset_id "
             "WHERE lp.lang = ?")
    row = conn.execute(query, (lang,)).fetchone()
    if row is None and create:
        _ensure_lang_preset(conn, lang)
        row = conn.execute(query, (lang,)).fetchone()
    conn.close()
    return dict(row) if row else None
