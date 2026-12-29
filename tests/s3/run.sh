#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${S3_AUTH_PYTHON:?absolute pinned A1/A2 Python venv required}"
: "${S3_S2_PYTHON:?absolute pinned S2 Python venv required}"
: "${S3_WEED:?pinned SeaweedFS executable required}"
: "${S3_PG_NATIVE:?pinned disposable PostgreSQL 18.7 distribution required}"
: "${S3_LIBPQ_INCLUDE:?directory containing libpq-fe.h required}"
: "${S3_LIBPQ_LIBRARY:?absolute installed libpq shared library required}"
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
sh "$root/tests/fixture-runtime.sh" "$root" "$tmp" "$root/tests/s3/main.blood" "$S3_LIBPQ_INCLUDE" "$S3_LIBPQ_LIBRARY"
(cd "$tmp"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$tmp/s3")
export LD_LIBRARY_PATH="$tmp/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" S3_NATIVE="$tmp/s3" S3_AUTH_HELPER="$tmp/fixture/helper_fixture.py" PYTHONDONTWRITEBYTECODE=1
( unset S3_PG_NATIVE; "$S3_S2_PYTHON" "$root/tests/s3/test_native.py" )
"$S3_S2_PYTHON" "$root/tests/s3/test_native.py"
