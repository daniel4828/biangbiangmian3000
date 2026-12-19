"""First-use state and the onboarding write of one account database (#1748, T62).

Only the invited members' first screens use this (routes/onboarding.py decides
who). Reading is cheap (three LIMIT 1 queries); the one write, apply_onboarding(),
runs completely inside one database.transaction().
"""
import languages
from .core import get_db, transaction
from .decks import get_or_create_deck_path
from .presets import get_default_preset, get_lang_preset, update_preset
from .stories import (get_app_setting, get_disabled_langs, set_app_setting,
                      set_lang_enabled)

ONBOARDING_DONE_KEY = "onboarding_done"
NEW_PER_DAY_CHOICES = (5, 10, 20)


def get_first_use_state() -> dict:
    """What the account already has: entries, (live) cards, review log rows, and
    whether onboarding was finished before (app setting onboarding_done)."""
    conn = get_db()
    try:
        has_entries = conn.execute("SELECT 1 FROM entries LIMIT 1").fetchone() is not None
        has_cards = conn.execute(
            "SELECT 1 FROM cards WHERE deleted_at IS NULL LIMIT 1").fetchone() is not None
        has_reviews = conn.execute("SELECT 1 FROM review_log LIMIT 1").fetchone() is not None
    finally:
        conn.close()
    return {
        "has_entries": has_entries,
        "has_cards": has_cards,
        "has_reviews": has_reviews,
        "done": get_app_setting(ONBOARDING_DONE_KEY) == "1",
    }


def get_enabled_langs() -> list[str]:
    """Registered languages that are not switched off in Settings (#1252)."""
    disabled = set(get_disabled_langs())
    return [lang for lang in languages.LANGUAGES if lang not in disabled]


def get_new_per_day_by_lang(langs: list[str]) -> dict:
    """New cards per day of each language's scheduling preset (read only: a
    language without a preset of its own shows the default preset's value)."""
    default = get_default_preset()
    result = {}
    for lang in langs:
        preset = get_lang_preset(lang) or default
        result[lang] = preset["new_per_day"] if preset else None
    return result


def apply_onboarding(langs: list[str], new_per_day: int) -> None:
    """Languages, new cards per day and the language deck trees of a new account.

    ValueError for an empty/unknown language list or a new_per_day outside
    NEW_PER_DAY_CHOICES (nothing is written). zh can never be switched off
    (set_lang_enabled's rule), so choosing only es leaves zh enabled too.
    Idempotent: a second call re-applies the same values."""
    chosen = list(dict.fromkeys(langs or []))
    if not chosen:
        raise ValueError("Choose at least one language.")
    for lang in chosen:
        if not languages.is_valid_lang(lang):
            raise ValueError(f"Unknown language: {lang!r}")
    if new_per_day not in NEW_PER_DAY_CHOICES:
        raise ValueError("new_per_day must be one of "
                         + ", ".join(str(n) for n in NEW_PER_DAY_CHOICES))

    with transaction():
        for lang in languages.LANGUAGES:
            if lang == languages.DEFAULT_LANG and lang not in chosen:
                continue  # zh cannot be disabled
            set_lang_enabled(lang, lang in chosen)
        # The default preset first: language presets are cloned from it.
        default = get_default_preset()
        if default is None:
            raise RuntimeError("The account database has no default preset.")
        update_preset(default["id"], {"new_per_day": new_per_day})
        for lang in chosen:
            get_or_create_deck_path(languages.deck_root(lang), lang=lang)
            if lang != languages.DEFAULT_LANG:
                preset = get_lang_preset(lang, create=True)
                update_preset(preset["id"], {"new_per_day": new_per_day})
        set_app_setting(ONBOARDING_DONE_KEY, "1")
