#!/bin/sh
# Stage exact tracked product modules, substituting only the fixture entry.
# The shared maintained-libpq preparer verifies the actual installed public
# header closure and ABI (17+); PostgreSQL 19 no longer has pg_config_ext.h.
# Called by disposable fixture runners only; no external DSN or production data.
set -eu
root=$1
tmp=$2
main=$3
include=$4
lib=$5
mkdir -p "$tmp/fixture" "$tmp/toolchain"
cp -R "$root/src" "$tmp/"
cp "$root/tests/a5/dcr_fixture.blood" "$tmp/src/auth/mcp/dcr_fixture.blood"
rm "$tmp/src/runtime/server.blood"
cp "$main" "$tmp/src/main.blood"
cp "$root/package.blood" "$root/package.lock" "$tmp/"
cp "$root/toolchain/prepare-libpq.sh" "$tmp/toolchain/"
D2_LIBPQ_INCLUDE="$include" D2_LIBPQ_SO="$lib" sh "$tmp/toolchain/prepare-libpq.sh"
cp "$root/src/auth/google/helper.py" "$tmp/fixture/provider.py"
cp "$root/tests/a2/helper_fixture.py" "$tmp/fixture/helper_fixture.py"
