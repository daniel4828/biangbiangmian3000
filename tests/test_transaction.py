"""database.transaction() / savepoint() (#1748, T20).

One unit of work over many database functions: they all keep their own
`conn = get_db() ... conn.commit(); conn.close()` code, and inside
transaction() those calls share one connection that commits once at the end.

Isolation: database.core.DB_PATH is patched to a tmp file (NOT database.DB_PATH).
"""
import sqlite3
import threading

import pytest

import database
import database.core


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "tx.db")
    monkeypatch.setattr(database.core, "DB_PATH", path)
    database.init_db()
    return path


def _committed(path: str, key: str):
    """What a completely separate connection sees."""
    conn = sqlite3.connect(path)
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


# -- outside a transaction nothing changes --------------------------------------

def test_outside_a_transaction_get_db_is_a_plain_connection(db):
    conn = database.get_db()
    try:
        assert isinstance(conn, sqlite3.Connection)
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('k', 'v')")
        conn.commit()
    finally:
        conn.close()
    assert _committed(db, "k") == "v"
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")  # really closed


def test_outside_a_transaction_rollback_still_works(db):
    conn = database.get_db()
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('k', 'v')")
    conn.rollback()
    conn.close()
    assert _committed(db, "k") is None


# -- commit / rollback ------------------------------------------------------------

def test_existing_functions_commit_together_at_the_end(db):
    with database.transaction():
        database.set_app_setting("a", "1")
        database.set_app_setting("b", "2")
        # their own commit() did not commit: nobody else sees the values yet
        assert _committed(db, "a") is None
        assert database.get_app_setting("a") == "1"  # but this context does
    assert _committed(db, "a") == "1"
    assert _committed(db, "b") == "2"


def test_exception_rolls_everything_back_and_is_reraised(db):
    database.set_app_setting("a", "old")
    with pytest.raises(RuntimeError, match="boom"):
        with database.transaction():
            database.set_app_setting("a", "new")
            database.set_app_setting("b", "new")
            raise RuntimeError("boom")
    assert _committed(db, "a") == "old"
    assert _committed(db, "b") is None
    # and the context is clean again
    assert database.core._tx_conn.get() is None
    database.set_app_setting("c", "3")
    assert _committed(db, "c") == "3"


def test_commit_and_close_inside_are_no_ops(db):
    with database.transaction():
        conn = database.get_db()
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('k', 'v')")
        conn.commit()
        conn.close()
        assert _committed(db, "k") is None          # commit() did not commit
        # close() did not close: still usable, same shared connection
        assert database.get_db().execute(
            "SELECT value FROM app_settings WHERE key = 'k'").fetchone()["value"] == "v"
    assert _committed(db, "k") == "v"


def test_rollback_inside_raises_instead_of_discarding_the_unit(db):
    with pytest.raises(RuntimeError, match="rollback"):
        with database.transaction():
            database.set_app_setting("a", "1")
            database.get_db().rollback()
    assert _committed(db, "a") is None  # the error rolled the whole unit back


def test_executescript_inside_raises(db):
    with pytest.raises(RuntimeError, match="executescript"):
        with database.transaction():
            database.get_db().executescript("SELECT 1;")


def test_with_conn_form_inside_does_not_commit(db):
    with pytest.raises(ValueError):
        with database.transaction():
            with database.get_db() as conn:
                conn.execute("INSERT INTO app_settings (key, value) VALUES ('k', 'v')")
            assert _committed(db, "k") is None
            raise ValueError("later failure")
    assert _committed(db, "k") is None


def test_row_factory_and_cursor_pass_through(db):
    with database.transaction():
        conn = database.get_db()
        assert conn.row_factory is sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT 1 AS x")
        assert cur.fetchone()["x"] == 1
        assert conn.total_changes >= 0


# -- nesting ----------------------------------------------------------------------

def test_nested_transaction_joins_the_outer_one(db):
    with database.transaction() as outer:
        with database.transaction() as inner:
            assert inner is outer
            database.set_app_setting("a", "1")
        # the inner block ending did not commit
        assert _committed(db, "a") is None
    assert _committed(db, "a") == "1"


def test_exception_in_inner_block_rolls_the_outer_unit_back(db):
    with pytest.raises(RuntimeError):
        with database.transaction():
            database.set_app_setting("a", "1")
            with database.transaction():
                database.set_app_setting("b", "2")
                raise RuntimeError("inner")
    assert _committed(db, "a") is None
    assert _committed(db, "b") is None


# -- threads ----------------------------------------------------------------------

def test_other_threads_do_not_see_the_transaction(db):
    seen = {}

    def worker():
        seen["tx"] = database.core._tx_conn.get()
        seen["value"] = database.get_app_setting("a")  # own connection

    with database.transaction():
        database.set_app_setting("a", "uncommitted")
        t = threading.Thread(target=worker)
        t.start()
        t.join()
    assert seen["tx"] is None
    assert seen["value"] is None  # uncommitted data is not visible there
    assert _committed(db, "a") == "uncommitted"


# -- savepoint --------------------------------------------------------------------

def test_savepoint_rolls_back_only_its_own_writes(db):
    with database.transaction():
        database.set_app_setting("outer", "1")
        with pytest.raises(RuntimeError, match="inner"):
            with database.savepoint():
                database.set_app_setting("inner", "1")
                raise RuntimeError("inner")
        database.set_app_setting("after", "1")
    assert _committed(db, "outer") == "1"
    assert _committed(db, "inner") is None
    assert _committed(db, "after") == "1"


def test_successful_savepoint_is_kept(db):
    with database.transaction():
        with database.savepoint():
            database.set_app_setting("a", "1")
    assert _committed(db, "a") == "1"


def test_savepoint_is_rolled_back_with_the_transaction(db):
    with pytest.raises(RuntimeError):
        with database.transaction():
            with database.savepoint():
                database.set_app_setting("a", "1")
            raise RuntimeError("late")
    assert _committed(db, "a") is None


def test_savepoint_needs_a_transaction(db):
    with pytest.raises(RuntimeError, match="transaction"):
        with database.savepoint():
            pass
