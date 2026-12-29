#!/usr/bin/env python3
"""Guardrail, not a proof of absence of every possible Lean metaprogram trick.
Disallow admitted proofs, explicit axioms, unsafe model code, native_decide,
and unreviewed changes to options weakening proof checks. Kernel axiom reports
are the actual per-theorem evidence; reviewers must audit inventory coverage.
"""
import pathlib
import re
import sys

def without_comments(src: str) -> str:
    out = []
    i = 0
    depth = 0
    while i < len(src):
        if src.startswith("/-", i):
            depth += 1
            i += 2
        elif depth and src.startswith("-/", i):
            depth -= 1
            i += 2
        elif depth:
            if src[i] == "\n":
                out.append("\n")
            i += 1
        elif src.startswith("--", i):
            end = src.find("\n", i)
            i = len(src) if end < 0 else end
        else:
            out.append(src[i])
            i += 1
    if depth:
        raise ValueError("unclosed comment")
    return "".join(out)

pattern = re.compile(r"\b(?:sorry|admit|axiom|unsafe|native_decide|set_option\s+(?:sorry|debug\.skipKernelTC))\b")
files = sorted(p for p in pathlib.Path(".").rglob("*.lean") if ".lake" not in p.parts)
errors = []
for p in files:
    text = without_comments(p.read_text())
    for line, s in enumerate(text.splitlines(), 1):
        m = pattern.search(s)
        if m:
            errors.append(f"{p}:{line}: forbidden token {m.group()}")
if errors:
    print("\n".join(errors), file=sys.stderr)
    sys.exit(1)
print(f"Source guard: {len(files)} Lean source files scanned")
