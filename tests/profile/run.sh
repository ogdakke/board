#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) echo 'Blood 0.0.26 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/auth/profile"
cp "$ROOT/src/auth/profile/model.blood" "$out/src/auth/profile/"
python3 "$ROOT/tests/profile/generate.py" "$ROOT/tests/profile/vectors.json" "$out/src/auth/profile/fixture_tests.blood"
cat > "$out/package.blood" <<'MANIFEST'
Package {
    name: "profile_fixture"
    src: "src"
    entry: "fixture.main"
    toolchain: "0.0.26"
}
MANIFEST
cat > "$out/src/main.blood" <<'MAIN'
namespace fixture
pub fn main() -> u8 { 0u8 }
MAIN
cd "$out"
blood --frozen check --all-errors
blood --frozen test --engine native
