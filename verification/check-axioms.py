#!/usr/bin/env python3
"""Check exact inventory of named safety theorems and their kernel axiom output."""
import pathlib
import re
import sys

expected = {}
for line in pathlib.Path("proof-inventory.tsv").read_text().splitlines():
    if not line or line.startswith("#"):
        continue
    name, allowed_raw = line.split("\t")
    if name in expected:
        raise ValueError(f"duplicate inventory entry {name}")
    expected[name] = set() if allowed_raw == "-" else set(allowed_raw.split(","))
observed = {}
for line in pathlib.Path(sys.argv[1]).read_text().splitlines():
    match = re.fullmatch(r"'([^']+)' (does not depend on any axioms|depends on axioms: \[(.*)\])", line.strip())
    if not match:
        raise ValueError(f"unexpected audit output: {line!r}")
    name = match[1]
    if name in observed:
        raise ValueError(f"duplicate axiom report {name}")
    observed[name] = set() if match[3] is None else {a.strip() for a in match[3].split(",")}
if set(expected) != set(observed):
    raise ValueError(f"inventory mismatch: missing {set(expected)-set(observed)} extra {set(observed)-set(expected)}")
for name, actual in observed.items():
    if not actual <= expected[name]:
        raise ValueError(f"{name}: unapproved axioms {actual-expected[name]}")
print(f"Kernel axiom audit: {len(observed)} named theorem reports accepted")
