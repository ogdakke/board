#!/usr/bin/env python3
"""Check all enumerated paths and expected denominator for initial alphabet."""
import json
import subprocess
import sys
p = subprocess.run([sys.argv[1]], capture_output=True, text=True, timeout=30, check=True)
d = json.loads(p.stdout)
assert d["modelOnly"] is True and d["rule"] == "nonShortening"
assert len(d["alphabet"]) == 13 and d["depth"] == 4
stats = d["stats"]
assert stats["transitions"] == sum(13**n for n in range(1, 5))
assert stats["leaves"] == 13**4
assert stats["accepted"] + stats["denied"] == stats["transitions"]
assert stats["accepted"] > 0 and stats["denied"] > 0
assert stats["firstFailure"] is None
print("F15 initial finite model exploration:", stats)
