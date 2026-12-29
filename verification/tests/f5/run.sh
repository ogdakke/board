#!/bin/sh
# Standalone checker, with F0's pinned Core in the same verification checkout.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
mkdir -p "$work/Spec"
export LEAN_PATH="$work"
lean --version
lean -o "$work/Spec/Core.olean" Spec/Core.lean
lean -o "$work/Spec/Commit.olean" Spec/Commit.lean
lean tests/f5/Examples.lean
lean tests/f5/Audit.lean > "$work/axioms.txt"
cat "$work/axioms.txt"
test "$(grep -c "^'Plasma.Commit." "$work/axioms.txt")" -eq 27
if grep 'depends on axioms:' "$work/axioms.txt" | grep -Ev '\[(propext|propext, Quot\.sound)\]$'; then
  echo "unapproved proof axiom dependency" >&2
  exit 1
fi
