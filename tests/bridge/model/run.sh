#!/bin/sh
# Pure schema-free sync target: no DB, network, real time or provider.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/sync"
for f in model.blood types.blood slack.blood github.blood linear.blood events_slack.blood events_github.blood events_linear.blood native.blood native.c; do
    cp "$ROOT/src/sync/$f" "$TMP/src/sync/$f"
done
cp "$ROOT/tests/bridge/model/decisions.blood" "$ROOT/tests/bridge/model/oracle_tests.blood" "$ROOT/tests/bridge/model/signature_tests.blood" "$ROOT/tests/bridge/model/events_tests.blood" "$TMP/src/sync/"
cp "$ROOT/tests/bridge/model/package.blood" "$TMP/"
cp "$ROOT/tests/bridge/model/main.blood" "$TMP/src/main.blood"
(cd "$TMP"; blood --frozen check --all-errors; blood --frozen test --engine native --all-reaching)
