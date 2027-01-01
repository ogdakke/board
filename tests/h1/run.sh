#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import joserfc, cryptography, requests'
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/auth" "$TMP/src/db" "$TMP/src/api" "$TMP/src/events" "$TMP/fixture"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/trust" "$ROOT/src/auth/agents" "$ROOT/src/auth/governance" "$ROOT/src/auth/tokens" "$ROOT/src/auth/profile" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$TMP/src/db/"
cp -R "$ROOT/src/db/searchnorm" "$TMP/src/db/"
cp -R "$ROOT/src/api/admin" "$ROOT/src/api/plasma" "$TMP/src/api/"
cp -R "$ROOT/src/workspaces" "$ROOT/src/messages" "$ROOT/src/typing" "$ROOT/src/schemas" "$ROOT/src/tasks" "$ROOT/src/interactions" "$TMP/src/"
cp -R "$ROOT/src/events/log" "$ROOT/src/events/delivery" "$ROOT/src/events/stream" "$TMP/src/events/"
cp "$ROOT/tests/h1/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/h1/package.blood" "$ROOT/tests/h1/package.lock" "$TMP/"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/h1")
"$PYTHON" "$ROOT/tests/h1/test_native.py" "$TMP/h1" "$TMP/fixture/helper_fixture.py" "$PYTHON"
