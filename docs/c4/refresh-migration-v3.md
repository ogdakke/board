# C4 additive physical migration supplement: durable OAuth refresh v3

The original reviewed C4 logical contract and the C3 historical proof inputs
remain immutable. OAuth refresh is the additive authorization contract in
integrations/executor/C3-REFRESH-V2.md. It introduces native D3 schema v3,
not a new interpretation of old v1/v2 history, rows, or proofs.

The canonical v3 statement vectors are in src/db/migrate/migrate.blood and
src/db/migrate/postgres/runner.blood. Both drivers create the same three
logical relations: marker/family rooted in the immutable authorization-code
digest, append-only refresh token generations (digest only), and access
credential linkage for each rotated generation. No existing row rewrite,
fallback driver, loose catalog acceptance, or automatic downgrade. Old v2
pending codes lack a family marker and cannot acquire refresh permission.

| Driver | v3 script checksum | Cumulative catalog fingerprint |
|---|---|---|
| SQLite | 46cce120d69900dc1abc683e7563c0210d4b43219053e86a99d06281a034889f | 7c2452e7f47be01a3d76bd7e141c6f9a78ea1f982aebb0cf44f1804ef4694d2c |
| PostgreSQL 18 | 289fe41526b20b8a8af292f9b04c904c17e0ba672e2948eaf484681d499bd720 | 54c6b3a0b372eee7bc849c8f55066d4cbbc77c2dfe482e4ec43e2cfbe72ae751 |

Independent disposable actual SQLite/PostgreSQL 18.7 TLS/SCRAM verification
reproduces the frozen v1 and v2 catalogs before installing v3.
tests/a5/refresh/migration_fingerprints.py computes the same length-framed
script/catalog fingerprints from actual engine catalogs, including 54
SQLite rows and 1,211 PostgreSQL rows.

The native D3 tests first prove actual v1→v2 migration with existing crash
rollback/guard rules, then v2→v3 under the same exclusive migration gate,
readiness rejection by an old-version guard, SIGKILL rollback preserving
version history and rows, idempotent reopen, and tamper rejection. Actual
migration CI 52552717573 and 52553207195 passed both physical engines (same
v3 SQL and identifiers). No live schema migration performed.

C4 transaction semantics remain the existing global writer/monotonic DB clock,
PostgreSQL global auth barrier and scoped locks or SQLite single writer;
one-use generation CAS, credential insertion and all family revocation
updates commit together. The verified native driver does not return a
credential after an unknown commit. A retry of a known consumed refresh
handle revokes the family and all linked access; no fake success.
Historical F-series model/evidence files remain historical and must not be
relabeled as fresh proof of the new product. Fresh same-revision native
capture and acceptance are separate gates; the v3 lifecycle evidence is
provided by actual A5 native fixtures and joined HTTP tests.
