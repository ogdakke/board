#!/bin/sh
# Usage: build.sh exact-product-repo output-dir. Caller holds native build lock.
set -eu
[ "$#" = 2 ]
ROOT=$(cd "$1" && pwd)
OUT=$(mkdir -p "$2" && cd "$2" && pwd)
test "$(git -C "$ROOT" rev-parse HEAD)" = ac639dc41926e93a6ca7295c808ec12e7a449365
test -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)"
test ! -e "$OUT/build"
D="$OUT/build"
mkdir -p "$D/src/auth" "$D/src/db" "$D/src/events" "$D/fixture"
for module in google accounts policy trust agents; do cp -R "$ROOT/src/auth/$module" "$D/src/auth/"; done
cp -R "$ROOT/src/db/sqlite" "$D/src/db/"
for module in workspaces messages tasks interactions; do cp -R "$ROOT/src/$module" "$D/src/"; done
cp -R "$ROOT/src/events/log" "$D/src/events/"
cp "$ROOT/tests/b4/main.blood" "$D/src/main.blood"
cp "$ROOT/tests/b4/package.blood" "$ROOT/tests/b4/package.lock" "$D/"
cp "$ROOT/src/auth/google/helper.py" "$D/fixture/provider.py"
cp "$ROOT/tests/a2/helper_fixture.py" "$D/fixture/helper_fixture.py"
python3 "$ROOT/tests/b4/inject_clock_fixture.py" "$D/src/db/sqlite/transaction.blood"
export BLOOD_JOBS=1
(cd "$D"; blood pkg fetch; blood --frozen check; blood --frozen build --dev --opt 0 --lto off -o "$OUT/b4")
