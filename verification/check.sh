#!/usr/bin/env bash
set -euo pipefail
trap 'printf "Verification failed at check.sh line %s\n" "$LINENO" >&2' ERR
cd "$(dirname "$0")"
lean --version | grep -q 'version 4\.19\.0, .*commit 6caaee842e94, Release'
lake --version | grep -q 'Lake version 5\.0\.0-6caaee8 (Lean version 4\.19\.0)'
python3 check-source.py
lake --wfail build Spec Spec.Leases.Examples Spec.Leases.SealedExpiryExamples Spec.Delivery.Examples Spec.Progress.Examples Spec.Protocol.Examples History Challenge F2 F3Fixtures F9Fixtures lease-replay lease-explore sealed-lease-replay disposition-replay message-replay browser-message-replay browser-uncertain-replay current-lease-replay current-disposition-replay
lake env lean -DwarningAsError=true tests/f0/examples.lean
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
lake env lean -DwarningAsError=true tests/f5/Examples.lean
lake env lean -DwarningAsError=true --run tests/f10/Fixtures.lean > "$work/witnesses.jsonl"
cmp "$work/witnesses.jsonl" tests/f10/witnesses.jsonl
python3 tests/f10/check.py .lake/build/bin/lease-replay "$work/witnesses.jsonl"
python3 tests/f15/check.py .lake/build/bin/lease-explore
lake env lean -DwarningAsError=true --run tests/f12/validate.lean evidence/f12/*.jsonl
python3 tests/f12/replay.py .lake/build/bin/lease-replay evidence/f12
lake env lean -DwarningAsError=true --run tests/f12/validate.lean evidence/f12-sealed/*.jsonl
python3 tests/f12/replay-sealed.py .lake/build/bin/sealed-lease-replay .lake/build/bin/lease-replay evidence/f12-sealed
python3 tests/f11/run.py evidence/f12/claim-race.jsonl
export PYTHONDONTWRITEBYTECODE=1
python3 tests/f16/run.py .lake/build/bin/lease-replay "$work/f16"
python3 tests/f16/history.py "$PWD" .lake/build/bin/lease-replay "$work/f16" cc22b62befdb22e8eeffea264a48afc8324521ef
python3 tests/f16/amendment.py .lake/build/bin/lease-replay "$work/f16"
cmp "$work/f16/lease-corpus.jsonl" evidence/f16/lease-corpus.jsonl
cmp "$work/f16/history-corpus.jsonl" evidence/f16/history-corpus.jsonl
cmp "$work/f16/expiry-amendment-corpus.jsonl" evidence/f16/expiry-amendment-corpus.jsonl
python3 tests/f10/sealed.py .lake/build/bin/sealed-lease-replay evidence/f16/expiry-amendment-corpus.jsonl
lake env lean -DwarningAsError=true --run Challenge/F16AmendedReplay.lean evidence/f16/expiry-amendment-corpus.jsonl
python3 tests/f16/amendment_frozen.py .lake/build/bin/sealed-lease-replay .lake/build/bin/lease-replay "$work/f16"
lake env lean -DwarningAsError=true --run tests/disposition/Fixtures.lean > "$work/disposition.jsonl"
cmp "$work/disposition.jsonl" tests/disposition/witnesses.jsonl
python3 tests/disposition/check.py .lake/build/bin/disposition-replay "$work/disposition.jsonl"
mkdir "$work/sealed-capture"
cp evidence/f12-sealed/sealed-expiry.jsonl evidence/f12-sealed/sealed-expiry.witness.json "$work/sealed-capture/"
python3 Capture/B4SQLite/disposition.py "$work/sealed-capture" "$PWD/.lake/build/bin/disposition-replay"
cmp "$work/sealed-capture/sealed-expiry.disposition.witness.json" evidence/f12-sealed/sealed-expiry.disposition.witness.json
echo "F12 actual sealed disposition capture: five-step candidate accepted"
lake env lean -DwarningAsError=true --run tests/f12/validate.lean evidence/f13/*.jsonl
python3 tests/f13-replay.py .lake/build/bin/sealed-lease-replay .lake/build/bin/lease-replay evidence/f13
mkdir "$work/pg-sealed-capture"
cp evidence/f13/sealed-expiry.jsonl evidence/f13/sealed-expiry.witness.json "$work/pg-sealed-capture/"
python3 Capture/Postgres/disposition.py "$work/pg-sealed-capture" "$PWD/.lake/build/bin/disposition-replay"
cmp "$work/pg-sealed-capture/sealed-expiry.disposition.witness.json" evidence/f13/sealed-expiry.disposition.witness.json
echo "F13 actual PG sealed disposition capture: five-step candidate accepted"
python3 tests/disposition/strict-json.py .lake/build/bin/lease-replay .lake/build/bin/sealed-lease-replay .lake/build/bin/disposition-replay
python3 tests/f16-disposition-independent/challenge.py .lake/build/bin/disposition-replay > "$work/independent-disposition.json"
python3 tests/f16-disposition-independent/parser_edges.py .lake/build/bin/disposition-replay > "$work/independent-parser.json"
python3 tests/f16-disposition-independent/shared_parser.py . > "$work/independent-shared.json"
python3 - "$work" <<'PYGATE'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
a, b = [json.loads((p / f).read_text()) for f in ["independent-disposition.json", "independent-parser.json"]]
c = json.loads((p / "independent-shared.json").read_text())
assert a["passed"] == a["total"] == 55 and b["passed"] == b["total"] == 12
assert len(c) == 3 and all(x["pass_"] and len(x["observed"]) == 4 for x in c)
print("F16 independent disposition/strict decoder: 79/79 passed")
PYGATE
LEAN=lean F3_CAPTURE_RESULTS="$work/f3" sh tests/f3/check.sh
cmp "$work/f3/corpus-sha256.txt" evidence/f3/corpus-sha256.txt
cmp "$work/f3/verdicts.json" evidence/f3/verdicts.json
LEAN=lean F9_CAPTURE_RESULTS="$work/f9" sh tests/f9/check.sh
cmp "$work/f9/corpus-sha256.txt" evidence/f9/corpus-sha256.txt
cmp "$work/f9/verdicts.json" evidence/f9/verdicts.json
bash tests/f7/check.sh
bash tests/f8/check.sh
python3 tests/f14-message/projection_variant.py
python3 tests/f14-message/channel_wire_variant.py
python3 tests/f14-message/challenge.py --oracle .lake/build/bin/message-replay
python3 tests/f14-message/postgres.py --oracle .lake/build/bin/message-replay
python3 tests/f14-message/restart.py --oracle .lake/build/bin/message-replay
python3 tests/f14-message/task_lifecycle.py --oracle .lake/build/bin/current-lease-replay
python3 tests/f14-message/cli_task.py --oracle .lake/build/bin/current-lease-replay
python3 tests/f14-message/cli_message.py --oracle .lake/build/bin/browser-message-replay
python3 tests/f14-message/browser_task.py --oracle .lake/build/bin/current-lease-replay
python3 tests/f14-message/mcp_roundtrip.py --oracle .lake/build/bin/message-replay
python3 tests/f14-message/stdio_roundtrip.py --oracle .lake/build/bin/message-replay
python3 tests/f14-message/browser.py --oracle .lake/build/bin/browser-message-replay
python3 tests/f14-message/browser_restart.py --oracle .lake/build/bin/browser-message-replay
python3 tests/f14-message/browser_uncertain.py --oracle .lake/build/bin/browser-uncertain-replay
python3 tests/f16-fresh/check.py
python3 -m unittest discover -s tests/fresh -p 'test_*.py'
audit="$work/axioms.txt"
lake env lean -DwarningAsError=true Spec/Audit.lean | tee "$audit"
# F3 and F9 executable fixture modules both expose main; audit independently.
lake env lean -DwarningAsError=true tests/f9/Audit.lean | tee -a "$audit"
python3 check-axioms.py "$audit"
# Copy the exact checked kernel output after all model/historical tests.
if [[ -n "${PLASMA_PROOF_AUDIT_OUTPUT:-}" ]]; then
  python3 - "$audit" "$PLASMA_PROOF_AUDIT_OUTPUT" "$PWD" <<'PYEXPORT'
import pathlib,sys
source,target,verification=map(pathlib.Path,sys.argv[1:])
checkout=verification.resolve().parent
assert target.is_absolute() and target.parent.is_dir() and not target.parent.is_symlink()
assert not target.resolve().is_relative_to(checkout) and not target.is_symlink()
with target.open("xb") as out:out.write(source.read_bytes())
PYEXPORT
fi
echo "Verification quick checks pass (model evidence; native adapter replay checked separately; release gates open)"
