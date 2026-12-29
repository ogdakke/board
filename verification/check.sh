#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
lean --version | grep -q 'version 4\.19\.0, .*commit 6caaee842e94, Release'
lake --version | grep -q 'Lake version 5\.0\.0-6caaee8 (Lean version 4\.19\.0)'
python3 check-source.py
lake build
lake env lean -DwarningAsError=true tests/f0/examples.lean
audit="$(mktemp)"
trap 'rm -f "$audit"' EXIT
lake env lean -DwarningAsError=true Spec/Audit.lean | tee "$audit"
python3 check-axioms.py "$audit"
echo "F0 quick checks pass (model/core evidence only; release gates open)"
