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

Media selection and size (review finding D2, 2026-12-19): the owner's file directories are all top-level
directories of `data/` except `backups`, `users`, `tts`, `__pycache__`, hidden entries and the archived-feature
directories `audio`, `books`, `kahneman_chapters`, `knowledge`, `podcast`, `podcasts`, `signal`. Archived
directories are never deleted and never copied; each one found is listed in the manifest `warnings` as
"not backed up: <dir> (<size>), archived feature data" — back them up once by hand if they matter. Media files
are deduplicated between sets: a file with the same path, size and sha256 in the newest previous COMPLETE set is
hard-linked from there (`linked_from` in the manifest); deleting an old set never affects newer ones (on another
filesystem files are copied). Before copying, the media that must really be copied is checked against
`BACKUP_MAX_NEW_MEDIA_MB` (default 2048); above it the set fails (no `COMPLETE`, exit 1): run
`du -sh data/*` and decide (e.g. `data/offline` is not excluded). The account list of a set is read from the
copy of `accounts.db` inside the set, not from the live file.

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

Facts this procedure relies on (checked in the code, 2026-12-19):

- The server deploys `main` automatically: `deploy/deploy.sh` runs every minute from biang's crontab
  (`deploy/crontab.managed`); when `HEAD != origin/main` it pulls, installs requirements and restarts the
  service. **Merging to `main` is deploying.** Never check out another branch on the server: the cron would
  restart the service every minute (also during the adoption) and pull it back to `main`.
- With `MULTI_USER` unset the new code runs in single-user mode exactly as before (login with
  `AUTH_USERNAME`/`AUTH_PASSWORD`, `data/srs.db`, no `accounts.db`); `init_db()` only adds tables/columns.
  The discontinued features (podcasts, audiobooks, transcription, mail-in, Instagram, knowledge base,
  e-book reader) are gone from that moment; their tables and files stay on disk.
- The service reads its environment from `/home/biang/biangbiangmian3000/.env` (`deploy/biangbiangmian3000.service`).
- Every Python CLI must run **as `biang`, from the repository root, with the venv**:
  `sudo -u biang .venv/bin/python scripts/<name>.py ...`. System `python3` lacks `argon2-cffi`, and files
  created by root (`accounts.db`, backups, mode 0600) would be unreadable for the service.

Approval from the product owner is required before step B.

**A. Before (no change on the server).** Full test suite green on the release branch; CI green on the PR.
Rehearse adoption and restore on a copy of a recent production backup, outside the server data directory
(`MIGRATION.md`, `scripts/restore_set.py`). Check disk: `du -sh /home/biang/biangbiangmian3000/data/*`
(free space at least twice `data/`; see §1 for which folders go into backup sets).

**B. Merge the PR to `main`** (after approval). Within ~1 minute the server runs the new code in single-user
mode. Check `deploy.log`, `/api/health`, log in as before, do one review. Do not merge anything else to
`main` until step D is done.

**C. Environment** — edit `.env` (keep it 0600, owned by biang). Keep `AUTH_USERNAME` and `AUTH_PASSWORD`
in the file: multi-user mode ignores them, but a rollback to single-user mode needs them (without them the
single-user app has no login at all). Add:

| Variable | Value | Why |
|---|---|---|
| `MULTI_USER` | `1` | switches accounts on (set in step D, not before) |
| `PUBLIC_BASE_URL` | `https://biangbiangmian3000.danielschreiber.eu` | invitation and recovery links |
| `TRUST_PROXY` | `1` | Caddy on localhost appends the real client address to `X-Forwarded-For`; the login throttle then counts per real address instead of per `127.0.0.1` |
| `AI_DAILY_BUDGET_USD` | `0.50` (default) | per member and day |
| `MEMBER_AI_MODELS` | `gpt-6-luna` (default) | models members may use |
| `AI_MAX_CONCURRENT` | `4` (default) | parallel AI calls per member (the app itself uses up to 4) |
| `TTS_DAILY_NEW_CHARS` | `20000` (default) | new speech per member and day |

**D. Adoption window** (a few minutes of downtime; operator with sudo):

    sudo systemctl stop biangbiangmian3000
    cd /home/biang/biangbiangmian3000
    sudo -u biang bash scripts/backup_db.sh                                   # fresh single-user backup
    sudo -u biang .venv/bin/python scripts/adopt_owner.py --username <owner>  # dry run, read every line
    sudo -u biang .venv/bin/python scripts/adopt_owner.py --username <owner> --display-name "<name>" --apply
    # add MULTI_USER=1 to .env
    sudo systemctl start biangbiangmian3000
    sudo -u biang bash scripts/backup_db.sh                                   # first backup set
    sudo -u biang .venv/bin/python scripts/backup_all.py --verify data/backups/set_<time>

The adoption takes its own verified backup first and exits non-zero unless every check passed; on a
non-zero exit do not set `MULTI_USER=1`, start the service (single-user as before) and send the output for review.

**E. Smoke checks.** `/api/health` answers; log in as the owner; deck list, due counts, a review and
statistics match the day before; log out; a wrong password is rejected; the owner creates one invitation
(`Me → Account`, or `sudo -u biang .venv/bin/python scripts/accounts.py invite`); the invited person registers
on a phone, sees an empty account, finishes onboarding and reviews a card; the owner still sees only own data.

Operator script template (R13 style; delete it after use):

    #!/bin/bash
    set -euo pipefail
    REPO=/home/biang/biangbiangmian3000; OWNER="<owner>"
    cd "$REPO"
    echo "== 步骤 1/5：停止服务 =="
    sudo systemctl stop biangbiangmian3000
    echo "== 步骤 2/5：单用户备份（约 1 分钟）=="
    sudo -u biang bash scripts/backup_db.sh
    echo "== 步骤 3/5：迁移演练（不改任何东西，约 1 分钟）=="
    sudo -u biang .venv/bin/python scripts/adopt_owner.py --username "$OWNER"
    echo "== 步骤 4/5：正式迁移（会询问密码，约 2 分钟）=="
    sudo -u biang .venv/bin/python scripts/adopt_owner.py --username "$OWNER" --apply
    echo "== 步骤 5/5：打开多用户并启动 =="
    grep -q '^MULTI_USER=' .env && sudo -u biang sed -i 's/^MULTI_USER=.*/MULTI_USER=1/' .env \
      || echo 'MULTI_USER=1' | sudo -u biang tee -a .env >/dev/null
    sudo systemctl start biangbiangmian3000
    sudo -u biang bash scripts/backup_db.sh
    echo "把以上全部输出发给 Claude。"

## 4. Rollback

All schema changes to the owner database are additive; old and new code both run on it.

**Level 1 — back to single-user, same code (seconds, preferred).** Set `MULTI_USER=0` in `.env` (keep
`AUTH_USERNAME`/`AUTH_PASSWORD`), `sudo systemctl restart biangbiangmian3000`. The owner logs in with the old
credentials and finds everything as left, including reviews done in multi-user mode. `accounts.db` and
`data/users/` stay on disk untouched; members cannot log in until `MULTI_USER=1` again (tell them first).
Backups: with `accounts.db` present `backup_db.sh` keeps writing sets, members included.

**Level 2 — previous code.** Revert the merge commit on `main` through a PR (never check out an old commit on
the server: the cron pulls it back to `main` within a minute). Before the revert, set `MULTI_USER=0` and take a
set (`sudo -u biang bash scripts/backup_db.sh`): the old `backup_db.sh` only writes `srs_<time>` files of the
owner database, so members' databases are no longer backed up while the old code runs. Do not delete
`accounts.db` or `data/users/` if members may come back. Reinstalled dependencies of removed features are not
needed by the old code's learning features; the old code's removed features come back with it.

**Level 3 — owner database damaged.** Stop the service; restore the pre-migration backup
(`data/backups/srs_pre-multiuser_<time>.db`) or the owner's `srs.db` from the last set over `data/srs.db`; delete
`srs.db-wal` and `srs.db-shm`; start. Reviews made after that backup are lost. For a full restore of all
accounts use `scripts/restore_set.py` (§2, "Real restore").
