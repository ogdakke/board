"""Known-commit v2 gate. Only envelope version changes in independent corpus."""
import copy
import json
import pathlib
import subprocess
import sys

binary, corpus = sys.argv[1:3]
rows = [json.loads(line) for line in pathlib.Path(corpus).read_text().splitlines()]
witnesses = [dict(x["witness"], version=2) for x in rows]
bad_rule = dict(copy.deepcopy(witnesses[0]), rule="reset")
old_pin = dict(copy.deepcopy(witnesses[0]), contractC2Sha256="ada7b96d08109bcd4d306e1733839dfb3822fb81d59e6a4831b8c9371802951e")
cases = witnesses + [bad_rule, old_pin, rows[0]["witness"]]
expected = [x["newOracleExpected"] for x in rows] + ["contract_mismatch","contract_mismatch","unsupported_version"]
names = [x["name"] for x in rows] + ["wrong-renewal-rule","old-contract-pin","old-envelope-version"]
out = subprocess.check_output([binary], input="".join(json.dumps(w)+"\n" for w in cases), text=True, timeout=30)
actual = [json.loads(line)["verdict"] for line in out.splitlines()]
assert len(actual) == len(expected)
for name, e, a in zip(names, expected, actual):
    print(name, a, "PASS" if a == e else "FAIL")
assert actual == expected
print(f"F10 v2: {len(actual)}/{len(expected)} known-commit controls passed")
