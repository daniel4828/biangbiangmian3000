"""Adopt the existing single-user database as the owner's account (#1748, T50, D1).

The owner's database (data/srs.db) is adopted IN PLACE: no learning row is
moved or rewritten. Adoption means

  preflight -> consistent backup -> fingerprint -> owner account in accounts.db
  (pointing at the existing file) -> additive schema migration (database.init_db()
  inside the owner's account context) -> verification against the fingerprint.

Every step is repeatable: a run that was interrupted anywhere can simply be
started again. All schema changes are additive, so the previous code keeps
working on the migrated file; the pre-migration backup is the safety net.

This module has no side effects at import: the app modules (database, auth,
srs) are imported lazily inside the functions. The source database is only ever
opened read-only here; it is written solely by database.init_db() (step 5).
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")

REQUIRED_TABLES = ("cards", "decks", "entries", "review_log", "deck_presets")

# Card columns that decide scheduling; hashed separately as dedicated evidence.
CARD_SCHED_COLS = (
    "id", "deck_id", "word_id", "category", "state", "due", "interval", "ease",
    "step_index", "repetitions", "lapses", "stability", "difficulty",
    "last_review", "learning_again_count", "is_leech", "buried_until",
    "leeched_at", "probation", "pre_suspend_state", "deleted_at",
)

# init_db() seeds default prompts; rows changing or appearing there is a warning only.
SEED_TABLES = {"prompt_templates", "prompt_presets"}
# Rows must never appear in these during adoption (nothing creates learning rows).
STRICT_NO_ADD = {"cards", "review_log", "entries", "stories", "story_sentences"}

_MEDIA_COL = re.compile(r"(path|file|audio|image|cover|media)", re.I)
_URL = re.compile(r"^([a-z][a-z0-9+.\-]*://|data:)", re.I)


class AdoptionError(RuntimeError):
    """A step failed in a way the caller must not paper over."""


class BackupError(AdoptionError):
    pass


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

@dataclass
class Check:
    name: str
    level: str          # "ok" | "warn" | "fail"
    detail: str = ""


@dataclass
class Report:
    title: str = ""
    checks: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    data: dict = field(default_factory=dict)
    dry_run: bool = False

    def add(self, name: str, ok: bool, detail: str = "", warn_only: bool = False) -> bool:
        level = "ok" if ok else ("warn" if warn_only else "fail")
        self.checks.append(Check(name, level, str(detail)))
        return ok

    def note(self, text: str) -> None:
        self.notes.append(text)

    def extend(self, other: "Report") -> None:
        self.checks.extend(other.checks)
        self.notes.extend(other.notes)
        self.data.update(other.data)

    @property
    def ok(self) -> bool:
        return not any(c.level == "fail" for c in self.checks)

    @property
    def warnings(self) -> list:
        return [c for c in self.checks if c.level == "warn"]

    @property
    def failures(self) -> list:
        return [c for c in self.checks if c.level == "fail"]

    def render(self) -> str:
        tags = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}
        lines = [self.title] if self.title else []
        for c in self.checks:
            lines.append(f"{tags[c.level]} {c.name}" + (f": {c.detail}" if c.detail else ""))
        lines.extend(self.notes)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ro(path: str) -> sqlite3.Connection:
    """Read-only connection (never creates the file, never writes)."""
    uri = Path(os.path.abspath(path)).as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.text_factory = lambda b: bytes(b).decode("utf-8", "surrogateescape")
    return conn


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _data_tables(conn) -> list:
    """Ordinary tables; skips sqlite_* internals and FTS virtual tables with
    their shadow tables (derived indexes that init_db rebuilds)."""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"
    ).fetchall()
    virtual = [n for n, sql in rows if sql and sql.lstrip().upper().startswith("CREATE VIRTUAL")]
    out = []
    for name, sql in rows:
        if name in virtual or any(name.startswith(v + "_") for v in virtual):
            continue
        out.append(name)
    return out


def _counts(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {_q(t)}").fetchone()[0]
            for t in _data_tables(conn)}


def _same_path(a: str, b: str) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def _free_bytes(path: str) -> int:
    p = os.path.abspath(path)
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return shutil.disk_usage(p).free


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@contextlib.contextmanager
def _accounts_at(path: str):
    """Point database.accounts at the given control DB for the block."""
    from database import accounts
    old = accounts.ACCOUNTS_DB_PATH
    accounts.ACCOUNTS_DB_PATH = str(path)
    try:
        yield accounts
    finally:
        accounts.ACCOUNTS_DB_PATH = old


def _accounts_state(accounts_db_path: str, db_path: str):
    """-> (accounts_db_exists, owner or None, other accounts pointing at db_path).
    Never creates accounts.db."""
    if not os.path.exists(accounts_db_path):
        return False, None, []
    with _accounts_at(accounts_db_path) as accounts:
        rows = accounts.list_accounts()
    owner = next((a for a in rows if a["is_owner"]), None)
    conflicts = [a for a in rows if not a["is_owner"] and _same_path(a["db_path"], db_path)]
    return True, owner, conflicts


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

def preflight(db_path, accounts_db_path, backup_dir=None) -> Report:
    db_path, accounts_db_path = str(db_path), str(accounts_db_path)
    r = Report("Preflight")
    r.data.update(already_adopted=False, owner_exists=False)
    if not r.add("database file exists", os.path.isfile(db_path), db_path):
        return r
    if not r.add("database file readable", os.access(db_path, os.R_OK), db_path):
        return r
    size = os.path.getsize(db_path)
    try:
        conn = _ro(db_path)
    except sqlite3.Error as e:
        r.add("database opens read-only", False, str(e))
        return r
    try:
        try:
            res = conn.execute("PRAGMA integrity_check").fetchall()
            ok = [tuple(x) for x in res] == [("ok",)]
            r.add("PRAGMA integrity_check", ok,
                  "ok" if ok else "; ".join(str(x[0]) for x in res[:5]))
            if not ok:
                return r
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            r.data["foreign_key_violations"] = len(fk)
            r.add("PRAGMA foreign_key_check (pre-existing violations are listed, not fixed)",
                  not fk,
                  f"{len(fk)} violation(s), first: {[tuple(x) for x in fk[:5]]}" if fk else "none",
                  warn_only=True)
            tables = set(_data_tables(conn))
            missing = [t for t in REQUIRED_TABLES if t not in tables]
            r.add("required tables present", not missing,
                  f"missing: {missing}" if missing else ", ".join(REQUIRED_TABLES))
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            wal = db_path + "-wal"
            wal_size = os.path.getsize(wal) if os.path.exists(wal) else 0
            r.data["journal_mode"] = mode
            r.add("journal state", True,
                  f"journal_mode={mode}" + (f", {wal_size} bytes pending in WAL "
                                            "(the online backup includes them)" if wal_size else ""))
        except sqlite3.DatabaseError as e:
            r.add("database readable as SQLite", False, str(e))
            return r
    finally:
        conn.close()

    free = _free_bytes(backup_dir or os.path.dirname(os.path.abspath(db_path)))
    r.add("free disk space >= 2x database size", free >= 2 * size,
          f"free {free // (1 << 20)} MiB, database {size // (1 << 20)} MiB")

    try:
        exists, owner, conflicts = _accounts_state(accounts_db_path, db_path)
    except Exception as e:  # unreadable control DB must stop the run
        r.add("accounts database readable", False, f"{type(e).__name__}: {e}")
        return r
    r.data["accounts_db_exists"] = exists
    if conflicts:
        r.add("no other account uses this database file", False,
              f"accounts: {[c['username'] for c in conflicts]}")
    if owner is None:
        r.add("owner account", True, "none yet: will be created")
    elif _same_path(owner["db_path"], db_path):
        r.data.update(owner_exists=True, already_adopted=True)
        r.add("owner account", True, f"already adopted by '{owner['username']}'")
    else:
        r.data["owner_exists"] = True
        r.add("owner account", False,
              f"an owner already exists and points at a different database: {owner['db_path']}")
    return r


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------

def _manifest_path(backup_path: str) -> str:
    return backup_path + ".manifest.json"


def backup(db_path, backup_dir) -> str:
    """Consistent copy via the SQLite online backup API, verified. Returns the path."""
    db_path, backup_dir = str(db_path), str(backup_dir)
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now(BERLIN).strftime("%Y%m%d_%H%M%S")
    target = os.path.join(backup_dir, f"srs_pre-multiuser_{stamp}.db")
    n = 2
    while os.path.exists(target):
        target = os.path.join(backup_dir, f"srs_pre-multiuser_{stamp}_{n}.db")
        n += 1

    def cleanup():
        for p in (target, _manifest_path(target), target + ".sha256"):
            if os.path.exists(p):
                os.remove(p)

    try:
        src = _ro(db_path)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        src = _ro(db_path)
        try:
            src_counts = _counts(src)
        finally:
            src.close()
        copy = _ro(target)
        try:
            copy_counts = _counts(copy)
        finally:
            copy.close()
    except sqlite3.Error as e:
        cleanup()
        raise BackupError(f"backup failed: {e}") from e
    if src_counts != copy_counts:
        cleanup()
        raise BackupError(
            "row counts differ between source and backup (is the app still writing? "
            f"stop it first): {src_counts} != {copy_counts}")

    manifest = {
        "created_at": datetime.now(BERLIN).isoformat(timespec="seconds"),
        "source": os.path.abspath(db_path),
        "backup_file": os.path.basename(target),
        "size": os.path.getsize(target),
        "sha256": _sha256_file(target),
        "sqlite_version": sqlite3.sqlite_version,
        "tables": copy_counts,
    }
    with open(_manifest_path(target), "w") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
    with open(target + ".sha256", "w") as f:
        f.write(f"{manifest['sha256']}  {os.path.basename(target)}\n")

    rep = verify_backup(target)
    if not rep.ok:
        cleanup()
        raise BackupError("backup verification failed:\n" + rep.render())
    return target


def verify_backup(backup_path) -> Report:
    """Check a backup against its manifest: checksum, integrity, per-table counts."""
    backup_path = str(backup_path)
    r = Report("Backup verification")
    if not r.add("backup file exists", os.path.isfile(backup_path), backup_path):
        return r
    mpath = _manifest_path(backup_path)
    if not r.add("manifest exists", os.path.isfile(mpath), mpath):
        return r
    try:
        with open(mpath) as f:
            manifest = json.load(f)
    except (OSError, ValueError) as e:
        r.add("manifest readable", False, str(e))
        return r
    r.add("size matches manifest", os.path.getsize(backup_path) == manifest.get("size"),
          f"{os.path.getsize(backup_path)} vs {manifest.get('size')}")
    sha_ok = _sha256_file(backup_path) == manifest.get("sha256")
    r.add("sha256 matches manifest", sha_ok)
    try:
        conn = _ro(backup_path)
        try:
            res = [tuple(x) for x in conn.execute("PRAGMA integrity_check").fetchall()]
            r.add("backup integrity_check", res == [("ok",)], str(res[:3]))
            counts = _counts(conn)
        finally:
            conn.close()
        r.add("per-table row counts equal manifest", counts == manifest.get("tables"),
              "" if counts == manifest.get("tables") else f"{counts} != {manifest.get('tables')}")
    except sqlite3.Error as e:
        r.add("backup readable as SQLite", False, str(e))
    r.data["manifest"] = manifest
    return r


# ---------------------------------------------------------------------------
# Fingerprint
# ---------------------------------------------------------------------------

def _row_hash(values) -> str:
    return hashlib.sha256(
        repr(tuple(values)).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _table_fingerprint(conn, table: str, wanted_cols) -> dict:
    info = conn.execute(f"PRAGMA table_info({_q(table)})").fetchall()
    all_cols = [r[1] for r in info]
    cols = all_cols if wanted_cols is None else [c for c in wanted_cols if c in all_cols]
    lost = [] if wanted_cols is None else [c for c in wanted_cols if c not in all_cols]
    pk = [r[1] for r in sorted((r for r in info if r[5] > 0), key=lambda r: r[5])]
    types = {r[1]: (r[2] or "").upper() for r in info}
    # Text/composite primary keys identify rows (INSERT OR REPLACE changes rowids);
    # integer primary keys are the rowid.
    use_pk = bool(pk) and not (len(pk) == 1 and types[pk[0]] == "INTEGER") \
        and all(c in cols for c in pk)
    collist = ", ".join(_q(c) for c in cols)
    rows, values, table_hash = {}, {}, hashlib.sha256()
    if cols:
        if use_pk:
            sql = f"SELECT {collist} FROM {_q(table)} ORDER BY " + ", ".join(_q(c) for c in pk)
            idx = [cols.index(c) for c in pk]
            for row in conn.execute(sql):
                key = repr(tuple(row[i] for i in idx))
                h = _row_hash(row)
                rows[key] = h
                table_hash.update((key + h).encode("utf-8", "surrogateescape"))
        else:
            sql = f"SELECT rowid, {collist} FROM {_q(table)} ORDER BY rowid"
            for row in conn.execute(sql):
                key = str(row[0])
                h = _row_hash(row[1:])
                rows[key] = h
                if table == "cards":   # values kept to recognise the known due normalisation
                    values[key] = dict(zip(cols, row[1:]))
                table_hash.update((key + h).encode("utf-8", "surrogateescape"))
    return {"columns": cols, "lost_columns": lost, "count": len(rows),
            "sha256": table_hash.hexdigest(), "rows": rows, "values": values}


def _scan_media(conn, tables: dict, base_dir: str) -> list:
    out = []
    for t, info in tables.items():
        for col in info["columns"]:
            if not _MEDIA_COL.search(col):
                continue
            refs = set()
            for (v,) in conn.execute(
                    f"SELECT DISTINCT {_q(col)} FROM {_q(t)} WHERE {_q(col)} IS NOT NULL"):
                if (isinstance(v, str) and v and len(v) <= 300 and "\n" not in v
                        and not _URL.match(v)):
                    refs.add(v)
            if not refs:
                continue
            missing = sorted(v for v in refs if not any(
                os.path.exists(c) for c in (v, os.path.join(base_dir, v))))
            out.append({"table": t, "column": col, "refs": len(refs),
                        "missing": len(missing), "missing_sample": missing[:5]})
    return out


def fingerprint(db_path, only_columns: Optional[dict] = None) -> dict:
    """Semantic fingerprint of the database (read-only).

    Per table: row count, a hash over all rows, and a hash per row (keyed by the
    primary key or rowid), using only the columns given in `only_columns`
    ({table: [columns]}, as recorded before a migration) or all columns.
    Plus dedicated evidence: scheduling columns of every card, card states,
    deck/preset binding, settings and referenced media files."""
    db_path = str(db_path)
    conn = _ro(db_path)
    try:
        present = _data_tables(conn)
        tables = {}
        for t in present:
            if only_columns is not None and t not in only_columns:
                continue
            tables[t] = _table_fingerprint(
                conn, t, None if only_columns is None else only_columns[t])
        if only_columns is not None:
            for t in only_columns:
                if t not in present:
                    tables[t] = {"missing": True, "columns": [], "lost_columns": [],
                                 "count": 0, "sha256": "", "rows": {}, "values": {}}
        summary = {}
        if "cards" in tables and tables["cards"]["columns"]:
            cols = [c for c in CARD_SCHED_COLS if c in tables["cards"]["columns"]]
            h = hashlib.sha256()
            for row in conn.execute(
                    f"SELECT {', '.join(_q(c) for c in cols)} FROM cards ORDER BY id"):
                h.update(repr(tuple(row)).encode("utf-8", "surrogateescape"))
            summary["cards_sched_cols"] = cols
            summary["cards_sched_sha256"] = h.hexdigest()
            if "state" in tables["cards"]["columns"]:
                summary["cards_by_state"] = dict(conn.execute(
                    "SELECT state, COUNT(*) FROM cards GROUP BY state ORDER BY state").fetchall())
        if "decks" in tables and "preset_id" in tables["decks"]["columns"]:
            summary["decks_by_preset"] = {
                str(k): v for k, v in conn.execute(
                    "SELECT preset_id, COUNT(*) FROM decks GROUP BY preset_id ORDER BY 1")}
        if "deck_presets" in tables:
            summary["presets"] = tables["deck_presets"]["count"]
        if "app_settings" in tables and {"key", "value"} <= set(tables["app_settings"]["columns"]):
            summary["settings"] = dict(conn.execute(
                "SELECT key, value FROM app_settings ORDER BY key").fetchall())
        for t in ("review_log", "stories", "story_sentences", "known_words"):
            if t in tables:
                summary[t] = tables[t]["count"]
        base = os.path.dirname(os.path.abspath(db_path))
        summary["media"] = _scan_media(conn, tables, base)
    finally:
        conn.close()
    return {"tables": tables, "summary": summary}


def columns_of(fp: dict) -> dict:
    return {t: list(info["columns"]) for t, info in fp["tables"].items()
            if not info.get("missing")}


def _is_due_normalisation(b: Optional[dict], a: Optional[dict]) -> bool:
    if not b or not a:
        return False
    diff = [c for c in b if b[c] != a.get(c)]
    return (diff == ["due"] and b.get("state") in ("learning", "relearn")
            and isinstance(b["due"], str) and "T" in b["due"]
            and a["due"] == b["due"][:10])


def compare_fingerprints(before: dict, after: dict, report: Report) -> bool:
    """Every pre-existing row must be byte-identical afterwards (restricted to the
    pre-existing columns). Added rows are information, except in learning tables."""
    problems = 0
    normalised_only = False
    for t, b in before["tables"].items():
        a = after["tables"].get(t)
        if a is None or a.get("missing"):
            report.add(f"table {t} preserved", False, "table is gone after migration")
            problems += 1
            continue
        if a["lost_columns"]:
            report.add(f"table {t} columns preserved", False, f"lost: {a['lost_columns']}")
            problems += 1
        brows, arows = b["rows"], a["rows"]
        removed = [k for k in brows if k not in arows]
        changed = [k for k, h in brows.items() if k in arows and arows[k] != h]
        added = [k for k in arows if k not in brows]
        seed = t in SEED_TABLES
        if t == "cards" and changed:
            # init_db() (also run by the app at every start) shortens the due value of
            # learning/relearn cards that fall on a future day from datetime to date.
            # Same card, same day: accepted, but listed.
            norm = [k for k in changed if _is_due_normalisation(
                b["values"].get(k), a["values"].get(k))]
            if norm and len(norm) == len(changed):
                report.add("cards.due of learning cards normalised to a date (known init_db rule)",
                           False, f"{len(norm)} card(s), e.g. {norm[:5]}", warn_only=True)
                normalised_only = True
                changed = []
        if removed or changed:
            report.add(f"table {t} rows unchanged", False,
                       f"{len(removed)} removed {removed[:5]}, {len(changed)} changed {changed[:5]}",
                       warn_only=seed)
            problems += 0 if seed else 1
        if added:
            strict = t in STRICT_NO_ADD
            report.add(f"table {t} no rows added", False,
                       f"{len(added)} added {added[:5]}", warn_only=not strict)
            problems += 1 if strict else 0
    bs, as_ = before["summary"], after["summary"]
    same = bs.get("cards_sched_sha256") == as_.get("cards_sched_sha256")
    report.add("scheduling fields of every card identical", same or normalised_only,
               "" if same else "differs only by the due normalisation listed above"
               if normalised_only else "cards_sched_sha256 differs")
    problems += 0 if (same or normalised_only) else 1
    report.add(f"{len(before['tables'])} pre-existing tables compared (counts + row hashes)",
               problems == 0)
    return problems == 0


# ---------------------------------------------------------------------------
# Adoption
# ---------------------------------------------------------------------------

def _rollback_text(db_path, backup_path, accounts_db_path, accounts_db_created) -> str:
    lines = [
        "ROLLBACK (the previous code works on the migrated file, because all changes are additive):",
        f"  1. Stop the app.",
        f"  2. Only if you want the exact pre-adoption state: copy {backup_path} over {db_path} "
        f"and delete {db_path}-wal and {db_path}-shm if they exist.",
    ]
    if accounts_db_created:
        lines.append(f"  3. This run created {accounts_db_path}: delete it to return to single-user mode.")
    lines.append("  4. Start the previous version of the app.")
    return "\n".join(lines)


def adopt(db_path, accounts_db_path, username, password, backup_dir, display_name="",
          apply=False, progress: Optional[Callable[[int, int, str], None]] = None) -> Report:
    """Dry run by default. With apply=True: preflight -> backup -> fingerprint ->
    owner account -> init_db in the owner's context -> compare. Idempotent."""
    db_path, accounts_db_path, backup_dir = str(db_path), str(accounts_db_path), str(backup_dir)
    report = Report("Owner adoption" + ("" if apply else " (dry run: nothing is changed)"),
                    dry_run=not apply)
    total = 6

    def step(i, title):
        if progress:
            progress(i, total, title)

    step(1, "Preflight checks")
    pre = preflight(db_path, accounts_db_path, backup_dir)
    report.extend(pre)
    if not pre.ok:
        report.note("Preflight failed. Nothing was changed.")
        return report
    already = bool(pre.data.get("already_adopted"))
    report.data["already_adopted"] = already

    import auth
    if not already:
        try:
            auth.validate_username(username)
            if apply or password:
                auth.validate_password(password, username)
            report.add("username and password acceptable", True)
        except auth.AuthError as e:
            report.add("username and password acceptable", False, e.message)
            report.note("Nothing was changed.")
            return report

    if not apply:
        report.data["plan"] = [
            "backup the database with the SQLite online backup API and verify the copy",
            "fingerprint every table (counts + row hashes + scheduling fields)",
            "already adopted: keep the owner account" if already else
            f"create owner account '{username}' (admin) pointing at {db_path}",
            "run the additive schema migration (database.init_db) in the owner's context",
            "re-fingerprint and require every pre-existing row to be identical",
        ]
        report.note("Dry run. Plan:\n" + "\n".join(f"  - {p}" for p in report.data["plan"]))
        return report

    accounts_db_created = not os.path.exists(accounts_db_path)

    step(2, "Consistent backup")
    try:
        backup_path = backup(db_path, backup_dir)
    except AdoptionError as e:
        report.add("backup", False, str(e))
        report.note("The database was not touched.")
        return report
    report.add("backup written and verified", True, backup_path)
    report.data["backup"] = backup_path
    report.data["accounts_db_created"] = accounts_db_created
    rollback = _rollback_text(db_path, backup_path, accounts_db_path, accounts_db_created)
    report.data["rollback"] = rollback

    def fail(name, e):
        report.add(name, False, f"{type(e).__name__}: {e}")
        report.note("Adoption is NOT complete. Fix the cause and run the same command again "
                    "(every step is repeatable).\n" + rollback)
        return report

    step(3, "Fingerprint before")
    try:
        before = fingerprint(db_path)
    except Exception as e:
        return fail("fingerprint before", e)
    report.add("fingerprint before", True, f"{len(before['tables'])} tables")
    report.data["summary_before"] = {k: v for k, v in before["summary"].items() if k != "media"}
    report.data["media"] = before["summary"]["media"]
    for m in before["summary"]["media"]:
        if m["missing"]:
            report.add(f"media references {m['table']}.{m['column']}", False,
                       f"{m['missing']} of {m['refs']} files not found, e.g. {m['missing_sample']}",
                       warn_only=True)

    step(4, "Owner account")
    if already:
        with _accounts_at(accounts_db_path) as accounts:
            owner = next(a for a in accounts.list_accounts() if a["is_owner"])
        report.add("owner account", True, "already adopted, not touched")
    else:
        try:
            with _accounts_at(accounts_db_path):
                owner = auth.create_owner(
                    username=username, password=password, db_path=db_path,
                    files_root=os.path.dirname(db_path) or ".", display_name=display_name)
        except Exception as e:
            return fail("create owner account", e)
        report.add("owner account created", True, f"id {owner['id']}")
    report.data["owner_id"] = owner["id"]

    step(5, "Additive schema migration")
    try:
        import account_context
        from database import core
        acct = account_context.Account(
            id=owner["id"], db_path=owner["db_path"], files_root=owner["files_root"],
            is_admin=True, is_owner=True)
        with account_context.use(acct):
            resolved = core.current_db_path()
            if not _same_path(resolved, db_path):
                raise AdoptionError(f"account context resolves to {resolved}, not {db_path}")
            core.init_db()
    except Exception as e:
        return fail("schema migration (init_db)", e)
    report.add("schema migration (init_db) in the owner's account context", True)

    step(6, "Verification")
    try:
        after = fingerprint(db_path, only_columns=columns_of(before))
        compare_fingerprints(before, after, report)
        conn = _ro(db_path)
        try:
            res = [tuple(x) for x in conn.execute("PRAGMA integrity_check").fetchall()]
            report.add("integrity_check after migration", res == [("ok",)], str(res[:3]))
            fk = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            conn.close()
        report.add("no new foreign key violations", fk <= pre.data.get("foreign_key_violations", 0),
                   f"{fk} now, {pre.data.get('foreign_key_violations', 0)} before")
    except Exception as e:
        return fail("verification", e)
    report.data["summary_after"] = {k: v for k, v in after["summary"].items() if k != "media"}
    if report.ok:
        report.note("Adoption complete." + (" (it was already adopted; nothing new was created)"
                                            if already else ""))
    else:
        report.note("Verification FAILED.\n" + rollback)
    return report


# ---------------------------------------------------------------------------
# Restore rehearsal
# ---------------------------------------------------------------------------

def verify_restore(backup_path, scratch_dir, sample: int = 50) -> Report:
    """Restore a backup into scratch_dir and prove the restored installation works:
    open it through an account context, migrate, read cards, count due, preview intervals."""
    backup_path, scratch_dir = str(backup_path), str(scratch_dir)
    report = Report("Restore rehearsal")
    rep = verify_backup(backup_path)
    report.extend(rep)
    if not rep.ok:
        return report
    os.makedirs(scratch_dir, exist_ok=True)
    restored = os.path.join(scratch_dir, "srs.db")
    shutil.copyfile(backup_path, restored)
    report.add("backup copied to scratch directory", True, restored)

    import account_context
    import srs
    from database import core
    import database
    acct = account_context.Account(
        id="restore-check", db_path=restored,
        files_root=os.path.join(scratch_dir, "files"), is_admin=True, is_owner=True)
    try:
        with account_context.use(acct):
            core.init_db()
            report.add("init_db on the restored copy", True)
            conn = core.get_db()
            try:
                decks = conn.execute(
                    "SELECT id, category FROM decks WHERE category IS NOT NULL").fetchall()
                card_ids = [r[0] for r in conn.execute(
                    "SELECT id FROM cards ORDER BY id").fetchall()]
            finally:
                conn.close()
            total_cards = len(card_ids)
            manifest_cards = report.data["manifest"]["tables"].get("cards")
            report.add("card count equals the backup manifest", total_cards == manifest_cards,
                       f"{total_cards} vs {manifest_cards}")
            for d in decks:
                due = database.count_due(d["id"], d["category"])
                if not isinstance(due, dict) or "review" not in due:
                    raise AdoptionError(f"count_due({d['id']}) returned {due!r}")
            report.add("due counts computed for every category deck", True, f"{len(decks)} decks")
            step = max(1, total_cards // sample)
            checked = 0
            for cid in card_ids[::step]:
                card = database.get_card(cid)
                if card is None:
                    raise AdoptionError(f"get_card({cid}) returned None")
                labels = srs.preview_intervals(card)
                if sorted(labels) != [1, 2, 3, 4]:
                    raise AdoptionError(f"preview_intervals({cid}) returned {labels!r}")
                checked += 1
            report.add("get_card + preview_intervals on a sample", True, f"{checked} cards")
    except Exception as e:
        report.add("restored installation works", False, f"{type(e).__name__}: {e}")
    return report
