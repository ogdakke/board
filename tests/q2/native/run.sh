#!/bin/sh
# Builds actual D1 source into independent Q2 fixture; no stubs.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../../.." && pwd)
source_root=${Q2_D1_SOURCE_ROOT:-"$root"}
out=${1:-}
[ -n "$out" ] || { echo "usage: $0 ABSOLUTE_OUTPUT_PATH" >&2; exit 2; }
case "$out" in /*) ;; *) echo "absolute output required" >&2; exit 2 ;; esac
[ -f "$source_root/src/db/sqlite/transaction.blood" ] || { echo "NOT_RUN: actual D1 source missing" >&2; exit 3; }
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo "Blood 0.0.28 required" >&2; exit 2 ;; esac
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$temp/src/auth" "$temp/src/db"
cp -R "$source_root/src/auth/profile" "$temp/src/auth/"
cp "$here/package.blood" "$here/package.lock" "$temp/"
cp "$here/main.blood" "$temp/src/"
cp -R "$source_root/src/db/sqlite" "$temp/src/db/"
if [ -d "$source_root/src/db/searchnorm" ]; then cp -R "$source_root/src/db/searchnorm" "$temp/src/db/"; fi
(cd "$temp" && blood pkg fetch && blood --frozen check && blood --frozen build -o "$out")
