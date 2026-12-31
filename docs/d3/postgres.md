# Native PostgreSQL migration adapter (D3)

This is the PostgreSQL 18 implementation; the SQLite v1 migration and
hash are unchanged. PostgreSQL uses D2's maintained libpq native effect.
The server must be a dedicated application database with a non-superuser,
non-role-admin, non-replication, non-BYPASSRLS login role which owns the
database and all application relations. No explicit role memberships,
database privileges to other roles, or extra public schema CREATE/table/
column grants are accepted. PostgreSQL's public schema may be owned by the
runtime role or `pg_database_owner`. The current DDL and SQL queries require
the fixed public search path. Do not mix this database with other apps.

Provisioning (operator only; example role/database names):

```sql
CREATE ROLE plasma LOGIN; -- set a strong password through a secure method
CREATE DATABASE plasma OWNER plasma;
REVOKE ALL ON DATABASE plasma FROM PUBLIC;
```

D2 establishes verify-full TLS, numeric hostaddr, hostname verification,
SCRAM channel binding, fixed timeouts, synchronous_commit=on, and
search_path=public. No SQLite fallback. The adapter verifies the server
major is 18, UTF-8, primary, current connection/session mode and privilege
boundary, and fails closed if a catalog feature or query is unsupported.
The application database must retain default pg_catalog and plpgsql;
do not allow external privileged writers or DDL. As with all PostgreSQL
applications, the superuser and underlying storage administrator are trusted.

## Host contract and lock lifecycle

The **dedicated** physical D2 Open session, not a reconnecting pool,
is the guard connection. Register D2's native FFI symbols and
D3's existing maintained SHA-256 bridge in the root package. With
`plasma.db.postgres.Native` and `plasma.db.migrate.Native`, provide
`plasma.db.postgres.Open(config)`. Call:

```blood
let (guard, result)=plasma.db.migrate.acquire_postgres(.Auto)?
defer { let _=(try plasma.db.migrate.release_postgres(move guard)).ok() }
// Keep the Open scope and guard alive while serving; workers use separate
// connections. Check the guard before reporting ready and continuously.
plasma.db.migrate.verify_postgres_guard(guard)?
```

A migration CLI uses the same adapter with `.Auto` or `.Check`;
`.Check` is read-only and refuses pending or unknown history, never
applying DDL. The returned guard must be consumed before ending its scope;
releasing the session also releases PostgreSQL advisory locks.

The adapter initially obtains the fixed shared session advisory lock
`(1112490322, 1)`. Healthy current schema peers can start together under
shared locks. If a valid prefix is pending, Auto releases shared, tries
exclusive nonblocking, and rechecks under exclusive ownership. A running
peer blocks upgrade; an exclusive migrator blocks serving/check peers.
All DDL, transformations and history inserts are in one transaction.
After successful commit the same session obtains shared **before** releasing
exclusive, so there is no unprotected serving window. Kill/disconnect
releases advisory locks and PostgreSQL rolls back uncommitted DDL.
An ambiguous commit returns CommitUnknown; close and explicitly recheck,
never automatically replay. The guard stores backend PID and verifies
the matching held shared lock in pg_locks. Root readiness must fail closed
on a lost guard session; merely reconnecting does not renew readiness.
Do not run application request I/O in the guard's Open layer.

## Immutable v1 catalog and history

D2's exact 40 PostgreSQL initial schema statements plus D3 marker DDL
make 41 statements. v1 script digest domain is
`board-migration/postgres/v1\0`, then uint64 BE length-prefixed UTF-8
statement bytes. SHA-256:
`1fe243b5c04f090c5a6a6841080f22ef5e2dc4c539aac0d00d21a8d4f67bd43d`.

Catalog fingerprint: 962 rows on PostgreSQL 18.7, sorted binary by
category/subject/detail. Domain `board-postgres18-catalog/v1\0` followed
by length-prefixed UTF-8 values for each of the three fields.
SHA-256:
`5019fbe0a5409c3616e218b9cc78afdf6f7c837ed3949b71f79383e9185a2314`.

The catalog covers public relations and owner status, column types,
default/generated expressions, collations, constraints including
validation/enforcement, indexes and validity, sequences and identity links,
trigger enablement/definitions including internal FK triggers without
unstable generated OID names, types, views, rules and policies. Outside
the catalog hash the gate rejects unexpected user schemas/functions/
operators/collations/extensions/etc. and explicit privileges beyond the
dedicated owner. A nonempty unversioned application catalog is never
adopted. The ledger must be a contiguous prefix of the compiled immutable
version/checksum plan, and its latest expected catalog must match exactly.
The PG engine enforces validated constraints in normal non-superuser
operation. This is not a storage-level checksum or protection against a
malicious superuser or underlying disk corruption.

Reference hash was produced independently from exact frozen SQL against
a fresh actual PostgreSQL 18.7 server, then verified with the production
native runner on a separate database. A new PG major requires a reviewed
catalog contract and independently established fingerprints; do not learn
hashes dynamically in production. A future schema update must be a new
contiguous migration for both requested engines, never edit v1.

## Reproduce

From repository root, `tests/d3/pg/run.sh` builds an isolated native
fixture using D2's PostgreSQL driver and test cluster helper. Requires
the same pinned PostgreSQL 18.7 distribution and maintained libpq as D2,
Python psycopg, OpenSSL and Blood toolchain 0.0.26. Set `PG_NATIVE` to the
disposable PostgreSQL distribution, `LIBPQ_INCLUDE_ROOT` to the directory
containing postgresql/libpq-fe.h, `LIBPQ_LIBRARY` to the maintained
shared-lib file. No live DSN is accepted. The fixture generates temporary
TLS/SCRAM credentials, creates non-superuser owned databases, and passes
credentials only via process stdin. It tests full native install/check,
two real processes on the advisory lock, SIGKILL rollback of an actual
v2 migration with marker and data, retry, no downgrade/adoption, exact
fingerprint match and constraint/index/trigger/history/ACL tamper rejection.
