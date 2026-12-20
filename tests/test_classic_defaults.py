"""Classic scheduling defaults for new member accounts (#1750).

The owner's database (and single-user mode) keeps today's custom rules; only a
freshly created database of a non-owner account in multi-user mode starts with
classic Anki behaviour.
"""

import os
import re

import pytest

import account_context
import database
import database.core
from account_context import Account

ROOT = os.path.dirname(os.path.dirname(__file__))
RULE_FIELDS = ("learning_hard_1d", "learning_good_compromise", "enable_probation",
               "leech_threshold", "learning_leech_threshold")


@pytest.fixture
def multi_user(monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")


def _account(tmp_path, name, is_owner):
    return Account(id=name, db_path=str(tmp_path / f"{name}.db"),
                   files_root=str(tmp_path / f"{name}-files"), is_owner=is_owner)


def _presets():
    conn = database.get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM deck_presets").fetchall()]
    finally:
        conn.close()


def _lang_preset(lang):
    conn = database.get_db()
    try:
        database.core._ensure_lang_preset(conn, lang)
    finally:
        conn.close()
    return [p for p in _presets() if p["name"] != "Default" and p["name"] != "Anki Default"]


def _assert_classic(preset):
    assert preset["learning_hard_1d"] == 0
    assert preset["learning_good_compromise"] == 0
    assert preset["enable_probation"] == 0
    assert preset["leech_threshold"] == 8
    assert preset["learning_leech_threshold"] == 8


def _assert_custom(preset):
    assert preset["learning_hard_1d"] == 1
    assert preset["learning_good_compromise"] == 1
    assert preset["enable_probation"] == 1
    assert preset["learning_leech_threshold"] == 6


def test_member_database_gets_classic_defaults(tmp_path, multi_user):
    member = _account(tmp_path, "member", is_owner=False)
    with account_context.use(member):
        database.init_db()
        presets = _presets()
        assert presets
        for p in presets:
            _assert_classic(p)
        by_name = {p["name"]: p for p in presets}
        assert by_name["Anki Default"]["learning_steps"] == "1m 10m"
        assert database.get_app_setting("daily_target_enabled") == "0"
        assert database.get_daily_target_settings("zh")["enabled"] is False
        assert database.get_daily_target_settings("es")["enabled"] is False
        # language presets are cloned from the default preset: classic propagates
        for p in _lang_preset("es"):
            _assert_classic(p)


def test_owner_database_keeps_custom_rules(tmp_path, multi_user):
    owner = _account(tmp_path, "owner", is_owner=True)
    with account_context.use(owner):
        database.init_db()
        presets = _presets()
        for p in presets:
            _assert_custom(p)
        by_name = {p["name"]: p for p in presets}
        assert by_name["Default"]["leech_threshold"] == 3
        assert database.get_app_setting("daily_target_enabled") is None
        assert database.get_daily_target_settings("zh")["enabled"] is True


def test_single_user_database_keeps_custom_rules(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "single.db"))
    database.init_db()
    for p in _presets():
        _assert_custom(p)
    assert database.get_daily_target_settings("zh")["enabled"] is True


def test_reinit_does_not_touch_member_changes(tmp_path, multi_user):
    member = _account(tmp_path, "member", is_owner=False)
    with account_context.use(member):
        database.init_db()
        conn = database.get_db()
        conn.execute("UPDATE deck_presets SET learning_hard_1d = 1")
        conn.commit()
        conn.close()
        database.set_app_setting("daily_target_enabled", "1")
        database.init_db()
        assert all(p["learning_hard_1d"] == 1 for p in _presets())
        assert all(p["leech_threshold"] == 8 for p in _presets())
        assert database.get_app_setting("daily_target_enabled") == "1"


def test_new_preset_follows_the_default_preset(tmp_path, multi_user):
    member = _account(tmp_path, "member", is_owner=False)
    owner = _account(tmp_path, "owner", is_owner=True)
    with account_context.use(member):
        database.init_db()
        pid = database.insert_preset({**database.default_preset(), "name": "Mine"})
        _assert_classic(database.get_preset(pid))
    with account_context.use(owner):
        database.init_db()
        pid = database.insert_preset({**database.default_preset(), "name": "Mine"})
        p = database.get_preset(pid)
        _assert_custom(p)
        assert p["leech_threshold"] in (3, 8)  # follows the owner's default preset


def test_info_texts_and_icons_exist():
    with open(os.path.join(ROOT, "static", "js", "tools.js"), encoding="utf-8") as f:
        tools = f.read()
    with open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8") as f:
        html = f.read()
    for key in ("hard_1d", "good_compromise", "enable_probation", "leech_threshold",
                "learning_leech_threshold", "sibling_separation"):
        assert re.search(rf"^\s*{key}: \[", tools, re.M), f"INFO_TEXT missing {key}"
        assert f'data-info="{key}"' in html, f"index.html missing icon for {key}"
