#!/usr/bin/env python3
"""Restore a backup set (scripts/backup_all.py) into an EMPTY directory (#1748, T80).

    python3 scripts/restore_set.py <set_dir> --target <dir>            # dry run (default)
    python3 scripts/restore_set.py <set_dir> --target <dir> --apply

1. Verifies the set: COMPLETE marker, manifest, sizes, sha256, integrity, row counts.
2. Refuses a target that is not empty, and refuses the live data directory unless
   --i-know-this-is-live is given (the live directory must STILL be empty: move the old
   one aside first, with the app stopped).
3. Writes the production layout into the target:
       accounts.db, srs.db (owner), <owner media dirs>/...,
       users/<account-id>/srs.db, users/<account-id>/files/...
   and re-verifies every restored file (databases: integrity + row counts as in the manifest).
4. accounts.db in the RESTORED copy: if an account's db_path/files_root does not already
   point at the restored file, it is rewritten to the absolute restored path. The set itself
   is never modified. Restoring into the live data directory keeps the original paths.
5. Functional check of every restored database on a scratch copy (the restored file stays
   byte-identical to the set): account context, init_db, due counts for every deck,
   get_card + preview_intervals on a sample.
Exit code 0 only if everything passed.
"""
import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import backup_all as ba  # noqa: E402  (also puts the repository root on sys.path)
import owner_adoption as oa  # noqa: E402


def restore_rel(logical: str, owner_id) -> str:
    """Location of a set file below the target directory."""
    parts = logical.split("/")
    if logical == "accounts.db":
        return "accounts.db"
    if parts[0] == "accounts" and len(parts) >= 3:
        aid, rest = parts[1], "/".join(parts[2:])
        if rest == "srs.db":
            return "srs.db" if aid == owner_id else f"users/{aid}/srs.db"
        if parts[2] == "files" and len(parts) > 3:
            sub = "/".join(parts[3:])
            return sub if aid == owner_id else f"users/{aid}/files/{sub}"
    if parts[0] == "unlisted" and len(parts) == 3 and parts[2] == "srs.db":
        return f"users/{parts[1]}/srs.db"
    raise ba.SetBackupError(f"unexpected path in the set: {logical}")


def _is_empty(path: str) -> bool:
    return not os.path.exists(path) or (os.path.isdir(path) and not os.listdir(path))


def _functional_check(db_path: str, label: str, report, sample: int = 20) -> None:
    import account_context
    import database
    import srs
    from database import core
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "srs.db")
        shutil.copyfile(db_path, work)
        acct = account_context.Account(id=f"restore-check-{label}", db_path=work,
                                       files_root=os.path.join(tmp, "files"),
                                       is_admin=False, is_owner=False)
        old_cwd = os.getcwd()
        os.chdir(tmp)   # init_db() creates ./data relative to the working directory
        try:
            with account_context.use(acct):
                core.init_db()
                conn = core.get_db()
                try:
                    decks = conn.execute(
                        "SELECT id, category FROM decks WHERE category IS NOT NULL").fetchall()
                    card_ids = [r[0] for r in conn.execute("SELECT id FROM cards ORDER BY id")]
                finally:
                    conn.close()
                for d in decks:
                    due = database.count_due(d["id"], d["category"])
                    if not isinstance(due, dict) or "review" not in due:
                        raise RuntimeError(f"count_due({d['id']}) returned {due!r}")
                step = max(1, len(card_ids) // sample)
                checked = 0
                for cid in card_ids[::step]:
                    card = database.get_card(cid)
                    if card is None:
                        raise RuntimeError(f"get_card({cid}) returned None")
                    if sorted(srs.preview_intervals(card)) != [1, 2, 3, 4]:
                        raise RuntimeError(f"preview_intervals({cid}) is not 1..4")
                    checked += 1
            report.add(f"functional check {label}", True,
                       f"{len(decks)} decks, {len(card_ids)} cards, {checked} cards previewed")
        except Exception as e:
            report.add(f"functional check {label}", False, f"{type(e).__name__}: {e}")
        finally:
            os.chdir(old_cwd)


def restore_set(set_dir, target, *, apply=False, allow_live=False, live_data_dir=None,
                base_dir=None) -> "oa.Report":
    set_dir, target = str(set_dir), os.path.abspath(str(target))
    base_dir = os.path.abspath(str(base_dir or ba.REPO_ROOT))
    live = os.path.realpath(str(live_data_dir or os.path.join(base_dir, "data")))
    report = oa.Report("Restore of a backup set" + ("" if apply else " (dry run: nothing is written)"),
                       dry_run=not apply)

    ver = ba.verify_set(set_dir, require_complete=True)
    report.extend(ver)
    if not ver.ok:
        report.note("The set is not valid. Nothing was written.")
        return report
    manifest = ver.data["manifest"]
    owner_id = next((a["id"] for a in manifest["accounts"] if a["is_owner"]), None)

    is_live = os.path.realpath(target) == live
    if is_live and not allow_live:
        report.add("target is not the live data directory", False,
                   f"{target} is the live data directory; use --i-know-this-is-live "
                   "(app stopped, old directory moved away)")
        return report
    if not report.add("target directory is empty", _is_empty(target), target):
        report.note("Restore only into an empty directory. Nothing was written.")
        return report

    plan = [(e, restore_rel(ba.logical_path(e), owner_id)) for e in manifest["files"]]
    for _, rel in plan:
        if not ba.safe_rel(rel):
            report.add(f"safe target path {rel!r}", False)
            return report
    n_db = sum(1 for e, _ in plan if e["kind"] != "file")
    report.note(f"Plan: {len(plan)} files ({n_db} databases) from {os.path.basename(set_dir)} into {target}")
    if not apply:
        report.note("Dry run. Add --apply to write.")
        return report

    os.makedirs(target, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for e, rel in plan:
                dest = os.path.join(target, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                src = os.path.join(set_dir, e["path"])
                if e["kind"] == "file":
                    shutil.copyfile(src, dest)
                    if ba._sha256(dest) != e["sha256"]:
                        raise ba.SetBackupError(f"{rel}: sha256 differs after writing")
                else:
                    if e.get("compression") == "zstd":
                        ba._zstd("-d", "-f", src, "-o", dest)
                    else:
                        shutil.copyfile(src, dest)
                    integ, counts = ba._db_facts(dest)
                    if integ != [("ok",)] or counts != e["tables"]:
                        raise ba.SetBackupError(f"{rel}: integrity or row counts differ after writing")
                    os.chmod(dest, 0o600)
    except (ba.SetBackupError, OSError, subprocess.CalledProcessError, sqlite3.Error) as e:
        report.add("files written and re-verified", False, f"{type(e).__name__}: {e}")
        report.note(f"The target {target} is partially written: delete it and try again.")
        return report
    report.add("files written and re-verified", True, f"{len(plan)} files")

    # accounts.db of the restored copy must point at the restored files.
    restored_accounts = os.path.join(target, "accounts.db")
    rewritten, path_ok = 0, True
    try:
        with oa._accounts_at(restored_accounts) as accounts:
            for a in manifest["accounts"]:
                if a["db"] is None:
                    continue
                want_db = os.path.join(target, restore_rel(a["db"], owner_id))
                want_root = target if a["is_owner"] else os.path.join(target, "users", a["id"], "files")
                cur_db = ba._resolve(a["orig_db_path"], base_dir)
                cur_root = ba._resolve(a["orig_files_root"], base_dir)
                if (os.path.realpath(cur_db) != os.path.realpath(want_db)
                        or os.path.realpath(cur_root) != os.path.realpath(want_root)):
                    accounts.set_account_paths(a["id"], db_path=want_db, files_root=want_root)
                    rewritten += 1
            for row in accounts.list_accounts():
                mine = next((a for a in manifest["accounts"] if a["id"] == row["id"]), None)
                if mine and mine["db"] and not os.path.isfile(row["db_path"]):
                    path_ok = False
                    report.add(f"accounts.db points at the restored database of {row['id']}", False,
                               row["db_path"])
    except Exception as e:
        report.add("accounts.db paths in the restored copy", False, f"{type(e).__name__}: {e}")
        return report
    report.add("accounts.db points at the restored files", path_ok,
               f"{rewritten} account path(s) rewritten in the restored copy")

    for e, rel in plan:
        if e["kind"] != "file":
            if e["kind"] == "accounts_db":
                continue
            _functional_check(os.path.join(target, rel), e.get("account_id") or rel, report)
    for w in manifest.get("warnings", []):
        report.add("warning recorded at backup time", False, w, warn_only=True)
    if report.ok:
        report.note(f"Restore complete: {target}")
    else:
        report.note("Restore finished WITH FAILURES, see [FAIL] above.")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set_dir")
    ap.add_argument("--target", required=True, help="empty directory to restore into")
    ap.add_argument("--apply", action="store_true", help="really write (default: dry run)")
    ap.add_argument("--i-know-this-is-live", action="store_true", dest="live",
                    help="allow the live data directory as target (it must be empty)")
    ap.add_argument("--live-data-dir", default=None, help="default: <repository>/data")
    ap.add_argument("--base-dir", default=None,
                    help="resolves relative paths stored in accounts.db (default: repository root)")
    args = ap.parse_args(argv)
    report = restore_set(args.set_dir, args.target, apply=args.apply, allow_live=args.live,
                         live_data_dir=args.live_data_dir, base_dir=args.base_dir)
    print(report.render())
    print("RESULT: " + ("all checks passed" if report.ok else "checks FAILED"))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
