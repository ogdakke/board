#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${S2_PYTHON:?absolute Python venv interpreter required}"
: "${S2_WEED:?pinned SeaweedFS executable required}"
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
mkdir -p "$tmp/src/storage/s3"
cp "$root/src/storage/s3/store.blood" "$tmp/src/storage/s3/"
cp "$root/tests/s2/harness.blood" "$tmp/src/main.blood"
cp "$root/tests/s2/package.blood" "$tmp/"
(cd "$tmp"; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$tmp/s2")
S2_NATIVE="$tmp/s2" S2_HELPER="$root/src/storage/s3/helper.py" PYTHONDONTWRITEBYTECODE=1 "$S2_PYTHON" "$root/tests/s2/test_native.py"
