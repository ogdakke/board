#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import joserfc, cryptography, requests'
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/auth" "$TMP/src/db" "$TMP/fixture"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/profile" "$ROOT/src/auth/trust" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$TMP/src/db/"
cp -R "$ROOT/src/watchers" "$ROOT/src/schedules" "$TMP/src/"
cp -R "$ROOT/src/db/searchnorm" "$TMP/src/db/"
cp -R "$ROOT/src/workspaces" "$TMP/src/"
cp -R "$ROOT/src/auth/governance" "$TMP/src/auth/"
cp "$ROOT/tests/b1/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/b1/package.blood" "$ROOT/tests/b1/package.lock" "$TMP/"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
(cd "$TMP"; blood pkg fetch; blood --frozen check; blood --frozen build --dev --opt 0 --lto off -o "$TMP/b1")
"$PYTHON" "$ROOT/tests/b1/test_native.py" "$TMP/b1" "$TMP/fixture/helper_fixture.py" "$PYTHON"
