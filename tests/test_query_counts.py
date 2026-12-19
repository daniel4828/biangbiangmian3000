"""Query-count guard for the review queue (#1748, T70).

`ensure_daily_target` ran `SELECT new_per_day FROM preset_category_overrides`
once per candidate card (3,100 statements for one "next card" request on an
account with 2,400 due cards, scripts/bench_journeys.py). The lookup is now
cached per call; this test keeps it that way: the number of override lookups
must not depend on the number of cards.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import account_context
import database
from database import core
from legacy_fixtures import build_legacy_db


def _override_lookups(monkeypatch, db_path) -> int:
    monkeypatch.setattr(core, "DB_PATH", str(db_path))
    seen = []
    real_open = core._open_connection

    def traced(*a, **k):
        conn = real_open(*a, **k)
        conn.set_trace_callback(
            lambda sql: seen.append(sql) if "FROM preset_category_overrides" in sql else None)
        return conn

    monkeypatch.setattr(core, "_open_connection", traced)
    with account_context.use(None):
        database.ensure_daily_target("zh")
    return len(seen)


def test_override_lookup_count_does_not_grow_with_cards(tmp_path, monkeypatch):
    db = tmp_path / "srs.db"
    build_legacy_db(db)
    n = _override_lookups(monkeypatch, db)
    # a handful of (preset, category) pairs, never one per card (270 cards here)
    assert n <= 12, n
