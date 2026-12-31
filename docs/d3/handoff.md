# D3: SQLite migration gate

The native Blood runner is the only supported schema installer. V1 freezes D1's
`2eccd2e494996b71cb1b1baac309a0d32c1e5a6e` initial schema, including the D1
atomic auth followup. Never edit its SQL or record hashes after shipping.
A later schema change requires a new contiguous, immutable migration.

## Runtime integration

Register `board_d3_lock`, `board_d3_close`, `board_d3_sha256` in the root
FFI symbols, add `src/db/migrate/native.c` to common C sources and Linux
`crypto` to libs (macOS uses CommonCrypto). There is no custom crypto implementation.

Provide `plasma.db.migrate.Native` at the host boundary. Before opening the
database, acquire `plasma.db.migrate.acquire_sqlite(path, allow_create)`, and
defer `release_sqlite(move lock)` until after the database and all workers
have closed. Open the exact `database_path(lock)` through
`sql.sqlite.Open(...,busy_ms:3000u64)`. Call `apply_sqlite(lock, .Auto)`
before exposing any service. For `migrate --check`, use `.Check` and
`allow_create=false`. Do not call D1's original stand-alone installer after
this gate. Both startup and manual migration must acquire the same lock.
If acquiring another S1 lock, use a consistent lexical lock-path order.

The SQLite path must be absolute and normalized; the runtime UID must own
the 0700 DB parent. Existing DB files, WAL/SHM/journal and adjacent
`<database>.board.lock` must be regular files, 0600, single hardlink and
owned by the runtime UID. Root-owned sticky ancestors (e.g. /tmp) are
allowed; other ancestors must be trusted and non-writable by other users.
Auto may create the final parent but not nested missing ancestors. Use
`umask 077`. Never delete or replace the lock file. The lock is an exclusive,
nonblocking POSIX flock held for the lifetime of the running native service
or migration command. No unrelated process sharing the trusted UID should
edit the database or its directory. Network filesystems are unsupported.

Every operation uses one SQLite writer connection and one IMMEDIATE
transaction with foreign keys enabled and WAL/FULL verified. All DDL,
data transforms and ledger inserts commit together. Existing schemas must
have an exact, contiguous history prefix matching the compiled plan, with
no unexpected objects in the catalog and no known integrity violations.
A fresh file with zero objects can install; a nonempty unversioned schema
cannot be silently adopted. Check mode never applies pending DDL. It still
acquires the lock and opens the SQLite connection; this may initialize
journal files. A commit error is unknown outcome, not grounds for automatic
retry. Close and reopen under the lock for explicit verification instead.

SHA-256 script domain: UTF-8 bytes `board-migration/sqlite/v1` then NUL;
each exact UTF-8 statement prefixed with its 64-bit big-endian byte length.
Catalog domain: `board-sqlite-catalog/v1` then NUL; each ordered row of
non-`sqlite_` object type, name, table name, and stored DDL (empty for NULL),
each field preceded by its 64-bit big-endian byte length. Ordering is
binary by type, name, table name. Ledger checksums and catalog hash are
distinct: the latter also detects manual DDL changes under unchanged history.
V1 script SHA-256: `100538f90a96369565862fc5ef6cea231b6675ed25b3b8687f8c988c415f5100`.
V1 expected catalog: `0499b870e49e51a261d04c7dd4baa74c2f97398075b4fe0373bdd9c7ecdf5869`,
derived independently with SQLite 3.55.0 from frozen SQL. The SQLite
version used for migration must preserve its catalog serialization;
a driver version change requires compatibility verification. The
hash is an integrity/version marker, not a MAC against the DB owner.
Direct foreign-key and integrity_check operations may take time on large DBs; the
busy timeout bounds lock contention, not CPU wall clock. External startup
watchdog remains responsible for a process deadline.

## PostgreSQL contract

No PG driver is registered by D3; `postgres_unregistered()` returns
DRIVER_UNAVAILABLE rather than falling back to SQLite. A future adapter
must use a dedicated PG session and stable deployment/database-scoped
advisory lock, with every service/migration participant honoring the same
lock (exclusive migration, lifetime shared runtime, no unlock gap before
service availability). Use a transaction for DDL and marker insertion;
persist a contiguous version/checksum ledger with engine-specific script
SHA-256 and a catalog contract. Fail on unrecognized/missing history, schema
mismatch or ambiguous commit. Check must not mutate schema; no automatic
downgrade or adoption. D2 owns actual driver and dialect DDL; do not
advertise PG support until migration and integration tests run on real PG.
