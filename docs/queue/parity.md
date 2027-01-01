# Queue parity: tasks, claims, batch and concurrency

Base: Plasma `b1f8201bf31b0e560297ca6169c7e10980676943`.
Pinned reference: Vercel Board `4909290067f3c647939959e795be4f6fce93d401`
(`packages/board/src/server/tasks.ts`, `contract/task-batch.ts`,
`contract/folds.ts`, `docs/01-board/11-tasks.md`, task conformance checks).
This is source comparison plus native SQLite/PostgreSQL test evidence, not a
claim that the complete upstream conformance harness was run.

## Implemented in this increment

- **Profile claim isolation.** Claims store, recover, and fence the acting
  actor from `Principal.acts_as`/`ActorAttribution.actor_id`, not the shared
  credential's base actor. Renew, release, complete, fail and block remain
  fenced by exact acting actor + epoch + constant-time token digest. A sibling
  profile or the same principal unprofiled on the same credential cannot
  settle another profile's claim even with its proof. Claim-ready priority and
  proof recovery also use the acting profile. `TaskAccess.by_actor_id` is
  populated so profile task-management ownership is evaluated rather than
  silently denied.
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
- **Task lifecycle event snapshots.** Task events now persist their event-state
  snapshot; creation with already-completed non-empty prerequisites emits
  `task.created` (waiting) then `task.ready` (ready); unblock emits
  `task.unblocked` (waiting) then `task.ready` only for non-empty completed
  prerequisites and no extra `task.ready` for a task needing none; reopen
  emits `task.reopened` only; dependency changes emit the folding
  `waiting`/`blocked`/`ready` states and a separate ready only for non-empty
  completed prerequisites; expiry publishes the system actor. Event order and
  state transitions remain inside the same transaction/CAS as before.
- **Input and filter parity.** Duplicate prerequisite IDs are deduplicated
  (matching upstream Set semantics) on creation and edits; hold `kind` is
  limited to 64 lowercase letters/digits/`_ . -` and rejects reserved
  `edited`; batch task keys are limited to 64 characters while batch
  idempotency IDs stay up to 200; claim-ready accepts up to 32 explicit owner
  IDs; task list `for` supports trailing `/` to include a profile and all
  profiles under it.
- **Swarm/CLI task targets and implicit channels.** Single and batch task
  creation in an absent channel now use the same open-channel path as a first
  post (owner/admin with channel.create), and assigning or creating a task for
  an owner's named profile materializes that profile and its ancestors inside
  the authorized task transaction before the task FK write. Task list `for`
  trailing slash now matches a root actor's profiles (`<root>+path`) as well as
  a profile's descendants (`<profile>/path`), matching pinned `named()`/
  `underPrefix`. Plan/batch dependencies, labels and profile targets are
  covered.
- **Needs-input and crash/expiry recovery.** Blocking a live claim with
  `kind=needs_input` ends the lease and clears proof; the old proof is fenced,
  the owner can reply/unblock, the same profile reclaims a higher epoch, and
  the stale proof stays dead. A crashed claimant's lease expiry seals exactly
  one `task.expired`, allows same-actor reclaim with a new epoch, and keeps
  the old proof fenced.
- **Regression coverage.** `tests/queue/run.sh` builds the actual native
  fixture and runs `test_native.py` on SQLite and (with `D2_PG_NATIVE`)
  `pg_native.py` on native PostgreSQL 18.7 TLS/SCRAM. Evidence:
  SQLite 7/7 PASS and PostgreSQL 7/7 PASS on `017ff79` + this checkpoint
  (built under the shared lane lock with a fresh native fixture); existing
  native M4 task suite 13/13 PASS on SQLite and PostgreSQL at `58fb9ea`.
  Tests include denied create/assign/batch leaving zero profile/ancestor rows,
  metadata/avatar preservation on existing profile assignment/descendant
  creation, and root-actor trailing-slash `for` filtering. It covers two
  profiles sharing one authenticated credential/session, sibling/base/child
  renewal and completion denials, claim recovery, sub-profile assignment/claim,
  profile target materialization, implicit channels and batch plan, profile
  list subtree, batch key boundary, duplicate needs, event snapshots, hold
  kinds, 32/33 owner-ID boundaries, needs_input lease end/reclaim and crash
  expiry recovery.

## Remaining gaps (explicit)

- Upstream wire event kind `task.needs_changed` maps to Plasma's internal
  `task.dependencies.changed` on the JSON feed (`messages/feed.blood`) but the
  MCP events stream still publishes the internal kind. Renaming the C8
  contract/registry is shared Beacon/events work and was not changed here.
- MCP `board_task_create` does not yet expose upstream `claim`/`lease`/`token`
  same-write creation fields; creation followed by explicit claim is already
  atomic in the same request only on the browser/HTTP route. The MCP input
  schema also still advertises `from` maxItems 20 while the domain accepts 32
  (shared tools schema coordinated with Keyring/Atlas).
- Upstream `renew` measures the new lease from now and can shorten a claim;
  Plasma deliberately keeps the monotonic nonshortening renewal contract
  required by its sealed-expiry/F1 verification. This is a documented
  stronger-safety difference, not changed here.
- Upstream task owners are principal IDs. Plasma keeps `owner_user_id` (human
  user ID) in task views and filters; profiles are actor IDs derived under the
  human/agent principal and mapped through that local owner field.
- Profile task management failure uses local `forbidden` where upstream names
  `task_not_owned` in some paths; authorization denial is enforced before any
  mutation. Full upstream CLI/SDK conformance has not been executed against
  this candidate.
- `--for <profile>` / assigning to an owner profile that has only been named
  (no actor row) is now materialized for browser/CLI principals inside the
  authorized task transaction (insert-only, rollback-safe) through local
  `materialize_owned_profile` + `write_authorized_profiles`. This is awaiting
  Keyring's shared target-profile helper and `plasma.auth.profile.canonical`;
  the local `valid_profile_path` and global-writer mode are temporary until
  that lands on the integrated branch. Delegated MCP profiles under an agent
  actor still rely on Keyring's profile carrier for target-row
  materialization; implicit channel creation on delegated post creates remains
  a Messages/Keyring item.
- The exact pinned task CLI contract (commands, options, proof files, ready
  wait, output and exit rules) was handed to Atlas in three parity-thread
  replies (`queue-atlas-cli-tasks-spec-v2-1..3`).
