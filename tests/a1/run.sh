#!/bin/sh
# Compiler and pinned helper dependencies must be available; tests do NOT contact Google by default.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TEMP=$(mktemp -d)
trap 'rm -rf "$TEMP"' EXIT HUP INT TERM
mkdir "$TEMP/src"
cp "$ROOT/tests/a1/native/package.blood" "$TEMP/package.blood"
cp "$ROOT/tests/a1/native/main.blood" "$TEMP/src/probe.blood"
cp "$ROOT/src/auth/google/provider.blood" "$TEMP/src/google.blood"
(cd "$TEMP" && blood --frozen check && blood --frozen build -o "$TEMP/a1-probe")
cd "$ROOT"
A1_NATIVE_PROBE="$TEMP/a1-probe" PYTHONDONTWRITEBYTECODE=1 "${A1_PYTHON:-python3}" -m unittest discover -s tests/a1 -v
