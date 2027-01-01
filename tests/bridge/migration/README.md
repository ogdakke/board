# Migration 12 design probe

Disposable-only tests for the migration 12 design package in
[`docs/bridge/migration-v12.md`](../../../docs/bridge/migration-v12.md). No
product migration, database, route or credential is touched.

Local run (the Python interpreter must have `psycopg` for the PostgreSQL half;
`D2_PG_NATIVE` points at the pinned PostgreSQL 18.7 `bin/`+`lib/` directory):

```sh
PYTHONPATH=/path/to/psycopg/site-packages python3 tests/bridge/migration/migration_probe.py \
  --old-binary /path/to/plasma-0a0a9d7 \
  --pg-native /path/to/postgresql18.7 \
  --engine both
```

Checks:

- v12 adds only the declared `sync_*` tables/indexes; existing schema objects
  and seed rows are unchanged;
- the same DDL succeeds both without and with Relay migration 11's
  `messages.blind` column;
- a history-aware apply is a no-op on the second call, while a raw SQL replay
  fails and rolls back safely;
- a child process that aborts mid-transaction leaves no v12 objects and no
  marker, then a normal apply succeeds;
- the probe records (and with `--require-live-compatible` fails on) the live
  `0a0a9d7` binary result on the schema-12 fixture.  Currently `0a0a9d7`
  refuses it because its whole-catalog/history verifier rejects schema 12; see
  the blocking finding in the design document.
