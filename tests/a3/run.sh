#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo 'Blood 0.0.28 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/auth/policy" "$out/src/auth/profile"
cp "$root/src/auth/policy/"*.blood "$out/src/auth/policy/"
cp "$root/src/auth/profile/profile.blood" "$out/src/auth/profile/"
python3 "$root/tests/a3/generate.py" "$root/tests/c3/fixtures.json" "$out/src/auth/policy/fixture_tests.blood"
cat > "$out/package.blood" <<'MANIFEST'
Package {
    name: "a3_fixture"
    src: "src"
    entry: "fixture.main"
    toolchain: "0.0.28"
}
MANIFEST
cat > "$out/src/main.blood" <<'MAIN'
namespace fixture
pub fn main() -> u8 { 0u8 }
MAIN
cd "$out"
blood --frozen check
blood --frozen test --engine native
blood --frozen build -o "$out/probe"
