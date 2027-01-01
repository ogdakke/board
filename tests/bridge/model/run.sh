#!/bin/sh
# Pure native sync decision target: no DB, network, real time or provider.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/sync"
cp "$ROOT/src/sync/model.blood" "$TMP/src/sync/model.blood"
cp "$ROOT/tests/bridge/model/decisions.blood" "$ROOT/tests/bridge/model/oracle_tests.blood" "$TMP/src/sync/"
cp "$ROOT/tests/bridge/model/package.blood" "$TMP/"
cp "$ROOT/tests/bridge/model/main.blood" "$TMP/src/main.blood"
(cd "$TMP"; blood --frozen check --all-errors; blood --frozen test --engine native --all-reaching)
