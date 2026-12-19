"""Backup set of a multi-user installation, restore, retention (T80, #1748).

World: Alice (owner, adopted legacy database with an audio file) and Ben (invited
account with a deck, a card, a review and a file). Everything lives in tmp_path;
the real data/ is never touched.
"""
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta

import pytest
from argon2 import PasswordHasher

import account_context
import auth
import owner_adoption as oa
from database import accounts, core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backup_all as ba  # noqa: E402
import backup_retention as br  # noqa: E402
import restore_set as rs  # noqa: E402

from tests.legacy_fixtures import _card_row, build_legacy_db  # noqa: E402

PW = "alice has a long passphrase"
PW2 = "another long passphrase"
NOW = datetime(2026, 12, 19, 10, 0, 0, tzinfo=oa.BERLIN)
HAVE_ZSTD = shutil.which("zstd") is not None


@pytest.fixture(scope="session")
def legacy_template(tmp_path_factory):
    d = tmp_path_factory.mktemp("alice-template-backup")
    build_legacy_db(d / "data" / "srs.db")
    return d


def rows(db_path, sql):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


class World:
    def __init__(self, root):
        self.root = root
        self.data = str(root / "data")
        self.db = str(root / "data" / "srs.db")
        self.accounts_db = str(root / "data" / "accounts.db")
        self.backups = str(root / "data" / "backups")
        self.owner = None
        self.ben = None

    def backup(self, **kw):
        kw.setdefault("now", NOW)
        return ba.create_set(self.data, self.backups, base_dir=str(self.root), log=lambda s: None, **kw)

    def restore(self, set_dir, target, **kw):
        kw.setdefault("base_dir", str(self.root))
        return rs.restore_set(set_dir, target, **kw)


@pytest.fixture
def world(tmp_path, monkeypatch, legacy_template):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "data" / "accounts.db"))
    monkeypatch.setattr(auth, "USERS_ROOT", str(tmp_path / "data" / "users"))
    monkeypatch.setattr(auth, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    monkeypatch.setattr(auth, "_dummy_cache", None)
    monkeypatch.setattr(core, "DB_PATH", str(tmp_path / "fallback.db"))
    shutil.copytree(legacy_template / "data", tmp_path / "data")
    w = World(tmp_path)

    report = oa.adopt(w.db, w.accounts_db, "alice", PW, w.backups, apply=True)
    assert report.ok, report.render()
    w.owner = next(a for a in accounts.list_accounts() if a["is_owner"])

    _, tok = auth.create_invitation(created_by=w.owner["id"])
    ben = auth.accept_invitation(token=tok, username="benny", password=PW2)
    w.ben = ben
    acct = account_context.Account(id=ben["id"], db_path=ben["db_path"], files_root=ben["files_root"])
    with account_context.use(acct):
        core.init_db()
        import database
        parent = database.get_or_create_deck_path("Spanish::Daily", lang="es")
        leaf = database.get_or_create_category_decks(parent, "Daily")
        conn = core.get_db()
        try:
            cur = conn.execute(
                "INSERT INTO entries (word_zh, lang, definition, note_type, source, date_added) "
                "VALUES ('hola', 'es', 'hello', 'vocabulary', 'test', '2026-12-01 10:00:00')")
            card = _card_row(random.Random(7), "review", 1)
            card.update(word_id=cur.lastrowid, deck_id=leaf["reading"], category="reading")
            cols = list(card)
            cid = conn.execute(
                f"INSERT INTO cards ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [card[k] for k in cols]).lastrowid
            conn.execute(
                "INSERT INTO review_log (card_id, reviewed_at, rating, state, last_interval) "
                "VALUES (?, '2026-12-02 09:00:00', 3, 'review', 4)", (cid,))
            conn.commit()
        finally:
            conn.close()
    os.makedirs(os.path.join(ben["files_root"], "uploads"), exist_ok=True)
    with open(os.path.join(ben["files_root"], "uploads", "note.txt"), "w") as f:
        f.write("ben's file")
    # Owner media that IS part of a set (data/audio is archived-feature data and is not).
    os.makedirs(tmp_path / "data" / "media", exist_ok=True)
    (tmp_path / "data" / "media" / "photo.bin").write_bytes(b"photo-bytes")
    # Regenerable cache that must NOT be part of a set.
    os.makedirs(tmp_path / "data" / "tts", exist_ok=True)
    (tmp_path / "data" / "tts" / "cache.mp3").write_bytes(b"cache")
    return w


def ben_db(w):
    return w.ben["db_path"]


# --- backup -----------------------------------------------------------------------

@pytest.mark.parametrize("compress", [False, pytest.param(True, marks=pytest.mark.skipif(
    not HAVE_ZSTD, reason="zstd not installed"))])
def test_backup_restore_roundtrip(world, tmp_path, compress):
    alice_reviews = rows(world.db, "SELECT * FROM review_log ORDER BY id")
    ben_cards = rows(ben_db(world), "SELECT * FROM cards ORDER BY id")
    ben_reviews = rows(ben_db(world), "SELECT * FROM review_log ORDER BY id")
    assert alice_reviews and ben_cards and ben_reviews

    set_dir = world.backup(compress=compress)
    assert os.path.basename(set_dir) == "set_2026-12-19_10-00-00"
    assert os.path.isfile(os.path.join(set_dir, "COMPLETE"))
    rep = ba.verify_set(set_dir)
    assert rep.ok, rep.render()

    manifest = json.load(open(os.path.join(set_dir, "manifest.json")))
    assert {a["id"] for a in manifest["accounts"]} == {world.owner["id"], world.ben["id"]}
    paths = {e["path"] for e in manifest["files"]}
    assert any(p.startswith("accounts.db") for p in paths)
    assert any(p.startswith(f"accounts/{world.owner['id']}/srs.db") for p in paths)
    assert any(p.startswith(f"accounts/{world.ben['id']}/srs.db") for p in paths)
    assert f"accounts/{world.owner['id']}/files/media/photo.bin" in paths
    assert not any("/audio/" in p for p in paths)                 # archived feature dir excluded
    assert f"accounts/{world.ben['id']}/files/uploads/note.txt" in paths
    assert not any("tts" in p.split("/") for p in paths)          # regenerable cache excluded
    assert not any("backups" in p.split("/") for p in paths)
    for e in manifest["files"]:
        assert e["size"] > 0 and len(e["sha256"]) == 64
        if e["kind"] != "file":
            assert e["integrity"] == "ok" and e["tables"]
    ben_entry = next(e for e in manifest["files"] if e["path"].startswith(f"accounts/{world.ben['id']}/srs.db"))
    assert ben_entry["tables"]["cards"] == len(ben_cards)
    assert (ben_entry["compression"] == "zstd") == compress

    target = tmp_path / "restore"
    dry = world.restore(set_dir, target)
    assert dry.ok and dry.dry_run, dry.render()
    assert not target.exists() or not os.listdir(target)

    done = world.restore(set_dir, target, apply=True)
    assert done.ok, done.render()
    assert any("functional check" in c.name for c in done.checks)

    # Content identical after restore.
    assert rows(str(target / "srs.db"), "SELECT * FROM review_log ORDER BY id") == alice_reviews
    ben_restored = str(target / "users" / world.ben["id"] / "srs.db")
    assert rows(ben_restored, "SELECT * FROM cards ORDER BY id") == ben_cards
    assert rows(ben_restored, "SELECT * FROM review_log ORDER BY id") == ben_reviews
    assert (target / "media" / "photo.bin").read_bytes() == b"photo-bytes"
    assert not (target / "audio").exists()
    assert (target / "users" / world.ben["id"] / "files" / "uploads" / "note.txt").read_text() == "ben's file"
    assert not (target / "tts").exists()

    # accounts.db of the restored copy points at the restored files; the live one is untouched.
    with oa._accounts_at(str(target / "accounts.db")) as acc:
        restored = {a["id"]: a for a in acc.list_accounts()}
    assert restored[world.owner["id"]]["db_path"] == str(target / "srs.db")
    assert restored[world.ben["id"]]["db_path"] == ben_restored
    assert restored[world.ben["id"]]["files_root"] == str(target / "users" / world.ben["id"] / "files")
    assert accounts.get_account(world.ben["id"])["db_path"] == world.ben["db_path"]
    # The restored databases are exactly the set's contents (the functional check ran on copies).
    assert oa._counts(oa._ro(ben_restored)) == ben_entry["tables"]


def test_archived_feature_dirs_are_excluded_with_a_sized_warning(world):
    books = os.path.join(world.data, "books")
    os.makedirs(books)
    with open(os.path.join(books, "big.epub"), "wb") as f:
        f.write(b"x" * 3000)
    set_dir = world.backup()
    manifest = json.load(open(os.path.join(set_dir, "manifest.json")))
    paths = {e["path"] for e in manifest["files"]}
    assert not any("/books/" in p or "/audio/" in p for p in paths)
    assert any(w.startswith("not backed up: books (") and "archived feature data" in w
               for w in manifest["warnings"])
    assert any(w.startswith("not backed up: audio (") for w in manifest["warnings"])
    assert os.path.exists(os.path.join(books, "big.epub"))      # nothing deleted
    assert ba.verify_set(set_dir).ok


def _media(set_dir, w, rel):
    return os.path.join(set_dir, "accounts", w.owner["id"], "files", rel)


def test_second_set_hard_links_unchanged_media_and_copies_changed(world, tmp_path):
    changing = os.path.join(world.data, "media", "changing.bin")
    with open(changing, "wb") as f:
        f.write(b"version-1")
    first = world.backup()
    with open(changing, "wb") as f:
        f.write(b"version-2!")
    second = world.backup(now=NOW + timedelta(hours=6))
    m2 = json.load(open(os.path.join(second, "manifest.json")))
    by_path = {e["path"]: e for e in m2["files"]}
    owner = world.owner["id"]
    same = by_path[f"accounts/{owner}/files/media/photo.bin"]
    assert same["linked_from"] == os.path.basename(first)
    assert (os.stat(_media(first, world, "media/photo.bin")).st_ino
            == os.stat(_media(second, world, "media/photo.bin")).st_ino)
    assert "linked_from" not in by_path[f"accounts/{owner}/files/media/changing.bin"]
    assert (os.stat(_media(first, world, "media/changing.bin")).st_ino
            != os.stat(_media(second, world, "media/changing.bin")).st_ino)
    assert ba.verify_set(second).ok

    # Retention deleting the older set must not break the newer one.
    shutil.rmtree(first)
    assert ba.verify_set(second).ok
    rep = world.restore(second, tmp_path / "restore", apply=True)
    assert rep.ok, rep.render()
    assert (tmp_path / "restore" / "media" / "photo.bin").read_bytes() == b"photo-bytes"
    assert (tmp_path / "restore" / "media" / "changing.bin").read_bytes() == b"version-2!"


def test_media_size_guard_fails_the_set(world, monkeypatch):
    with open(os.path.join(world.data, "media", "huge.bin"), "wb") as f:
        f.write(b"\0" * (2 * 1024 * 1024))
    monkeypatch.setenv("BACKUP_MAX_NEW_MEDIA_MB", "1")
    with pytest.raises(ba.SetBackupError, match="BACKUP_MAX_NEW_MEDIA_MB"):
        world.backup()
    set_dir = os.path.join(world.backups, "set_2026-12-19_10-00-00")
    assert not os.path.exists(os.path.join(set_dir, "COMPLETE"))
    assert os.path.exists(os.path.join(set_dir, "INCOMPLETE.txt"))
    monkeypatch.setenv("BACKUP_MAX_NEW_MEDIA_MB", "100")
    assert os.path.isfile(os.path.join(world.backup(now=NOW + timedelta(hours=1)), "COMPLETE"))


def test_account_list_is_read_from_the_copy_not_the_live_database(world, monkeypatch):
    original = ba._Builder.add_db

    def add_db_then_new_account(self, src, logical, *a, **kw):
        result = original(self, src, logical, *a, **kw)
        if logical == "accounts.db":      # an account appears right after the copy was taken
            _, tok = auth.create_invitation(created_by=world.owner["id"])
            auth.accept_invitation(token=tok, username="carla", password=PW2)
        return result

    monkeypatch.setattr(ba._Builder, "add_db", add_db_then_new_account)
    set_dir = world.backup()
    manifest = json.load(open(os.path.join(set_dir, "manifest.json")))
    assert {a["id"] for a in manifest["accounts"]} == {world.owner["id"], world.ben["id"]}
    assert len(accounts.list_accounts()) == 3          # the live database does have her
    assert ba.verify_set(set_dir).ok


def test_unlisted_account_database_is_saved_with_a_warning(world):
    stray = os.path.join(world.data, "users", "stray", "srs.db")
    os.makedirs(os.path.dirname(stray))
    shutil.copyfile(world.db, stray)
    set_dir = world.backup()
    manifest = json.load(open(os.path.join(set_dir, "manifest.json")))
    assert any("stray" in w for w in manifest["warnings"])
    assert any(e["path"] == "unlisted/stray/srs.db" for e in manifest["files"])


# --- refusals ---------------------------------------------------------------------------

def test_corrupt_media_file_is_refused(world, tmp_path):
    set_dir = world.backup()
    note = os.path.join(set_dir, "accounts", world.ben["id"], "files", "uploads", "note.txt")
    with open(note, "w") as f:
        f.write("tampered")
    assert not ba.verify_set(set_dir).ok
    target = tmp_path / "restore"
    rep = world.restore(set_dir, target, apply=True)
    assert not rep.ok
    assert not target.exists() or not os.listdir(target)


def test_corrupt_database_is_refused(world, tmp_path):
    set_dir = world.backup()
    db = os.path.join(set_dir, "accounts", world.ben["id"], "srs.db")
    with open(db, "r+b") as f:
        f.truncate(os.path.getsize(db) // 2)
    rep = world.restore(set_dir, tmp_path / "restore", apply=True)
    assert not rep.ok
    assert not (tmp_path / "restore").exists() or not os.listdir(tmp_path / "restore")


def test_missing_file_is_refused(world, tmp_path):
    set_dir = world.backup()
    os.remove(os.path.join(set_dir, "accounts", world.owner["id"], "files", "media", "photo.bin"))
    assert not world.restore(set_dir, tmp_path / "restore", apply=True).ok


def test_incomplete_set_is_refused(world, tmp_path):
    set_dir = world.backup()
    os.remove(os.path.join(set_dir, "COMPLETE"))
    rep = world.restore(set_dir, tmp_path / "restore", apply=True)
    assert not rep.ok and "incomplete" in rep.render()
    assert not (tmp_path / "restore").exists()


def test_tampered_manifest_is_refused(world, tmp_path):
    set_dir = world.backup()
    path = os.path.join(set_dir, "manifest.json")
    manifest = json.load(open(path))
    manifest["created_at"] = "1999-01-01T00:00:00"
    json.dump(manifest, open(path, "w"))
    assert not ba.verify_set(set_dir).ok


def test_backup_failure_leaves_no_complete_marker(world, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("simulated disk failure")

    monkeypatch.setattr(oa, "_ro", boom)
    with pytest.raises(ba.SetBackupError):
        world.backup()
    set_dir = os.path.join(world.backups, "set_2026-12-19_10-00-00")
    assert os.path.isdir(set_dir) and not os.path.exists(os.path.join(set_dir, "COMPLETE"))
    assert os.path.exists(os.path.join(set_dir, "INCOMPLETE.txt"))
    assert not ba.verify_set(set_dir).ok


def test_non_empty_target_is_refused(world, tmp_path):
    set_dir = world.backup()
    target = tmp_path / "full"
    target.mkdir()
    (target / "precious.txt").write_text("keep")
    rep = world.restore(set_dir, target, apply=True)
    assert not rep.ok
    assert os.listdir(target) == ["precious.txt"]


def test_live_data_directory_needs_the_flag(world, tmp_path):
    set_dir = world.backup()
    rep = world.restore(set_dir, world.data, apply=True)
    assert not rep.ok and "live" in rep.render()
    # Even with the flag, a non-empty live directory is refused.
    rep = world.restore(set_dir, world.data, apply=True, allow_live=True)
    assert not rep.ok and "empty" in rep.render()


def test_live_restore_into_an_empty_directory_with_the_flag(world, tmp_path):
    set_dir = world.backup()
    live = tmp_path / "newlive"
    live.mkdir()
    assert not world.restore(set_dir, live, apply=True, live_data_dir=live).ok
    rep = world.restore(set_dir, live, apply=True, allow_live=True, live_data_dir=live)
    assert rep.ok, rep.render()


def test_single_user_installation_is_not_a_set(tmp_path):
    (tmp_path / "data").mkdir()
    with pytest.raises(ba.SetBackupError):
        ba.create_set(tmp_path / "data", tmp_path / "data" / "backups", log=lambda s: None)


# --- retention ---------------------------------------------------------------------------

RNOW = datetime(2026, 10, 23, 15, 0, 0)


def _set(d, ts, complete=True):
    p = d / f"set_{ts:%Y-%m-%d_%H-%M-%S}"
    p.mkdir()
    (p / "manifest.json").write_text("{}")
    if complete:
        (p / "COMPLETE").write_text("x")
    return p.name


def test_retention_parses_set_names_only_exactly():
    assert br.parse_timestamp("set_2026-10-23_12-00-02") == datetime(2026, 10, 23, 12, 0, 2)
    assert br.parse_timestamp("set_2026-10-23_12-00-02.db") is None
    assert br.parse_timestamp("set_2026-10-23") is None
    assert br.parse_timestamp(".set_2026-10-23_12-00-02.partial") is None


def test_retention_manages_sets_as_a_whole_and_touches_nothing_else(tmp_path):
    d = tmp_path / "backups"
    d.mkdir()
    old_a = _set(d, datetime(2020, 1, 1))
    old_b = _set(d, datetime(2020, 1, 31))          # same month, newer -> keeps this one
    recent = _set(d, RNOW - timedelta(hours=3))
    stale_incomplete = _set(d, datetime(2020, 3, 1), complete=False)
    fresh_incomplete = _set(d, RNOW - timedelta(hours=1), complete=False)
    (d / "set_notes").mkdir()
    (d / "set_notes" / "x.txt").write_text("mine")
    (d / "pre-728-fix-20260813-083803.db").write_bytes(b"keep me")
    (d / "srs_2020-01-01_00-00-00.db").write_bytes(b"old")
    (d / "srs_2020-01-31_00-00-00.db").write_bytes(b"old")
    (d / "srs_2026-10-23_12-00-00.db").write_bytes(b"recent")

    plan = br.run(str(d), apply=True, compress=False, now=RNOW)
    left = set(os.listdir(d))
    assert old_b in left and recent in left and fresh_incomplete in left
    assert old_a not in left and stale_incomplete not in left
    assert not (d / old_a).exists()
    assert (d / "set_notes" / "x.txt").read_text() == "mine"
    assert "pre-728-fix-20260813-083803.db" in left
    assert "srs_2020-01-31_00-00-00.db" in left and "srs_2020-01-01_00-00-00.db" not in left
    assert "srs_2026-10-23_12-00-00.db" in left
    assert old_a in plan.delete and old_b in plan.keep


def test_retention_dry_run_keeps_the_directories(tmp_path):
    d = tmp_path / "backups"
    d.mkdir()
    _set(d, datetime(2020, 1, 1))
    new = _set(d, datetime(2020, 1, 31))
    plan = br.run(str(d), apply=False, compress=False, now=RNOW)
    assert len(os.listdir(d)) == 2 and new in plan.keep


def test_newest_set_is_kept_independent_of_single_file_snapshots():
    names = ["set_2020-01-01_00-00-00", "srs_2026-10-23_12-00-00.db"]
    plan = br.plan_retention(names, RNOW)
    assert "set_2020-01-01_00-00-00" in plan.keep
    assert plan.delete == []


# --- backup_db.sh -----------------------------------------------------------------------

def _run_script(world, tmp_path, db, bdir):
    env = {**os.environ, "BACKUP_DB": str(db), "BACKUP_DIR": str(bdir), "BACKUP_PYTHON": sys.executable}
    env.pop("MULTI_USER", None)
    return subprocess.run(["bash", os.path.join(ROOT, "scripts", "backup_db.sh")],
                          env=env, capture_output=True, text=True, cwd=str(tmp_path))


def test_backup_db_sh_writes_a_set_in_a_multi_user_installation(world, tmp_path):
    bdir = tmp_path / "script-backups"
    r = _run_script(world, tmp_path, world.db, bdir)
    assert r.returncode == 0, r.stderr + r.stdout
    names = os.listdir(bdir)
    sets = [n for n in names if n.startswith("set_")]
    assert len(sets) == 1 and not [n for n in names if n.startswith("srs_")]
    assert ba.verify_set(str(bdir / sets[0])).ok


@pytest.mark.skipif(shutil.which("sqlite3") is None, reason="sqlite3 CLI not installed")
def test_backup_db_sh_single_user_is_unchanged(tmp_path):
    db = tmp_path / "plain" / "srs.db"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.execute("create table t(x)")
    con.commit()
    con.close()
    bdir = tmp_path / "plain-backups"
    r = _run_script(None, tmp_path, db, bdir)
    assert r.returncode == 0, r.stderr + r.stdout
    names = os.listdir(bdir)
    assert len(names) == 1 and names[0].startswith("srs_")
    assert names[0].endswith(".db.zst" if HAVE_ZSTD else ".db")
    assert not [n for n in names if n.startswith("set_")]
