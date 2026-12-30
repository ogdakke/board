#!/bin/sh
# Pure native test target: no database, network, real time or event runtime.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir "$TMP/src"
cp -R "$ROOT/src/source_sync" "$TMP/src/"
cp "$ROOT/tests/source-sync/decisions.blood" "$ROOT/tests/source-sync/oracle_tests.blood" "$TMP/src/source_sync/"
cp "$ROOT/tests/source-sync/package.blood" "$TMP/"
cp "$ROOT/tests/source-sync/main.blood" "$TMP/src/main.blood"
(cd "$TMP"; blood --frozen check --all-errors; blood --frozen test --engine native --all-reaching)
