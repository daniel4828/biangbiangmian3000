# Adopting the existing installation as the owner account

Decision D1: one SQLite file per account. The existing owner database
(`data/srs.db`) is adopted **in place**. No learning row is moved or rewritten.
Tooling: `owner_adoption.py`, CLI `scripts/adopt_owner.py`. Tests:
`tests/test_owner_adoption.py` (synthetic legacy database in
`tests/legacy_fixtures.py`). This procedure has NOT been run against live data;
that needs the product owner's explicit approval.

## What adoption does

1. **Preflight.** File readable; `PRAGMA integrity_check` is `ok`; `foreign_key_check`
   (violations that already exist are listed as warnings, never fixed);
   required tables (`cards, decks, entries, review_log, deck_presets`); journal
   state; free disk space at least twice the database size; whether an owner
   exists. It refuses if an owner exists for a different database or another
   account uses this file.
2. **Backup.** SQLite online backup API to
   `data/backups/srs_pre-multiuser_<Berlin time>.db`, plus `.sha256` and
   `.manifest.json`. The copy is verified (checksum, integrity, per-table row counts).
   The name does not match the retention script's `srs_<time>.db` pattern, so it is never pruned.
3. **Fingerprint before.** Per table: row count and a hash for every row,
   plus a hash of the scheduling fields of every card, card states, deck-to-preset
   binding, settings and media references (missing files are warnings).
4. **Owner account.** Created in `data/accounts.db` (admin, owner), pointing at the
   existing file; `files_root` is its directory. Skipped if it already exists.
5. **Schema migration.** `database.init_db()` inside the owner's account context.
   Additive; nothing in the learning data is removed.
6. **Verification.** Re-fingerprint restricted to the columns that existed before.
   Every pre-existing row must be identical, no rows may appear in cards, review
   log, entries or stories, scheduling hash must match, integrity check is `ok`,
   no new foreign key violations.

Known accepted difference: `init_db()` (which the app also runs at every start)
shortens the `due` of learning/relearn cards that fall on a future day from a
datetime to a date. It is reported as a warning, not a failure.

The run is repeatable. After an interruption at any step run the same command
again: an existing owner is kept, `init_db()` is idempotent, and a new backup is
taken each time.

## Production commands (run from the repository root, app stopped)

Dry run, changes nothing (no backup, no accounts.db):

    python3 scripts/adopt_owner.py --username <owner-name>

Apply (asks for the password twice; or set `BBM_OWNER_PASSWORD`):

    python3 scripts/adopt_owner.py --username <owner-name> --display-name "<name>" --apply

Defaults: `--db data/srs.db --accounts-db data/accounts.db --backup-dir data/backups`.
Exit code is 0 only if every check passed.

Expected output: `== 步骤 1/6 ... 6/6 ==` headers, a list of `[OK]`/`[WARN]`/`[FAIL]` lines,
and the final line `结果：全部检查通过`. Warnings (pre-existing foreign key
violations, referenced media files that are gone) are information from the old
data, not errors of the migration. Send the complete output back for review.

## Verify afterwards

- Log in as the owner; decks, due counts, history and statistics match the day before.
- Rehearse a restore without touching live data:

      python3 -c "import owner_adoption as o; print(o.verify_restore('data/backups/<file>.db', '/tmp/restore-check').render())"

  It restores the backup into a scratch directory, migrates it, counts due cards for
  every deck and computes interval previews for a sample of cards.

## Roll back

All changes to `srs.db` are additive, so the previous code version keeps working on
the migrated file. To return to single-user mode:

1. Stop the app.
2. Deploy the previous code version.
3. Delete `data/accounts.db` (only if it was created by the adoption).
4. Only if the exact pre-adoption bytes are needed: copy the backup over `data/srs.db`
   and delete `data/srs.db-wal` and `data/srs.db-shm`. Reviews done after the
   adoption are lost this way.

## What NOT to do

- Do not run it while the app writes to the database (stop the service first).
- Do not copy a local or old `data/srs.db` over the production file.
- Do not hand-edit `accounts.db`, and do not delete the backup before the new
  version has run for a few days.
- Do not pass the password on the command line.
- Do not run it on the production host before the product owner has approved the release.
