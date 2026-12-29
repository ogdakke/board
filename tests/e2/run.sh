#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import authlib, joserfc, cryptography, requests'
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$ROOT/tests/e2/main.blood" "$INCLUDE" "$LIB"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/e2")
if test -n "${E2_NATIVE_ARTIFACT_DIR:-}"; then
    mkdir -p "$E2_NATIVE_ARTIFACT_DIR/fixture"
    cp "$TMP/e2" "$E2_NATIVE_ARTIFACT_DIR/e2"
    cp "$TMP/fixture/provider.py" "$TMP/fixture/helper_fixture.py" "$E2_NATIVE_ARTIFACT_DIR/fixture/"
fi
export LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
"$PYTHON" "$ROOT/tests/e2/test_native.py" "$TMP/e2" "$TMP/fixture/helper_fixture.py" "$PYTHON"
if test -n "${D2_PG_NATIVE:-}"; then
    "$PYTHON" "$ROOT/tests/e2/pg_native.py" "$TMP/e2" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
