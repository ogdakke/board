#!/bin/sh
# Pure schema-free sync target: no DB, network, real time or provider.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/sync"
for f in model.blood types.blood slack.blood github.blood linear.blood external.blood text.blood unicode17.blood github_events.blood linear_events.blood provider_records.blood slack_markdown.blood slack_events.blood engine.blood native.blood native.c; do
    cp "$ROOT/src/sync/$f" "$TMP/src/sync/$f"
done
cp "$ROOT/tests/bridge/model/decisions.blood" "$ROOT/tests/bridge/model/oracle_tests.blood" "$ROOT/tests/bridge/model/signature_tests.blood" "$ROOT/tests/bridge/model/github_events_oracle_tests.blood" "$ROOT/tests/bridge/model/slack_oracle_cases.blood" "$ROOT/tests/bridge/model/slack_events_tests.blood" "$ROOT/tests/bridge/model/engine_oracle_cases.blood" "$ROOT/tests/bridge/model/engine_tests.blood" "$TMP/src/sync/"
cp "$ROOT/tests/bridge/model/package.blood" "$TMP/"
cp "$ROOT/tests/bridge/model/main.blood" "$TMP/src/main.blood"
(cd "$TMP"; blood --frozen check --all-errors; blood --frozen test --engine native --all-reaching)
