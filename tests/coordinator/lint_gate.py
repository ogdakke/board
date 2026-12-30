"""Gate all native lint warnings except individually tracked, tested unwired ports.

These ports are not advertised or reached by the fail-closed root runtime.
Remove the matching entries when real producers connect them; never allow
security/correctness findings besides this specific pending wiring diagnostic.
"""
import json
from pathlib import Path
import subprocess
import sys

from source_lint import source_findings

findings = list(source_findings(Path(__file__).resolve().parents[2]))
for path, line, rule, message in findings:
    print(f"{path}:{line}: error {rule}: {message}", file=sys.stderr)
if findings:
    raise SystemExit(1)

allowed = set(json.loads((Path(__file__).parent / "pending-wiring.json").read_text()))
result = subprocess.run(["blood", "--frozen", "--json", "lint"], capture_output=True, text=True)
sys.stderr.write(result.stderr)
if result.returncode not in (0, 1):
    sys.stdout.write(result.stdout)
    raise SystemExit(result.returncode)
report = json.loads(result.stdout)
assert report["schema_version"] == 1
warnings = [f for f in report["findings"] if f["severity"] in ("error", "warning")]
assert len(warnings) == report["warnings"] + report["errors"]
unexpected = []
observed = set()
for finding in report["findings"]:
    label = finding["def_name"]
    print(f'{finding["severity"]} {finding["rule"]}: {label}: {finding["message"]}')
    if finding["severity"] == "warning" and finding["rule"] == "unwired_export" and label in allowed:
        observed.add(label)
    elif finding["severity"] in ("error", "warning"):
        unexpected.append(finding)
assert not unexpected, "unapproved lint findings"
assert result.returncode == (1 if warnings else 0), "unexpected lint exit"
assert observed == allowed, f"stale pending-wiring list: {sorted(allowed - observed)}"
print(f"Lint gate: {len(observed)} explicitly tracked unfinished integration ports, no other warnings/errors")
