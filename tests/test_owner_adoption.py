"""Adoption of the existing single-user database as the owner's account (T50, #1748).

Scenarios K (migration preserves everything), L (restore works) and P
(interrupted and repeated runs), against a synthetic legacy database for the
fictional learner "Alice" (tests/legacy_fixtures.py). Nothing here touches
data/srs.db: every test works on a copy in tmp_path.
"""
import hashlib
import os
import shutil
import sqlite3

import pytest
from argon2 import PasswordHasher

import account_context
import auth
import database
import owner_adoption as oa
import srs
from database import accounts, core

from tests.legacy_fixtures import build_legacy_db

PW = "alice has a long passphrase"
PW2 = "another long passphrase"


# --- fixtures ----------------------------------------------------------------

@pytest.fixture(scope="session")
def legacy_template(tmp_path_factory):
    d = tmp_path_factory.mktemp("alice-template")
    facts = build_legacy_db(d / "data" / "srs.db")
    return d, facts


class Env:
    def __init__(self, root):
        self.root = root
        self.db = str(root / "data" / "srs.db")
        self.accounts_db = str(root / "data" / "accounts.db")
        self.backups = str(root / "data" / "backups")

    def adopt(self, apply=True, **kw):
        args = dict(username="alice", password=PW, backup_dir=self.backups, apply=apply)
        args.update(kw)
        return oa.adopt(self.db, self.accounts_db, **args)

    def owner(self):
        if not os.path.exists(self.accounts_db):
            return None
        return next((a for a in accounts.list_accounts() if a["is_owner"]), None)


@pytest.fixture
def env(tmp_path, monkeypatch, legacy_template):
    template, _ = legacy_template
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "data" / "accounts.db"))
    monkeypatch.setattr(auth, "USERS_ROOT", str(tmp_path / "data" / "users"))
    monkeypatch.setattr(auth, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    monkeypatch.setattr(auth, "_dummy_cache", None)
    monkeypatch.setattr(core, "DB_PATH", str(tmp_path / "fallback.db"))  # safety net
    shutil.copytree(template / "data", tmp_path / "data")
    return Env(tmp_path)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def account_for(db_path, account_id="legacy-check"):
    return account_context.Account(id=account_id, db_path=db_path,
                                   files_root=os.path.dirname(db_path),
                                   is_admin=True, is_owner=True)


def scheduling_snapshot(db_path):
    """Per card: scheduling columns plus the interval labels the UI would show."""
    out = {}
    with account_context.use(account_for(db_path)):
        conn = core.get_db()
        try:
            ids = [r[0] for r in conn.execute("SELECT id FROM cards ORDER BY id")]
        finally:
            conn.close()
        for cid in ids:
            card = database.get_card(cid)
            sched = {k: card[k] for k in oa.CARD_SCHED_COLS if k in card}
            out[cid] = (sched, srs.preview_intervals(card))
    return out


def rows(db_path, sql):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


# --- the legacy fixture itself ---------------------------------------------------

def test_legacy_fixture_covers_every_state(env, legacy_template):
    _, facts = legacy_template
    states = dict(rows(env.db, "SELECT state, COUNT(*) FROM cards GROUP BY state"))
    assert set(states) == {"new", "learning", "review", "relearn", "suspended"}
    assert rows(env.db, "SELECT COUNT(*) FROM cards WHERE is_leech = 1")[0][0] > 0
    assert rows(env.db, "SELECT COUNT(*) FROM cards WHERE buried_until IS NOT NULL")[0][0] > 0
    assert rows(env.db, "SELECT COUNT(*) FROM cards WHERE stability IS NOT NULL")[0][0] > 50
    assert rows(env.db, "SELECT COUNT(*) FROM review_log")[0][0] == facts["reviews"] > 300
    assert rows(env.db, "SELECT COUNT(DISTINCT lang) FROM entries")[0][0] == 3
    assert rows(env.db, "SELECT COUNT(*) FROM story_sentences")[0][0] > 0
    assert rows(env.db, "SELECT COUNT(DISTINCT preset_id) FROM decks")[0][0] >= 2


# --- scenario K: dry run, apply, preservation ---------------------------------------

def test_dry_run_changes_nothing(env):
    before = sha(env.db)
    report = env.adopt(apply=False)
    assert report.ok, report.render()
    assert report.dry_run and report.data["plan"]
    assert sha(env.db) == before
    assert not os.path.exists(env.accounts_db)
    assert not os.path.exists(env.backups)


def test_apply_adopts_in_place_and_preserves_everything(env):
    fp_before = oa.fingerprint(env.db)
    sched_before = scheduling_snapshot(env.db)
    reviews_before = rows(env.db, "SELECT * FROM review_log ORDER BY id")
    assert sched_before

    report = env.adopt()
    assert report.ok, report.render()
    assert report.data["already_adopted"] is False

    # Owner account points at the same file.
    owner = env.owner()
    assert owner["is_owner"] and owner["is_admin"] and owner["username"] == "alice"
    assert os.path.samefile(owner["db_path"], env.db)
    account, token = auth.login(username="alice", password=PW)
    assert account["id"] == owner["id"] and token
    acct = account_context.Account(id=account["id"], db_path=account["db_path"],
                                   files_root=account["files_root"], is_admin=True, is_owner=True)
    with account_context.use(acct):
        assert os.path.samefile(core.current_db_path(), env.db)
        assert core.get_db().execute("SELECT COUNT(*) FROM cards").fetchone()[0] == \
            fp_before["tables"]["cards"]["count"]

    # Semantic fingerprint: every pre-existing row identical.
    fp_after = oa.fingerprint(env.db, only_columns=oa.columns_of(fp_before))
    check = oa.Report()
    assert oa.compare_fingerprints(fp_before, fp_after, check), check.render()
    for t in ("cards", "review_log", "entries", "decks", "deck_presets", "stories",
              "story_sentences", "known_words"):
        assert fp_after["tables"][t]["sha256"] == fp_before["tables"][t]["sha256"], t
    assert fp_after["summary"]["cards_sched_sha256"] == fp_before["summary"]["cards_sched_sha256"]
    assert fp_after["summary"]["settings"]["alice_custom_setting"] == "kept"

    # Scheduling and review history equivalence.
    assert scheduling_snapshot(env.db) == sched_before
    assert rows(env.db, "SELECT * FROM review_log ORDER BY id") == reviews_before

    # Backup exists and verifies; media gaps are reported as warnings, not failures.
    assert oa.verify_backup(report.data["backup"]).ok
    media = {(m["table"], m["column"]): m for m in report.data["media"]}
    assert media[("audio_tracks", "audio_path")]["refs"] == 2
    assert media[("audio_tracks", "audio_path")]["missing"] == 1
    assert any("audio_path" in w.name for w in report.warnings)


def test_rerun_is_a_noop_for_the_account(env):
    first = env.adopt()
    assert first.ok, first.render()
    owner = env.owner()
    fp = oa.fingerprint(env.db)
    second = env.adopt()
    assert second.ok, second.render()
    assert second.data["already_adopted"] is True
    assert env.owner() == owner
    assert len(accounts.list_accounts()) == 1
    again = oa.fingerprint(env.db)
    for t in ("cards", "review_log", "entries", "decks", "deck_presets"):
        assert again["tables"][t]["sha256"] == fp["tables"][t]["sha256"], t


def test_tampering_is_detected(env):
    before = oa.fingerprint(env.db)
    conn = sqlite3.connect(env.db)
    conn.execute("UPDATE cards SET stability = stability + 1 WHERE id = (SELECT MIN(id) FROM cards "
                 "WHERE stability IS NOT NULL)")
    conn.execute("DELETE FROM review_log WHERE id = (SELECT MIN(id) FROM review_log)")
    conn.commit()
    conn.close()
    after = oa.fingerprint(env.db, only_columns=oa.columns_of(before))
    check = oa.Report()
    assert not oa.compare_fingerprints(before, after, check)
    failed = " ".join(c.name for c in check.failures)
    assert "cards" in failed and "review_log" in failed


def test_preexisting_fk_violation_is_a_warning(env):
    conn = sqlite3.connect(env.db)   # foreign keys are off on a plain connection
    conn.execute("INSERT INTO review_log (card_id, rating) VALUES (999999, 3)")
    conn.commit()
    conn.close()
    report = env.adopt()
    assert report.ok, report.render()
    assert any("foreign_key_check" in w.name for w in report.warnings)
    assert rows(env.db, "SELECT COUNT(*) FROM review_log WHERE card_id = 999999")[0][0] == 1


def test_weak_password_stops_before_anything_is_written(env):
    report = env.adopt(password="short")
    assert not report.ok
    assert not os.path.exists(env.backups) and not os.path.exists(env.accounts_db)


# --- scenario P: interrupted and repeated runs ---------------------------------------

def test_failure_creating_owner_then_rerun(env, monkeypatch):
    before = sha(env.db)

    def boom(**kw):
        raise RuntimeError("simulated crash while creating the owner")

    with monkeypatch.context() as m:
        m.setattr(auth, "create_owner", boom)
        failed = env.adopt()
    assert not failed.ok
    assert any("simulated crash" in c.detail for c in failed.failures)
    assert "ROLLBACK" in failed.render()
    assert sha(env.db) == before            # the learning database was not touched
    assert env.owner() is None
    assert os.path.exists(failed.data["backup"])

    done = env.adopt()
    assert done.ok, done.render()
    assert len(accounts.list_accounts()) == 1 and env.owner()["username"] == "alice"


def test_failure_in_migration_then_rerun(env, monkeypatch):
    before = sha(env.db)
    fp_before = oa.fingerprint(env.db)

    def boom():
        raise RuntimeError("simulated crash in init_db")

    with monkeypatch.context() as m:
        m.setattr(core, "init_db", boom)
        failed = env.adopt()
    assert not failed.ok
    assert any("simulated crash" in c.detail for c in failed.failures)
    assert sha(env.db) == before
    assert env.owner() is not None and len(accounts.list_accounts()) == 1

    done = env.adopt()
    assert done.ok, done.render()
    assert done.data["already_adopted"] is True      # the account survived the crash
    assert len(accounts.list_accounts()) == 1        # nothing duplicated
    after = oa.fingerprint(env.db, only_columns=oa.columns_of(fp_before))
    check = oa.Report()
    assert oa.compare_fingerprints(fp_before, after, check), check.render()


def test_refuses_corrupt_database(env):
    with open(env.db, "wb") as f:
        f.write(b"this is not a sqlite database" * 200)
    pre = oa.preflight(env.db, env.accounts_db)
    assert not pre.ok
    report = env.adopt()
    assert not report.ok
    assert not os.path.exists(env.backups) and not os.path.exists(env.accounts_db)


def test_refuses_missing_database(env):
    os.remove(env.db)
    assert not oa.preflight(env.db, env.accounts_db).ok
    assert not env.adopt().ok


def test_refuses_when_owner_points_elsewhere(env):
    auth.create_owner(username="someone", password=PW2, db_path="data/other.db", files_root="data")
    pre = oa.preflight(env.db, env.accounts_db)
    assert not pre.ok
    assert any("different database" in c.detail for c in pre.failures)
    assert not env.adopt().ok
    assert not os.path.exists(env.backups)


# --- scenario L: backup and restore ---------------------------------------------------

def test_backup_is_consistent_and_verified(env):
    path = oa.backup(env.db, env.backups)
    assert os.path.basename(path).startswith("srs_pre-multiuser_")
    assert os.path.exists(path + ".sha256") and os.path.exists(path + ".manifest.json")
    rep = oa.verify_backup(path)
    assert rep.ok, rep.render()
    live = sqlite3.connect(env.db)
    try:
        assert rep.data["manifest"]["tables"]["cards"] == \
            live.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    finally:
        live.close()


def test_truncated_backup_is_detected(env):
    path = oa.backup(env.db, env.backups)
    size = os.path.getsize(path)
    with open(path, "r+b") as f:
        f.truncate(size // 2)
    rep = oa.verify_backup(path)
    assert not rep.ok
    assert any("sha256" in c.name or "size" in c.name for c in rep.failures)


def test_backup_without_manifest_is_rejected(env):
    path = oa.backup(env.db, env.backups)
    os.remove(path + ".manifest.json")
    assert not oa.verify_backup(path).ok


def test_verify_restore_proves_a_restored_installation_works(env, tmp_path):
    report = env.adopt()
    assert report.ok, report.render()
    source_hash = sha(env.db)
    scratch = tmp_path / "scratch"
    rep = oa.verify_restore(report.data["backup"], scratch)
    assert rep.ok, rep.render()
    assert any("preview_intervals" in c.name for c in rep.checks)
    assert os.path.exists(scratch / "srs.db")
    assert sha(env.db) == source_hash            # the rehearsal never touches the live file


def test_verify_restore_refuses_a_damaged_backup(env, tmp_path):
    path = oa.backup(env.db, env.backups)
    with open(path, "r+b") as f:
        f.truncate(os.path.getsize(path) // 2)
    assert not oa.verify_restore(path, tmp_path / "scratch").ok


# --- accounts stay separate ------------------------------------------------------------

def test_new_invited_account_starts_empty(env):
    assert env.adopt().ok
    owner = env.owner()
    _, tok = auth.create_invitation(created_by=owner["id"])
    bob = auth.accept_invitation(token=tok, username="bobby", password=PW2)
    assert bob["db_path"] != owner["db_path"] and not os.path.exists(bob["db_path"])
    acct = account_context.Account(id=bob["id"], db_path=bob["db_path"],
                                   files_root=bob["files_root"])
    with account_context.use(acct):
        core.init_db()
        conn = core.get_db()
        try:
            for table in ("entries", "cards", "review_log", "stories", "known_words"):
                assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
            assert conn.execute(
                "SELECT COUNT(*) FROM app_settings WHERE key = 'alice_custom_setting'"
            ).fetchone()[0] == 0
        finally:
            conn.close()
    # ...and Alice's data is untouched by it.
    assert rows(env.db, "SELECT COUNT(*) FROM cards")[0][0] > 0
