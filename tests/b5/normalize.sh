#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
node "$root/toolchain/gen-search-unicode.mjs" --check
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
mkdir -p "$out/src/db/searchnorm"
cp "$root/src/db/searchnorm/fold.blood" "$root/src/db/searchnorm/unicode17.blood" "$out/src/db/searchnorm/"
cp "$root/tests/b5/normalize-driver.blood" "$out/src/main.blood"
printf 'Package {name:"searchnorm_fixture",src:"src",entry:"fixture.main",toolchain:"0.0.26"}\n' > "$out/package.blood"
(cd "$out"; blood --frozen check; blood --frozen build -o "$out/driver")
node "$root/tests/b5/normalize-native.mjs" "$out/driver"
