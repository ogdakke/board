#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
mkdir -p "$out/src/runtime/http"
cp "$root/src/runtime/http/lifecycle.blood" "$out/src/runtime/http/"
cp "$here/probe.blood" "$out/src/main.blood"
cp "$here/package.blood" "$here/package.lock" "$out/"
cd "$out"
blood pkg fetch
blood --frozen check --all-errors
blood --frozen test --engine native
blood --frozen lint
blood --frozen build -o "$out/probe"
python3 "$here/blackbox.py" "$out/probe"
