#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${S3_AUTH_PYTHON:?absolute pinned A1/A2 Python venv required}"
: "${S3_S2_PYTHON:?absolute pinned S2 Python venv required}"
: "${S3_WEED:?pinned SeaweedFS executable required}"
: "${S3_LIBPQ_INCLUDE:?directory containing libpq-fe.h required}"
: "${S3_LIBPQ_LIBRARY:?absolute installed libpq shared library required}"
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
mkdir -p "$tmp/fixture" "$tmp/vendor/libpq/include/postgresql" "$tmp/vendor/libpq/lib"
cp -R "$root/src" "$tmp/"
rm "$tmp/src/runtime/server.blood"
for h in libpq-fe.h postgres_ext.h pg_config_ext.h; do cp "$S3_LIBPQ_INCLUDE/$h" "$tmp/vendor/libpq/include/postgresql/$h"; done
cp -L "$S3_LIBPQ_LIBRARY" "$tmp/vendor/libpq/lib/libpq.so"
ln -s libpq.so "$tmp/vendor/libpq/lib/libpq.so.5"
cp "$root/tests/s3/main.blood" "$tmp/src/main.blood"
cp "$root/package.blood" "$root/package.lock" "$tmp/"
cp "$root/src/auth/google/helper.py" "$tmp/fixture/provider.py"
cp "$root/tests/a2/helper_fixture.py" "$tmp/fixture/helper_fixture.py"
(cd "$tmp"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$tmp/s3")
LD_LIBRARY_PATH="$tmp/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" S3_NATIVE="$tmp/s3" S3_AUTH_HELPER="$tmp/fixture/helper_fixture.py" PYTHONDONTWRITEBYTECODE=1 "$S3_S2_PYTHON" "$root/tests/s3/test_native.py"
