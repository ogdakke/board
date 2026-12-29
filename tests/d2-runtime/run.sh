#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${D2_PG_NATIVE:?path to pinned PostgreSQL 18.7 server distribution}"
PYTHON=$(command -v "${A2_PYTHON:-python3}")
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
"$PYTHON" -I -c 'import joserfc, cryptography, requests'
"$PYTHON" -c 'import psycopg'
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/auth" "$TMP/src/db" "$TMP/src/api" "$TMP/src/events" "$TMP/fixture" "$TMP/vendor/include/postgresql" "$TMP/vendor/lib"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/trust" "$ROOT/src/auth/agents" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$ROOT/src/db/postgres" "$TMP/src/db/"
cp -R "$ROOT/src/api/admin" "$ROOT/src/api/board" "$TMP/src/api/"
cp -R "$ROOT/src/workspaces" "$ROOT/src/messages" "$ROOT/src/tasks" "$TMP/src/"
if test -d "$ROOT/src/interactions"; then cp -R "$ROOT/src/interactions" "$TMP/src/"; fi
cp -R "$ROOT/src/events/log" "$TMP/src/events/"
cp "$ROOT/tests/d2-runtime/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/d2-runtime/package.blood" "$ROOT/tests/d2-runtime/package.lock" "$TMP/"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
for h in libpq-fe.h postgres_ext.h pg_config_ext.h; do cp "$INCLUDE/$h" "$TMP/vendor/include/postgresql/$h"; done
cp -L "$LIB" "$TMP/vendor/lib/libpq.so"
ln -s libpq.so "$TMP/vendor/lib/libpq.so.5"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/pg-h1")
export LD_LIBRARY_PATH="$TMP/vendor/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$PYTHON" "$ROOT/tests/h1/test_native.py" "$TMP/pg-h1" "$TMP/fixture/helper_fixture.py" "$PYTHON"
"$PYTHON" "$ROOT/tests/d2-runtime/pg_native.py" --binary "$TMP/pg-h1" --helper "$TMP/fixture/helper_fixture.py" --python "$PYTHON" --pg-native "$D2_PG_NATIVE"
