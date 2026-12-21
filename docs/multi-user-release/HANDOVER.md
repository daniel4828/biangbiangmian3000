# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27, plus part 3 (removed features) and part 4 (the smartphone experience is a primary release criterion).

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Since 2026-12-18 evening a cloud Claude Code session continues the work on branch **`claude/gallant-ptolemy-envmog`** (the cloud session may only push there). It started from `origin/release/multi-user` 759ea3d; **the newest work is on `claude/gallant-ptolemy-envmog`**. Whoever continues: `git fetch origin && git log --oneline origin/release/multi-user..origin/claude/gallant-ptolemy-envmog`, then fast-forward `release/multi-user` to it (it is a strict descendant). Never merge either into `main` without the product owner's approval.

## Current milestone
Rollout step B done 2026-12-19: PR #1749 merged to `main` (2290c1e) with the product owner's approval; the server runs the new code in single-user mode. Next: the product owner runs `sudo bash deploy/multiuser-umstellung.sh` on the server (steps A/C/D/E in one script: independent copy in /root/bbm-sicherung-<time>, rehearsal on a copy, confirmation, adoption, MULTI_USER=1, first set). Follow-up #1750 (scheduling: custom rules switchable with ⓘ, classic defaults for new member accounts) in progress on `claude/gallant-ptolemy-envmog` (restarted from main).

## Completed and verified
Baseline; T01; T02 (hermetic: `tests/conftest.py` blocks every non-loopback connect and unsets proxies); T05; T06/T07 removal; T09 e-book reader removal (D13, code gone, tables kept); T10; T11/T40; T20-T22; T30; T31 (+ fix: invitation/recovery POSTs sent `Origin: null`, now decided by `Sec-Fetch-Site`); T41; T42 browser state per account + logout + account page (Scenario J); T43 AI/TTS limits + members limited to `MEMBER_AI_MODELS` (default gpt-6-luna, `limits.effective_model`, review finding 5); T44 settings scope tags; T50; T51 (Scenario M: `tests/test_scenario_m.py`); T60; T61; T62 onboarding (walk at 320x568); T63 add-word sheet; T70 performance (`PERFORMANCE.md`); T71 private logs + `/api/health` + click logger sends no element text; T80 backup/restore (`OPERATIONS.md`). Security review findings 1-6 fixed (cross-site `/api/*` refused, browser Basic checked, due-notify owner-only, TTS cache private, tts.preload scoped, member models). Mobile findings M1-M13 fixed and browser-checked. T66 (`codex_quota.py`, `matrix_bridge.py`, `deploy/bbm-chat-einrichten.sh`, spec `tasks/T66.md`) browser-checked end to end on a scratch copy: member blocked at 12 %/10 % → sheet → request → owner approves in People → 20 %. Full suite 2026-12-19: 2050 passed, 4 skipped, 0 failed; Node 137 passed.

## Implemented but unverified
T64 real-device check (only emulated viewports). T66 Matrix path only tested with fakes (no Synapse here): the product owner must run `sudo bash deploy/bbm-chat-einrichten.sh` once on the server; then send a test request.

## Work in progress
None. Selectable style (D15: Paper default, Classic, Jade, Bold) committed cc8005a; review round 2 fixes cfdde99.

## Active subagent assignments
None.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
None blocking. Documented limitations: `PERFORMANCE.md` (daily-target fill on every next-card request; whole word list in one response, 122 KB gzipped for 6,660 words). Real-device checks have not been done (simulated viewports only).

## Test status
See `TESTING.md`.

## Next actions
1. Wait for the script output from the product owner; check it (every adoption line [OK], health, set valid).
2. Finish #1750, PR, CI, merge (follow-ups after the release merge go through normal PRs; the product owner approved the release).
3. After the switch: `deploy/bbm-chat-einrichten.sh` (Postbote), real-phone check, delete `deploy/multiuser-umstellung.sh` via PR (R13). Done 2026-12-21: the switch and `deploy/alte-daten-loeschen.sh` ran on production, both scripts deleted; `deploy/bbm-chat-einrichten.sh` also ran (room "🀄 BBM" created) and was deleted.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
