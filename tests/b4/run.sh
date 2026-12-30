#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import joserfc, cryptography, requests'
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/auth" "$TMP/src/db" "$TMP/fixture"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/profile" "$ROOT/src/auth/trust" "$ROOT/src/auth/agents" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$TMP/src/db/"
cp -R "$ROOT/src/watchers" "$ROOT/src/schedules" "$TMP/src/"
cp -R "$ROOT/src/db/searchnorm" "$TMP/src/db/"
cp -R "$ROOT/src/workspaces" "$ROOT/src/messages" "$ROOT/src/typing" "$ROOT/src/tasks" "$ROOT/src/interactions" "$TMP/src/"; mkdir -p "$TMP/src/events"; cp -R "$ROOT/src/events/log" "$ROOT/src/events/delivery" "$TMP/src/events/"
cp "$ROOT/tests/b4/main.blood" "$TMP/src/main.blood"
if [ "${B4_TEST_CLOCK:-0}" = 1 ]; then
  "$PYTHON" "$ROOT/tests/b4/inject_clock_fixture.py" "$TMP/src/db/sqlite/transaction.blood"
fi
cp "$ROOT/tests/b4/package.blood" "$ROOT/tests/b4/package.lock" "$TMP/"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
(cd "$TMP"; blood pkg fetch; blood --frozen check; blood --frozen build --dev --opt 0 --lto off -o "$TMP/b4")
"$PYTHON" "$ROOT/tests/b4/test_native.py" "$TMP/b4" "$TMP/fixture/helper_fixture.py" "$PYTHON"
