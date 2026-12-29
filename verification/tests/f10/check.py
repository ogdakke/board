#!/usr/bin/env python3
"""Model-only executable controls; not F16 independent challenge evidence."""
import json
import pathlib
import subprocess
import sys

binary = pathlib.Path(sys.argv[1]).absolute()
witnesses = [
    json.loads(line)
    for line in pathlib.Path(sys.argv[2]).read_text().splitlines()
]
assert len(witnesses) == 6
# Structural errors and unknown version must never be treated as valid proof.
unknown = dict(witnesses[0], unexpected=True)
version = dict(witnesses[0], version=5)
invalid = dict(witnesses[0], rule="unsupported-renewal-rule")
inputs = [*witnesses, unknown, version, invalid]
wire = "\n".join(json.dumps(obj, separators=(",", ":")) for obj in inputs) + "\n{\n"
result = subprocess.run([binary], input=wire, text=True, capture_output=True, timeout=30, check=True)
actual = [json.loads(line)["verdict"] for line in result.stdout.splitlines()]
expected = [
    "accepted", "rejected", "rejected", "rejected", "rejected", "contract_mismatch",
    "noncanonical_schema", "unsupported_version", "unsupported_or_invalid_schema", "invalid_json",
]
assert actual == expected, (actual, expected, result.stderr)
print(f"F10 sequential witness controls: {len(expected)}/{len(expected)} passed")
