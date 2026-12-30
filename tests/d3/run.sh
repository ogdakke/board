#!/usr/bin/env bash
set -euo pipefail
umask 077
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/src/db/migrate" "$scratch/src/db/sqlite"
cp "$root/src/db/migrate/migrate.blood" "$root/src/db/migrate/native.c" "$scratch/src/db/migrate/"
cp "$root/src/db/sqlite/schema.blood" "$root/src/db/sqlite/grant_schema.blood" "$root/src/db/sqlite/board_grant_schema.blood" "$root/src/db/sqlite/schema_registry_schema.blood" "$root/src/db/sqlite/watch_schedule_schema.blood" "$root/src/db/sqlite/profile_schema.blood" "$root/src/db/sqlite/inbox_schema.blood" "$scratch/src/db/sqlite/"
cp -R "$root/src/db/searchnorm" "$scratch/src/db/"
cp "$root/tests/d3/test_support.blood" "$scratch/src/db/migrate/"
cp "$root/tests/d3/main.blood" "$scratch/src/"
cp "$root/tests/d3/package."{blood,lock} "$scratch/"
(
    cd "$scratch"
    blood pkg fetch
    blood --frozen check --all-errors
    blood --frozen build --dev -o "$scratch/migrate-probe"
)
if [ "${1:-}" = "--inbox-v11" ]; then
    "${A2_PYTHON:-python3}" "$root/tests/inbox/v11_d3_gate.py" "$scratch/migrate-probe" sqlite
else
    python3 "$root/tests/d3/blackbox.py" "$scratch/migrate-probe" "$scratch/dbs"
fi
