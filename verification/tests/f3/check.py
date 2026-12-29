"""F3 fail-closed own-scope audit plus independently authored witness corpus."""
import hashlib, json, pathlib, re, subprocess, sys
P=pathlib.Path
lean,build=sys.argv[1:]; build=P(build)
sources={"Spec/Identity.lean":"Plasma.Identity","Spec/Identity/Replay.lean":"Plasma.Identity.Replay","tests/f3/Fixtures.lean":"Plasma.Identity.Fixtures"}
named=set()
for path,ns in sources.items():
    text=P(path).read_text()
    assert not re.search(r'(?m)^\s*(axiom|unsafe|partial|sorry|admit)\b|\b(native_decide|sorryAx)\b',text),path
    named.update(ns+"."+x for x in re.findall(r"^theorem ([A-Za-z0-9_]+)",text,re.M))
expected={}
for line in P("tests/f3/proof-inventory.tsv").read_text().splitlines():
    if line and not line.startswith("#"):
        name,axioms=line.split("\t");assert name not in expected
        expected[name]=set() if axioms=="-" else set(axioms.split(","))
observed={}
for line in (build/"audit.txt").read_text().splitlines():
    m=re.fullmatch(r"'([^']+)' (?:does not depend on any axioms|depends on axioms: \[(.*)\])",line)
    assert m,line
    assert m[1] not in observed
    observed[m[1]]=set(m[2].replace(" ","").split(",")) if m[2] else set()
assert set(observed)==set(expected)==named
for name,axioms in observed.items():assert axioms<=expected[name] and axioms<={"propext","Quot.sound"},(name,axioms)
cases=[json.loads(line) for line in (build/"corpus.jsonl").read_text().splitlines()]
w=[json.dumps(c["witness"],separators=(",",":")) for c in cases]
# Raw hostile schema cases outside model fixtures.
duplicate='{"version":1,"version":2}'
noncanonical=json.dumps({**cases[0]["witness"],"ignored":"no"})
unsupported=w[0].replace('"operation":"messageEditSelf"','"operation":"unknownOperation"',1)
assert unsupported!=w[0]
nested=w[0].replace('"tx":1','"tx":1,"tx":2',1)
assert nested!=w[0]
w.extend([duplicate,noncanonical,'{"version":1}',unsupported,nested])
names=[c["name"] for c in cases]+["duplicate-field rejection","extra-field rejection","missing fields","unknown operation rejection","nested duplicate field"]
want=[c["expected"] for c in cases]+["invalid_json","noncanonical_schema","unsupported_or_invalid_schema","unsupported_or_invalid_schema","invalid_json"]
r=subprocess.run([lean,"--run","tests/f3/OracleMain.lean"],input="\n".join(w)+"\n",text=True,capture_output=True,timeout=60)
assert r.returncode==0,(r.returncode,r.stderr)
got=[json.loads(l)["verdict"] for l in r.stdout.splitlines()]
assert len(got)==len(want)
for name,a,e in zip(names,got,want):assert a==e,(name,a,e)
result=[{"name":n,"expected":e,"observed":a} for n,e,a in zip(names,want,got)]
print(f"F3 kernel audit: {len(observed)} theorem reports accepted; {len(result)} oracle cases passed")
print("generated corpus sha256:",hashlib.sha256((build/"corpus.jsonl").read_bytes()).hexdigest())
if __import__("os").environ.get("F3_CAPTURE_RESULTS"):
    path=P(__import__("os").environ["F3_CAPTURE_RESULTS"]);path.mkdir(exist_ok=True,parents=True)
    (path/"verdicts.json").write_text(json.dumps(result,indent=2)+"\n")
    (path/"audit.txt").write_text((build/"audit.txt").read_text())
    (path/"corpus-sha256.txt").write_text(hashlib.sha256((build/"corpus.jsonl").read_bytes()).hexdigest()+"\n")
