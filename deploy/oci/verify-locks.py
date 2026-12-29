"""Validate private wheel hash lock against exact source dependency pin set."""
import re
import sys
from pathlib import Path
src, lock = map(Path, sys.argv[1:])
def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()
def pins(path, hashes=False):
    found={}
    for line in path.read_text().splitlines():
        line=line.split("#",1)[0].strip()
        if not line: continue
        chunks=line.split()
        m=re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s=]+)",chunks[0])
        if not m or (not hashes and len(chunks)!=1):
            raise SystemExit("unreviewed requirement syntax")
        if hashes and (len(chunks)<2 or any(not re.fullmatch(r"--hash=sha256:[0-9a-f]{64}",c) for c in chunks[1:])):
            raise SystemExit("unhashed requirement")
        name,version=canonical(m[1]),m[2]
        if name in found: raise SystemExit("duplicate pin")
        found[name]=version
    return found
if pins(src)!=pins(lock,True): raise SystemExit("dependency lock differs from exact application pins; review update required")
print("exact dependency lock verified")
