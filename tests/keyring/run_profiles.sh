#!/bin/sh
# Build one disposable profile fixture and run its keyring SQLite/PostgreSQL suite.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
KIND=${1:?http or mcp}
BACKEND=${2:-sqlite}
case "$KIND" in http|mcp) ;; *) echo "usage: $0 http|mcp [sqlite|postgres]" >&2; exit 2 ;; esac
case "$BACKEND" in sqlite|postgres) ;; *) echo "invalid backend" >&2; exit 2 ;; esac
PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import authlib, joserfc, cryptography, requests'
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
if [ "$KIND" = http ]; then
    MAIN="$ROOT/tests/a5/http/main.blood"
    BIN="$TMP/a5"
    SQLITE_TEST=test_http_profiles.py
    PG_TEST=pg_http_profiles.py
else
    MAIN="$ROOT/tests/m2/native/main.blood"
    BIN="$TMP/m2-native"
    SQLITE_TEST=test_mcp_profiles.py
    PG_TEST=pg_mcp_profiles.py
fi
sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$MAIN" "$INCLUDE" "$LIB"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$BIN")
export LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
if [ "$BACKEND" = sqlite ]; then
    "$PYTHON" "$ROOT/tests/keyring/$SQLITE_TEST" "$BIN" "$TMP/fixture/helper_fixture.py" "$PYTHON"
else
    test -n "${D2_PG_NATIVE:-}"
    "$PYTHON" "$ROOT/tests/keyring/$PG_TEST" "$BIN" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
