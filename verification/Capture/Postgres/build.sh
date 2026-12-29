#!/bin/sh
# Usage: build.sh exact-product-repo output-dir libpq-include libpq-so. Caller holds native build lock.
set -eu
[ "$#" = 4 ]
ROOT=$(cd "$1" && pwd)
OUT=$(mkdir -p "$2" && cd "$2" && pwd)
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test "$(git -C "$ROOT" rev-parse HEAD)" = e556e7663284e07bf9598735b622b7b4d881d35d
test -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)"
test ! -e "$OUT/build"
D="$OUT/build"
mkdir -p "$D/src/auth" "$D/src/db" "$D/src/api" "$D/src/events" "$D/fixture" "$D/vendor/include/postgresql" "$D/vendor/lib"
for module in google accounts policy trust agents; do cp -R "$ROOT/src/auth/$module" "$D/src/auth/"; done
for module in sqlite postgres; do cp -R "$ROOT/src/db/$module" "$D/src/db/"; done
for module in admin board; do cp -R "$ROOT/src/api/$module" "$D/src/api/"; done
for module in workspaces messages tasks interactions; do cp -R "$ROOT/src/$module" "$D/src/"; done
cp -R "$ROOT/src/events/log" "$D/src/events/"
cp "$ROOT/tests/b4/main.blood" "$D/src/main.blood"
cp "$ROOT/tests/d2-runtime/package.blood" "$ROOT/tests/d2-runtime/package.lock" "$D/"
cp "$ROOT/src/auth/google/helper.py" "$D/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$D/fixture/helper_fixture.py"
for h in libpq-fe.h postgres_ext.h pg_config_ext.h; do cp "$3/$h" "$D/vendor/include/postgresql/$h"; done
cp -L "$4" "$D/vendor/lib/libpq.so"
ln -s libpq.so "$D/vendor/lib/libpq.so.5"
python3 "$HERE/fixture.py" "$D"
export BLOOD_JOBS=1
(cd "$D"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$OUT/pg-b4")
