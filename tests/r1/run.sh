#!/bin/sh
# Native test runner: exact R1 production source with isolated probe entry.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
fixture=${1:-"$root/tests/c7/config-cases.json"}
[ -f "$fixture" ] || { echo "C7 v1.0.1 config fixture is required" >&2; exit 2; }
# Absolute path because the compile happens in a temporary directory.
fixture=$(CDPATH= cd -- "$(dirname -- "$fixture")" && pwd)/$(basename -- "$fixture")
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo 'Blood 0.0.28 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/runtime/config"
cp "$here/package.blood" "$here/package.lock" "$out/"
cp "$here/probe.blood" "$out/src/main.blood"
cp "$root/src/runtime/config/"*.blood "$out/src/runtime/config/"
(
    cd "$out"
    blood pkg fetch
    blood --frozen check
    blood --frozen test --engine native
    blood --frozen lint
    blood --frozen build -o "$out/config-probe"
)
python3 "$here/config_probe.py" "$out/config-probe" "$fixture"
