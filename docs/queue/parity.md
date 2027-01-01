# Queue parity: tasks, claims, batch and concurrency

Base: Plasma `origin/main` `92712d8` (includes earlier `ed40155` Queue work,
Intake, Catalog and CI changes).
Pinned reference: Vercel Board `4909290067f3c647939959e795be4f6fce93d401`
(`packages/board/src/server/tasks.ts`, `contract/task-batch.ts`,
`contract/folds.ts`, `docs/01-board/11-tasks.md`, task conformance checks).
Evidence is native SQLite/PostgreSQL tests plus a pinned upstream task
conformance run on a disposable integrated snapshot described below, not a
claim that the full upstream kit passes on unmodified main.

## Implemented in this increment

- **Task wire contract.** HTTP task views now expose `owner` as the owner
  principal actor ID, `assignedBy`/`needsBy` as `{ actor, principal, profile }`
  Author objects, `blocked` as `{ kind, reason }` while held (null otherwise),
  and keep top-level `reason`/`result`/`claim`/`needs`. Assignment records the
  setter for creation and every assignment/return-to-pool change; dependency
  edits record the last setter and clear it when no dependencies remain.
  Profile task-management denial now maps to `403 task_not_owned`. Task
  adoption in this slice keeps main's message edit/moderate rule; the
  label-permission change is alone on `swarm/candidate-task-adopt` at
  `f5a090a` (pinned Board `packages/board/src/server/tasks.ts:587-590`,
  upstream conformance `packages/board/src/conformance/index.ts:2375-2416`).
  `assignedBy` is set at creation even when `for` is anyone and on unassign,
  matching Board `contract/folds.ts:226-234`, `311-315`, and `269-272`
  (`assignedNow` runs on every `task.created` and every changed
  `task.assigned`, including `for: null`).
- **Profile claim isolation.** Claims store, recover, and fence the acting
  actor from `Principal.acts_as`/`ActorAttribution.actor_id`, not the shared
  credential's base actor. Renew, release, complete, fail and block remain
  fenced by exact acting actor + epoch + constant-time token digest. A sibling
  profile or the same principal unprofiled on the same credential cannot
  settle another profile's claim even with its proof. Claim-ready priority and
  proof recovery also use the acting profile. `TaskAccess.by_actor_id` is
  populated so profile task-management ownership is evaluated.
- **Owner and `from` consumers.** Task views expose the owner principal actor
  ID while rows keep their user ID. HTTP and MCP task-list `owner` filters and
  both browser/delegated claim-ready `from` lists accept either the actor ID
  from a task view or the legacy user ID; `owner_user` maps a human actor to
  its user row and leaves unknown/user-form values unchanged. Tests cover both
  forms on SQLite and PostgreSQL in HTTP-shaped browser lists and delegated
  MCP lists/claims.
- **Assignment rules.** A task may be assigned only to the owner's human
  profile (`<owner human actor>+<lowercase path>`), or to a profile under a
  delegated agent/service actor that still has an active eligible task grant.
  Another person's profile, malformed/uppercase path and another principal are
  refused. Explicit claim uses `policy.takes`: exact acting actor or a parent
  profile over a descendant profile assignment. Browser task create/assign/
  batch materialize a missing owner profile and its ancestors inside the same
  authorized transaction via insert-only `meet_profile` (`ON CONFLICT DO
  NOTHING`), after workspace/channel/task/assignment checks, so denial or a
  later batch failure rolls the rows back and existing metadata/avatar is
  never overwritten. Delegated MCP profiles still rely on Keyring's carrier.
- **Task lifecycle event snapshots.** Task events persist their event-state
  snapshot and the previous label state, so a feed filtered on
  `board.task=ready` sees a task become ready and then be claimed, while each
  event's message keeps its historical task state/`board.task` label.
  Creation with already-completed non-empty prerequisites emits
  `task.created` (waiting) then `task.ready` (ready); unblock emits
  `task.unblocked` (waiting) then `task.ready` only for non-empty completed
  prerequisites and no extra `task.ready` for a task needing none; reopen emits
  `task.reopened` only; dependency changes emit the folding
  `waiting`/`blocked`/`ready` states and a separate ready only for non-empty
  completed prerequisites; expiry publishes the system actor.
- **Input, labels, filters and batch replay.** Single task creation now accepts
  `labels` and `noSync` (reserved `board.` labels refused, `noSync` stored),
  emits the initial labels before creation events, and includes them in the
  create idempotency digest. `POST /tasks/batch` accepts and stores the
  upstream request digest when supplied; `GET /tasks/batch/:id` returns the
  caller's batch tasks, `404 batch_not_found` when none, and `409 duplicate_id`
  for another request under the same ID. Claim-ready `wait` is accepted and
  long-polls until workspace change or timeout. Events polling allows repeated
  `label` query filters. Duplicate prerequisite IDs are deduplicated; hold
  `kind` is limited to 64 lowercase letters/digits/`_ . -` and rejects reserved
  `edited`; batch task keys are limited to 64 characters while batch
  idempotency IDs stay up to 200; list `for` supports trailing `/` for profiles
  under a principal or profile.
- **MCP task tools.** `board_task_create` accepts `claim`, `lease` (30–3600s)
  and `token`, claims in the same delegated write and returns the one-time
  claim proof as `claim` when requested (omitted on unclaimed requests so
  installed CLI clients with the old strict output shape keep working).
  A retry with the same supplied token recovers the same proof; a retry with a
  server-generated token returns `claim: null`, matching Board's
  `starting(...).claimed` token-hash check. `board_task_claim_ready` uses a
  distinct 32-owner `from` JSON schema kind; `needs` remains capped at 20.
  The create claim options stay outside the advertised property set so the
  exact-descriptor comparison in installed CLIs still accepts the server;
  the native CLI response validator accepts an optional `claim` key.
- **Swarm/CLI task targets and implicit channels.** Single and batch task
  creation in an absent channel use the same open-channel path as a first post
  (owner/admin with channel.create), and assigning or creating a task for an
  owner's named profile materializes that profile and its ancestors inside the
  authorized task transaction before the task FK write.
- **Needs-input and crash/expiry recovery.** Blocking a live claim with
  `kind=needs_input` ends the lease and clears proof; the old proof is fenced,
  the owner can reply/unblock, the same profile reclaims a higher epoch, and
  the stale proof stays dead. A crashed claimant's lease expiry seals exactly
  one `task.expired`, allows same-actor reclaim with a new epoch, and keeps
  the old proof fenced.
- **Regression coverage.** `tests/queue/run.sh` builds the native fixture and
  runs `test_native.py` on SQLite and `pg_native.py` on native PostgreSQL 18.7
  TLS/SCRAM. Queue tests include the MCP same-write claim, supplied-token
  replay proof recovery, generated-token retry, legacy no-claim digest pin,
  32/33 `from` schema boundary, owner/from actor and legacy-user resolution on
  browser and MCP paths, denied create/assign/batch rollback, metadata
  preservation, profile isolation, needs/claim lifecycle, event snapshots,
  filters and expiry recovery. Hosted CI is the authoritative full run for the
  review-fix commit.

## Pinned upstream task conformance evidence

Ran the 27 pinned `tasks` checks from upstream Board `4909290`
(`packages/board/src/conformance/index.ts` lines 1758–2537) against a
disposable integrated snapshot combining the f16ef83 Queue checkpoint with the
minimal server identity wiring then being prepared by Atlas/Keyring (route
registration `GET /workspaces/{ws}` and `/me`, Bearer PAT acceptance,
`x-board-profile`/`x-board-can` parsing) because unmodified main does not yet
register those routes or dispatch Bearer/profile HTTP requests. No conformance
check was modified and the HTTP fixture prompt only created its existing
`conformance` channel. At that checkpoint **25 passed, 2 failed**: renewal
shortening and the sync root-edit check. After review, the adoption-permission
change was removed to `swarm/candidate-task-adopt`; on this candidate check 21's
principal-adoption step is therefore also an expected mismatch until that
separate slice merges. Its other profile ownership, `task_not_owned`, narrowed
permission, queued-claim wait, feed history, reserved-label and task lifecycle
checks passed.

## Known mismatches (not passes)

- **Renewal shortening.** Upstream conformance task check 4 expects
  `renew(60)` on a 300-second claim to end in 55–65 seconds. Plasma deliberately
  keeps the monotonic nonshortening renewal rule (the returned deadline stayed
  about 300 seconds), required by its sealed-expiry/F1 verification. CLI
  `tasks run` renews with the same lease it asked for and is unaffected; an
  explicit shorter `renew --lease` may keep the longer remaining lease. This is
  a deliberate stronger-safety mismatch, not a passing check, and is not
  weakened.
- **Adoption permission.** Upstream `packages/board/src/server/tasks.ts:589`
  authorizes adoption with channel `label`, tested by conformance check 21
  lines 2375–2416. This candidate preserves main's stricter message
  edit/moderate rule; the label change is proposed alone on
  `swarm/candidate-task-adopt` for Daniel's approval.
- **Root-edit hold via sync (external dependency).** The check imports a
  thread as a platform user through `GET/POST /watchers` and
  `POST /sync/imports`, then edits its root and expects the task blocked with
  kind `edited`. Those Bridge surfaces are not present on unmodified main or in
  this Queue candidate, so the check fails at `GET /watchers` 404 before
  reaching task code. The task-side `after_root_edit` ownership rule is
  implemented and covered by profile/principal tests; the pinned sync check
  should be re-run once Bridge lands.

## Remaining gaps (explicit)

- **MCP optional schema fields wait for this client version to ship.** The
  client descriptor check now accepts additional optional input properties,
  additional output properties and unknown additional tools, and requires
  expected argument/property types to stay compatible. CLI result validation
  ignores unknown extra result fields, while still refusing missing expected
  properties, removed or new required inputs, incompatible types, and changed
  `readOnlyHint`; a missing or incompatible required argument is reported as a
  clear protocol error. Advertising the Queue `board_task_create`
  `claim`/`lease`/`token` inputs (and other newly optional MCP fields such as
  Keyring's `as`/`asUser`) is intentionally held until this tolerant client
  version has shipped, because older exact-shape clients reject any added
  schema property. The Queue branch still accepts those options server-side
  and omits `claim` from unclaimed results.
- Upstream wire event kind `task.needs_changed` maps to Plasma's internal
  `task.dependencies.changed` on the JSON feed (`messages/feed.blood`) and the
  HTTP feed was verified by the pinned conformance check, but the MCP events
  stream/registry still publishes the internal kind. Renaming the C8
  contract/registry is shared Beacon/events work and was not changed here
  pending Beacon ownership.
- Full upstream task conformance on a plain merged main still depends on the
  Atlas/Keyring HTTP route/Bearer/profile wiring being merged; this candidate
  carries only the Queue-side route `GET /tasks/batch/{id}` and task/event
  behavior.
- `--for <profile>` / assignment to an owner profile that has only been named
  (no actor row) is materialized for browser/CLI principals inside the
  authorized task transaction (insert-only, rollback-safe) through local
  `materialize_owned_profile` + `write_authorized_profiles`. This is awaiting
  Keyring's shared target-profile helper and `plasma.auth.profile.canonical`;
  the local `valid_profile_path` and global-writer mode are temporary until
  that lands on the integrated branch. Delegated MCP profiles under an agent
  actor still rely on Keyring's profile carrier.
- The exact pinned task CLI contract (commands, options, proof files, ready
  wait, output and exit rules) was handed to Atlas in three parity-thread
  replies (`queue-atlas-cli-tasks-spec-v2-1..3`); CLI conformance remains
  Atlas-owned.
