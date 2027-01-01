#!/bin/sh
# Build one exact-commit keyring profile fixture (build mode) or run its
# SQLite/PostgreSQL suite using the prebuilt fixture (test mode).
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
KIND=${1:?http or mcp}
BACKEND=${2:-sqlite}
case "$KIND" in http|mcp) ;; *) echo "usage: $0 http|mcp [sqlite|postgres]" >&2; exit 2 ;; esac
case "$BACKEND" in sqlite|postgres) ;; *) echo "invalid backend: $BACKEND" >&2; exit 2 ;; esac
if [ "$KIND" = http ]; then
    MAIN="$ROOT/tests/a5/http/main.blood"
    BIN_NAME=a5
    SQLITE_TEST=test_http_profiles.py
    PG_TEST=pg_http_profiles.py
else
    MAIN="$ROOT/tests/m2/native/main.blood"
    BIN_NAME=m2-native
    SQLITE_TEST=test_mcp_profiles.py
    PG_TEST=pg_mcp_profiles.py
fi

INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}

if [ "${KEYRING_BUILD_ONLY:-0}" = 1 ]; then
    : "${KEYRING_OUT:?KEYRING_OUT is required in build-only mode}"
    TMP=$(mktemp -d)
    trap 'rm -rf "$TMP"' EXIT HUP INT TERM
    BIN="$TMP/$BIN_NAME"
    sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$MAIN" "$INCLUDE" "$LIB"
    (cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$BIN")
    mkdir -p "$KEYRING_OUT"
    cp "$BIN" "$KEYRING_OUT/$BIN_NAME"
    cp "$TMP/fixture/helper_fixture.py" "$KEYRING_OUT/helper_fixture.py"
    cp "$TMP/fixture/provider.py" "$KEYRING_OUT/provider.py"
    exit 0
fi

PYTHON=$(command -v "${A2_PYTHON:-python3}")
"$PYTHON" -I -c 'import authlib, joserfc, cryptography, requests, jsonschema'
: "${KEYRING_BIN:?KEYRING_BIN is required; build the keyring fixture instead of compiling on the host}"
: "${KEYRING_HELPER:?KEYRING_HELPER is required}"
: "${KEYRING_BIN_SHA256:?KEYRING_BIN_SHA256 is required}"
test -x "$KEYRING_BIN" || { echo "run_profiles.sh: keyring $KIND fixture binary is not executable: $KEYRING_BIN" >&2; exit 1; }
test -f "$KEYRING_HELPER" || { echo "run_profiles.sh: keyring $KIND fixture helper is missing: $KEYRING_HELPER" >&2; exit 1; }
ACTUAL_SHA256=$(sha256sum "$KEYRING_BIN" | awk '{print $1}')
if [ "$ACTUAL_SHA256" != "$KEYRING_BIN_SHA256" ]; then
    echo "run_profiles.sh: refusing keyring $KIND fixture binary $KEYRING_BIN: sha256 $ACTUAL_SHA256 does not match expected $KEYRING_BIN_SHA256" >&2
    exit 1
fi
HELPER_DIR=$(CDPATH= cd -- "$(dirname -- "$KEYRING_HELPER")" && pwd)
PROVIDER=${KEYRING_PROVIDER:-$HELPER_DIR/provider.py}
test -f "$PROVIDER" || { echo "run_profiles.sh: keyring $KIND fixture provider is missing: $PROVIDER" >&2; exit 1; }
if [ "$PROVIDER" != "$HELPER_DIR/provider.py" ] && ! cmp -s "$PROVIDER" "$HELPER_DIR/provider.py"; then
    echo "run_profiles.sh: keyring $KIND fixture provider $PROVIDER does not match helper directory provider $HELPER_DIR/provider.py" >&2
    exit 1
fi
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
if [ "$BACKEND" = sqlite ]; then
    "$PYTHON" "$ROOT/tests/keyring/$SQLITE_TEST" "$KEYRING_BIN" "$KEYRING_HELPER" "$PYTHON"
else
    test -n "${D2_PG_NATIVE:-}"
    "$PYTHON" "$ROOT/tests/keyring/$PG_TEST" "$KEYRING_BIN" "$KEYRING_HELPER" "$PYTHON"
fi
