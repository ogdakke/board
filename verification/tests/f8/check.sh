#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
lean --version | grep -q 'version 4\.19\.0, .*commit 6caaee842e94, Release'
lake --wfail build Spec.Protocol.Examples
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
lake env lean -DwarningAsError=true tests/f8/Audit.lean > "$work/audit.txt"
lake env lean -DwarningAsError=true --run tests/f8/Explore.lean > "$work/trace.jsonl"
python3 tests/f8/check.py "$work/trace.jsonl" > "$work/report.json"
cmp "$work/report.json" evidence/f8/explore.json
sha256sum "$work/trace.jsonl" | cut -d' ' -f1 | cmp - evidence/f8/corpus-sha256.txt
python3 - "$work/audit.txt" <<'PY'
import pathlib,re,sys
p=pathlib.Path
wanted={n:set(a.split(',')) if a!='-' else set() for n,a in [l.split('\t') for l in p('tests/f8/proof-inventory.tsv').read_text().splitlines() if l and not l.startswith('#')]}
named={ns+'.'+n for file,ns in [('Spec/Protocol.lean','Plasma.Protocol'),('Spec/Protocol/Examples.lean','Plasma.Protocol.Examples')] for n in re.findall(r'^theorem (\w+)',p(file).read_text(),re.M)}
actual={}
for l in p(sys.argv[1]).read_text().splitlines():
 m=re.fullmatch(r"'([^']+)' (?:does not depend on any axioms|depends on axioms: \[(.*)\])",l);assert m and m[1] not in actual,l
 actual[m[1]]=set(m[2].replace(' ','').split(',')) if m[2] else set()
assert named==set(actual)==set(wanted) and len(actual)==79
assert all(axioms <= wanted[n] and axioms <= {'propext','Quot.sound'} for n,axioms in actual.items())
print('F8: 79 exact named kernel reports, 3200 registry cases, five rejected projected mutations, actual illustrative C6 fixture bytes')
PY
