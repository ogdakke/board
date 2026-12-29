#!/usr/bin/env python3
"""Model-only regression: never a fresh native trace or provider test."""
import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("controls",ROOT/"Challenge/Fresh/invalid_witness.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
B=ROOT/".lake/build/bin"
OLD="fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232"
NEW=m.PIN
count=0

def check(name,oracle,witness,expected):
    global count
    p=subprocess.run([str(B/oracle)],input=m.canonical(witness)+b"\n",capture_output=True,timeout=10)
    assert p.returncode==0 and not p.stderr and json.loads(p.stdout)=={"verdict":expected},name
    count+=1

def blocked(call):
    global count
    try: call()
    except ValueError: count+=1
    else: raise AssertionError("invalid input unexpectedly admitted")

for case,reason in m.REASONS.items():
    c=m.case_pair(case)
    raw=m.canonical(c)+b"\n"
    assert m.validate(case,raw,B/"current-lease-replay")["reason"]==reason
    count+=1
    good=c["positiveNeighbor"];bad=c["invalidWitness"]
    # v2 and v3 both check exact own version+contract; admissible behavior
    # proven unchanged by separate legal semantics; retag ONLY version or
    # ONLY contract is rejected. Historical bytes unchanged on disk.
    check(case,"current-lease-replay",good,"accepted")
    check(case,"current-lease-replay",bad,"rejected")
    check(case,"sealed-lease-replay",good,"unsupported_version")
    check(case,"current-lease-replay",dict(good,contractC2Sha256=OLD),"contract_mismatch")
    check(case,"current-lease-replay",dict(good,version=2),"unsupported_version")
    check(case,"sealed-lease-replay",dict(good,version=2),"contract_mismatch")
    old_good=dict(good,version=2,contractC2Sha256=OLD)
    old_bad=dict(bad,version=2,contractC2Sha256=OLD)
    check(case,"sealed-lease-replay",old_good,"accepted")
    check(case,"sealed-lease-replay",old_bad,"rejected")
    check(case,"current-lease-replay",old_good,"unsupported_version")
    # Same schema but unrelated corruption cannot produce a labelled kill.
    x=copy.deepcopy(c);x["invalidWitness"]["steps"][-1]["sample"]+=10000000
    blocked(lambda:m.validate(case,m.canonical(x)+b"\n",B/"current-lease-replay"))
    blocked(lambda:m.validate(case,raw+b" ",B/"current-lease-replay"))
    blocked(lambda:m.validate(case,raw.replace(b'"schemaVersion":1',b'"schemaVersion":1,"schemaVersion":1'),B/"current-lease-replay"))
    blocked(lambda:m.validate(case,raw,B/"sealed-lease-replay"))
    with tempfile.TemporaryDirectory() as tmp:
        fake=pathlib.Path(tmp)/"oracle"
        for output in (b'{"verdict":"rejected"}\n{"verdict":"rejected"}\n',
                       b'{"verdict":"accepted"}\n{"verdict":"invalid_json"}\n'):
            fake.write_text("#!/usr/bin/env python3\nimport sys\nsys.stdout.buffer.write("+repr(output)+")\n")
            fake.chmod(0o700)
            blocked(lambda:m.validate(case,raw,fake))

# Current disposition v3 uses exactly the previous disposition relation,
# but independent version/hash pins. Exercise positive and semantically bad
# examples from existing authored fixture only, not a purported fresh run.
p=subprocess.run(["lake","env","lean","--run","tests/disposition/Fixtures.lean"],cwd=ROOT,capture_output=True,check=True)
rows=[json.loads(line) for line in p.stdout.splitlines()]
for row in rows:
    # fixture format uses name, expected, witness; reject unsupported legacy
    # metadata cases separately via direct retag tests.
    w=row["witness"]
    if w.get("version")!=2 or w.get("contractC2Sha256")!=OLD or w.get("rule")!="nonShortening":
        continue
    want=row["expected"]
    if want not in ("accepted","rejected","inconclusive_missing_readback"):
        continue
    current=dict(w,version=3,contractC2Sha256=NEW)
    check(row["name"],"disposition-replay",w,want)
    check(row["name"],"current-disposition-replay",current,want)
    check(row["name"],"disposition-replay",current,"unsupported_version")
    check(row["name"],"current-disposition-replay",w,"unsupported_version")
    check(row["name"],"current-disposition-replay",dict(current,contractC2Sha256=OLD),"contract_mismatch")
    check(row["name"],"disposition-replay",dict(w,contractC2Sha256=NEW),"contract_mismatch")
print(f"{count}/{count} independent v3 binding/negative witness controls passed (MODEL ONLY)")
