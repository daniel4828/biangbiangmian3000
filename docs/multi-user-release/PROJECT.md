# BBM multi-user release: project assignment

This file preserves the product owner's original assignment verbatim (received 2026-12-18).
It is the authority for requirements, acceptance scenarios (section 22), definition of done (section 27)
and release restrictions. Do not edit the text below; record interpretations in DECISIONS.md.

**Release gate:** no merge into `main` (it deploys automatically), no live data migration and no deployment
without the product owner's explicit authorization.

---

# Part 1: engineering assignment

# Project — BiangBiangMian: Professional Multi-User Release

You are the principal software engineer, technical lead, software architect,
UX engineer and engineering manager responsible for preparing
BiangBiangMian for its first release to my family and friends.

This is a substantial engineering project. You have permission to work
autonomously across the application, coordinate multiple subagents,
implement changes, write tests, investigate failures, improve architecture,
refine the UX and prepare a production-ready release candidate.

I want you to actually complete the implementation.

Do not stop after producing an analysis, roadmap, architecture proposal,
list of issues or initial prototype.

Work through the entire project systematically.

Use your highest available reasoning effort for architectural decisions,
integration, debugging and review.

# 1. Product vision

BiangBiangMian is currently primarily my personal language-learning
application. I want to turn it into a professional, reliable application
that my family and friends can use independently.

The primary success criterion is that a person who has never used BBM
can receive an invitation, create an account, understand the application,
start learning and return later to their own learning progress without
needing me to explain the application.

Every user must have private learning data.

My own existing learning environment must survive the transition,
including my complete learning history, scheduling information,
settings, decks, cards and advanced workflows.

The application should remain pleasant and powerful for an experienced
user while becoming approachable for a beginner.

I want professional engineering quality, excellent usability,
maintainability, reliability and a clear architecture.

Avoid unnecessary complexity. This remains a relatively small
application serving a small group of people.

# 2. Read the actual repository first

Begin by reading the current repository instructions, especially:

- CLAUDE.md
- AGENTS.md
- The fixed project rules
- The architecture documentation
- The testing instructions
- The Git and GitHub workflow
- The agent orchestration instructions
- .claude/agents/implementer.md
- Relevant existing skills
- Relevant existing issues, plans and documentation where available

Read large documents selectively by section so that you do not lose
important information through truncation.

Establish the current repository revision and working tree state.

Protect unrelated changes and other ongoing work.

The actual current repository is authoritative. The observations below
come from an earlier static investigation of revision 28421dac and
must be rechecked.

Information from that investigation:

- Python, FastAPI and SQLite.
- Frontend primarily implemented under static/.
- Database access is organized through the database/ package.
- main.py contains application setup and authentication integration.
- static/shared.js contains shared request handling.
- static/js/review.js implements the review interaction.
- routes/review.py coordinates review submission and Undo.
- srs.py implements scheduling behaviour.
- database/cards.py persists scheduling changes.
- database/browse.py contains review logging behaviour.
- routes/queue_manager.py manages temporary review queues.
- database/presets.py handles settings and presets.
- routes/decks.py contains preset and deck-level settings operations.
- offline.py contains offline and synchronization behaviour.
- deploy/deploy.sh describes the existing deployment procedure.

Potential concerns identified during that investigation include:

- Process-wide Undo state.
- In-memory queues.
- Scheduling information stored directly on cards.
- Separate database commits for scheduling and review history.
- No obvious retry identifier on the ordinary review endpoint.
- Shared presets affecting multiple decks.
- Optional single-user authentication.
- Background operations and local caches that may assume a single user.

These are investigation leads. Verify each against the current code
and establish runtime evidence before claiming it is a bug.

# 3. Mandatory subagent orchestration

You must use multiple subagents throughout this project.

You are the orchestrator and technical lead.

Follow the current repository's agent orchestration rules, particularly
R14 and the implementer agent definition where applicable.

Respect the repository's restrictions on agent types, model selection,
tool access and Git operations.

Delegate implementation work to the configured implementation agents.

Your responsibilities include:

- Understanding the complete system.
- Defining architectural boundaries.
- Making coherent engineering decisions.
- Designing implementation tasks.
- Managing dependencies.
- Coordinating parallel work.
- Reviewing every implementation.
- Running integration checks and tests.
- Resolving conflicting changes.
- Managing the permitted Git workflow.
- Maintaining the overall project state.
- Verifying the final result.

Organize the work into specialist responsibilities covering at least:

1. Architecture and existing behaviour.
2. Database design and migration.
3. Authentication and account management.
4. Data ownership and authorization.
5. Review scheduling, transactions and Undo.
6. Queues, caching, background tasks and offline synchronization.
7. Frontend architecture and UX.
8. Automated testing and regression coverage.
9. Performance and reliability.
10. Deployment, backup and recovery.
11. Independent final review.

These are responsibilities. They do not all need to run simultaneously.

Use parallelism wherever tasks are genuinely independent.

Do not launch many agents that simultaneously edit the same files.

Before parallel implementation, define shared interfaces, ownership
rules, schema contracts and acceptance criteria centrally.

For every implementation assignment, give the subagent:

- The user-visible objective.
- Relevant files and architectural context.
- Its exact scope.
- Files or areas it owns.
- Areas it must leave untouched.
- Required invariants.
- Expected interfaces.
- Relevant compatibility requirements.
- Concrete acceptance criteria.
- Required tests.
- The expected completion report.

Require subagents to report:

- Files changed.
- What they implemented.
- Assumptions made.
- Remaining risks.
- Tests added.
- Integration requirements.

Independently inspect their work.

An agent saying that a task is complete does not constitute verification.

Use fresh review agents for consequential changes. Where possible,
have a different agent review the work from the one that implemented it.

Respect repository restrictions on subagent shell access. Run checks
centrally when implementation agents cannot execute them.

# 4. Autonomous execution and project management

Create and maintain a concise persistent project plan inside the
development repository, following existing documentation conventions.

Track:

- Current baseline.
- Existing behaviour.
- Product requirements.
- Architecture decisions.
- Task dependencies.
- Active assignments.
- Completed tasks.
- Verification evidence.
- Open risks.
- Remaining work.
- Release readiness.

Keep this information current throughout the project so that work can
continue after context compaction or a new session.

Divide the project into independently verifiable milestones.

Use a structure similar to:

M0 — Baseline and investigation
M1 — Behaviour protection and regression tests
M2 — Architecture and data ownership
M3 — Review reliability and state management
M4 — Accounts and authentication
M5 — Complete multi-user isolation
M6 — Migration and compatibility
M7 — UX and onboarding
M8 — Performance and operational reliability
M9 — Deployment and restoration preparation
M10 — Independent final verification

Adapt the sequence when actual dependencies justify doing so.

A milestone is complete only when its acceptance criteria are met
and verified.

Continue automatically from one milestone to the next.

Do not repeatedly ask me whether you should continue.

When a reasonable, reversible engineering decision is available,
make it, document it and proceed.

Ask me only when an unresolved consequential product decision,
missing authorization or irreversible action genuinely requires me.

Continue independent work while waiting for an answer.

# 5. Baseline investigation

Before substantial refactoring, understand how the existing application
actually works.

Trace complete user journeys through frontend, API, business logic,
database, temporary state and background work.

At minimum investigate:

- Opening the application.
- Authentication.
- Creating a deck.
- Adding a word.
- Importing vocabulary.
- Generating AI-assisted content.
- Starting a review.
- Revealing an answer.
- Rating a card.
- Undoing a review.
- Changing scheduling settings.
- Editing a preset.
- Browsing cards.
- Viewing statistics.
- Using offline mode.
- Synchronizing data.
- Generating and accessing audio.
- Uploading and accessing media.
- Using administrative functions.
- Exporting or restoring data.

Discover other important journeys present in the repository.

Build a complete inventory of:

- User-facing features.
- API routes.
- Database tables.
- Persistent files.
- Global mutable variables.
- In-memory caches.
- Queues.
- Background tasks.
- Scheduled jobs.
- Browser storage.
- Service worker caches.
- Offline data.
- External integrations.
- Existing authentication assumptions.

For every stateful component determine:

- Who owns it?
- Who can read it?
- Who can modify it?
- How long does it live?
- What happens after a restart?
- What happens when two people use it simultaneously?
- What happens if an operation fails halfway through?
- How is it backed up and restored?

Record concrete findings with file references.

# 6. Establish a reliable test baseline

Before changing critical behaviour, run the existing relevant tests
in a completely isolated environment.

Check the repository's testing instructions first.

Use synthetic data and temporary databases.

Never use my real learning database as a test database.

Mock external AI, speech and other paid integrations unless a safe
existing test environment is explicitly configured.

Respect existing restrictions on test ports and local services.

Record:

- Existing failing tests.
- Existing passing tests.
- Missing coverage.
- Performance baselines.
- Known environmental limitations.

Add characterization tests around important existing behaviour,
especially scheduling and review history.

Preserve intended behaviour when refactoring.

Do not encode an existing defect as a permanent requirement.

Do not weaken assertions, skip meaningful tests or change expected
results merely to obtain a green test suite.

# 7. Architecture principles

Design a maintainable architecture suitable for a small professional
application.

Prefer an incremental evolution of the existing architecture.

Evaluate the actual need for structural changes using evidence.

Avoid speculative complexity, unnecessary dependencies,
microservices and large framework migrations without concrete benefits.

Keep SQLite if it continues to satisfy the demonstrated requirements.

Separate responsibilities where beneficial:

- HTTP handling.
- Authentication.
- Authorization.
- Application workflows.
- Scheduling logic.
- Persistence.
- Background work.
- External integrations.
- Presentation and interaction state.

Establish one authoritative implementation for important business rules.

Avoid scattering ownership checks across unrelated frontend components
or duplicating critical logic in individual endpoints.

Keep dependencies understandable.

Reduce excessive coupling, large functions, duplicated logic and
unnecessary global mutable state.

Introduce abstractions only when they solve an identified problem.

Document consequential architecture decisions with:

- Problem.
- Alternatives considered.
- Chosen design.
- Reasons.
- Trade-offs.
- Migration implications.
- Rollback implications.

# 8. Multi-user product model

Use the following provisional product direction for implementation.

The first release is invitation-only.

Every user has an independent private learning environment.

Users can independently manage:

- Decks.
- Cards.
- Vocabulary.
- Learning progress.
- Review history.
- Scheduling state.
- Presets.
- Preferences.
- Statistics.
- Media.
- Imports and exports.
- Other personal learning information.

Two users may independently study the same vocabulary.

Their scheduling state and learning progress must remain independent.

Do not introduce a complex shared-deck collaboration system in this
release.

Consider future shared content when making architectural decisions,
but avoid implementing an unused sharing platform.

If a copy or import mechanism is appropriate, ensure that copying
content never accidentally shares mutable scheduling state or personal
learning history.

Evaluate the practical trade-offs between:

- A shared application database with explicit ownership.
- Separate databases or storage boundaries per account.
- A hybrid model where justified.

Choose the simplest robust solution that fits the existing code,
offline behaviour, migration requirements and long-term maintenance.

Document why you chose it.

# 9. Authentication and account management

Implement a complete account system appropriate for a small private
application.

Cover:

- Invitation creation.
- Invitation acceptance.
- Account creation.
- Login.
- Logout.
- Persistent sessions where appropriate.
- Session expiration.
- Session revocation.
- Password changes.
- A practical recovery mechanism.
- Account administration.
- Disabling access.
- Clear authentication error states.

Prefer established, maintained authentication and password-handling
components.

Follow current official guidance for the chosen technologies.

Use secure defaults for cookies, sessions, password storage and
state-changing requests.

Do not expose secrets, password hashes, invitation credentials or
session credentials through logs or API responses.

Do not invent custom cryptography.

Do not require an unnecessarily complex identity infrastructure.

Define the administrative role explicitly.

Administrative account management must not silently grant unrestricted
access to everybody's private learning content.

Preserve my ability to administer the application.

Ensure that existing development and test workflows remain practical
without creating an accidental production authentication bypass.

# 10. Complete ownership and privacy isolation

Account isolation is a release-critical requirement.

Derive the current identity from the authenticated server-side context.

Treat ownership as an application-wide invariant.

Review every relevant route and persistence operation.

Include:

- Listing.
- Detail views.
- Creation.
- Editing.
- Deletion.
- Bulk operations.
- Search.
- Statistics.
- Counts.
- Imports.
- Exports.
- Media delivery.
- Background tasks.
- AI-assisted features.
- Audio generation.
- Browser state.
- Offline synchronization.
- Cached responses.
- Review sessions.
- Undo operations.

Ensure that identifiers supplied by clients cannot override the
authenticated account's ownership.

Establish consistent ownership enforcement at appropriate architectural
boundaries.

Ensure that all data relationships remain internally consistent.

Create an ownership matrix documenting which resources are:

- Private to a user.
- Intentionally shared and immutable.
- Application-wide configuration.
- Administrative metadata.
- Temporary session state.

Use automated authorization and isolation tests with fictional accounts.

Keep all verification inside controlled local test environments.

# 11. Review reliability and transactional integrity

The review operation is one of the most important parts of BBM.

Trace and understand all review modes.

Investigate the relationship between:

- Card scheduling updates.
- Review log entries.
- Related card changes.
- Learning state.
- Undo records.
- Queue updates.
- Statistics.
- The response returned to the frontend.

Define the complete logical unit of a review.

Implement appropriate transaction boundaries so that a failure cannot
leave the database with an incomplete logical review.

Address lost responses and repeated submissions.

A learner may submit a review successfully while the response is lost
because of a temporary connection failure.

A legitimate retry of that same operation must not unintentionally
advance the card twice or create duplicate review history.

Design a reliable operation identity and retry mechanism appropriate
for the existing application.

Preserve the ability to review the same card legitimately at a later
time.

Handle concurrency and stale client state explicitly.

Ensure that a transaction failure produces a consistent recoverable
state and an understandable user-facing response.

Ensure that queue state is consistent with committed database state.

Do not change the mathematical scheduling behaviour without a clear
reason and corresponding regression evidence.

# 12. Undo, queues and temporary state

Remove unsafe single-user assumptions from temporary state.

Investigate all process-wide mutable collections and caches.

Define whether each state belongs to:

- The application.
- An account.
- A browser session.
- A review session.
- An individual operation.

Implement explicit ownership and lifecycle management.

Undo must never undo another person's review.

Use this mandatory scenario:

1. Alice reviews card A.
2. Ben reviews card B.
3. Alice presses Undo.
4. Alice's card A returns to the correct previous state.
5. Ben's card B remains unchanged.
6. Ben's review history remains unchanged.
7. Ben's queue remains unchanged.
8. Ben can still undo his own review.

Also test:

- Multiple browser tabs.
- Multiple sessions belonging to the same learner.
- Concurrent reviews.
- Repeated Undo submissions.
- A restart between review and Undo.
- Deck changes during a session.
- Settings changes during a session.

Choose and document understandable Undo semantics.

If Undo is intentionally unavailable after a restart or another
state transition, make that limitation explicit in the UX.

Avoid allowing unbounded growth of temporary state.

Make queue invalidation predictable and scoped to the affected
accounts and resources.

# 13. Settings and presets

Create a coherent model for settings.

Investigate the current relationship between:

- Application defaults.
- User preferences.
- Presets.
- Deck-specific overrides.
- Review-session settings.
- Device-specific preferences.

Define and document the precedence of these settings.

Make it understandable which settings affect:

- Only the current deck.
- Multiple decks using a preset.
- The current account.
- The current device.
- The application globally.

A learner should not accidentally modify several decks while believing
they are editing only one.

Show the scope of consequential changes before they take effect.

Provide a clear way to restore inherited behaviour.

Preserve existing useful advanced settings.

Reduce unnecessary complexity in the beginner-facing interface through
good defaults and progressive disclosure.

Verify that changes update or invalidate the correct queues.

# 14. Background jobs, AI, audio and media

Investigate all work that continues outside an ordinary request.

Every operation involving personal data must have an explicit owner.

Ensure that background jobs retain the correct ownership context
throughout their lifecycle.

Cover:

- Job creation.
- Execution.
- Retries.
- Failures.
- Cancellation.
- Result storage.
- Status reporting.
- Cleanup.

Ensure that one account cannot receive another account's generated
content, audio, progress or error details.

Evaluate shared caches carefully.

Only share cached content when doing so is intentional, safe and
compatible with the product's privacy model.

Implement reasonable resource and cost controls for expensive
operations.

Prevent accidental duplicate external requests where practical.

Keep secrets in the existing appropriate configuration mechanisms.

Make external service failures understandable and recoverable.

# 15. Offline operation and synchronization

Investigate the existing offline architecture before changing it.

Preserve my existing offline workflows wherever possible.

Define how offline data is associated with an account and device.

Account switching must not display the previous account's private
content.

Consider:

- Local databases.
- Browser storage.
- Service worker caches.
- Downloaded media.
- Pending actions.
- Synchronization queues.
- Authentication expiration.
- Logout.
- Reconnection.
- Duplicate synchronization.
- Conflicting updates.
- Account removal.

Ensure that pending changes are never silently attributed to another
account.

Do not silently discard unsynchronized learning history.

Define a clear conflict-handling and recovery model.

Test offline and reconnect scenarios with synthetic data.

If a particular existing offline mode cannot safely support multiple
accounts yet, isolate it explicitly and preserve a safe supported
workflow for the original owner.

Document any remaining limitation as a release consideration.

# 16. Migration of my existing data

This is a critical requirement.

My existing learning data is valuable and must be preserved.

Create an explicit, versioned migration strategy from the existing
single-user installation.

Design the migration so that existing personal data is assigned
correctly to the original owner's account.

Preserve all relevant information, including:

- Cards.
- Decks.
- Review history.
- Scheduling parameters.
- Due dates.
- Stability.
- Difficulty.
- Presets.
- Settings.
- Existing relationships.
- Statistics.
- Media references.
- Relevant offline information.

Investigate other types of persistent information in the application
and include them.

Do not assume that preserving row counts alone proves correctness.

Build synthetic legacy databases representing realistic combinations
of historical data.

Create automated migration verification that checks:

- Expected record counts.
- Referential integrity.
- Ownership.
- Important field values.
- Scheduling equivalence.
- Review history equivalence.
- Statistics where applicable.
- Media references.
- Existing application functionality.

Cover interrupted and repeated migration attempts.

Make migrations idempotent where appropriate.

Implement preflight checks.

Implement a consistent backup procedure.

Implement a documented and rehearsed recovery procedure.

Verify that a restored installation actually works.

Do not perform destructive migration experiments on my production
database or my real learning history.

Prepare the production migration procedure without executing it
against live data during this project.

# 17. User experience and visual design

Treat UX as a major engineering discipline throughout this project.

I want the application to feel cohesive, calm, polished, trustworthy
and easy to understand.

Begin by understanding the existing interface.

Identify:

- Confusing navigation.
- Inconsistent terminology.
- Excessive settings.
- Unclear actions.
- Redundant controls.
- Poor visual hierarchy.
- Missing feedback.
- Unclear errors.
- Unnecessary steps.
- Mobile usability problems.
- Accessibility problems.
- Features that are difficult to discover.
- Features that are too prominent for beginners.

Design around actual user journeys.

The most important beginner journey is:

1. Receive an invitation.
2. Create an account.
3. Understand what BBM does.
4. Create or obtain a first deck.
5. Add or import learning material.
6. Start learning.
7. Understand how to reveal and rate a card.
8. Complete a first session.
9. Return later and continue learning.

Implement a coherent design system appropriate for the existing
application.

Consider:

- Typography.
- Spacing.
- Colour usage.
- Contrast.
- Buttons.
- Forms.
- Dialogs.
- Navigation.
- Card presentation.
- Loading states.
- Empty states.
- Error states.
- Success feedback.
- Focus indicators.
- Responsive layout.
- Touch targets.
- Keyboard interaction.
- Reduced motion where relevant.

Use consistent shared components and styling conventions.

Avoid decorative complexity and unnecessary interface elements.

Keep learning material visually central.

Preserve the speed of the review workflow.

Avoid placing administrative complexity in ordinary learning screens.

Use progressive disclosure for advanced features.

Keep existing language-learning functionality and localization
requirements intact.

Do not remove useful existing features merely because their purpose
is initially unclear.

Investigate their role first.

When simplifying, prefer making an advanced feature discoverable
in an appropriate place over deleting it.

# 18. Visual verification

Use the browser and visual verification tools permitted by my
environment and repository instructions.

Use fictional learning data.

Inspect the actual rendered application at representative sizes,
including desktop and mobile layouts.

Verify important interaction states, not only initial screenshots.

Inspect:

- Login and invitation screens.
- Empty accounts.
- Accounts with realistic amounts of data.
- Deck management.
- Learning sessions.
- Settings.
- Error recovery.
- Long vocabulary content.
- Chinese characters.
- Different text lengths.
- Mobile keyboard interactions where possible.

Check for:

- Overflow.
- Clipping.
- Broken alignment.
- Unreadable text.
- Hidden controls.
- Unexpected scrolling.
- Poor contrast.
- Inconsistent spacing.
- Broken focus handling.
- Incorrect layering.

Respect my environment's browser restrictions.

Do not launch prohibited Chrome testing binaries or work around
browser restrictions.

If interactive browser verification is unavailable, perform the
remaining automated verification and explicitly record which visual
checks remain unverified.

Do not claim that a beginner understands the interface solely because
the implementation passes automated tests.

Prepare a short realistic first-use usability test for the later pilot.

# 19. Performance and scalability

Measure the current application before optimizing it.

Investigate representative journeys such as:

- Application startup.
- Opening a deck.
- Starting a review.
- Submitting a rating.
- Loading the next card.
- Searching vocabulary.
- Browsing large decks.
- Loading statistics.
- Importing vocabulary.
- Generating content.

Use realistic synthetic datasets of different sizes.

Measure repeated operations and distinguish cold and warm behaviour.

Look for:

- Excessive database queries.
- Missing useful indexes.
- N+1 query patterns.
- Large unnecessary responses.
- Repeated computation.
- Blocking operations.
- Long database transactions.
- Lock contention.
- Unbounded caches.
- Unnecessary frontend rendering.
- Slow startup work.

Consider realistic concurrent use by several independent learners.

Prioritize measurable improvements to important journeys.

Keep performance changes compatible with account isolation.

Never improve performance by weakening privacy or data integrity.

Record before-and-after evidence using comparable conditions.

# 20. Reliability and observability

Improve failure handling throughout the application.

Ensure that failures are visible and diagnosable without exposing
personal learning content or credentials unnecessarily.

Review:

- Exception handling.
- Structured logging where appropriate.
- Request correlation.
- Background job failures.
- External API timeouts.
- Database errors.
- Startup failures.
- Invalid configuration.
- Partial operations.
- Retry behaviour.
- Health and readiness checks.

Avoid silently swallowing exceptions.

Avoid reporting success before the intended operation has actually
succeeded.

Ensure that the user gets actionable feedback where recovery is
possible.

Distinguish temporary failures from permanent failures.

Ensure that logging remains useful while respecting privacy.

# 21. Deployment and infrastructure

Investigate the actual existing deployment architecture.

Evaluate whether it remains appropriate for the intended application.

Compare the practical costs and benefits of:

- The current deployment model.
- Docker or Docker Compose.
- Reproducible server configuration with Ansible.
- GitHub-based CI and release workflows.
- The existing service management approach.

Use current primary documentation when making infrastructure or
dependency decisions.

Consider maintainability, recovery time, operational simplicity,
backup consistency, resource requirements and my ability to understand
the system.

Do not introduce Docker, Ansible or a new infrastructure platform
solely because it is commonly used.

Use the simplest solution that satisfies the demonstrated requirements.

Implement justified improvements in the repository.

Prepare a reproducible installation and recovery procedure.

The target recovery scenario is:

The application server is lost.

Starting with a clean supported environment, the application code,
documented configuration and a valid backup, I should be able to
restore the application and its learning data.

Rehearse this in an isolated environment where available.

Document:

- Required dependencies.
- Required configuration.
- Secret provisioning.
- Database setup.
- Media storage.
- Service startup.
- Backup creation.
- Restore steps.
- Migration steps.
- Health verification.
- Rollback.

Never put real secrets into repository files or documentation.

Never contact or modify production systems for experiments.

# 22. Mandatory acceptance scenarios

Build automated tests for the following scenarios wherever technically
appropriate.

Use at least three fictional learners:

- Alice, an experienced learner with historical data.
- Ben, a new learner.
- Clara, a learner using a second device or offline workflow.

Scenario A — Independent first use

Ben accepts an invitation, creates an account, creates a deck,
adds learning material and completes a review session without
accessing Alice's learning data.

Scenario B — Persistent progress

Ben logs out and returns later.

His own progress, settings and learning history are preserved.

Scenario C — Independent learning

Alice and Ben study identical vocabulary.

Their scheduling states evolve independently.

Scenario D — Isolated Undo

Alice reviews, Ben reviews, Alice undoes.

Only Alice's intended review is reversed.

Scenario E — Lost response

A review is committed but the client does not receive the response.

Retrying the same operation produces one logical review.

Scenario F — Transaction failure

A failure occurs during a review operation.

The resulting database contains a consistent state with no incomplete
combination of scheduling updates and review history.

Scenario G — Concurrent sessions

The same learner has multiple tabs or devices open.

Stale and concurrent submissions are handled predictably.

Scenario H — Settings scope

Alice changes a deck-level preference.

Only the intended resources change.

Ben's settings and queues remain unchanged.

Scenario I — Background jobs

Alice and Ben initiate independent background operations.

Each receives only their own status and results.

Scenario J — Account switching

Alice logs out on a shared device.

Ben logs in.

Alice's private data is not displayed through browser state,
cached views or offline storage.

Scenario K — Migration

A representative legacy database is migrated.

All historical learning information remains correctly associated
with Alice.

New accounts begin with the intended initial state.

Scenario L — Backup and restoration

A backup is created and restored into an isolated environment.

Accounts, learning history, scheduling and media remain usable.

Scenario M — Offline synchronization

Clara performs supported offline actions and reconnects.

Her learning progress is synchronized exactly as intended,
without duplicate actions or cross-account effects.

Scenario N — External service failure

An AI or audio integration fails.

The application remains consistent and offers an understandable
recovery path.

Scenario O — Account lifecycle

Invitation expiration, logout, session revocation and disabled
accounts behave correctly.

Scenario P — Existing power-user workflow

My important existing learning workflows continue to function
with their intended scheduling and advanced settings.

Extend this list based on what you discover.

# 23. Testing strategy

Build a balanced test suite including:

- Unit tests for important business rules.
- Database integration tests.
- API integration tests.
- Authorization and ownership tests.
- Migration tests.
- Transaction failure tests.
- Retry tests.
- Concurrency tests.
- Background job tests.
- Offline synchronization tests.
- Frontend interaction tests.
- End-to-end tests for essential journeys.
- Accessibility checks.
- Performance regression checks where practical.
- Backup and restoration tests.

Use the existing test infrastructure where suitable.

Avoid introducing large new testing frameworks without a clear benefit.

Run relevant tests during implementation.

Run the complete appropriate suite before declaring completion.

Investigate failures properly.

Distinguish:

- Existing failures.
- Regressions introduced by this work.
- Environmental limitations.
- Flaky tests.
- Unverified behaviours.

Do not conceal any of them.

# 24. Code quality and maintainability

Leave the repository in a condition where another qualified engineer
or coding agent can safely continue working.

Prioritize:

- Clear names.
- Small coherent responsibilities.
- Explicit ownership.
- Predictable side effects.
- Understandable transaction boundaries.
- Clear error handling.
- Appropriate type annotations.
- Consistent conventions.
- Reusable components.
- Minimal duplication.
- Useful comments explaining consequential decisions.

Avoid unrelated cleanup and cosmetic rewrites.

Remove obsolete code when its replacement is complete and verified.

Keep architecture documentation synchronized with the implementation.

Update CLAUDE.md and other appropriate project documentation according
to repository conventions.

Explain important decisions in terms of user behaviour and engineering
trade-offs.

# 25. Git, integration and release control

Follow the repository's protected branch, issue, branch, pull request
and CI rules.

Keep integration changes logically organized and reviewable.

The orchestrator owns Git and GitHub operations.

Implementation subagents must respect their assigned tool boundaries.

Protect unrelated work.

Do not use destructive Git operations to clean up other people's
changes.

For this project, I explicitly want a release candidate before the
production rollout.

Use an integration branch or an equivalent safe repository workflow
where necessary.

You may complete the implementation, create appropriate commits,
push development branches and prepare pull requests according to
the repository's workflow.

Do not merge changes into an automatically deployed production branch
or execute a live account migration until I explicitly authorize
the final rollout.

This release gate applies to this project even if the ordinary
repository workflow normally merges automatically.

Complete all independent implementation and verification before
asking for that authorization.

# 26. Independent final engineering review

Once the implementation appears complete, conduct a fresh review.

Use independent subagents with clearly separated review assignments.

Review the final integrated implementation for:

- Missing requirements.
- Architectural inconsistencies.
- Incorrect ownership assumptions.
- Privacy regressions.
- Data integrity problems.
- Migration risks.
- Incorrect scheduling behaviour.
- Undo inconsistencies.
- Cache isolation.
- Queue isolation.
- Background task ownership.
- Offline compatibility.
- Error recovery.
- Performance regressions.
- UX inconsistencies.
- Accessibility problems.
- Missing tests.
- Documentation inaccuracies.
- Deployment and recovery risks.

Require findings to include concrete evidence and affected files.

Classify findings by severity.

Independently evaluate the findings.

Fix confirmed important problems.

Run the relevant checks again after fixes.

Repeat the review cycle until the release criteria are met or a
genuine external blocker remains.

Do not accept an implementation simply because all subagents agree.

# 27. Definition of done

The project is complete only when:

- The application supports independent private accounts.
- The intended invitation and account lifecycle works.
- Existing learning history has a verified migration path.
- Important scheduling behaviour is preserved.
- Review submission is transactionally consistent.
- Legitimate retries do not duplicate reviews.
- Undo is correctly scoped.
- Queues and caches are correctly isolated.
- Background operations have explicit ownership.
- Relevant media and files are protected.
- Settings have predictable scope.
- Offline behaviour is safe and documented.
- Essential beginner journeys are implemented.
- The interface is coherent and accessible.
- Existing advanced workflows remain supported.
- Important performance regressions are addressed.
- Automated verification is complete to the extent supported
  by the environment.
- Backup and recovery procedures have been prepared and rehearsed
  where possible.
- Critical documentation is current.
- Independent review findings have been addressed.
- Remaining limitations are explicitly documented.
- A production rollout and rollback procedure exists.
- The release candidate is available for my final decision.

Do not describe the application as production-ready if essential
criteria remain unverified.

# 28. Communication with me

I am the product owner.

I want to understand the important engineering decisions without
having to micromanage implementation.

Communicate with me in English, following my existing French
restatement preference where applicable.

Give concise progress reports at meaningful milestones.

Each report should explain:

- What was completed.
- Which user-visible problem it solves.
- What was verified.
- What remains.
- Any consequential decision or risk.

Do not overwhelm me with routine implementation details.

Do not repeatedly ask me to choose between technical alternatives
when you have a well-supported recommendation.

Keep detailed technical evidence in the project documentation.

Clearly distinguish:

- Verified facts.
- Design decisions.
- Assumptions.
- Runtime evidence.
- Remaining risks.

When the entire release candidate is complete, provide a final
report containing:

1. Executive summary.
2. What users can now do.
3. Architecture before and after.
4. Major engineering decisions and their reasons.
5. Migration and data preservation evidence.
6. Account isolation evidence.
7. Review reliability evidence.
8. UX improvements.
9. Performance measurements.
10. Test results.
11. Independent review results.
12. Remaining limitations.
13. Exact rollout procedure.
14. Exact rollback procedure.
15. Your release recommendation.

Make the final recommendation one of:

- READY FOR CONTROLLED PILOT
- READY WITH DOCUMENTED LIMITATIONS
- NOT READY

Support the recommendation with evidence.

# 29. Start now

Begin immediately.

Read the repository instructions.

Establish the baseline.

Create the persistent implementation plan.

Launch the appropriate initial subagents.

Investigate the current system.

Then implement the complete project.

Continue through every milestone without waiting for routine
confirmation from me.

Your goal is a working, tested, maintainable and carefully verified
BiangBiangMian release candidate that my family and friends can use
independently.

Take the time required to do the engineering properly.

---

# Part 2: continuity and handover assignment

# Mandatory persistent progress and cross-agent handover

This project may exceed your usage limits, context window or session
duration. I want another coding agent, especially OpenAI Codex, to be
able to take over at any moment without losing progress or requiring
access to this conversation.

Implement the following mechanism immediately, before starting
substantial implementation work.

## 1. Persistent project memory

Create a directory in the actual development repository:

docs/multi-user-release/

Maintain the following files:

- PROJECT.md — Complete project objectives, requirements, original
  assignment, acceptance criteria and constraints.
- ARCHITECTURE.md — Current architecture, intended architecture,
  important interfaces and ownership boundaries.
- PLAN.md — Complete implementation roadmap with dependencies,
  milestones and individually identifiable tasks.
- PROGRESS.md — Chronological record of completed work and verification.
- DECISIONS.md — Consequential decisions, alternatives considered,
  reasons and trade-offs.
- TESTING.md — Test commands, baseline results, verification evidence,
  known failures and remaining coverage gaps.
- RISKS.md — Outstanding risks, unresolved problems and blockers.
- HANDOVER.md — Everything another agent needs to continue immediately.

Keep these documents agent-independent. Both Claude Code and Codex
must be able to understand and use them.

Preserve the complete original project assignment in PROJECT.md so
that another agent does not need this conversation.

## 2. Continuous checkpointing

Never rely on receiving a warning before reaching a usage limit.

Assume that your session could terminate unexpectedly after ANY tool
call.

Update persistent progress:

- Before beginning each substantial task.
- Immediately after completing each task.
- After receiving and reviewing subagent results.
- After consequential architectural decisions.
- After significant test runs.
- After discovering an important problem.
- Before and after database migration changes.
- Before and after major integration work.
- Before context compaction whenever possible.
- At least every 15 minutes during extended implementation work,
  whenever execution permits.

Do not wait until the end of a milestone to save progress.

Keep checkpoints concise so that maintaining them does not consume
unnecessary context or substantially slow implementation.

## 3. Task tracking

Assign every task a stable identifier.

Use explicit task states:

- TODO
- IN_PROGRESS
- IMPLEMENTED
- VERIFIED
- BLOCKED
- DEFERRED

For each task record:

- Identifier and objective.
- Dependencies.
- Acceptance criteria.
- Current status.
- Assigned agent or responsibility.
- Relevant files.
- Implementation summary.
- Verification performed.
- Remaining work.
- Relevant commit identifiers.

Distinguish implemented work from verified work.

An unfinished task must remain visible even if the agent responsible
for it disappears.

## 4. Subagent continuity

Before starting any subagent, record its assignment, scope, expected
output and file ownership in the persistent task plan.

Require every subagent to maintain a short progress record in:

docs/multi-user-release/tasks/<TASK-ID>.md

Each subagent owns its own task file.

Subagents must update their task files during substantial work and
before returning their final results.

Do not depend exclusively on subagent conversation history.

Record partial implementations, unresolved questions and outstanding
verification.

The orchestrator remains responsible for reviewing and integrating
these results.

Prevent simultaneous agents from overwriting shared progress files.

Respect the repository's existing subagent and Git restrictions.

## 5. Git checkpoints

Follow the repository's Git workflow.

Create small, coherent commits at meaningful implementation
checkpoints.

Keep work recoverable on a dedicated development or integration
branch that does not trigger production deployment.

Push safe development checkpoints regularly where authorized.

Do not wait until the entire project is finished before preserving
work remotely.

Include the persistent project documentation in these checkpoints.

Never commit secrets, real user data, private databases, generated
credentials or unrelated changes.

Never destroy unfinished work to obtain a clean working tree.

If interrupted with uncommitted changes, another agent must be able
to identify their purpose from the task records.

Record the current branch, latest implementation commit, latest
verified commit and any known uncommitted work in HANDOVER.md.

## 6. Mandatory HANDOVER.md structure

Keep HANDOVER.md concise, accurate and immediately actionable.

Use the following structure:

# BBM Engineering Handover

## Project objective
What we are building and the definition of done.

## Original assignment
Location of the complete project requirements.

## Current repository state
Branch, relevant commits, working tree information and environment.

## Current milestone
What we are currently trying to achieve.

## Completed and verified
Work that has actually been verified.

## Implemented but unverified
Code that exists but still needs testing or review.

## Work in progress
Exact unfinished tasks and their relevant files.

## Active subagent assignments
What each agent was doing and where its progress is documented.

## Important architectural decisions
Decisions that the next agent must understand and preserve.

## Current technical problems
Known failures, reproduction steps and investigation results.

## Test status
Exact commands, results, existing failures and remaining checks.

## Next actions
A prioritized, numbered list of concrete next steps.

## Safety and release constraints
Data preservation requirements, production restrictions and
outstanding approval requirements.

## Recovery instructions
How to reconcile the documentation with the actual repository
state after an unexpected interruption.

## 7. Unexpected interruption recovery

At the beginning of every new session, and after context compaction,
read the persistent project state before continuing.

If another agent takes over, it must:

1. Read the applicable repository instructions.
2. Read HANDOVER.md.
3. Read PROJECT.md and PLAN.md.
4. Inspect the actual repository branch, changes and recent commits.
5. Check for unfinished subagent work and running processes.
6. Reconcile documentation with actual code.
7. Verify partially completed changes before relying on them.
8. Resume from the highest-priority unfinished task.

Treat the actual repository state as authoritative when documentation
is stale.

Do not discard partial work simply because its previous agent did
not finish documenting it.

Do not restart the entire architecture investigation unless new
evidence makes that necessary.

## 8. Cross-agent compatibility

The successor may be OpenAI Codex, Claude Code or another capable
coding agent.

Do not rely on:

- Claude-specific conversation history.
- Private reasoning.
- Internal memory.
- Temporary agent identifiers.
- Session-only task lists.
- Unwritten architectural assumptions.
- Access to previous chat messages.

Persist the necessary information in ordinary repository files.

Add a concise continuation instruction to the appropriate shared
project instruction file, following existing repository conventions,
so that a new agent discovers the handover documentation automatically.

Create this additional file:

docs/multi-user-release/RESUME-PROMPT.md

It must contain a complete, ready-to-paste continuation prompt for
another coding agent, including Codex.

Keep it updated throughout the project.

## 9. Approaching a usage limit

If you become aware that a usage limit or session termination is
approaching, immediately prioritize:

1. Saving current implementation progress.
2. Updating all incomplete task statuses.
3. Collecting available subagent results.
4. Updating HANDOVER.md.
5. Recording unresolved failures and exact next steps.
6. Preserving safe Git checkpoints.
7. Updating RESUME-PROMPT.md.

However, continuous checkpointing remains mandatory because a usage
limit may occur without warning.

## 10. Release restrictions

An interruption or change of coding agent must never remove the
original release restrictions.

Do not merge into an automatically deployed production branch.
Do not migrate live user data.
Do not deploy the release candidate without my explicit final
authorization.

The successor inherits these restrictions.

## 11. Success criterion

At any point during this project, I should be able to open the
development repository in Codex and say:

"Continue the BBM multi-user release. Read
docs/multi-user-release/HANDOVER.md and
docs/multi-user-release/RESUME-PROMPT.md first. Take over the project,
use subagents where appropriate, and continue autonomously until
the original definition of done is satisfied."

The successor should then have sufficient information to continue
productively without asking me to reconstruct the previous session.

Implement this continuity mechanism now, then continue with the
complete original engineering assignment.

Do not stop after setting up the documentation.

---

# Part 3: product decision of 2026-12-18 (overrides part 1 for these features)

# Product decision — Remove unused features

I have decided to simplify BiangBiangMian significantly.

I never use the following features and no longer want to maintain them:

- Podcasts
- Audiobooks
- Transcription
- Email-based content processing and imports
- Instagram integration and imports
- Related content acquisition and processing workflows

This explicitly overrides my previous instruction to preserve all
existing advanced functionality for these feature categories.

## 1. Remove these features completely

Investigate their implementation and dependencies, then remove
feature-specific:

- Navigation entries.
- Pages and dialogs.
- Settings.
- Frontend components.
- Backend routes.
- Business logic.
- Background workers and scheduled jobs.
- External integrations.
- Configuration options.
- Dependencies.
- Tests that exclusively cover removed functionality.
- Obsolete documentation.
- Administrative controls.
- Feature-specific infrastructure.

Remove dead code and simplify the surrounding architecture.

I want an actual reduction in application complexity, maintenance
effort and technical debt. Merely hiding these features in the
interface is insufficient.

## 2. Protect core functionality

Preserve functionality shared with the core learning experience,
especially:

- Vocabulary management.
- Flashcards and spaced repetition.
- Pronunciation and text-to-speech.
- Vocabulary audio playback.
- AI-assisted vocabulary generation.
- Example sentences.
- Ordinary vocabulary imports and exports.
- Learning statistics.
- Offline learning.
- Existing useful learning workflows.
- Authentication and account-related email functionality where needed.

Distinguish vocabulary pronunciation audio from podcast and audiobook
functionality.

Trace dependencies carefully before removing shared components.

## 3. Preserve existing learning data

Preserve all vocabulary, cards, review history and learning progress
that may originally have been created through a removed feature.

Do not delete existing learning material merely because its original
source is being discontinued.

Do not destructively delete historical production data.

Prepare a safe migration or archival strategy for obsolete
feature-specific database tables and files.

Document what can eventually be removed and its storage implications.

## 4. Simplify the resulting UX

Use this opportunity to reconsider the information architecture.

Remove unnecessary navigation complexity and reorganize the application
around its actual purpose:

Learning languages and vocabulary effectively.

The removal of these features should make the application easier
to understand, faster to navigate and easier to maintain.

## 5. Identify further candidates for removal

While investigating the application, identify other independent,
peripheral features that appear to add substantial complexity to the
core learning product.

Prepare a concise list containing:

- Feature.
- Purpose.
- Architectural complexity.
- Maintenance burden.
- Dependencies.
- Expected benefit of removal.
- Your recommendation.

Do not remove additional unrelated features without my approval.

## 6. Integrate this decision into the ongoing project

Update PROJECT.md, PLAN.md, DECISIONS.md, PROGRESS.md and HANDOVER.md
to reflect this product decision.

Prioritize removing these features before investing substantial effort
in adapting them for multi-user support, redesigning their interfaces
or improving their infrastructure.

There is no reason to spend engineering resources making discontinued
features production-ready.

Delegate the investigation and removal to appropriate subagents.

Verify that the remaining application works correctly and that no
broken references, orphaned jobs or unnecessary dependencies remain.

Continue autonomously with the original engineering assignment after
this change.

---

# Part 4: product decision of 2026-12-18, mobile first (extends part 1, sections 17, 18 and 27)

# Product decision — Mobile-first design

I expect most of my family and friends to use BiangBiangMian
primarily on their smartphones.

Therefore, the smartphone experience is the primary design target
for this release.

This applies to the entire application, including navigation,
onboarding, learning, vocabulary management and settings.

## 1. Mobile-first development

Design every important user journey for smartphones first.

Then adapt it intelligently to tablets and desktop computers.

Do not simply shrink a desktop interface to fit a smaller screen.

The application should feel like a carefully designed mobile
application when used on a smartphone.

Preserve a powerful and comfortable desktop experience for me,
including keyboard shortcuts and efficient advanced workflows.

## 2. One-handed usability

Assume that users frequently study:

- On public transport.
- While walking or standing.
- During short breaks.
- While holding their phone with one hand.
- In interrupted sessions of a few minutes.

Design accordingly:

- Place frequent actions within comfortable thumb reach.
- Use sufficiently large touch targets.
- Provide adequate spacing between interactive elements.
- Minimize unnecessary reaching towards the top of the screen.
- Avoid interactions that depend on hovering.
- Avoid gestures that conflict with browser or operating system
  navigation.
- Prevent accidental destructive actions.

## 3. Mobile navigation

Develop a coherent smartphone navigation system.

Evaluate whether persistent bottom navigation is appropriate
for the most important destinations.

Keep the primary navigation small and immediately understandable.

Prioritize:

- Learning.
- Vocabulary and decks.
- Adding learning material.
- Progress.
- Account and settings.

Avoid excessive nested menus, crowded toolbars and unnecessary
navigation levels.

Choose the final structure based on actual user journeys.

## 4. Optimize the review experience

The review screen is the most important screen in the application.

It should be exceptionally comfortable on a smartphone.

Prioritize:

- Large, readable vocabulary.
- Excellent typography for Chinese characters.
- Easy access to pronunciation audio.
- Comfortable answer revelation.
- Large, clearly differentiated rating buttons.
- Stable button positions throughout the session.
- Minimal visual distractions.
- Immediate interaction feedback.
- Fast transitions between cards.
- Protection against accidental double taps.
- Easily accessible Undo.
- Clear progress information.

Users should be able to complete ordinary reviews with one thumb.

Avoid requiring scrolling for ordinary short cards whenever possible.

Handle longer content gracefully without hiding essential actions.

Do not obscure learning content with persistent controls.

## 5. Mobile vocabulary entry

Make adding new vocabulary comfortable on a phone.

Minimize typing, unnecessary form fields and configuration steps.

Consider:

- Intelligent defaults.
- Appropriate mobile keyboard behaviour.
- Convenient pasting.
- Existing clipboard workflows.
- Fast access to frequently used decks.
- AI-assisted vocabulary generation.
- Clear previews before saving.
- Efficient correction of generated content.

Ensure that the virtual keyboard never makes essential actions
inaccessible.

## 6. Smartphone-specific technical requirements

Account for:

- iPhone safe areas.
- Android system navigation areas.
- Dynamic browser toolbars.
- Changing viewport heights.
- Virtual keyboards.
- Portrait and landscape orientation.
- Different screen sizes.
- Browser text scaling.
- System dark mode where supported.
- Slow or unstable mobile connections.
- Backgrounding and returning to the application.
- Screen locking and unlocking.
- Interrupted network requests.
- Existing PWA and native wrapper behaviour where applicable.

Ensure that the application resumes gracefully after interruptions.

Preserve unsaved input and learning progress wherever practical.

## 7. Performance

Optimize for ordinary smartphones, including older and less
powerful devices.

Prioritize:

- Fast initial loading.
- Immediate response to touch.
- Fast card transitions.
- Efficient resource loading.
- Low unnecessary network usage.
- Smooth scrolling.
- Minimal layout shifts.
- Reasonable memory and battery consumption.

Avoid expensive decorative animations.

Use subtle transitions only where they improve comprehension
or interaction feedback.

## 8. Mobile visual verification

Inspect and verify the actual rendered application at representative
mobile viewport widths, including:

- 320 px
- 360 px
- 375 px
- 390 px
- 430 px

Also verify tablet and desktop layouts.

Check every important journey, including:

- Invitation acceptance.
- Registration and login.
- First-time onboarding.
- Empty account.
- Creating a deck.
- Adding vocabulary.
- Reviewing cards.
- Revealing answers.
- Rating cards.
- Undo.
- Statistics.
- Settings.
- Account management.
- Error recovery.

Test with realistic learning content, including long translations,
Chinese characters and large decks.

Verify that there is no unintended horizontal scrolling, clipping,
overlapping content or inaccessible controls.

Where possible, test both mobile Safari and Android Chrome using
permitted environments.

Clearly distinguish simulated viewport verification from real-device
testing.

Respect all existing browser and testing restrictions.

## 9. Dedicated mobile UX subagent

Assign a dedicated subagent responsibility for mobile UX.

Its responsibilities include:

- Auditing the existing smartphone experience.
- Identifying desktop assumptions.
- Designing mobile interaction patterns.
- Reviewing touch ergonomics.
- Checking navigation consistency.
- Identifying accessibility issues.
- Reviewing the final integrated mobile experience.

Use an independent reviewer for the final mobile UX assessment.

## 10. Definition of done

The smartphone experience is a primary release criterion.

A complete desktop implementation with an uncomfortable smartphone
experience is insufficient.

The application should feel intentionally designed for everyday
smartphone use.

A family member should be able to open BBM, complete a useful
two-minute learning session and put their phone away without
encountering unnecessary friction.

Update the persistent project requirements, implementation plan,
acceptance criteria and handover documentation accordingly.

Continue autonomously with the existing engineering assignment.
