#!/bin/sh
# Compile exact production S1 source with a standalone test package; no root manifest edits.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo 'Blood 0.0.28 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$work/src/storage/local"
cp "$root/src/storage/local/store.blood" "$root/src/storage/local/posix.c" "$work/src/storage/local/"
cp "$here/harness.blood" "$work/src/main.blood"
cp "$here/package.blood" "$work/package.blood"
(
    cd "$work"
    blood --db "$work/compiler-db" check --all-errors
    blood --db "$work/compiler-db" lint
    blood --db "$work/compiler-db" build --dev -o "$work/s1-dev"
    S1_NATIVE="$work/s1-dev" python3 -m unittest discover -s "$here" -p 'test_*.py' -v
    blood --db "$work/compiler-db" build -o "$work/s1-release"
    S1_NATIVE="$work/s1-release" python3 -m unittest discover -s "$here" -p 'test_*.py' -v
)
