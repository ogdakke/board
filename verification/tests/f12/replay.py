#!/usr/bin/env python3
"""Replay stored actual adapter witness & actual comparator-mutant observation.
Does not claim to rerun the native binary or validate every recorded operation.
"""
import hashlib
import json
import pathlib
import subprocess
import sys

binary = pathlib.Path(sys.argv[1]).absolute()
evidence = pathlib.Path(sys.argv[2])
manifest = json.loads((evidence / "manifest.json").read_text())
for name, sha in manifest["results"].items():
    assert hashlib.sha256((evidence / name).read_bytes()).hexdigest() == sha, name
names = ["actual-single-claim.witness.json", "mutant-expiry.witness.json"]
wire = "\n".join(json.dumps(json.loads((evidence / n).read_text()), separators=(",", ":")) for n in names) + "\n"
p = subprocess.run([binary], input=wire, text=True, capture_output=True, timeout=30, check=True)
actual = [json.loads(line)["verdict"] for line in p.stdout.splitlines()]
assert actual == ["accepted", "rejected"], actual
print("F12 exact stored actual adapter single claim witness accepted; actual expiry-mutant witness rejected")
