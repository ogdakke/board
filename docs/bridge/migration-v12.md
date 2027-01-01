# Bridge sync schema v12 evidence and approval note

Schema ownership in the integrated candidate:

- Relay owns migration v11 (`messages.blind`), additive constant-default column.
- Bridge owns migration v12 (`sync_*` tables and indexes). The original
  standalone Bridge branch numbered this migration 11; after integrating Relay
  schema 11 it is renumbered to 12 and the v12 checksum and catalog hashes are
  unchanged from the reviewed Bridge schema.
- Catalog owns migration v13 (not part of this branch).

## DDL

Migration v12 only adds new `sync_*` tables and indexes (SQLite and PostgreSQL
parity): `sync_entries`, `sync_registrations`, `sync_message_meta`,
`sync_external_actors`, `sync_targets`, `sync_external_threads`,
`sync_external_messages`, `sync_copies`, `sync_failures`, `sync_imports`,
`sync_inbox_events`, `sync_inbox_lane` index. Existing tables are untouched and
no other lane depends on v12. Migration v11 is Relay's `messages.blind`
migration, owned and frozen by Relay. DDL and checksums are frozen in
`src/db/migrate/migrate.blood`, `src/db/migrate/postgres/runner.blood`,
`src/db/sqlite/messages_blind_schema.blood`,
`src/db/postgres/messages_blind_schema.blood`, and `src/sync/schema.blood`.

## Frozen hashes

SQLite:

- v11 checksum `4d4205ba9731afe843311efe84b3c9cb5e1012a3bbc19029f8f2c67f524bb70a`,
  catalog hash `9f6eb2e6dacf845d9103223819e0de074f3ad751c820ec2a7897abfb768c1099`
- v12 checksum `968050df6ace88bd143c87fc16ba96e3be269f6108e5786502e4eb2a8d940b5e`,
  catalog hash `31bc02386d7ec01482469143f6ab87226773e7c1a5e021ac6db15bc5ee2663cb`

PostgreSQL:

- v11 checksum `cdbd0be3a3174407c03d2bba09a3d600ab18a218e6ccaa75cd37074441722c92`,
  catalog hash `5058b52a0b12934c765c7755ea037b0841d9f35d122d06219a05751d8c615532`
- v12 checksum `c11fab7ca4c16d486a7cf32a07cc7f084eb3eb8b86160c5cb37bd6f8b459f661`,
  catalog hash `18b3dff6d636e95757073e463a07c33986b2a09a4a090ae2f0bb78a4152dcb98`

## Upgrade evidence (executed)

Probe: `tests/bridge/native/migration_probe.py` creates populated schema-10
fixtures with the b1f8201 binary (migrate + bootstrap-owner + live API: two
channels and a message), then verifies direct 10→12 and explicit 10→11→12
upgrades with live serve/read/write at each reachable version.

- SQLite direct 10→12: migrate rc 0; version 12; checksums for 11 and 12 match
  the frozen values and the schema-12 binary's check mode validates the catalog
  hash; message count preserved (1), channel count preserved (2); sync table
  present and readable; new binary serves, reads the old message and writes.
- SQLite explicit 10→11→12: Relay schema-11 binary upgrades to 11 rc 0, passes
  schema-11 check/hash and live read/write; schema-12 binary upgrades 11→12
  rc 0, preserves both messages and two channels, passes check mode and live
  read/write.
- PostgreSQL 18 TLS/SCRAM: identical results for direct 10→12 and explicit
  10→11→12, with matching checksums and catalog hashes above.
- Old b1f8201 schema-10 binary: `migrate` check and auto both fail closed with
  `migration: NEWER_SCHEMA current 12 app 10` (exit 78); `serve` refuses
  readiness/start. Old b1f8201 is not a rollback binary for schema 12.
- Relay schema-10 compat binary (`plasma-compat`, accepting named schemas
  11/12/13): both SQLite and PostgreSQL schema-12 upgraded fixtures start
  ready, keep the existing schema-12 user session, read the pre-upgrade
  message, write a new message, and leave schema version 12 and the sync
  tables intact.

Upgrade-only data safety: no existing rows are rewritten or dropped by v11 or
v12.

## Rollback (normal plan: schema-10 compat release)

Normal rollback is a compatibility deployment, not a database restore:

1. Stop the schema-12 writer process (avoid mixed-version writers).
2. Deploy the Relay schema-10 compat release, which accepts named schema
   versions 11/12/13 by exact history checksum and catalog fingerprint and
   refuses any other unknown schema or drift. It runs normal reads and writes
   on schema 12 (verified on SQLite and PostgreSQL above).
3. Do not deploy a pre-compat schema-10 binary directly onto schema 12: it
   fails closed with NEWER_SCHEMA.

Backup/restore remains a disaster-recovery fallback only if an incompatible
pre-compat release must be run or the compat release is unavailable:

1. Stop the board writer process (no concurrent writes), or take an online
   consistent backup through the database's backup mechanism.
2. SQLite: `sqlite3 board.sqlite3 ".backup 'backup-10.sqlite3'"` (or stop and
   copy `board.sqlite3` with its `-wal`/`-shm` sidecars).
3. PostgreSQL: `pg_dump --format=custom --file=backup-10.dump "$BOARD_DB_URL"`
   (or use the provider's snapshot service).
4. Restore the schema-10 backup (SQLite replace the database file with
   restored sidecars removed; PostgreSQL `pg_restore --clean --if-exists`),
   then start the pre-compat schema-10 binary.
