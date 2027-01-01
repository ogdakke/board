#!/usr/bin/env python3
"""Independent F16 semantic controls for the pinned C2 v3 witness checker.

No product captures; these are intentionally authored model tests. A valid
positive neighbor must be accepted and the exact, schema-valid invalid witness
must be rejected. A parser refusal/timeout/crash is never a challenge kill.
"""
import argparse
import copy
import hashlib
import pathlib
import json
import subprocess
import sys

PIN = "aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20"
REASONS = {
    "invalid-expired-witness": "expired-proof-at-equality",
    "invalid-stale-generation-witness": "stale-generation",
    "invalid-missing-event-witness": "atomic-event-missing",
}
CALLER = {"principal": 137, "actor": 899, "authEpoch": 23}
TOKEN = 557
START = 7001
LEASE = 30000
UNTIL = START + LEASE

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def case_pair(case):
    if case not in REASONS:
        raise ValueError("unregistered challenge")
    initial = {"workspace": 223, "task": 441, "status": "ready", "assigned": None,
               "claim": None, "epoch": 0, "lastWall": START-19,
               "workers": [CALLER], "managers": [CALLER], "deleters": [CALLER]}
    claim = {"actor": CALLER["actor"], "epoch": 1, "token": TOKEN, "until": UNTIL}
    held = dict(initial, claim=claim, epoch=1, status="claimed", lastWall=START)
    steps = [{"operation": {"claim": {"caller": CALLER, "token": TOKEN, "lease": LEASE}},
              "sample": START, "observed": {"after": held, "events": ["taskClaimed"],
                                           "observation": {"accepted": {"value": {"acquired": {"claim": claim}}}}}}]
    if case == "invalid-stale-generation-witness":
        # Reclaim with the same actor AND token. Only the epoch gates the stale
        # operation; use no other wrong fields or ineligible caller.
        claim = dict(claim, epoch=2, until=UNTIL+LEASE)
        held = dict(held, claim=claim, epoch=2, lastWall=UNTIL)
        steps.append({"operation": {"claim": {"caller": CALLER, "token": TOKEN, "lease": LEASE}},
                      "sample": UNTIL, "observed": {"after": held, "events": ["taskExpired","taskClaimed"],
                        "observation": {"accepted": {"value": {"acquired": {"claim": claim}}}}}})
        sample = UNTIL+1
    else:
        sample = UNTIL-1
    final = dict(held, claim=None, status="completed", lastWall=sample)
    steps.append({"operation": {"work": {"caller": CALLER, "proof": {"epoch": claim["epoch"],"token": TOKEN},
                                         "action": "complete"}},
                  "sample": sample,
                  "observed": {"after": final, "events": ["taskCompleted"],
                               "observation": {"accepted": {"value": "completed"}}}})
    good = {"version": 3, "contractC2Sha256": PIN, "rule": "nonShortening", "initial": initial,
            "steps": steps, "final": final}
    bad = copy.deepcopy(good)
    if case == "invalid-expired-witness":
        # Advance only time to equality, including consistent claimed
        # after-state clock. Still falsely reports successful completion.
        bad["steps"][-1]["sample"] = UNTIL
        bad["steps"][-1]["observed"]["after"]["lastWall"] = UNTIL
        bad["final"]["lastWall"] = UNTIL
    elif case == "invalid-stale-generation-witness":
        bad["steps"][-1]["operation"]["work"]["proof"]["epoch"] = 1
    else:
        bad["steps"][-1]["observed"]["events"] = []
    return {"schemaVersion": 1,"id":case,"positiveNeighbor":good,"invalidWitness":bad}

def validate(case, raw, oracle):
    expected = case_pair(case)
    # Exact canonical bytes bind the independent corpus, not the producer's
    # claimed reason. Also rejects duplicate keys, type substitutions, extra
    # properties and any unrelated corruption before invoking the checker.
    if raw != canonical(expected) + b"\n":
        raise ValueError("not the independently authored control")
    # Verify an actual exact-version contract at the trusted checkout. Pin
    # changes must go through review rather than silently updating the oracle.
    root = pathlib.Path(__file__).resolve().parents[3]
    if hashlib.sha256((root/"src/contracts/domain/v1.md").read_bytes()).hexdigest() != PIN:
        raise ValueError("independent C2 contract pin changed")
    payload = b"".join(canonical(expected[k])+b"\n" for k in ("positiveNeighbor","invalidWitness"))
    p = subprocess.run([str(oracle.resolve())], input=payload, capture_output=True, timeout=15, check=False)
    if p.returncode != 0 or p.stderr or p.stdout != b'{"verdict":"accepted"}\n{"verdict":"rejected"}\n':
        raise ValueError("expected exact accepted neighbor and semantic rejection")
    return {"id":case,"verdict":"rejected","reason":REASONS[case],
            "inputSha256":hashlib.sha256(raw).hexdigest()}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, choices=REASONS)
    parser.add_argument("--input", type=pathlib.Path)
    parser.add_argument("--artifact", type=pathlib.Path)
    parser.add_argument("--emit", type=pathlib.Path)
    a = parser.parse_args()
    try:
        if a.emit:
            if a.input or a.artifact:
                raise ValueError("emit and verify are separate")
            with a.emit.open("xb") as f:
                f.write(canonical(case_pair(a.case))+b"\n")
        else:
            if not a.input or not a.artifact:
                raise ValueError("input + oracle required")
            if a.input.stat().st_size > 65536:
                raise ValueError("oversized challenge")
            print(json.dumps(validate(a.case,a.input.read_bytes(),a.artifact)))
    except (ValueError,OSError,subprocess.TimeoutExpired) as e:
        print("challenge blocked: "+type(e).__name__+": "+str(e),file=sys.stderr)
        return 2
    return 0
if __name__ == "__main__":
    sys.exit(main())
