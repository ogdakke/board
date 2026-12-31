# E1 — native event transaction boundary

Based on C2, C4, C8 and D1 frozen
`2eccd2e494996b71cb1b1baac309a0d32c1e5a6e`. No schema changes and no
raw runtime SQL outside D1. Integration against A2/A3 is the caller's
responsibility; policy and authentication must run inside the actual
transaction, not a preflight snapshot.

## Integration API

`plasma.events.log.mutate_message(ws, op, id, idem)` runs a single D1
`write` transaction using the `MessageMutation` effect. The production B2
caller may preserve detailed domain failures by using the split API directly:
within ONE D1 write Scope, revalidate and authorize, call
`begin_message(scope,op,id,idem,actor)`, then match `.Replay(result)`
(recheck current result visibility before returning) or `.Proceed(plan)`
(domain/projection mutation, then
`finish_message(scope,plan,changed,event_id)`). Propagate every failure.
Blood 0.0.26 rejects nested failing forwarded blocks; the effect/split
design avoids that limitation. Never carry plans across transactions.

- `id` is server-generated opaque message identity. Event producer
  recognizes the five C8 message keys (native fixture verifies creation); no task/inbox/channel kind is
  registered by this lane. `operation(.Created)` is `post.create`,
  shared with future task root creation. Digest canonical request semantics
  (incl. requested refs/body/options, not generated IDs) using A0's
  SHA-256. Idempotency key is valid Unicode 1–200 characters, no NUL.
- `authorize(scope) -> actorId` verifies live credential, workspace
  membership, exact target channel/object, operation and reference scope,
  and consumes A3 permit, using trusted principal from A2/A5. The wrapper
  independently checks active actor and never takes actor from request.
- `authorize_replay(scope,actorId,storedMessageId)` must reauthorize
  current visibility of the original persisted result, even if the request
  now supplied a fresh server-generated message ID. Never return deleted
  or inaccessible original content. Same actor/namespace/key + same digest
  returns immutable original ID with replayed=true; differing digest fails
  DuplicateId (C2 409 duplicate_id). No second callback mutation or event.
- `change(scope,actorId)` does domain writes, CAS and search/other derived
  projections using that exact D1 Scope, and returns true only for the
  actual transition. It must not call D1 append or insert idempotency
  itself. Message creation verifies post-state actor and initial version;
  edits/deletes verify revision/version growth and immutable thread/actor/
  channel identity. Interaction changes must touch version; only an
  explicitly no-op interaction may return false.
- `new_event_id()` must use A0 trusted `plasma.auth.trust.new_token()`
  (43-character URL-safe cryptographic token). E1 verifies its syntax;
  uniqueness is enforced by D1 SQL. The fixture uses deterministic IDs
  only for repeatable collision injection.
- E1 encodes only C8 minimum facts from the actual stored message row,
  validates server ID syntax, and uses immutable channel ID as
  `policy_ref`. The current channel scope/visibility must be looked up
  during delivery: policy ref is not a grant. No content, request JSON,
  secret or credential in event payload.
- E1 returns `WriteResult { result_ref,replayed,changed }` only after D1
  commits; do not emit wake before success. On unknown commit surface a
  redacted unavailable/uncertain result. Do not retry blindly, even for
  busy; with same key and request digest a *new, fully authorized*
  operation can resolve an uncertain creation without duplicate event.
  E1 does not perform blanket retries; H1 retry only confirmed rollback
  under C4's bounded conditions.

Pure `encode_message` yields validated event and `record` yields
backend-neutral storage record. `EventWriter` is an effect seam for
future D2. E1's actual adapter uses D1 append under its existing linear
Scope. D2 must acquire its own proper locks and pass the same transaction;
no generic auto-increment, fallback, fixture or secondary transaction.

`replay_sqlite(scope,after,limit)` runs in a D1 read Scope. Caller must
check current admission in that same transaction; result is raw ordered internal `EventScan`;
never expose sequence/head/floor/count or unfiltered rows to clients.
D1's explicit `CursorExpired` must produce a resync-required error.
D1 rejects ahead-of-head and malformed raw positions. E2 additionally
filters/current-policy-authorizes each event, obtains both durable auth
epochs consistently, uses A0 sealed cursor, and rechecks prior to delivery.
`retain_sqlite(ws,through)` is trusted retention-worker-only; contiguous
prefix deletion and floor update are atomic. Worker schedule and age/
capacity policy are separate; no implicit skip.

## Reproduce

From repository root, pinned Blood 0.0.26 and native SQLite:

    BLOOD_JOBS=1 sh tests/e1/run.sh

Real E1/D1 source copied into an isolated fixture project, pinned SQL and
SQLite package lock. The Python harness drives compiled native subprocesses
on one temp on-disk database, injects a trigger failure after E1 event
append but before commit, and inspects exact persisted state. This is not a
production store, and the fixture does not mock repository transactions.
No secrets/live Google/network/deployment.

Verified in isolated Linux environment: `blood --frozen check`,
`blood --frozen build --dev --opt 0 --lto off`, and the native Python
harness run five times on fresh stores. Auth denial and replay visibility
denial, state and search projection failure injection, ID-generation
failure, event uniqueness collision (rollback of allocated position),
idempotency-insert trigger failure after append, unchanged replay with
same digest, incompatible digest rejection, ordered stable replay,
explicit CursorExpired below retention floor, floor equality, competing
writers racing same key and one logical event/idempotency/state/projection
after process restart all pass. Edits/deletes/interaction changes and
exact producer registrations must also be exercised by B2/B3 and Q lanes;
no advertisement is implied.

The fixture uses fixed actor and repository state to prove the transaction
boundary; it does not prove real OAuth/C3 authorization or external HTTP
endpoints. Exact full candidate and first Google-authenticated post must
be exercised through H1/H2/Q4; actual task/inbox producers and E2
authorization/filtering/cursor/wake registration still unimplemented.
Postgres D2 must repeat concurrency and transaction tests on two native
connections. No capability is advertised publicly by E1 alone.
