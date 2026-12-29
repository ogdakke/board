#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
lean --version | grep -q 'version 4\.19\.0, .*commit 6caaee842e94, Release'
lake --version | grep -q 'Lake version 5\.0\.0-6caaee8 (Lean version 4\.19\.0)'
python3 check-source.py
lake --wfail build Spec Spec.Leases.Examples Spec.Leases.SealedExpiryExamples History Challenge lease-replay lease-explore sealed-lease-replay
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
python3 tests/f11/run.py evidence/f12/claim-race.jsonl
export PYTHONDONTWRITEBYTECODE=1
python3 tests/f16/run.py .lake/build/bin/lease-replay "$work/f16"
python3 tests/f16/history.py "$PWD" .lake/build/bin/lease-replay "$work/f16" cc22b62befdb22e8eeffea264a48afc8324521ef
python3 tests/f16/amendment.py .lake/build/bin/lease-replay "$work/f16"
cmp "$work/f16/lease-corpus.jsonl" evidence/f16/lease-corpus.jsonl
cmp "$work/f16/history-corpus.jsonl" evidence/f16/history-corpus.jsonl
cmp "$work/f16/expiry-amendment-corpus.jsonl" evidence/f16/expiry-amendment-corpus.jsonl
python3 tests/f10/sealed.py .lake/build/bin/sealed-lease-replay evidence/f16/expiry-amendment-corpus.jsonl
lake env lean -DwarningAsError=true --run Challenge/F16AmendedReplay.lean evidence/f16/expiry-amendment-corpus.jsonl
python3 tests/f16/amendment_frozen.py .lake/build/bin/sealed-lease-replay .lake/build/bin/lease-replay "$work/f16"
audit="$work/axioms.txt"
lake env lean -DwarningAsError=true Spec/Audit.lean | tee "$audit"
python3 check-axioms.py "$audit"
echo "Verification quick checks pass (model evidence; native adapter replay checked separately; release gates open)"
