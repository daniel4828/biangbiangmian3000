# Operations: backup, restore, rollout, rollback (T80)

Nothing here has been run against live data. Every step that touches production
needs the product owner's explicit approval first.

Run every CLI here (`scripts/adopt_owner.py`, `scripts/backup_all.py`, `scripts/restore_set.py`,
`scripts/accounts.py`) **from the repository root** (`cd /home/biang/biangbiangmian3000`).
`init_db()` imports `lexicon` and friends relative to the working directory; from another
directory the post-adoption step fails with `No module named 'lexicon'` (found in the rehearsal).

## 1. Backup sets

`scripts/backup_db.sh` (cron, every 6 hours, line unchanged in `deploy/crontab.managed`):

- no `data/accounts.db` (single-user): exactly the old behaviour, `srs_<time>.db[.zst]`.
- `data/accounts.db` exists (multi-user): `scripts/backup_all.py` writes one set
  `data/backups/set_<Europe/Berlin time>/`:

  | Path in the set | Content |
  |---|---|
  | `accounts.db` | control database (online backup API) |
  | `accounts/<id>/srs.db` | every account's learning database, owner included |
  | `accounts/<id>/files/...` | learning media (owner: every top-level directory of the owner's files root except `tts`, `backups`, `users`; members: everything except `tts`) |
  | `unlisted/<dir>/srs.db` | `data/users/*/srs.db` not listed in accounts.db (warning in the manifest) |
  | `manifest.json` | per file: path, size, sha256, kind, account id, integrity result and per-table row counts for databases |
  | `COMPLETE` | written last; contains the sha256 of `manifest.json` |

  Databases are `.zst` when `zstd` exists. A set is verified right after writing; on any failure
  the script exits non-zero and the set has no `COMPLETE` marker (`INCOMPLETE.txt` states why).
- Retention (`backup_retention.py`): same rules as for single files (2 days all, 14 days daily,
  60 days weekly, then monthly forever), applied to `set_*` directories as a whole. Sets without
  `COMPLETE` older than 2 days are deleted. Other names are never touched.
- Each database is consistent on its own; the set is taken within seconds, not as one global
  snapshot. Members' sessions and invitations live in `accounts.db`, so they are in the set too.
- The sets contain password hashes and learning data: keep `data/backups` unreadable for others
  (files are created 0600, the set directory 0700).

Verify a set at any time (read-only):

    python3 scripts/backup_all.py --verify data/backups/set_<time>

## 2. Restore rehearsal (does not touch live data)

    python3 scripts/restore_set.py data/backups/set_<time> --target /tmp/restore-check            # dry run
    python3 scripts/restore_set.py data/backups/set_<time> --target /tmp/restore-check --apply

The target must be empty or missing. Restore verifies the manifest, writes the production layout
(`accounts.db`, `srs.db`, owner media, `users/<id>/srs.db`, `users/<id>/files/...`), re-verifies
every file, rewrites the paths in the RESTORED `accounts.db` where they do not already point at the
restored files (the set is never modified), then runs a functional check on a scratch copy of
every database (account context, schema migration, due counts, card read, interval preview).
Exit code 0 only if all passed. Delete the target afterwards.

Real restore (operator steps, app stopped): move the old `data/` aside, create an empty `data/`,
run restore with `--target data --i-know-this-is-live --apply`, check, start the app. Keep the old
directory until the restored system has run for a few days. Files that are not in a set
(`.env`, `data/tts`, logs) stay where they were: copy them back from the old directory if needed.

## 3. Production rollout (multi-user release)

Approval from the product owner is required before step 4. Pre-checks, from the repository root
of the release branch on a rehearsal copy first, then on the server:

1. Latest backup exists and is valid: `python3 scripts/backup_all.py --verify ...` (multi-user)
   or the newest `srs_<time>.db.zst` decompresses and passes `PRAGMA integrity_check`.
2. Free disk space at least twice the size of `data/`.
3. Full test suite green on the release branch; rehearsal of adoption and restore on a copy
   of a recent backup passed (`docs/multi-user-release/MIGRATION.md`).
4. Operator steps (the repository cannot know the host-specific `sudo` commands):
   - Stop the service (needs the operator's privileges).
   - Deploy the release branch (check it out in the deployment directory; the automatic
     deploy follows `main`, so keep it from pulling over the release branch while you work).
   - Dry run: `python3 scripts/adopt_owner.py --username <owner-name>`; read every line.
   - Apply: `python3 scripts/adopt_owner.py --username <owner-name> --display-name "<name>" --apply`
     (password prompt; it takes its own verified backup first).
   - Set `MULTI_USER=1` in the service environment, start the service.
5. Smoke checks: `/api/health` answers; log in as the owner; deck list, due counts, a review,
   statistics match the day before; log out; a wrong password is rejected; the owner creates one
   invitation; the invited person registers, sees an empty account and can review a card; the
   owner still sees only own data.
6. Run `bash scripts/backup_db.sh` once by hand and verify the new set; from then on cron writes sets.

Operator script template (R13 style; delete it after use):

    #!/bin/bash
    set -euo pipefail
    cd "$REPO"                      # repository root on the server
    echo "== 步骤 1/4：备份并校验（约 1 分钟）=="
    bash scripts/backup_db.sh
    echo "== 步骤 2/4：迁移演练（不改任何东西，约 1 分钟）=="
    python3 scripts/adopt_owner.py --username "$OWNER"
    echo "== 步骤 3/4：正式迁移（会询问密码，约 2 分钟）=="
    python3 scripts/adopt_owner.py --username "$OWNER" --apply
    echo "== 步骤 4/4：确认备份集有效（约 1 分钟）=="
    python3 scripts/backup_db.sh
    echo "把以上全部输出发给 Claude。"

(Stopping/starting the service and setting `MULTI_USER=1` are separate operator steps.)

## 4. Rollback

All schema changes to the owner database are additive, so the previous code runs on it unchanged.

1. Stop the service. Set `MULTI_USER` to 0 or remove it.
2. Deploy the previous revision; start the service. The owner's data is exactly as left
   (including reviews done since the migration). Check `/api/health` and a review.
3. `data/accounts.db` and `data/users/` can stay on disk; the old code ignores them.
   Do not delete them if members may come back.
4. Only if the owner database itself is damaged: restore the pre-migration backup
   (`data/backups/srs_pre-multiuser_<time>.db`, or the owner's `srs.db` from the last set) over
   `data/srs.db` and delete `srs.db-wal` and `srs.db-shm`. Reviews done after that backup are lost.
5. Invited members' data stays in `data/users/<id>/` and in `accounts.db`; nothing is deleted, but
   the old code cannot serve them: their logins stop working until multi-user mode is switched on
   again. Tell them beforehand.
6. After a rollback the single-user backup cron writes `srs_<time>` files again only if
   `accounts.db` is removed; with it present, sets continue (harmless).
