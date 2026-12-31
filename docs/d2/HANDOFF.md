# D2 maintained PostgreSQL native repository — first integration slice

Status: **actual native driver, dialect schema and tested repository subset
implemented**. This is not a claim that the SQLite-specific production runtime
can select PostgreSQL yet. Full D2/A2/A3/A4/B3/B4/B5/E2/S3/HTTP/MCP parity,
normal pool/guard wiring, deploy and Q2 complete cross-engine acceptance remain
gates. D3 independently owns immutable migration history/catalog validation.
No deployed database, user DSN or actual credentials were accessed.

## Maintained transport and native provider

`plasma.db.postgres.Open(Config)` provides actual pinned Blood 0.0.26
`sql.Db` through native libpq. Provide `plasma.db.postgres.Native` first;
use one Open on a bounded worker for a physical connection's scoped lifetime,
never a reactor. Do not fork/share/reuse a layer for another request. A
non-blocking native try-lock detects overlapping calls, and all transaction
IDs are process-wide nonrepeating (not reusable cross-worker policy permits).
Close on scope teardown; dirty/failed/cancelled or lost-ack physical sessions
are poisoned/closed, never returned as healthy.

Operator-only config fields:

- host: TLS certificate name; hostaddr: pre-resolved numeric IPv4/IPv6. Single
  target, explicit port/database/user/password, absolute trusted CA bundle path.
  Resolving address outside the worker avoids libpq's potentially synchronous
  DNS. Runtime must refresh DNS via its own bounded mechanism; the address is
  not a substitute for verified TLS identity.
- connect_ms: 100–30000; statement_ms: 100–30000; lock_ms: 1–statement_ms;
  transaction_ms: statement_ms–120000. Runtime clamps all to actual admitted
  budget. Monotonic PQconnectPoll/PQsendQueryParams/PQflush/PQconsumeInput
  deadlines plus server statement/lock/transaction/idle-in-transaction timeouts.
  A timeout or interrupted socket retires the physical session; no replay.
- Strict `sslmode=verify-full`, TLS >=1.2, GSS encryption disabled in favor
  of verified TLS; password SCRAM-SHA-256 (channel binding required),
  read-write server, UTF8 client/server, synchronous_commit=on, public search
  path with implicitly searched pg_catalog. No raw DSN/URI expansion, no
  local plaintext mode, no inherited PG service/client key or passfile.
  Roles/databases/CA paths are trusted operator configuration. D3 must
  verify dedicated DB/schema ownership and restricted ACLs.
- Maintained libpq >=17, PostgreSQL >=17 (transaction_timeout). Evidence uses
  Debian libpq 17.12 runtime, official corresponding dev headers, PostgreSQL
  server 18.7; keep the distro security-patched, pin exact image/package versions
  when deploying. No custom SCRAM, SQL protocol or TLS implementation.
- Uncached single extended-protocol SQL statement; bounded SQL 128 KiB,
  1024 params / 4 MiB encoded request, 128 columns / 4096 rows / 8 MiB result
  frame. Single-row delivery caps cumulative result memory, though libpq may
  allocate an individual server-provided row before the application can reject
  oversized fields; trusted schema and domain field caps also required.
  Typed NULL, bool, int64, finite float, UTF8 text/JSON and bytea; unknown OIDs,
  non-finite floats and unsupported extensions fail closed. No result or
  binding strings/errors are logged; only redacted structured SQLSTATE classes.
- `Db.begin(ReadOnly)`: REPEATABLE READ READ ONLY. Immediate/Deferred:
  READ COMMITTED READ WRITE, Exclusive unsupported. Active transaction id
  must match every operation; no Auto execution inside a tx. Transaction
  control only through begin/end (managed savepoint spelling supported).
  Script/multiple statements fail Usage; D3 calls Db.run In(tx) per static
  manifest statement. Statement IDs are intentionally uncached.
- C4 write wrappers classify every failed COMMIT as CommitUnknown, including
  lost acknowledgements. Rollback on callback failure; no automatic retry
  of uncertain mutation. Domain callers own safe idempotency/recovery.

FFI manifest, coordinator-owned: seven symbols
`board_d2_open`, `board_d2_close`, `board_d2_begin`, `board_d2_end`,
`board_d2_run`, `board_d2_frame_copy`, `board_d2_frame_free`.
C source `src/db/postgres/libpq.c`, Linux libraries `pq,pthread`.
Install matching maintained libpq-dev and runtime in production build image.
Isolated harness declares vendor include/library directories and copies real
headers/library locally; no vendored binaries or custom protocol code committed.
Official source: [libpq connection controls](https://www.postgresql.org/docs/17/libpq-connect.html),
[asynchronous command execution](https://www.postgresql.org/docs/17/libpq-async.html).

## D3 migration lock and dialect schema

`initial_schema() -> Vec<str>` gives 40 ordered individual PostgreSQL-native
statements, frozen for D3 catalog and checksum manifest. BIGINT logical clocks
and revisions, C-collation opaque text, true native booleans, scoped FKs,
generated tsvector and GIN index. Internal search document identity uses BIGINT
identity; event sequences never use server sequences.

`try_migration_lock(exclusive:bool)->bool`, `release_migration_lock(exclusive:bool)->bool`,
both need Sql.Db / fail Sql.Error; fixed session advisory key (1112490322,1).
D3 holds exclusive on dedicated Open through all exact atomic DDL/history
validation, then obtains shared on same physical session before relinquishing
exclusive (no gap); each serving process holds its own dedicated shared guard
session for lifetime. Probe guard connectivity and schema readiness; guard
connection drop must remove readiness/stop service, not silently reacquire.
These D2 functions are actual native SQL; D3 owns the locking startup protocol.

## C4 scope and implemented ports

`read(ws, callback(Scope))`, `write(ws, AuthLocks, callback(Scope))`,
`create_workspace(ws,slug,display,AuthLocks,callback(Scope))` are own native
Postgres transactions, not D1 driver substitution. Linear scope cannot escape.
Write locks trusted credential/actor/user IDs in deterministic table/key order
(FOR SHARE), then the workspace's stream_head (FOR UPDATE), before any domain
read/mutation. Every future revoker affecting both global state and workspace
must obey the same lock order. Different workspaces may write concurrently.
AuthLocks is only a list derived from a trusted resolved principal, NOT a permit:
callers must revalidate exact C3 credential, active state, membership, grants,
scopes, audience, channel/resource policy and operation in this Scope. Empty
global lists are only explicit trusted maintenance. PG A2/A3 orchestration and
global identity revocation/epoch mutation are NOT implemented/registered.
create_workspace is a storage primitive, not first-owner proof endpoint.

Clock uses DB clock_timestamp() sampled after lock; monotonic max with persisted
workspace/global high-water marks; task lease CAS samples again before update.
Event append reserves contiguous sequence under the same workspace lock and
same transaction as domain mutation. Scan pins head/floor/rows in one RR
snapshot and verifies contiguous range; retention and safe idempotency ports.
Event and idempotency storage does not register unimplemented event kinds.

Implemented PostgreSQL entity ports cover channels, memberships, actor and
credential read/create (trusted identity creation only), messages/timelines,
task/dependency/lease CAS and event/idempotency primitives. PostgreSQL search
uses generated tsvector + GIN, literal pre-normalized ASCII terms, workspace /
permitted channel predicate before limit. `search_human` filters by authoritative
active membership/actor & channel visibility with JOIN/EXISTS (no materialized
channel list ceiling); B5 caller must authorize search in same Scope first.
Explicit allowlist search accepts up to 1000 IDs, not complete grant search
for arbitrary-sized delegation allowlists. No unfiltered counts/snippets.
Interactions/attachment lifecycle port, global auth/enrollment/login/session
and revocation, complete Pg pool/readiness plus services adapted to D2 are
not claimed. Schema includes their tables to preserve immutable migration
shape. Tombstones remove dependent rows/search transactionally as D1 semantics,
but not all copied entity/task variants have dedicated native test coverage.

## Actual independent native evidence

Real native `blood --frozen check --all-errors` and
`blood --frozen build --dev --opt 0 --lto off` succeeded. The native executable
connected to a fresh unprivileged loopback PG 18.7 server using generated local
CA/certificate and generated SCRAM password under verify-full, independently
verified exact data_directory. The observer used maintained psycopg 3.2.13;
only observation and explicit fixture fault injection are SQL-only; actual
schema/seed/domain/event/lease/search/lock operations originate in native D2.
No external credentials, server or storage.

PASS: verified TLS hostname & credential rejection, NULL/bool/int64/f64/UTF8/
bytea typed binding, native migration and unique SQLSTATE mapping; two native
processes race one task claim (one winner), fixture-only forced expiration then
native lease reclaim and old-owner fencing; callback rollback; SIGKILL held
native writer after mutation/event, queued writer succeeds with no sequence gap;
ordered same-workspace writes, distinct-workspace parallelism, RR replay
snapshot; global credential row share lock blocks independent revoker; deferred
fixture trigger terminates backend during COMMIT, native CommitUnknown and no
retry (observer confirms rollback); native GIN search across 507 channels excludes
private matches; shared/exclusive advisory locks and bounded statement/client
timeout. C compile with official headers also `-Wall -Wextra -Werror` clean
before native compile. A first duplicate-key test caught an async result-drain
bug; fixed and reran entire suite successfully.

Reproduce on Linux, exact pinned Blood 0.0.26 and PostgreSQL test distribution:

```sh
# install matching maintained PostgreSQL 17 development headers/runtime and
# psycopg 3.2.13 (independent test observer), openssl, pinned PG server 18.7.
# D2_LIBPQ_INCLUDE and D2_LIBPQ_SO optionally locate those exact packages.
export D2_PG_NATIVE=/path/to/embedded-postgres/package/native
export BLOOD_JOBS=1
# Set TMPDIR and XDG_CACHE_HOME to private disk directories; use cooperative
# native build lease when other swarm agents share the compiler machine.
sh tests/d2/run.sh
```

Exact fixture package `@embedded-postgres/linux-x64@18.7.0-beta.19` SHA512
`AtioykrKVZ5N+LNJWnxt1GW3p7yol7/s5nfcvnIpYR6jlCk+c3hHyHgc2c4tK5yeXC/+0uS1Wt53giu22C2yOA==`
(from C4/Q2 independent fixture). Native libpq version 170012, corresponding
Debian official `libpq-dev_17.12-0+deb13u1_amd64.deb` SHA256
`1b85e44447cb99c8de59995be228d6f3763ca3200c1234caba72f1f74b86acf6`
([Debian package checksum](https://packages.debian.org/en/trixie/amd64/libpq-dev/download)).
No downloaded package artifacts stored in Git. Q2 actual full integrated
dual-engine/service acceptance remains separate; D3 PG runner has its own tests.
