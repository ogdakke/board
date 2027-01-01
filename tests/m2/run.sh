#!/bin/sh
# Native integration probe from actual M1 and M2 sources, no production auth.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
mkdir -p "$out/src/mcp/http" "$out/src/mcp/protocol" "$out/src/auth/profile"
test -f "$root/src/mcp/protocol/protocol.blood"
test -f "$root/src/auth/profile/profile.blood"
cp "$root/src/mcp/protocol/protocol.blood" "$out/src/mcp/protocol/"
cp "$root/src/mcp/http/transport.blood" "$out/src/mcp/http/"
cp "$root/src/auth/profile/profile.blood" "$out/src/auth/profile/"
cp "$here/probe.blood" "$out/src/main.blood"
cp "$here/package.blood" "$here/package.lock" "$out/"
cd "$out"
blood pkg fetch
blood --frozen check src/mcp/http/transport.blood src/main.blood
blood --frozen test --engine native -k M2
blood --frozen lint src/mcp/http/transport.blood src/main.blood
blood --frozen build -o "$out/probe"
python3 "$here/blackbox.py" "$out/probe" "$root/tests/c6/wire.json"
