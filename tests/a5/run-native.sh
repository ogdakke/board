#!/bin/sh
set -eu
py=${1:?absolute Python venv path}
root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
mkdir -p "$tmp/src/auth/mcp"
cp "$root/src/auth/mcp/provider.blood" "$tmp/src/auth/mcp/"
cp "$root/tests/a5/native/main.blood" "$tmp/src/"
cat > "$tmp/package.blood" <<'SPEC'
Package {
 name: "a5_probe"
 src: "src"
 entry: "a5_probe.main"
 toolchain: "0.0.26"
}
SPEC
cd "$tmp"
blood --frozen check --all-errors
blood --frozen build
helper="$root/src/auth/mcp/helper.py"
meta=$(echo '{}' | ./a5_probe "$py" "$helper" metadata unavailable)
"$py" -c 'import json,sys; assert json.loads(sys.argv[1])["resource"]=="https://board.example.test/mcp"' "$meta"
query='{"raw_query":"response_type=code&client_id=dcr1-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2Fcallback&scope=board%3Aread&state=state&resource=https%3A%2F%2Fboard.example.test%2Fmcp&code_challenge=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&code_challenge_method=S256"}'
preview=$(echo "$query" | ./a5_probe "$py" "$helper" preview fixture)
"$py" -c 'import json,sys; assert json.loads(sys.argv[1])["client_id"]=="dcr1-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"' "$preview"
test "$(echo "$query" | ./a5_probe "$py" "$helper" preview unavailable)" = AUTH_UNAVAILABLE
echo "native A5 probe passed"
