#!/bin/sh
# Native Blood→libpq→disposable TLS/SCRAM PostgreSQL only. No user DSN.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${D2_PG_NATIVE:?path to pinned PostgreSQL 18.7 distribution with bin/ and lib/}"
PYTHON=${D2_PYTHON:-python3}
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
"$PYTHON" -c 'import psycopg'
# Exercise authenticated readiness before native fixture compilation.
"$PYTHON" "$ROOT/tests/d2/test_fixture_readiness.py" --pg-native "$D2_PG_NATIVE"
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/db" "$TMP/toolchain"
cp -R "$ROOT/src/db/postgres" "$TMP/src/db/"
cp -R "$ROOT/src/db/searchnorm" "$TMP/src/db/"
cp "$ROOT/tests/d2/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/d2/package.blood" "$ROOT/tests/d2/package.lock" "$TMP/"
cp "$ROOT/toolchain/prepare-libpq.sh" "$TMP/toolchain/"
D2_LIBPQ_INCLUDE="$INCLUDE" D2_LIBPQ_SO="$LIB" sh "$TMP/toolchain/prepare-libpq.sh"
(
  cd "$TMP"
  blood pkg fetch
  blood --frozen check --all-errors
  blood --frozen build --dev --opt 0 --lto off -o "$TMP/d2"
)
LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$PYTHON" "$ROOT/tests/d2/fixture.py" --pg-native "$D2_PG_NATIVE" --binary "$TMP/d2"
