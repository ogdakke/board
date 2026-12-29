#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
: "${LEAN:=lean}"
test "$("$LEAN" --version | sed -n 's/^Lean (version 4\.19\.0,.*$/4.19.0/p')" = 4.19.0
build="$(mktemp -d)"
trap 'rm -rf "$build"' EXIT
mkdir -p "$build"/Spec "$build"/F2
"$LEAN" -o "$build/Spec/Core.olean" Spec/Core.lean
export LEAN_PATH="$build"
"$LEAN" -o "$build/Spec/Dependencies.olean" Spec/Dependencies.lean
"$LEAN" -o "$build/F2/Examples.olean" F2/Examples.lean
"$LEAN" F2/Audit.lean > "$build/audit.txt"
python3 - "$build/audit.txt" <<'PY'
import pathlib, re, sys
expected={}
for line in pathlib.Path("F2/proof-inventory.tsv").read_text().splitlines():
    if line and not line.startswith("#"):
        name, axioms=line.split("\t")
        assert name not in expected
        expected[name]=set() if axioms=="-" else set(axioms.split(","))
observed={}
for line in pathlib.Path(sys.argv[1]).read_text().splitlines():
    m=re.fullmatch(r"'([^']+)' (?:does not depend on any axioms|depends on axioms: \[(.*)\])",line)
    assert m, line
    assert m[1] not in observed
    observed[m[1]]=set(m[2].replace(" ","").split(",")) if m[2] else set()
assert set(observed)==set(expected),(set(observed)-set(expected),set(expected)-set(observed))
for name, axioms in observed.items():
    assert axioms<=expected[name] and axioms<={"propext","Quot.sound"},(name,axioms)
print(f"F2 kernel audit: {len(observed)} theorem reports accepted")
PY
python3 check-source.py
