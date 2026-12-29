# Board persistence contract C4 v0.1.0

Status: kickoff interface; identifiers and public projections come from C2, principal/membership policy from C3, event envelope and cursor encoding from C8, config and lifecycle from C7. This file is the persistence boundary, not a claim that either native driver is implemented. D1, D2, D3, E1, B1–B5, A2/A4 and S3 should review before coding. Changes require affected owners' acknowledgement and a version bump.

## Model / repository surface

Notation is language-neutral, not an asserted Blood syntax. Implement in the native package layout C1 maps. Domain values use C2 types, e.g. opaque string WorkspaceId, ChannelId, MessageId, TaskId, PrincipalId; a task is keyed by its root MessageId. A workspace scopes every domain lookup and foreign key. No repository may take an unscoped channel/message/task/attachment ID. All I/O is bound to the transaction capability.

```
Database.open(config) -> Db | DbError
Db.read<T>(workspace, callback(ReadTx)->T) -> T | DbError
Db.write<T>(workspace, callback(WriteTx)->T) -> T | DbError
Db.createWorkspace<T>(id, callback(WriteTx)->T) -> T | DbError
Db.close(deadline) -> Result

ReadTx: {
  workspace: WorkspaceId
  clock: ClockSample
  membership: MembershipReader
  principals: PrincipalReader
  channels: ChannelReader
  messages: MessageReader
  interactions: InteractionReader
  tasks: TaskReader
  attachments: AttachmentReader
  events: EventReader
  search: SearchReader
  idempotency: IdempotencyReader
}
WriteTx extends ReadTx {
  membership, principals, channels, messages, interactions, tasks,
  attachments, events, search, idempotency: corresponding writers
}
```

All read operations return absence distinctly from database failure. Callback cannot retain transaction/connection/rows iterator after return. Writes are atomic: either callback succeeds and durable COMMIT succeeds, or transaction rolls back. Side-effects (external storage uploads, network, user notification, wakeups) are prohibited inside a retryable callback. Collect results for AFTER commit. Auth policy is evaluated using C3 against the same tx's current membership/session state, not a cached decision. Never let a SQL driver infer permission from a client-supplied tenant id. Missing/forbidden handling in service contracts, with no existence leakage across workspaces. Authenticated principal context is resolved server-side; DB receives it explicitly via domain service.

Each reader exposes get(key) and bounded ordered list(scope, PageRequest) for its entity. Membership lookup(actor); channels lookupPath(normalizedPath); messages listByChannel/listByThread(rootId), exact parent validation, task projection keyed by root, tasks listReady, dependencies(taskId) and dependents(taskId), interactions lookup unique key and listByMessage/listInbox(actor), attachments by message and id. Search takes already-authorized channel scopes plus bounded normalized query; it never exposes unfiltered total/snippets. Events read after an internal integer scan cursor (C8 validates external opaque cursor and auth, reader returns committed head/floor and matching events + scannedThrough). Idempotency lookup(actor, operation, key), never globally keyed.

Each writer exposes insert(new entity), update(expectedVersion or expectedRevision, new values), and delete/tombstone where C2 explicitly permits. Return actual persisted new revision/version; zero changed rows is explicit conflict, not a successful no-op. Uniqueness conflicts are distinct; service handles defined idempotent repeats. For relationship operations, add/remove with explicit unique member/reaction/label/dependency key; affected-row counts decide whether any event should be appended. Task claim/renew/release/complete must additionally compare prior state, claim actor, epoch, current lease token digest and expiration in same transaction. Expose a dedicated tasks.compareAndSetLease(expectedState, expectedEpoch, expectedOwner, expectedTokenDigest, newLeaseState) returning Updated|Conflict, never raw claim token. Dependency graph check and ready-state changes occur inside the same workspace write transaction; validate all parents/deps same workspace, reject self and transitive cycles. C2 defines projection and event names. C4 does not choose HTTP routes or auth scopes.

Entity field ownership remains with C2/C3/C8; schema/migration manifest contains at least the following logical tables. No actual migrations applied by this contract.

| Table / aggregate | Identity/constraint | Required access pattern |
|---|---|---|
| workspaces | workspace_id PK | get, creation |
| stream_heads | workspace_id PK -> workspaces; last_seq >= retention_floor >= 0; last_wall_ms >= 0 | per-workspace mutex + committed sequence + logical clock |
| principals / identities / sessions | C3 issuer+subject, identity/session uniqueness; no email-only linking | principal lookup; revoked/expiry checked, token digest only where needed |
| memberships | (workspace_id,principal_id) PK | actor access, invite/role transitions |
| channels | (workspace_id,channel_id) PK, unique normalized path per workspace | list, path lookup |
| messages | (workspace_id,message_id) PK; scoped channel/root/parent FKs; positive version/revision | channel timeline; root replies; optimistic revision CAS |
| reactions/labels/mentions/inbox | workspace-scoped unique relationships; inbox actor-bound | repeated mutations idempotent; actor inbox |
| tasks | (workspace_id,root_message_id) PK+FK; state constraints from C2; nonnegative claim epoch; lease validity | ready ordered by stable key; exact task CAS |
| task_dependencies | (workspace_id,task_id,depends_on_id) PK; composite FKs; no self edge | directions both indexed for graph walk |
| attachments | (workspace_id,attachment_id) PK, scoped FK to message when attached | private metadata/object key/checksum/size; orphan lifecycle per C5 |
| events | (workspace_id,seq) PK, immutable payload and actor/event type | ordered replay/filter, delete prefix retention |
| idempotency | (workspace_id,actor_id,operation,idempotency_key) PK; request digest + safe replay result | duplicate write recovery on exact digest; reject key reuse with altered payload |
| search_documents + engine FTS index | scoped document identity; same-transaction index update | query authorized visible subset only |
| schema_migrations | ordered stable ID PK, SHA-256 checksum, applied timestamp | startup verify exact prefix of manifest |

Physical primary and foreign keys include workspace in all scoped relationships. Nullable parent/root state per C2. Never rely solely on random IDs to enforce tenancy. Opaque IDs are text, binary collation; no auto-increment IDs in API. Server-generated event seq positive signed 64-bit, serialized as decimal string in JSON (JS exactness), zero reserved for before first event. Times signed 64-bit UTC Unix epoch milliseconds, inclusive epoch; compare lease expiration as `now >= lease_until` => expired. Public encodings per C2/C8. Reject integer overflow and overlong values; do not silently truncate. Lease token digest bound to owner and epoch, no clear tokens stored, logged or put in events/views. Other opaque secret digests per C3 with audited primitive. DB credentials never in schema or fixture.

## Transactions/concurrency

* SQLite: local filesystem (not NFS/network/shared multi-process deployment), every connection enables foreign_keys and sets bounded busy_timeout; open verifies PRAGMA journal_mode=WAL, synchronous=FULL (durability), rejects if unavailable. One writer queue per native process, fair scheduling, read connections isolated; write explicitly BEGIN IMMEDIATE before policy/state reads; read BEGIN DEFERRED snapshot. Reject nested transactions and upgrade from read to write. WAL checkpoint/backup aware (do not copy just .db). D1 demonstrates contention/restart and driver-supported mode, not merely host SQLite.
* PostgreSQL: read tx REPEATABLE READ READ ONLY (stable snapshot). Write tx READ COMMITTED; first statement after BEGIN on existing workspace acquires `SELECT workspace_id FROM stream_heads WHERE workspace_id = $1 FOR UPDATE`; no domain reads before lock. All mutations of workspace memberships, channels, messages/attachments, task graph, idempotency and event log must take same lock, even operations without event. Domain and event writes happen on same physical connection before COMMIT. Same-workspace writers serialize; distinct workspaces concurrent. Transactional workspace creation inserts workspace and initial stream head atomically; uniqueness conflict rolls back. Existing workspace missing stream head is Corrupt, not lazy init. For global session revocation lock C3 identity/session row consistently before workspace lock; ensure no inverse order. Cross-workspace operations forbidden at kickoff; later sorted lock order required. Never use SKIP LOCKED for explicit claims or replay. Set bounded lock, statement and transaction deadlines; cancel and rollback on disconnect.
* Event allocation: E1 uses the held stream_head, increments last_seq in transaction for each event, inserts exact (workspace,seq), updates head. No db sequence/autoincrement, timestamps, or MAX(seq)+1 allocation. No event visible without domain mutation and no mutation with a required event missing; commit wake notification optional hint only. Failed writes leave no head gap. A transaction allocating multiple events reserves contiguous range; rollback rolls all back. Retention uses same workspace lock, deletes prefix and advances floor (cursor exactly floor valid, below expired); last_seq never decreases and remains after all event rows removed. Replay queries use one snapshot for head/floor and rows; if filtering scans over unmatched events, cursor advancement is actual scanned-through last row (or committed head if verified no further rows), never last matching row blindly. C8 authorizes current principal and filter on each poll.
* Clocks: sample DB server wall clock after workspace lock acquisition (Postgres clock_timestamp(), SQLite host wall clock or verified SQLite function). For workspace writes use max(sample,last_wall_ms), persisted monotonically in stream_heads as part of commit. A read uses max(now,last_wall_ms) from snapshot. Process monotonic clock only for local deadlines. Lease now captured at operation under lock; if work may take significant time, re-check time immediately before CAS. Wall-clock reversal cannot resurrect a lease once workspace's committed logical clock reaches expiration; deploy NTP clock discipline, alert severe drift; forward jumps can expire leases, no promises about real elapsed time after big clock step. Test injectable fake time only in tests. One writer in SQLite, multi-process Postgres use DB server time (not individual app host clocks).
* Retry whole side-effect-free transaction only after definite rollback: SQLite BUSY/LOCKED before commit or after confirmed rollback; PostgreSQL 40001 serialization failure and 40P01 deadlock or explicitly classified lock timeout/connection loss before statement accepted. Bounded deadlines and jittered backoff (initial 10 ms, cap 200 ms, at most 5 attempts), fresh authorization/state/clock check each attempt. No retry on constraint/auth/domain conflict, invalid query, cancellation, corrupt/schema mismatch. If connection dies during COMMIT, classify CommitUnknown, surface retry with same idempotency key (if service supports); never assume rollback or auto-retry a mutation. Idempotency row and event in same tx, exact canonical request digest; replay result must not contain secrets and be checked against current authorization. For claim token delivery use service design that avoids plaintext persisted tokens; a lost response means lease recovery/expiry, not a second token or claim.
* Connection pool bounded by runtime C7 config, return only clean sessions; discard if rollback/cleanup uncertain. Backpressure Busy rather than unbounded executor tasks; graceful shutdown stops new transactions, completes/rolls back admitted writes within deadline, closes handles.

## Migration ordering

D3 owns SQL migrations and manifest/runner. Manifest immutable ordered IDs, engine-specific scripts checksums per engine, same logical version. Verify database expected driver/schema version, exact applied prefix+checksums, reject gaps/unknown/newer/divergent history. Use explicit global migration lock before opening normal pool/readiness, SQLite exclusive maintenance mode (one owner, transaction with BEGIN IMMEDIATE/verified schema lock), PostgreSQL dedicated advisory session lock with known fixed namespace/key independent of workspace plus readiness protocol; normal instances must not serve across an incompatible migration (coordinate deployment or shared advisory lock for process lifetime). Every transactional script and its checksum row commit together. Nontransactional steps only with defined durable phase/checkpoint recovery and explicit operator approval, otherwise reject. No automatic fallback, auto-downgrade or startup destructive repair. Retry safe interrupted transactional migration on next boot; release lock on session close. Validate schema constraints/indexes before ready. O2 backup/restore verifies manifest/checksum compatibility.

## Search

Define an explicit supported content query contract with C2; proposed portable baseline: nonempty bounded literal normalized term AND, not raw user-provided SQL/FTS grammar, stable tie-break by (updated_ms,message_id) descending, exact page key; no cross-tenant hit counts/snippets. Normalize once in Board, pass bounded terms as parameters; use deterministic ASCII token representation (UTF-8 normalized term mapped to alphanumeric hex with prefix) if necessary to match SQLite FTS5 vs PostgreSQL simple dictionary exactly; cap tokens and reject unsupported operators rather than silently interpreting. D1 FTS5 and D2 generated/stored tsvector + GIN indexes; filter document rows by allowed workspace/channel in query before ranking/count/limit. Keep index changes in same write tx including edits/tombstone. If native driver lacks verified indexing or FTS, declare blocker and coordinate FFI decision with C1; no production substring scan disguised as indexed search. Test non-ASCII, punctuation/operator injection, bounded query, identical authorized result/order for fixtures.

## Typed failures

`DbError = InvalidConfig | Unavailable | Timeout | Busy | Cancelled | NotFound | Conflict | UniqueViolation | ForeignKeyViolation | ConstraintViolation | InvalidQuery | SchemaMismatch | Corrupt | UnsupportedCapability | CommitUnknown | Internal`. Distinguish database internal diagnostic from sanitized domain response. Map engine errors by structured error code, not English message substring. Don't log full SQL bindings, tokens, payloads, DSNs or customer text. Query only needed columns; bounded result sizes. No automatic engine switch.

## Fixture requirements

See tests/c4/fixtures.json and subsequent engine probe harness. Q2 repeats on actual repository implementation, not just SQL probes: rollback data+events; simultaneous claim has exactly one winner; stale owner fails after expiration/reclaim; graph cycles and cross-tenant FKs reject; same-workspace writer blocks until preceding commits, aborted predecessor consumes no sequence; repeatable-read replay sees committed head consistently; index search authorization before LIMIT/count; restart roundtrip; invalid migration hash and unsupported declared config fail closed. Native Blood test must independently prove driver features against this interface. Probe evidence belongs in docs/c4/.
