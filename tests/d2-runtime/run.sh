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
sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$ROOT/tests/d2-runtime/main.blood" "$INCLUDE" "$LIB"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/pg-h1")
export LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$PYTHON" "$ROOT/tests/h1/test_native.py" "$TMP/pg-h1" "$TMP/fixture/helper_fixture.py" "$PYTHON"
"$PYTHON" "$ROOT/tests/d2-runtime/pg_native.py" --binary "$TMP/pg-h1" --helper "$TMP/fixture/helper_fixture.py" --python "$PYTHON" --pg-native "$D2_PG_NATIVE"
