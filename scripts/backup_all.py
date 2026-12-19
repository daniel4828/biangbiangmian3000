#!/usr/bin/env python3
"""Backup of a whole multi-user installation as ONE set (#1748, T80).

A set is a directory `<backup_dir>/set_<Europe/Berlin time>/` holding

    accounts.db                        control database (online backup API)
    accounts/<account-id>/srs.db       every account's learning database (owner included)
    accounts/<account-id>/files/...    learning media of the account
    unlisted/<dir>/srs.db              data/users/*/srs.db that accounts.db does not list (warning)
    manifest.json                      per file: path, size, sha256, kind, account id,
                                       sqlite integrity and per-table row counts for databases
    COMPLETE                           written last: sha256 of manifest.json

Without the COMPLETE marker a set is incomplete and is refused by restore_set.py.
Every database is copied with the SQLite online backup API (safe while the app
runs; each database is consistent on its own, the set is taken within seconds).
The owner's file directories are all top-level directories of the owner's
files_root except the regenerable TTS cache, the backup directory, data/users and the
archived-feature directories (ARCHIVED_FEATURE_DIRS; listed with their size in the manifest
warnings). Unchanged media are hard-linked from the newest previous complete set (manifest
field "linked_from"); BACKUP_MAX_NEW_MEDIA_MB (default 2048) caps what one set may copy. With --compress (and a zstd binary) the databases are stored as .zst.

Usage (run from anywhere; relative paths in accounts.db are resolved against --base-dir,
default the repository root):
    python3 scripts/backup_all.py --data-dir data --backup-dir data/backups [--compress]
    python3 scripts/backup_all.py --verify data/backups/set_<time>
Exit code 0 only if the set was written AND verified.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import owner_adoption as oa  # noqa: E402

FORMAT = "bbm-backup-set-1"
SET_PREFIX = "set_"
MANIFEST = "manifest.json"
COMPLETE = "COMPLETE"
INCOMPLETE = "INCOMPLETE.txt"
# Top-level entries of a files root that are not learning media.
EXCLUDED_TOPLEVEL = {"backups", "users", "tts", "__pycache__"}
# Top-level directories of the OWNER's files root that belong to features removed in the
# multi-user release (#1748): podcast/audiobook/story audio (data/audio), e-books
# (data/books, data/kahneman_chapters), knowledge base and transcription
# (data/knowledge, data/podcast, data/podcasts), Signal inbox (data/signal).
# Their data is archived on disk, never deleted, but may be many GB and would otherwise be
# copied uncompressed into EVERY set (disk-full risk). They are NOT part of a set; each one
# found is recorded with its size in the manifest warnings. Back them up once by hand.
ARCHIVED_FEATURE_DIRS = {
    "audio", "books", "kahneman_chapters", "knowledge", "podcast", "podcasts", "signal",
}
DEFAULT_MAX_NEW_MEDIA_MB = 2048
_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class SetBackupError(RuntimeError):
    pass


def set_name(now: datetime) -> str:
    return SET_PREFIX + now.strftime("%Y-%m-%d_%H-%M-%S")


def _resolve(path: str, base_dir: str) -> str:
    return path if os.path.isabs(path) else os.path.join(base_dir, path)


def _sha256(path: str) -> str:
    return oa._sha256_file(path)


def _write_json(path: str, data) -> None:
    with open(path, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.chmod(path, 0o600)


def _zstd(*args) -> None:
    if shutil.which("zstd") is None:
        raise SetBackupError("zstd binary not found (needed for a compressed set)")
    subprocess.run(["zstd", "-q", *args], check=True)


def _tree_size(path: str) -> int:
    """Total bytes of the regular files below `path` (symbolic links not followed)."""
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for fn in files:
            fp = os.path.join(dirpath, fn)
            try:
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
            except OSError:
                pass
    return total


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _max_new_media_bytes() -> int:
    raw = os.environ.get("BACKUP_MAX_NEW_MEDIA_MB", "").strip()
    if not raw:
        return DEFAULT_MAX_NEW_MEDIA_MB * 1024 * 1024
    try:
        mb = float(raw)
    except ValueError:
        raise SetBackupError(f"BACKUP_MAX_NEW_MEDIA_MB={raw!r} is not a number") from None
    return int(mb * 1024 * 1024)


def _previous_set(backup_dir: str, current: str):
    """-> (set name, {logical path: manifest entry} of kind 'file') of the newest COMPLETE
    set in backup_dir other than `current`, or (None, {})."""
    try:
        names = sorted((n for n in os.listdir(backup_dir)
                        if n.startswith(SET_PREFIX) and n != current), reverse=True)
    except OSError:
        return None, {}
    for name in names:
        d = os.path.join(backup_dir, name)
        if not os.path.isfile(os.path.join(d, COMPLETE)):
            continue
        try:
            with open(os.path.join(d, MANIFEST)) as f:
                files = json.load(f)["files"]
            return name, {e["path"]: e for e in files if e.get("kind") == "file"}
        except (OSError, ValueError, KeyError, TypeError):
            return None, {}      # newest complete set unreadable: no linking, plain copies
    return None, {}


def _db_facts(path: str) -> tuple:
    """-> (integrity result list, per-table counts) of a database file, read-only."""
    conn = oa._ro(path)
    try:
        integ = [tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        counts = oa._counts(conn)
    finally:
        conn.close()
    return integ, counts


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

class _Builder:
    def __init__(self, set_dir, base_dir, compress, log):
        self.set_dir, self.base_dir, self.compress, self.log = set_dir, base_dir, compress, log
        self.files, self.warnings = [], []
        self.pending = []      # media files queued by add_file, written by flush_media

    def warn(self, text):
        self.warnings.append(text)
        self.log(f"  [WARN] {text}")

    def add_db(self, src, logical, account_id, kind="db", on_plain=None):
        """`on_plain(path)` is called with the uncompressed copy (before zstd replaces it)."""
        dest = os.path.join(self.set_dir, logical)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            s = oa._ro(src)
            d = sqlite3.connect(dest)
            try:
                s.backup(d)
                d.execute("PRAGMA journal_mode=DELETE")   # a plain file, no -wal/-shm in the set
            finally:
                d.close()
                s.close()
            integ, counts = _db_facts(dest)
        except sqlite3.Error as e:
            raise SetBackupError(f"cannot back up {logical}: {e}") from e
        if integ != [("ok",)]:
            raise SetBackupError(f"integrity_check of the copy of {logical} failed: {integ[:3]}")
        if on_plain is not None:
            on_plain(dest)
        stored, compression = dest, None
        if self.compress and shutil.which("zstd"):
            stored, compression = dest + ".zst", "zstd"
            _zstd("-f", "-T0", "-3", dest, "-o", stored)
            _zstd("-t", stored)
            os.remove(dest)
        os.chmod(stored, 0o600)
        self.files.append({
            "path": os.path.relpath(stored, self.set_dir).replace(os.sep, "/"),
            "kind": kind, "account_id": account_id, "compression": compression,
            "size": os.path.getsize(stored), "sha256": _sha256(stored),
            "integrity": "ok", "tables": counts,
        })

    def add_file(self, src, logical, account_id):
        """Queue a media file; flush_media() writes all queued files (link or copy)."""
        self.pending.append((src, logical, account_id))

    def flush_media(self, backup_dir):
        """Write the queued media. A file that is unchanged (same logical path, size and
        sha256) in the newest previous COMPLETE set is hard-linked from there instead of
        copied (any OSError, e.g. another filesystem: plain copy). Before copying, the total
        size of the files that really have to be copied is checked against
        BACKUP_MAX_NEW_MEDIA_MB (default 2048)."""
        prev_name, prev = _previous_set(backup_dir, os.path.basename(self.set_dir))
        plan, to_copy = [], 0
        for src, logical, account_id in self.pending:
            try:
                size = os.path.getsize(src)
                old = prev.get(logical)
                link_from, sha = None, None
                if old is not None and old.get("size") == size:
                    sha = _sha256(src)
                    old_path = os.path.join(backup_dir, prev_name, logical)
                    if sha == old.get("sha256") and os.path.isfile(old_path):
                        link_from = old_path
            except OSError as e:
                raise SetBackupError(f"cannot read media file {src}: {e}") from e
            if link_from is None:
                to_copy += size
            plan.append((src, logical, account_id, link_from, sha))
        limit = _max_new_media_bytes()
        if to_copy > limit:
            raise SetBackupError(
                f"{_human(to_copy)} of media would be copied into this set, more than "
                f"BACKUP_MAX_NEW_MEDIA_MB ({_human(limit)}). Check `du -sh data/*` for "
                f"directories that do not belong in a backup (set is incomplete)")
        for src, logical, account_id, link_from, sha in plan:
            dest = os.path.join(self.set_dir, logical)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            entry = {"path": logical, "kind": "file", "account_id": account_id,
                     "compression": None}
            linked = False
            if link_from is not None:
                try:
                    os.link(link_from, dest)
                    linked = True
                except OSError:
                    linked = False
            if linked:
                entry["linked_from"] = prev_name
                entry["size"], entry["sha256"] = os.path.getsize(dest), sha
            else:
                shutil.copyfile(src, dest)
                os.chmod(dest, 0o600)
                entry["size"], entry["sha256"] = os.path.getsize(dest), _sha256(dest)
            self.files.append(entry)
        self.pending = []

    def add_tree(self, root, prefix, account_id, owner_dirs_only):
        """Copy the learning media below `root` to `<prefix>/...`. Returns the file count."""
        if not os.path.isdir(root):
            return 0
        n = 0
        for top in sorted(os.listdir(root)):
            p = os.path.join(root, top)
            if top in EXCLUDED_TOPLEVEL or top.startswith("."):
                continue
            if os.path.islink(p):
                self.warn(f"symbolic link skipped: {top} (account {account_id})")
                continue
            if owner_dirs_only and top in ARCHIVED_FEATURE_DIRS and os.path.isdir(p):
                self.warn(f"not backed up: {top} ({_human(_tree_size(p))}), archived feature data")
                continue
            if os.path.isfile(p):
                if not owner_dirs_only:
                    self.add_file(p, f"{prefix}/{top}", account_id)
                    n += 1
                continue
            for dirpath, dirnames, filenames in os.walk(p):
                for dn in list(dirnames):
                    if os.path.islink(os.path.join(dirpath, dn)):
                        self.warn(f"symbolic link skipped: {os.path.relpath(os.path.join(dirpath, dn), root)}")
                        dirnames.remove(dn)
                dirnames.sort()
                for fn in sorted(filenames):
                    fp = os.path.join(dirpath, fn)
                    if os.path.islink(fp):
                        self.warn(f"symbolic link skipped: {os.path.relpath(fp, root)}")
                        continue
                    rel = os.path.relpath(fp, root).replace(os.sep, "/")
                    self.add_file(fp, f"{prefix}/{rel}", account_id)
                    n += 1
        return n


def create_set(data_dir, backup_dir, *, accounts_db=None, base_dir=None, compress=False,
               now=None, log=print) -> str:
    """Write and verify a set; returns its directory. On any failure the directory is
    left WITHOUT the COMPLETE marker (with INCOMPLETE.txt) and SetBackupError is raised."""
    data_dir = os.path.abspath(str(data_dir))
    backup_dir = os.path.abspath(str(backup_dir))
    accounts_db = os.path.abspath(str(accounts_db or os.path.join(data_dir, "accounts.db")))
    base_dir = os.path.abspath(str(base_dir or REPO_ROOT))
    if not os.path.isfile(accounts_db):
        raise SetBackupError(f"{accounts_db} does not exist: this is not a multi-user installation")
    now = now or datetime.now(oa.BERLIN)
    os.makedirs(backup_dir, exist_ok=True)
    set_dir = os.path.join(backup_dir, set_name(now))
    try:
        os.mkdir(set_dir, 0o700)
    except FileExistsError as e:
        raise SetBackupError(f"{set_dir} already exists (one set per second)") from e

    b = _Builder(set_dir, base_dir, compress, log)
    try:
        log("  accounts.db")
        # The account list is read from the COPY (on a throwaway duplicate of the
        # uncompressed snapshot, taken before zstd replaces it), not from the live
        # accounts.db: an account created meanwhile must not be listed without its files.
        got = {}

        def read_accounts(plain):
            with tempfile.TemporaryDirectory() as tmp:
                dup = os.path.join(tmp, "accounts.db")
                shutil.copyfile(plain, dup)
                with oa._accounts_at(dup) as accounts:
                    got["rows"] = accounts.list_accounts()

        b.add_db(accounts_db, "accounts.db", None, kind="accounts_db", on_plain=read_accounts)
        rows = got["rows"]
        listed, account_info = set(), []
        for a in rows:
            aid = a["id"]
            if not _ID_RE.match(aid):
                raise SetBackupError(f"account id {aid!r} is not a safe directory name")
            src = _resolve(a["db_path"], base_dir)
            listed.add(os.path.realpath(src))
            info = {"id": aid, "is_owner": bool(a["is_owner"]), "db": None,
                    "orig_db_path": a["db_path"], "orig_files_root": a["files_root"]}
            if os.path.exists(src):
                log(f"  account {aid}: database")
                b.add_db(src, f"accounts/{aid}/srs.db", aid)
                info["db"] = f"accounts/{aid}/srs.db"
            elif a["is_owner"]:
                raise SetBackupError(f"the owner's database {src} does not exist")
            else:
                b.warn(f"account {aid}: database {src} does not exist yet (never used?)")
            n = b.add_tree(_resolve(a["files_root"], base_dir), f"accounts/{aid}/files",
                           aid, owner_dirs_only=bool(a["is_owner"]))
            log(f"  account {aid}: {n} media file(s)")
            account_info.append(info)
        users_root = os.path.join(data_dir, "users")
        if os.path.isdir(users_root):
            for name in sorted(os.listdir(users_root)):
                cand = os.path.join(users_root, name, "srs.db")
                if os.path.isfile(cand) and os.path.realpath(cand) not in listed:
                    if not _ID_RE.match(name):
                        raise SetBackupError(f"directory name {name!r} is not safe")
                    b.warn(f"{cand} is not listed in accounts.db; saved under unlisted/{name}")
                    b.add_db(cand, f"unlisted/{name}/srs.db", None, kind="unlisted_db")
        b.flush_media(backup_dir)
        manifest = {
            "format": FORMAT, "created_at": now.isoformat(timespec="seconds"),
            "sqlite_version": sqlite3.sqlite_version, "compress": bool(compress),
            "accounts": account_info, "warnings": b.warnings, "files": b.files,
        }
        _write_json(os.path.join(set_dir, MANIFEST), manifest)
        rep = verify_set(set_dir, require_complete=False)
        if not rep.ok:
            raise SetBackupError("verification of the new set failed:\n" + rep.render())
    except Exception as e:
        reason = f"{type(e).__name__}: {e}"
        try:
            with open(os.path.join(set_dir, INCOMPLETE), "w") as f:
                f.write(reason + "\n")
        except OSError:
            pass
        if isinstance(e, SetBackupError):
            raise
        raise SetBackupError(reason) from e
    with open(os.path.join(set_dir, COMPLETE), "w") as f:
        f.write(_sha256(os.path.join(set_dir, MANIFEST)) + "\n")
    os.chmod(os.path.join(set_dir, COMPLETE), 0o600)
    return set_dir


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------

def logical_path(entry: dict) -> str:
    p = entry["path"]
    return p[:-4] if entry.get("compression") == "zstd" and p.endswith(".zst") else p


def safe_rel(path: str) -> bool:
    parts = path.split("/")
    return bool(path) and not os.path.isabs(path) and ".." not in parts and "" not in parts


def plain_db(set_dir: str, entry: dict, tmp_dir: str, name: str) -> str:
    """Path of a readable plain SQLite file for a database entry (decompressing if needed)."""
    src = os.path.join(set_dir, entry["path"])
    comp = entry.get("compression")
    if comp is None:
        return src
    if comp != "zstd":
        raise SetBackupError(f"unknown compression {comp!r} for {entry['path']}")
    out = os.path.join(tmp_dir, name)
    _zstd("-d", "-f", src, "-o", out)
    return out


def verify_set(set_dir, require_complete=True) -> "oa.Report":
    """Check a set against its manifest: marker, sizes, hashes, integrity, row counts."""
    set_dir = str(set_dir)
    r = oa.Report("Backup set verification")
    if not r.add("set directory exists", os.path.isdir(set_dir), set_dir):
        return r
    complete = os.path.join(set_dir, COMPLETE)
    if require_complete:
        note = ""
        if os.path.exists(os.path.join(set_dir, INCOMPLETE)):
            with open(os.path.join(set_dir, INCOMPLETE)) as f:
                note = " (" + f.read().strip() + ")"
        if not r.add("COMPLETE marker present", os.path.isfile(complete),
                     "" if os.path.isfile(complete) else "the set is incomplete" + note):
            return r
    mpath = os.path.join(set_dir, MANIFEST)
    if not r.add("manifest present", os.path.isfile(mpath), mpath):
        return r
    try:
        with open(mpath) as f:
            manifest = json.load(f)
        files = manifest["files"]
        fmt_ok = manifest.get("format") == FORMAT
    except (OSError, ValueError, KeyError, TypeError) as e:
        r.add("manifest readable", False, f"{type(e).__name__}: {e}")
        return r
    if not r.add("manifest format", fmt_ok, str(manifest.get("format"))):
        return r
    if os.path.isfile(complete):
        with open(complete) as f:
            marker = f.read().strip()
        r.add("COMPLETE marker matches manifest.json", marker == _sha256(mpath))
    r.data["manifest"] = manifest

    bad, n_db = 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, e in enumerate(files):
            path = e.get("path", "")
            if not safe_rel(path):
                r.add(f"safe path {path!r}", False)
                bad += 1
                continue
            full = os.path.join(set_dir, path)
            if not os.path.isfile(full):
                r.add(f"file {path}", False, "missing")
                bad += 1
                continue
            size_ok = os.path.getsize(full) == e.get("size")
            sha_ok = size_ok and _sha256(full) == e.get("sha256")
            if not (size_ok and sha_ok):
                r.add(f"file {path}", False,
                      "size differs from manifest" if not size_ok else "sha256 differs from manifest")
                bad += 1
                continue
            if e["kind"] in ("db", "accounts_db", "unlisted_db"):
                n_db += 1
                try:
                    plain = plain_db(set_dir, e, tmp, f"v{i}.db")
                    integ, counts = _db_facts(plain)
                except (SetBackupError, sqlite3.Error, subprocess.CalledProcessError) as ex:
                    r.add(f"database {path}", False, f"{type(ex).__name__}: {ex}")
                    bad += 1
                    continue
                if integ != [("ok",)]:
                    r.add(f"database {path} integrity_check", False, str(integ[:3]))
                    bad += 1
                elif counts != e.get("tables"):
                    r.add(f"database {path} row counts", False, "differ from manifest")
                    bad += 1
                if plain != os.path.join(set_dir, e["path"]) and os.path.exists(plain):
                    os.remove(plain)
    if not any(e["kind"] == "accounts_db" for e in files):
        r.add("accounts.db in the set", False)
        bad += 1
    r.add(f"{len(files)} files ({n_db} databases): size, sha256, integrity, row counts", bad == 0)
    return r


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--backup-dir", default=None, help="default: <data-dir>/backups")
    ap.add_argument("--accounts-db", default=None, help="default: <data-dir>/accounts.db")
    ap.add_argument("--base-dir", default=None,
                    help="resolves relative paths stored in accounts.db (default: repository root)")
    ap.add_argument("--compress", action="store_true", help="zstd the databases (if zstd exists)")
    ap.add_argument("--verify", metavar="SET_DIR", help="only verify an existing set")
    args = ap.parse_args(argv)

    if args.verify:
        rep = verify_set(args.verify)
        print(rep.render())
        print("RESULT: " + ("set is valid" if rep.ok else "set is NOT valid"))
        return 0 if rep.ok else 1

    backup_dir = args.backup_dir or os.path.join(args.data_dir, "backups")
    stamp = datetime.now(oa.BERLIN).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] backup set -> {backup_dir}", flush=True)
    try:
        set_dir = create_set(args.data_dir, backup_dir, accounts_db=args.accounts_db,
                             base_dir=args.base_dir, compress=args.compress,
                             log=lambda s: print(s, flush=True))
    except SetBackupError as e:
        print(f"BACKUP FAILED: {e}", file=sys.stderr)
        print("The set directory (if any) has no COMPLETE marker and is not usable.", file=sys.stderr)
        return 1
    size = sum(os.path.getsize(os.path.join(p, f)) for p, _, fs in os.walk(set_dir) for f in fs)
    print(f"[{stamp}] set complete: {os.path.basename(set_dir)} ({size / 1024 ** 2:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
