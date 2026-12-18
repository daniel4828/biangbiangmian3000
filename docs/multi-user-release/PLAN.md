# Plan

States: TODO, IN_PROGRESS, IMPLEMENTED, VERIFIED, BLOCKED, DEFERRED. "Implemented" never means "verified".
Implementation goes to the `implementer` agent (no shell); the orchestrator reviews, runs tests and owns Git.

| ID | Milestone | Objective | Depends on | Acceptance | Status |
|---|---|---|---|---|---|
| T00 | M0 | Baseline, inventory, handover documents | - | Documents committed, baseline recorded | IMPLEMENTED |
| T01 | M1 | Characterization tests for review, siblings, leech, Undo | T00 | Tests pass on old code; known defects listed separately | IN_PROGRESS |
| T02 | M1 | Hermetic, faster test suite; repair stale Node tests without weakening them | T00 | No test reaches the network; causes recorded | IN_PROGRESS |
| T10 | M2 | Account context, per-account `get_db()`, fail-closed mode | T01 | Two accounts isolated; existing suite unchanged | TODO |
| T11 | M2 | `AccountScoped` state and context-copying background helper | T10 | No raw `Thread(` in app code; leak tests | TODO |
| T20 | M3 | `database.transaction()` | T10 | Fault injection leaves no partial state | TODO |
| T21 | M3 | Review operation ID, retry, stale-state handling | T20 | Scenarios E, F, G | TODO |
| T22 | M3 | Persistent scoped Undo | T21 | Scenario D, restart, repeated Undo | TODO |
| T30 | M4 | Control DB: accounts, invitations, sessions, recovery | T10 | Scenario O | IN_PROGRESS |
| T31 | M4 | Auth routes and middleware, admin functions, script access | T30 | Scenarios A, B, O | TODO |
| T40 | M5 | Move every in-memory registry to account scope | T11 | Scenarios C, I | TODO |
| T41 | M5 | Per-account files; owner-only and admin-only routes | T31 | Route-by-route authorization test | TODO |
| T42 | M5 | Browser state per account | T31 | Scenario J | TODO |
| T43 | M5 | AI and audio cost limits per account | T40 | Scenario N, limit tests | TODO |
| T44 | M5 | Settings precedence and scope shown in the UI | T40 | Scenario H | TODO |
| T50 | M6 | Owner adoption command: preflight, backup, verify, repeatable | T30 | Scenarios K, P | TODO |
| T51 | M6 | Offline sync bound to the owner account | T50 | Scenario M | TODO |
| T60 | M7 | Login, invitation, onboarding, empty states | T31 | Scenario A; visual check | TODO |
| T61 | M7 | Navigation, settings and mobile clean-up, accessibility | T60 | Visual check; usability script | TODO |
| T70 | M8 | Performance baseline and fixes | T40 | Before/after under equal conditions | TODO |
| T71 | M8 | Health check, error handling, private logs | T31 | Tests; no learning content in logs | TODO |
| T80 | M9 | Multi-file backup, restore, rollout and rollback procedure | T50 | Scenario L rehearsed | TODO |
| T90 | M10 | Independent review, fixes, final report | all | Definition of done | TODO |
