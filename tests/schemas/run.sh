#!/bin/sh
# Pure native schema/block fixture. No HTTP, DB, credentials or runtime restart.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) echo 'Blood 0.0.26 required' >&2; exit 2 ;; esac
umask 077
export BLOOD_JOBS="${BLOOD_JOBS:-1}"
OUT=$(mktemp -d)
trap 'rm -rf -- "$OUT"' EXIT HUP INT TERM
mkdir -p "$OUT/src/schemas"
cp "$ROOT/tests/schemas/package.blood" "$ROOT/tests/schemas/package.lock" "$OUT/"
cp "$ROOT/tests/schemas/main.blood" "$OUT/src/"
cp "$ROOT/src/schemas/"*.blood "$OUT/src/schemas/"
(cd "$OUT"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$OUT/schema-fixture")
node "$ROOT/tests/schemas/test.mjs" "$OUT/schema-fixture" "$@"
