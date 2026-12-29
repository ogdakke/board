# C4 feasibility and reproducible engine checks

## Passed SQL semantics (not native Board)
Probe run on Linux x86_64, Python 3.12, SQLite 3.55.0 (stdlib sqlite3, WAL, FULL, FK ON), actual PostgreSQL 18.7 server, psycopg 3.2.13. All 9 assertion groups passed on each engine (18 total).

* Transactional migration schema/marker rollback; undisclosed pending mutation invisible to independent reader; event allocation rolled back without a gap.
* Committed snapshot replay head/rows remain consistent while writer commits (SQLite WAL / PostgreSQL REPEATABLE READ).
* Two real clients race a claim: exactly one winner, one claim event. Expiry boundary allows reclaim; old epoch/owner/digest fails; correct current claim completes. 1–4 event positions contiguous.
* Retention prefix removes 1–2 and leaves head=4 floor=2. Composite FK rejects foreign workspace channel.
* Literal AND search with an FTS5 index on SQLite and usable GIN expression index on PostgreSQL, authorization before LIMIT (hidden/foreign records have deliberately higher sort keys), Unicode and query injection literal handling.
* Connection close/reopen persistence; not proof of server crash recovery.
* SQLite planner: VIRTUAL TABLE INDEX 0:M1. PostgreSQL planner: Bitmap Index Scan on docs_search using to_tsvector('simple'::regconfig,...). Small fixture's fully scoped query may prefer scoped unique index; index usability separately asserted.

Reproduction from repository root:

```sh
python3 tests/c4/sql_probe.py
# Optional real PostgreSQL server dedicated to synthetic tests, no live database:
python3 -m pip install 'psycopg[binary]==3.2.13'
python3 tests/c4/sql_probe.py --postgres-test-dsn 'host=127.0.0.1 port=55439 dbname=postgres user=c4test'
```

The optional probe creates and deletes an isolated UUID schema and requires explicit disposable test DSN. No live credentials or records. Use a clean test role/database with no production access. In this environment a temporary unpacked @embedded-postgres/linux-x64@18.7.0-beta.19 package supplied the actual PostgreSQL 18.7 binaries (npm tarball SHA-1 9bb4eaa0097ea299c7b92f7bccdfc525aad92d7a, metadata SHA-512 AtioykrKVZ5N+LNJWnxt1GW3p7yol7/s5nfcvnIpYR6jlCk+c3hHyHgc2c4tK5yeXC/+0uS1Wt53giu22C2yOA==). Symlinks from bundled libicu*.so.60 to bundled libicu*.so.60.2 were created in isolated package lib dir, not system directories. initdb UTF8 locale C, freshly created synthetic DB, test-only local trust auth. Unix socket creation sandbox denied; loopback-only TCP started correctly. Server explicitly stopped after tests. None of these temporary package files or test data committed.

## Native Blood v0.0.26 pin findings

Pin 5e39bf1df33b6f948a10ad29dc8060682bf0233d from C1. Official pinned source:
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/sql/README.md
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/sql/sqlite/README.md
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/sql/pg/README.md

Both native adapters are shipped. Their documented transaction and capability support is enough to start engineering against contract, subject to native probe result and security boundary review. Crucial gaps: sql.tx_retry retries even a possibly committed timeout (do not use); SQLite defaults synchronous=NORMAL (need FULL and reconnection handling); SQLite explicit read transaction takes writer slot (correct serialized snapshots, not concurrent snapshot claim); PG generic read-only mode READ COMMITTED (use explicit repeatable-read options). Pool last_server_error shared across concurrent requests; don't expose or use it for correctness. SQLite FTS5 and PG GIN availability in independent SQL engines does not prove native adapter behavior.

**Security gate**: the pinned PostgreSQL adapter explicitly warns SCRAM-SHA-256 (even without TLS) and TLS implementation use unaudited pre-alpha Blood crypto. Do not ship it against actual credentials or remote production data. Recommend coordinator approve audited libpq/native FFI or a narrow audited database boundary; test full behavior before claiming PostgreSQL production support. Test-only local trust may be used for native feasibility probes. If selected boundary requires different APIs, reconcile C4/C1 before D2.

## Passed pinned native Blood adapter smoke probes (not full repository)

Linux x86_64 Blood 0.0.26, 8 exact locked dependencies at C1 pin, Clang 19.1.7. `blood check --all-errors` passed, `blood lint` completed with one advisory (unused Fs capability in pg_probe), `blood build -o c4-native-probe` passed. Executed compiled binary against a fresh file-backed bsqlite database and actual local PostgreSQL 18.7 (test-only loopback trust auth, SSL disabled); both exited 0 with "C4 native rollback/CAS/search passed". Native smoke tests cover bound SQL transaction rollback of state/head/event inserts, successful CAS+event transaction, stale epoch update has zero rows, SQLite FTS5 MATCH and PostgreSQL GIN index creation and text-search query. This is native adapter smoke evidence, not proof of native multi-client contention, unrelated-driver read concurrency, FULL mode reconnection, backup/migrations under crash, audited remote auth, or complete Board repository operation.

```sh
cd tests/c4/native
# Use exact C1 pinned compiler and Clang, in a disposable build directory.
blood pkg lock
blood check --all-errors
blood lint
blood build -o c4-native-probe
./c4-native-probe sqlite /tmp/c4-fresh.sqlite
# Use a dedicated fresh synthetic PostgreSQL database; probe uses fixed c4_native_* tables,
# creates and drops them, and requires local trust auth. NEVER target a live server.
./c4-native-probe pg 'postgres://c4test@127.0.0.1:55439/postgres?sslmode=disable'
```

D1 and D2 can start against the committed C4 contract. Native SQL API itself proved viable on both engines. D2 **must not** claim production safe SCRAM/TLS via native PG; coordinator decision on audited boundary remains. D1 must verify full durability and explicit transaction behavior in selected adapter before ready. Q2 must test actual repositories under contention on both engines. Exact cloned/compiled source under tests/c4/native; no vendored binaries, credentials, or live user data.
