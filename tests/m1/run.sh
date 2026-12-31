#!/bin/sh
# Builds actual M1 source and the synthetic fixture driver as a separate package.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo 'Blood 0.0.28 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/mcp/protocol"
cp "$root/src/mcp/protocol/protocol.blood" "$out/src/mcp/protocol/protocol.blood"
cp "$root/tests/m1/driver.blood" "$out/src/main.blood"
cat > "$out/package.blood" <<'MANIFEST'
Package {
    name: "m1_fixture"
    src: "src"
    entry: "fixture.main"
    toolchain: "0.0.28"
}
MANIFEST
(
    cd "$out"
    blood --frozen check
    blood --frozen build -o "$out/driver"
)
wire=${M1_C6_WIRE:-"$root/tests/c6/wire.json"}
python3 "$root/tests/m1/wire_probe.py" "$out/driver" "$wire" "$@"
