#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import authlib, joserfc, cryptography, requests'
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/api" "$TMP/src/auth" "$TMP/src/db" "$TMP/fixture" "$TMP/vendor/include/postgresql" "$TMP/vendor/lib"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/trust" "$ROOT/src/auth/agents" "$ROOT/src/auth/mcp" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$ROOT/src/db/migrate" "$ROOT/src/db/postgres" "$TMP/src/db/"
cp -R "$ROOT/src/workspaces" "$ROOT/src/messages" "$ROOT/src/tasks" "$ROOT/src/interactions" "$TMP/src/"
mkdir -p "$TMP/src/events" "$TMP/src/mcp"; cp -R "$ROOT/src/events/log" "$TMP/src/events/"; cp -R "$ROOT/src/mcp/protocol" "$ROOT/src/mcp/tools" "$ROOT/src/mcp/http" "$TMP/src/mcp/"
cp -R "$ROOT/src/api/admin" "$ROOT/src/api/mcp_auth" "$TMP/src/api/"
cp "$ROOT/tests/m2/native/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/m2/native/package.blood" "$ROOT/tests/m2/native/package.lock" "$TMP/"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
for h in libpq-fe.h postgres_ext.h pg_config_ext.h; do cp "$INCLUDE/$h" "$TMP/vendor/include/postgresql/$h"; done
cp -L "$LIB" "$TMP/vendor/lib/libpq.so"
ln -s libpq.so "$TMP/vendor/lib/libpq.so.5"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/m2-native")
if test -n "${M2_NATIVE_ARTIFACT_DIR:-}"; then
    mkdir -p "$M2_NATIVE_ARTIFACT_DIR/fixture"
    cp "$TMP/m2-native" "$M2_NATIVE_ARTIFACT_DIR/m2-native"
    cp "$TMP/fixture/provider.py" "$TMP/fixture/helper_fixture.py" "$M2_NATIVE_ARTIFACT_DIR/fixture/"
fi
export LD_LIBRARY_PATH="$TMP/vendor/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
"$PYTHON" "$ROOT/tests/m2/native/test_native.py" "$TMP/m2-native" "$TMP/fixture/helper_fixture.py" "$PYTHON"
if test -n "${D2_PG_NATIVE:-}"; then
    "$PYTHON" "$ROOT/tests/m2/native/pg_native.py" "$TMP/m2-native" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
