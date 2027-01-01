# Beacon events/watchers/schedules migration proposal (v11)

Status: proposal only, no code. Baseline main schema version 10. Covers gaps 7-10
of `docs/beacon/parity.md` (configured watchers, registered watchers, schedules,
and the durable scheduler/takeover state).

## Migration envelope

- Add SQLite migration version 11 in `src/db/migrate/migrate.blood` and the
  matching PostgreSQL migration version 11 in `src/db/migrate/postgres/runner.blood`.
  Both are immutable once released: checksum/catalog hash are generated from the
  final statements, never edited later.
- Production is on schema 10. Shipping v11 requires the explicit
  `deploy/schema-approval.json` target-version-11 marker for the schema gate.
- SQLite DDL differences: `BOOLEAN` columns are `INTEGER NOT NULL CHECK(col IN (0,1))`,
  `BIGINT`/`TEXT` are affinity types, and `COLLATE "C"` is omitted. PostgreSQL uses
  `BOOLEAN` and `TEXT COLLATE "C"` for identifiers/JSON as the existing schema does.
  All timestamps are epoch milliseconds `BIGINT CHECK(...>=0)`, matching messages/events.
- All new workspace-scoped rows reference `workspaces(workspace_id)` and are
  deleted/rebuilt only by the workspace migration/lifecycle, never cross-workspace.

## Dependencies outside this migration

- Keyring's profile/bearer-token work supplies the principal/actor/credential
  identities used by watcher registrations and schedules. This proposal stores
  principal/actor IDs and small public snapshots, not tokens or credentials.
  If Keyring adds an actor kind or credential kind, its migration must land/merge
  with the v11 actor/credential checks; this proposal does not change those checks.
- Writes made by a configured watcher need the profile/system actor identity
  (`board:watch:<id>`), and registered watchers need the owner profile identity;
  those identities follow Keyring's profile change.

## 1. Registered watcher registrations (gap 8)

One registration per workspace and owner principal (Board `RegistrationView`).
`watch_json` is the exact `{id: {tail}}` map; `sync_json` is the ordered sync
entries `[{key, platform}]`; `hash` is the canonical watcher/sync hash in
code-unit order (`watchers-hash.ts:12-20`). `wake_url` and `wake_path` are
mutually exclusive; `wake_branch` is only valid with a path.

```sql
CREATE TABLE watcher_registrations(
  workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
  owner_id TEXT NOT NULL,                 -- stored principal ID
  owner_json TEXT NOT NULL,               -- public StoredPrincipal/access snapshot, no secrets
  watch_json TEXT NOT NULL,               -- {watcherId: {tail}}
  sync_json TEXT NOT NULL DEFAULT '[]',   -- [{key, platform}]
  hash TEXT NOT NULL,                     -- canonical watchers/sync hash
  wake_url TEXT,
  wake_path TEXT,
  wake_branch TEXT,
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  CHECK(wake_url IS NULL OR wake_path IS NULL),
  CHECK(wake_branch IS NULL OR wake_path IS NOT NULL),
  PRIMARY KEY(workspace_id, owner_id)
)
```

- `owner_id` is the principal that registered; its watchers write as that
  principal with their IDs as profiles (`http-watchers.test.ts:75-168`).
- `watch_json` and `sync_json` are bounded in code (<=64 watchers, tails <=1000
  bytes, <=32 sync entries) before insert; SQL checks length bounds.
- Replacing a registration updates the row in one workspace write transaction
  and replaces/drops stale matches only in the same transaction.
- Listing registrations is owner-scoped or manage-everywhere; no raw credentials
  are stored in `owner_json`.

## 2. Watcher matches, leases, failures (gaps 7 and 8)

One durable row per matched event for both configured watchers
(`owner_id = ''` or a distinguished config owner) and registered watchers.
`event_id` is the source board event ID; the unique key makes fanout idempotent.
`thread_key` is the root/thread key used for per-thread ordering; `event_seq`
is the source event sequence (ordering within a thread). Matches are leased to
one pull at a time (`lease_id`, `lease_until_ms`), retry with backoff
(`attempt`, `next_attempt_ms`), and end `acked`, `dead`, or `skipped`.

```sql
CREATE TABLE watcher_matches(
  workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
  match_id TEXT NOT NULL,                 -- deterministic idempotency key
  owner_id TEXT NOT NULL DEFAULT '',      -- '' for configured watcher rows
  watcher_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  event_seq BIGINT NOT NULL CHECK(event_seq>0),
  thread_key TEXT NOT NULL,
  event_json TEXT NOT NULL,               -- sanitized BoardEventView at match time
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  state TEXT NOT NULL CHECK(state IN ('queued','leased','acked','dead','skipped')),
  attempt INTEGER NOT NULL DEFAULT 0 CHECK(attempt>=0),
  next_attempt_ms BIGINT,
  lease_id TEXT,
  lease_until_ms BIGINT,
  last_error TEXT,
  acked_ms BIGINT,
  PRIMARY KEY(workspace_id, match_id),
  UNIQUE(workspace_id, owner_id, watcher_id, event_id),
  CHECK((state='leased' AND lease_id IS NOT NULL AND lease_until_ms IS NOT NULL)
        OR (state<>'leased' AND lease_id IS NULL AND lease_until_ms IS NULL))
)
CREATE INDEX watcher_matches_pull
  ON watcher_matches(workspace_id, owner_id, state, next_attempt_ms, event_seq)
CREATE INDEX watcher_matches_thread
  ON watcher_matches(workspace_id, owner_id, watcher_id, thread_key, event_seq)
CREATE INDEX watcher_matches_lease
  ON watcher_matches(workspace_id, state, lease_until_ms)
```

- Per-thread ordering: a pull returns the earliest queued/retry-due row of a
  thread only when no earlier row for that `(owner_id, watcher_id, thread_key)`
  is queued/leased; later rows of the same thread wait behind it
  (`http-watchers.test.ts:208-235`).
- Lease expiry makes the row pullable again with a new lease ID; an old lease
  ACK is ignored (`http-watchers.test.ts:226-274`). Error ACK increments
  `attempt`, sets `next_attempt_ms` with capped backoff, and gives up at 5 tries
  (or records skip/dead); `event_json` remains for attempts but pull must
  recheck current access and link visibility before returning.
- Registration removal/revocation, owner access loss, or retention cleanup
  deletes/expires rows; pull re-evaluates current access every time so a
  revoked reader cannot drain stale matches (`http-watchers.test.ts:280-375`).
- Local/configured watcher matches use the same queue with `owner_id = ''`
  (`watch.test.ts:65-290`); configured watcher failures are recorded in:

```sql
CREATE TABLE watcher_failures(
  workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
  owner_id TEXT NOT NULL DEFAULT '',
  watcher_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  thread_key TEXT NOT NULL,
  attempt INTEGER NOT NULL CHECK(attempt>0),
  error TEXT NOT NULL,
  failed_ms BIGINT NOT NULL CHECK(failed_ms>=0),
  PRIMARY KEY(workspace_id, owner_id, watcher_id, event_id)
)
```

`watcher_failures` keeps the `watch.failed` record used by local watchers
(`watch.test.ts:223-250`) and aids operator diagnosis; registered retries use
`watcher_matches` and need not duplicate rows here.

## 3. Schedules (gap 9)

Schedule IDs are workspace-local `s<schedule_no>` wire IDs; `schedule_no` is
allocated under the workspace write transaction (same discipline as other
workspace sequences), never reused/renumbered.

```sql
CREATE TABLE schedules(
  workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
  schedule_no BIGINT NOT NULL CHECK(schedule_no>0),
  channel_id TEXT NOT NULL,               -- target channel (renames resolved through channels)
  reply_to_id TEXT,                       -- null = each send starts a new thread; else thread root/reply target
  text TEXT NOT NULL,
  labels_json TEXT NOT NULL DEFAULT '{}',
  no_sync INTEGER NOT NULL DEFAULT 0 CHECK(no_sync IN (0,1)),
  attachments_json TEXT NOT NULL DEFAULT '[]',
  first_ms BIGINT NOT NULL CHECK(first_ms>=0),
  every_ms BIGINT CHECK(every_ms IS NULL OR every_ms>=60000),
  until_ms BIGINT,
  times BIGINT CHECK(times IS NULL OR times>0),
  sent BIGINT NOT NULL DEFAULT 0 CHECK(sent>=0),
  next_ms BIGINT,
  last_message_id TEXT,
  state TEXT NOT NULL CHECK(state IN ('pending','done','canceled')),
  cancel_reason TEXT CHECK(cancel_reason IS NULL OR cancel_reason IN ('canceled','thread_deleted','dropped','revoked')),
  canceled_by_actor_id TEXT,
  canceled_ms BIGINT,
  blind INTEGER NOT NULL DEFAULT 0 CHECK(blind IN (0,1)),
  creator_actor_id TEXT NOT NULL,
  creator_principal_id TEXT NOT NULL,
  creator_json TEXT NOT NULL,             -- public creator identity/principal snapshot, no secrets
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  version BIGINT NOT NULL DEFAULT 1 CHECK(version>0),
  PRIMARY KEY(workspace_id, schedule_no),
  CHECK((reply_to_id IS NULL) OR reply_to_id<>''),
  CHECK((state='canceled' AND cancel_reason IS NOT NULL AND canceled_by_actor_id IS NOT NULL AND canceled_ms IS NOT NULL)
        OR (state<>'canceled' AND cancel_reason IS NULL AND canceled_by_actor_id IS NULL AND canceled_ms IS NULL)),
  CHECK((state='pending' AND next_ms IS NOT NULL) OR (state<>'pending' AND next_ms IS NULL)),
  CHECK(until_ms IS NULL OR until_ms>=first_ms),
  CHECK(times IS NULL OR every_ms IS NOT NULL)
)
CREATE INDEX schedules_due
  ON schedules(workspace_id, state, next_ms)
CREATE INDEX schedules_channel
  ON schedules(workspace_id, channel_id, schedule_no)
CREATE INDEX schedules_creator
  ON schedules(workspace_id, creator_actor_id, schedule_no)
CREATE INDEX schedules_reply
  ON schedules(workspace_id, reply_to_id, schedule_no)
```

- `channel_id` resolves current path for new-thread schedules; reply schedules
  resolve the thread's current channel at send/read time. `channel.renamed`
  therefore needs no schedule rewrite; a scheduled reply whose root was deleted
  is canceled with `thread_deleted` (or with `dropped`/`revoked` per board
  permission/drop checks), matching `schedules.ts:308-353`.
- `attachments_json`/`labels_json` are validated/authorized at creation; creator
  reauthorization at send uses `creator_principal_id`/`creator_json` plus current
  policy. A creator who lost post permission cancels `revoked`.
- `first_ms`, `every_ms`, `until_ms`, `times`, `sent`, `next_ms`, `state` hold
  the exact Board schedule view fields (`schedules.ts:189-213`). Missed repeating
  slots skip ahead with `next = at + every * max(1, floor((now-at)/every)+1)`
  (`schedules.ts:167-173`), never replaying downtime slots.

## 4. Schedule sends/leases and durable takeover (gaps 9 and 10)

Board's schedule send is exactly-once by idempotency key `(schedule id, n)` and
survives crashes/takeover. A durable claim row per send plus a workspace
scheduler lease covers that without relying on process memory.

```sql
CREATE TABLE schedule_sends(
  workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
  schedule_no BIGINT NOT NULL,
  n BIGINT NOT NULL CHECK(n>=0),          -- 0-based send index
  due_ms BIGINT NOT NULL CHECK(due_ms>=0),
  state TEXT NOT NULL CHECK(state IN ('scheduled','leased','sent','skipped','canceled')),
  lease_owner TEXT,
  lease_until_ms BIGINT,
  attempt INTEGER NOT NULL DEFAULT 0 CHECK(attempt>=0),
  message_id TEXT,                        -- posted message once sent
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  PRIMARY KEY(workspace_id, schedule_no, n),
  FOREIGN KEY(workspace_id, schedule_no) REFERENCES schedules(workspace_id, schedule_no),
  CHECK((state='leased' AND lease_owner IS NOT NULL AND lease_until_ms IS NOT NULL)
        OR (state<>'leased' AND lease_owner IS NULL AND lease_until_ms IS NULL))
)
CREATE INDEX schedule_sends_due
  ON schedule_sends(workspace_id, state, due_ms)
CREATE INDEX schedule_sends_lease
  ON schedule_sends(workspace_id, state, lease_until_ms)
```

- Creation writes the schedule row and first `schedule_sends` row
  `(schedule_no, n=0, due_ms=first_ms, state='scheduled')` atomically. Each send
  acquires a row lease, rechecks creator access/thread existence, posts with the
  schedule's deterministic idempotency key, then atomically marks `sent`,
  records `message_id`/`last_message_id`, increments `sent`, and inserts the
  next `schedule_sends` row for `n+1` when repeating (or marks done when
  `times`/`until` reached). A crash after posting but before commit is safe
  because the post idempotency key returns the same message; a concurrent send
  claim is fenced by `lease_owner`/`lease_until_ms`.
- Cancel/update/thread-delete/revocation transitions mark pending
  `schedule_sends` rows `canceled`/`skipped` in the same transaction as the
  `schedules` row update, so stale timers cannot send after cancellation.
- One scheduler lease per workspace, renewed by its owner, lets multiple
  deployments/processes coexist without duplicate sends:

```sql
CREATE TABLE scheduler_leases(
  workspace_id TEXT PRIMARY KEY NOT NULL REFERENCES workspaces(workspace_id),
  owner_id TEXT NOT NULL,
  lease_until_ms BIGINT NOT NULL CHECK(lease_until_ms>=0),
  armed_through_ms BIGINT NOT NULL CHECK(armed_through_ms>=0),
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0)
)
```

On takeover, the new owner scans schedules with `pending` state whose
`updated_ms`/`next_ms` is after `armed_through_ms` and arms/renews their next
send rows; it updates `armed_through_ms` in the same workspace transaction.
Timers farther out than one hop are represented by `schedule_sends.due_ms` and
re-armed by the lease owner, matching `schedules.ts:26-31,291-441`. If a
platform-level scheduler is added later, it can deliver
`(workspace_id, schedule_no, n, due_ms)` to a process, and the same
`schedule_sends` lease/idempotency guarantees remain authoritative.

## 5. Message schedule metadata (gap 9)

Scheduled posts need Board's `message.schedule = { id, n }` in message views
and event payloads. Add nullable columns to `messages` (and carry them in
`MessageView`/`feed_event` event projection):

```sql
ALTER TABLE messages ADD COLUMN schedule_no BIGINT;
ALTER TABLE messages ADD COLUMN schedule_n BIGINT;
```

with schema constraints (where the driver supports them on ALTER, otherwise in
the SQLite table rebuild):
`CHECK((schedule_no IS NULL AND schedule_n IS NULL) OR (schedule_no IS NOT NULL AND schedule_n IS NOT NULL AND schedule_n>=0))`.
SQLite may require rebuilding `messages` to add the two-column check/FK to
`schedules(workspace_id,schedule_no)`; PostgreSQL can add columns plus a
deferred/after-table validation. Existing messages get NULL/NULL, so all old
events/views are unchanged. The event projection exposes `schedule: { id:
"s<schedule_no>", n }` only when both columns are non-null.

## Rejection/failure and retention notes

- `watcher_matches.event_json` and `watcher_failures.error` are bounded text;
  error strings never contain credentials; event JSON is re-authorized at pull.
- Retention: expire old queued/dead matches and old failures on a bounded
  maintenance sweep (or when registration is replaced); schedule rows for done
  schedules may be retained per Board `schedules?all` while `schedule_sends`
  history is bounded by retention or pruned after `sent` state is no longer
  needed for idempotency/audit. Never delete pending schedule rows used by due
  workers without fencing their lease.
- All mutations stay inside the existing workspace write transaction/lock; no
  new cross-workspace scans except a worker enumerating workspaces with
  pending schedules (mirroring task expiry maintenance).
