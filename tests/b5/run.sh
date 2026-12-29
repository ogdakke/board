#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${B5_AUTH_PYTHON:?absolute pinned A1 Python venv required}"
: "${B5_LIBPQ_INCLUDE:?directory containing libpq-fe.h required}"
: "${B5_LIBPQ_LIBRARY:?absolute installed libpq shared library required}"
: "${B5_PG_NATIVE:?pinned disposable PostgreSQL 18.7 distribution required}"
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
sh "$root/tests/fixture-runtime.sh" "$root" "$tmp" "$root/tests/d2-runtime/main.blood" "$B5_LIBPQ_INCLUDE" "$B5_LIBPQ_LIBRARY"
(cd "$tmp"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$tmp/b5")
export LD_LIBRARY_PATH="$tmp/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" B5_NATIVE="$tmp/b5" B5_AUTH_HELPER="$tmp/fixture/helper_fixture.py" PYTHONDONTWRITEBYTECODE=1
# Stock SQL oracle is separately labeled; execute native signed H1 on both.
B5_PG_NATIVE= "$B5_AUTH_PYTHON" "$root/tests/b5/sql_oracle.py" || exit 1
B5_PG_SOURCE="$root" "$B5_AUTH_PYTHON" "$root/tests/b5/sql_oracle.py" || exit 1
( unset B5_PG_NATIVE; "$B5_AUTH_PYTHON" "$root/tests/b5/test_native.py" )
"$B5_AUTH_PYTHON" "$root/tests/b5/test_native.py"
