#!/usr/bin/env bash
set -euo pipefail
umask 077
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/src/db/migrate" "$scratch/src/db/sqlite"
cp "$root/src/db/migrate/migrate.blood" "$root/src/db/migrate/native.c" "$scratch/src/db/migrate/"
cp "$root/src/db/sqlite/schema.blood" "$root/src/db/sqlite/grant_schema.blood" "$root/src/db/sqlite/board_grant_schema.blood" "$root/src/db/sqlite/schema_registry_schema.blood" "$root/src/db/sqlite/accounts_events_schema.blood" "$root/src/db/sqlite/messages_blind_schema.blood" "$scratch/src/db/sqlite/"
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
python3 "$root/tests/d3/blackbox.py" "$scratch/migrate-probe" "$scratch/dbs"
