#!/bin/sh
# probe-only no-op marker: measure parallel fixture build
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
sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$ROOT/tests/queue/main.blood" "$INCLUDE" "$LIB"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/queue")
export LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
"$PYTHON" "$ROOT/tests/queue/test_native.py" "$TMP/queue" "$TMP/fixture/helper_fixture.py" "$PYTHON"
if test -n "${D2_PG_NATIVE:-}"; then
    "$PYTHON" "$ROOT/tests/queue/pg_native.py" "$TMP/queue" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
