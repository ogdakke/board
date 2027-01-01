# Bridge sync schema v11 evidence and approval note

## DDL

Migration v11 only adds new `sync_*` tables and indexes (SQLite and PostgreSQL
parity): `sync_entries`, `sync_registrations`, `sync_message_meta`,
`sync_external_actors`, `sync_targets`, `sync_external_threads`,
`sync_external_messages`, `sync_copies`, `sync_failures`, `sync_imports`,
`sync_inbox_events`, `sync_inbox_lane` index. Existing tables are untouched and
no other lane depends on v11. DDL and checksums are frozen in
`src/sync/schema.blood`, `src/db/migrate/migrate.blood`, and
`src/db/migrate/postgres/runner.blood`.

## Upgrade evidence (executed)

Probe: `tests/bridge/native/migration_probe.py` created populated schema-10
fixtures with the b1f8201 binary (migrate + bootstrap-owner + live API: two
channels and a message), upgraded with the branch binary, and checked
preservation and old-binary behavior.

- SQLite: 10→11 migration rc 0; message count preserved (1), channel count
  preserved (2); new sync table readable; b1f8201 `migrate` (check and auto)
  answers `migration: NEWER_SCHEMA current 11 app 10` (exit 78) and b1f8201
  `serve` refuses readiness/start. Rollback binary is not compatible with
  schema 11; restore the pre-upgrade backup before running the old binary.
- PostgreSQL 18 TLS/SCRAM: identical results: 10→11 rc 0, preserved message 1 /
  channels 2, old binary NEWER_SCHEMA exit 78, old serve refused.

Upgrade-only data safety: no existing rows are rewritten or dropped by v11.

## Backup and restore (required for rollback)

1. Stop the board writer process (no concurrent writes), or take an online
   consistent backup through the database's backup mechanism.
2. SQLite: `sqlite3 board.sqlite3 ".backup 'backup-10.sqlite3'"` (or stop and
   copy `board.sqlite3` with its `-wal`/`-shm` sidecars).
3. PostgreSQL: `pg_dump --format=custom --file=backup-10.dump "$BOARD_DB_URL"`
   (or use the provider's snapshot service).
4. Upgrade with `plasma migrate` (auto); verify `migration: schema version 11`.
5. To roll back to the b1f8201 binary: stop the board, restore the schema-10
   backup (SQLite replace the database file with restored sidecars removed;
   PostgreSQL restore with `pg_restore --clean --if-exists`), then start the
   old binary. Do not attempt to run the old binary directly on schema 11; it
   fails closed with NEWER_SCHEMA.
