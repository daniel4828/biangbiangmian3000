# Plan

States: TODO, IN_PROGRESS, IMPLEMENTED, VERIFIED, BLOCKED, DEFERRED. "Implemented" never means "verified".
Implementation goes to the `implementer` agent (no shell); the orchestrator reviews, runs tests and owns Git.

| ID | Milestone | Objective | Depends on | Acceptance | Status |
|---|---|---|---|---|---|
| T00 | M0 | Baseline, inventory, handover documents | - | Documents committed, baseline recorded | IMPLEMENTED |
| T01 | M1 | Characterization tests for review, siblings, leech, Undo | T00 | Tests pass on old code; known defects listed separately | VERIFIED |
| T02 | M1 | Hermetic, faster test suite; repair stale Node tests without weakening them | T00 | No test reaches the network; causes recorded | VERIFIED |
| T05 | M1 | Map discontinued features and their shared code; define the boundary | T00 | Boundary recorded with evidence | VERIFIED |
| T06 | M1 | Remove discontinued backend, jobs, scripts, configuration, dependencies and tests | T05 | Suite passes, no broken references, learning data untouched | VERIFIED |
| T07 | M1 | Remove discontinued frontend and simplify navigation | T05 | No dead links or calls to removed routes | VERIFIED |
| T08 | M1 | Archive plan for obsolete tables and files; list of further removal candidates | T06 | Documents ready, nothing deleted | VERIFIED |
| T09 | M1 | Remove the e-book reader (D13) | T07 | Suite passes, no reference to `/api/books`, book tables kept | VERIFIED |
| T10 | M2 | Account context, per-account `get_db()`, fail-closed mode | T01 | Two accounts isolated; existing suite unchanged | VERIFIED |
| T11 | M2 | `AccountScoped` state and context-copying background helper | T10 | No raw `Thread(` in app code; leak tests | VERIFIED |
| T20 | M3 | `database.transaction()` | T10 | Fault injection leaves no partial state | VERIFIED |
| T21 | M3 | Review operation ID, retry, stale-state handling | T20 | Scenarios E, F, G | VERIFIED |
| T22 | M3 | Persistent scoped Undo | T21 | Scenario D, restart, repeated Undo | VERIFIED |
| T30 | M4 | Control DB: accounts, invitations, sessions, recovery | T10 | Scenario O | VERIFIED |
| T31 | M4 | Auth routes and middleware, admin functions, script access | T30 | Scenarios A, B, O | VERIFIED |
| T40 | M5 | Move every in-memory registry to account scope | T11 | Scenarios C, I | VERIFIED |
| T41 | M5 | Per-account files; owner-only and admin-only routes | T31 | Route-by-route authorization test | VERIFIED |
| T42 | M5 | Browser state per account | T31 | Scenario J | VERIFIED |
| T43 | M5 | AI and audio cost limits per account | T40 | Scenario N, limit tests | VERIFIED |
| T44 | M5 | Settings precedence and scope shown in the UI | T40 | Scenario H | VERIFIED |
| T50 | M6 | Owner adoption command: preflight, backup, verify, repeatable | T30 | Scenarios K, P | VERIFIED |
| T51 | M6 | Offline sync bound to the owner account | T50 | Scenario M | VERIFIED |
| T59 | M7 | Mobile UX audit and interaction design (`MOBILE-UX.md`) | T05 | Covers PROJECT part 4; reviewed by the orchestrator | VERIFIED |
| T60 | M7 | Mobile-first shell: navigation, safe areas, viewport and keyboard handling, design tokens | T07, T59 | No horizontal scrolling at 320 to 430 px; desktop intact | VERIFIED |
| T61 | M7 | Mobile review screen: thumb-reach ratings, stable buttons, double-tap protection, Undo, resume after interruption | T21, T22, T60 | Two-minute session with one thumb; keyboard shortcuts intact | VERIFIED |
| T62 | M7 | Login, invitation, onboarding, empty states | T31, T60 | Scenario A on a phone | VERIFIED |
| T63 | M7 | Mobile vocabulary entry, decks, progress, settings, account; accessibility | T60 | Keyboard never hides essential actions | VERIFIED |
| T64 | M7 | Visual verification at 320, 360, 375, 390, 430 px, tablet and desktop; independent mobile review; usability script | T61, T62, T63 | Findings fixed; simulated and real-device checks listed separately | VERIFIED (emulated; real device open) |
| T70 | M8 | Performance baseline and fixes | T40 | Before/after under equal conditions | VERIFIED |
| T71 | M8 | Health check, error handling, private logs | T31 | Tests; no learning content in logs | VERIFIED |
| T80 | M9 | Multi-file backup, restore, rollout and rollback procedure | T50 | Scenario L rehearsed | VERIFIED |
| T66 | M10 | Members share the owner's Codex subscription: 10 %/day of the 5-h window, request more via Postbote Matrix (D14, `tasks/T66.md`) | T41, T43 | Quota enforced without paid fallback; request/approve via app and Matrix; tests | VERIFIED (Matrix with fakes) |
| T90 | M10 | Independent review, fixes, final report | all | Definition of done | VERIFIED (awaiting owner approval for rollout) |

Note 2026-12-19: commit 715af8d had set T42, T44, T51, T63, T70 to done by mistake (shifted statuses). Corrected here; T51 is VERIFIED: T41 made every sync route owner-only, and the Scenario M test (`tests/test_scenario_m.py`) now exists.
