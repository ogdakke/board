#!/usr/bin/env bash
set -euo pipefail
umask 077
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
: "${PG_NATIVE:?PG_NATIVE must point to disposable PostgreSQL 18.7 server distribution}"
: "${LIBPQ_INCLUDE_ROOT:?LIBPQ_INCLUDE_ROOT must contain postgresql/libpq-fe.h}"
: "${LIBPQ_LIBRARY:?LIBPQ_LIBRARY must name the installed maintained libpq shared library}"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/src/db/migrate/postgres" "$scratch/src/db/sqlite" "$scratch/src/db/postgres" "$scratch/vendor/include" "$scratch/vendor/lib"
cp "$root/src/db/migrate/"{migrate.blood,native.c} "$scratch/src/db/migrate/"
cp "$root/src/db/migrate/postgres/"*.blood "$scratch/src/db/migrate/postgres/"
cp "$root/src/db/sqlite/schema.blood" "$root/src/db/sqlite/grant_schema.blood" "$root/src/db/sqlite/board_grant_schema.blood" "$root/src/db/sqlite/schema_registry_schema.blood" "$root/src/db/sqlite/watch_schedule_schema.blood" "$root/src/db/sqlite/profile_schema.blood" "$root/src/db/sqlite/inbox_schema.blood" "$scratch/src/db/sqlite/"
cp -R "$root/src/db/searchnorm" "$scratch/src/db/"
cp "$root/src/db/postgres/"{driver.blood,schema.blood,grant_schema.blood,board_grant_schema.blood,schema_registry_schema.blood,watch_schedule_schema.blood,profile_schema.blood,inbox_schema.blood,libpq.c} "$scratch/src/db/postgres/"
cp "$root/tests/d3/pg/"{package.blood,package.lock} "$scratch/"
cp "$root/tests/d3/pg/main.blood" "$scratch/src/"
cp "$root/tests/d3/pg/support.blood" "$scratch/src/db/migrate/postgres/"
cp -r "$LIBPQ_INCLUDE_ROOT/postgresql" "$scratch/vendor/include/"
cp -L "$LIBPQ_LIBRARY" "$scratch/vendor/lib/libpq.so"
(
 cd "$scratch"
 blood pkg fetch
 blood --frozen check --all-errors
 blood --frozen build --dev -o "$scratch/pg-probe"
)
if [ "${1:-}" = "--inbox-v11" ]; then
    "${A2_PYTHON:-python3}" "$root/tests/inbox/v11_d3_gate.py" "$scratch/pg-probe" postgres "$PG_NATIVE"
else
    python3 "$root/tests/d3/pg/blackbox.py" --pg-native "$PG_NATIVE" --binary "$scratch/pg-probe"
fi
