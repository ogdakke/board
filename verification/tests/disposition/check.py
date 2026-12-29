#!/usr/bin/env python3
"""Execute exact-sequential disposition fixture controls."""
import json
import pathlib
import subprocess
import sys
binary, corpus = sys.argv[1:3]
xs = [json.loads(l) for l in pathlib.Path(corpus).read_text().splitlines()]
out = subprocess.check_output([binary],input="".join(json.dumps(x["witness"])+"\n" for x in xs),text=True,timeout=30)
actual = [json.loads(l)["verdict"] for l in out.splitlines()]
assert len(actual) == len(xs)
for x,v in zip(xs,actual):
    print(x["name"],x["expected"],v)
assert actual == [x["expected"] for x in xs]
print(f"F10 exact disposition: {len(actual)}/{len(xs)} passed")
