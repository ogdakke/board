#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
: "${LEAN:=lean}"
test "$("$LEAN" --version | sed -n 's/^Lean (version 4\.19\.0,.*$/4.19.0/p')" = 4.19.0
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
mkdir -p "$D/Spec/Identity" "$D/tests/f3"
export LEAN_PATH="$D"
"$LEAN" -o "$D/Spec/Core.olean" Spec/Core.lean
"$LEAN" -o "$D/Spec/StrictJson.olean" Spec/StrictJson.lean
"$LEAN" -o "$D/Spec/Identity.olean" Spec/Identity.lean
"$LEAN" -o "$D/Spec/Identity/Replay.olean" Spec/Identity/Replay.lean
"$LEAN" -o "$D/tests/f3/Fixtures.olean" tests/f3/Fixtures.lean
"$LEAN" tests/f3/Audit.lean > "$D/audit.txt"
"$LEAN" --run tests/f3/Fixtures.lean > "$D/corpus.jsonl"
python3 tests/f3/check.py "$LEAN" "$D"
