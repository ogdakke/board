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
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/db" "$TMP/vendor/include/postgresql" "$TMP/vendor/lib"
cp -R "$ROOT/src/db/postgres" "$TMP/src/db/"
cp "$ROOT/tests/d2/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/d2/package.blood" "$ROOT/tests/d2/package.lock" "$TMP/"
# The Blood FFI build sanitizes CPATH/LIBRARY_PATH. Copy only maintained public
# headers and ABI-matched libpq runtime into contained disposable include dirs.
for h in libpq-fe.h postgres_ext.h pg_config_ext.h; do
    cp "$INCLUDE/$h" "$TMP/vendor/include/postgresql/$h"
done
cp -L "$LIB" "$TMP/vendor/lib/libpq.so"
ln -s libpq.so "$TMP/vendor/lib/libpq.so.5"
(
  cd "$TMP"
  blood pkg fetch
  blood --frozen check --all-errors
  blood --frozen build --dev --opt 0 --lto off -o "$TMP/d2"
)
LD_LIBRARY_PATH="$TMP/vendor/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$PYTHON" "$ROOT/tests/d2/fixture.py" --pg-native "$D2_PG_NATIVE" --binary "$TMP/d2"
