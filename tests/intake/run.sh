#!/bin/sh
# Build one SQLite+PostgreSQL native fixture and run Intake (and H1 when present).
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PYTHON=$(command -v "${A2_PYTHON:-python3}")
if test "${INTAKE_SKIP_TESTS:-0}" != "1"; then
    "$PYTHON" -I -c 'import joserfc, cryptography, requests'
fi
INCLUDE=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
LIB=${D2_LIBPQ_SO:-$(ldconfig -p 2>/dev/null | awk '/libpq\.so\.5 \(/ {print $NF; exit}')}
test -f "$LIB"
export PYTHONDONTWRITEBYTECODE=1
export BLOOD_JOBS=${BLOOD_JOBS:-1}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP/src/auth" "$TMP/src/db" "$TMP/src/api" "$TMP/src/events" "$TMP/fixture" "$TMP/toolchain"
cp -R "$ROOT/src/auth/google" "$ROOT/src/auth/accounts" "$ROOT/src/auth/policy" "$ROOT/src/auth/trust" "$ROOT/src/auth/agents" "$ROOT/src/auth/governance" "$ROOT/src/auth/tokens" "$TMP/src/auth/"
cp -R "$ROOT/src/db/sqlite" "$ROOT/src/db/searchnorm" "$ROOT/src/db/postgres" "$ROOT/src/db/migrate" "$TMP/src/db/"
cp -R "$ROOT/src/api/admin" "$ROOT/src/api/plasma" "$TMP/src/api/"
cp -R "$ROOT/src/workspaces" "$ROOT/src/messages" "$ROOT/src/typing" "$ROOT/src/schemas" "$ROOT/src/tasks" "$ROOT/src/interactions" "$TMP/src/"
cp -R "$ROOT/src/events/log" "$ROOT/src/events/delivery" "$TMP/src/events/"
cp "$ROOT/tests/intake/main.blood" "$TMP/src/main.blood"
cp "$ROOT/tests/intake/package.blood" "$ROOT/tests/intake/package.lock" "$TMP/"
cp "$ROOT/toolchain/prepare-libpq.sh" "$TMP/toolchain/"
D2_LIBPQ_INCLUDE="$INCLUDE" D2_LIBPQ_SO="$LIB" sh "$TMP/toolchain/prepare-libpq.sh"
cp "$ROOT/src/auth/google/helper.py" "$TMP/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$TMP/fixture/helper_fixture.py"
(cd "$TMP"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$TMP/intake")
if test -n "${INTAKE_OUT:-}"; then
    mkdir -p "$INTAKE_OUT"
    cp "$TMP/intake" "$INTAKE_OUT/intake"
    sha256sum "$INTAKE_OUT/intake" 2>/dev/null || true
fi
if test "${INTAKE_SKIP_TESTS:-0}" = "1"; then
    exit 0
fi
export LD_LIBRARY_PATH="$TMP/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$PYTHON" "$ROOT/tests/intake/test_native.py" "$TMP/intake" "$TMP/fixture/helper_fixture.py" "$PYTHON"
if test -f "$ROOT/tests/h1/test_native.py"; then
    "$PYTHON" "$ROOT/tests/h1/test_native.py" "$TMP/intake" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
if test -n "${D2_PG_NATIVE:-}"; then
    "$PYTHON" "$ROOT/tests/intake/pg_native.py" "$TMP/intake" "$TMP/fixture/helper_fixture.py" "$PYTHON"
fi
