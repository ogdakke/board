#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
lean --version | grep -q 'version 4\.19\.0, .*commit 6caaee842e94, Release'
lake --version | grep -q 'Lake version 5\.0\.0-6caaee8 (Lean version 4\.19\.0)'
python3 check-source.py
lake --wfail build Spec Spec.Leases.Examples lease-replay lease-explore
lake env lean -DwarningAsError=true tests/f0/examples.lean
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
lake env lean -DwarningAsError=true tests/f5/Examples.lean
lake env lean -DwarningAsError=true --run tests/f10/Fixtures.lean > "$work/witnesses.jsonl"
cmp "$work/witnesses.jsonl" tests/f10/witnesses.jsonl
python3 tests/f10/check.py .lake/build/bin/lease-replay "$work/witnesses.jsonl"
python3 tests/f15/check.py .lake/build/bin/lease-explore
lake env lean -DwarningAsError=true --run tests/f12/validate.lean evidence/f12/*.jsonl
python3 tests/f12/replay.py .lake/build/bin/lease-replay evidence/f12
audit="$work/axioms.txt"
lake env lean -DwarningAsError=true Spec/Audit.lean | tee "$audit"
python3 check-axioms.py "$audit"
echo "Verification quick checks pass (model evidence; native adapter replay checked separately; release gates open)"
