#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
: "${LEAN:=lean}"
test "$("$LEAN" --version | sed -n 's/^Lean (version 4\.19\.0,.*$/4.19.0/p')" = 4.19.0
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
mkdir -p "$D/Spec/Blobs" "$D/tests/f9"
export LEAN_PATH="$D"
"$LEAN" -o "$D/Spec/Core.olean" Spec/Core.lean
"$LEAN" -o "$D/Spec/StrictJson.olean" Spec/StrictJson.lean
"$LEAN" -o "$D/Spec/Blobs.olean" Spec/Blobs.lean
"$LEAN" -o "$D/Spec/Blobs/Replay.olean" Spec/Blobs/Replay.lean
"$LEAN" -o "$D/tests/f9/Fixtures.olean" tests/f9/Fixtures.lean
"$LEAN" tests/f9/Audit.lean > "$D/audit.txt"
"$LEAN" --run tests/f9/Fixtures.lean > "$D/corpus.jsonl"
python3 tests/f9/check.py "$LEAN" "$D"
