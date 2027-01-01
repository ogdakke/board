#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
BACKEND=${LANE_BACKEND:-all}
BUILD_ONLY=${LANE_BUILD_ONLY:-0}
if test "$BUILD_ONLY" != 1; then
    "$PYTHON" -I -c 'import authlib, joserfc, cryptography, requests'
fi
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}
if test -n "${LANE_BIN:-}"; then
    BIN=$LANE_BIN
    HELPER=${LANE_HELPER:?LANE_HELPER required with LANE_BIN}
    test -x "$BIN"
    test -f "$HELPER"
else
    TMP=$(mktemp -d)
    trap 'rm -rf "$TMP"' EXIT HUP INT TERM
    sh "$ROOT/tests/fixture-runtime.sh" "$ROOT" "$TMP" "$ROOT/tests/queue/main.blood" "$INCLUDE" "$LIB"
    (cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/queue")
    BIN="$TMP/queue"
    HELPER="$TMP/fixture/helper_fixture.py"
    if test -n "${LANE_OUT:-}"; then
        mkdir -p "$LANE_OUT"
        cp "$BIN" "$LANE_OUT/queue"
        cp "$HELPER" "$LANE_OUT/helper_fixture.py"
        cp "$TMP/fixture/provider.py" "$LANE_OUT/provider.py"
    fi
fi
if test "$BUILD_ONLY" = 1; then exit 0; fi
export LD_LIBRARY_PATH="$ROOT/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export A5_HELPER="$ROOT/src/auth/mcp/helper.py"
case "$BACKEND" in
    all|sqlite)
        "$PYTHON" "$ROOT/tests/queue/test_native.py" "$BIN" "$HELPER" "$PYTHON"
        ;;
    postgres) ;;
    *) echo "unsupported LANE_BACKEND=$BACKEND" >&2; exit 2 ;;
esac
case "$BACKEND" in
    sqlite) ;;
    all|postgres)
        if test -n "${D2_PG_NATIVE:-}"; then
            "$PYTHON" "$ROOT/tests/queue/pg_native.py" "$BIN" "$HELPER" "$PYTHON"
        elif test "$BACKEND" = postgres; then
            echo "D2_PG_NATIVE required for LANE_BACKEND=postgres" >&2; exit 2
        fi ;;
    *) exit 2 ;;
esac
