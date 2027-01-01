#!/usr/bin/env python3
"""Executable pinned Agent Swarm guide acceptance.

Every `vercel board ...` command in pinned `vercel/board` 4909290
skills/board/references/swarm.md is run in guide order with its flags, changing
only the CLI prefix:
  reference: [node, @vercel/board/dist/cli.mjs]
  plasma:    [plasma binary]

Both passes run against disposable pinned Board local servers started by the
pinned CLI (`serve --no-inspect --no-open`). Setup commands for instructional
placeholders and task states are run with the same CLI prefix as the pass.
Stdout, stderr and exit code are recorded per step and normalized for generated
IDs and times. The first step whose normalized result differs from the pinned
reference stops the Plasma pass. No bearer bypass or test-only auth is used.
"""
import argparse
import glob
import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
GUIDE_PIN = "vercel/board 4909290067f3c647939959e795be4f6fce93d401"
GUIDE_PATH = "skills/board/references/swarm.md"
PLAN = [
    {
        "key": "limiter",
        "text": "Add a rate limiter to the checkout API. Paths you own: apps/api/checkout/. Done when: pnpm test apps/api/checkout passes.",
        "labels": {"role": "worker"},
    },
    {
        "key": "review",
        "text": "Review the rate limiter: its limits under concurrent requests, and what happens when the store is down.",
        "labels": {"role": "reviewer"},
        "needs": [{"key": "limiter"}],
    },
]
QUESTION = "Should we ship the limiter at 100 or 500 requests a minute?"
DECISION = "Open decision: ship the limiter at 100 or 500 requests a minute? Recommendation: 100, the store is untested above it."
COMPLETE_RESULT = "the limiter exists and tests pass"
FAIL_REASON = "the store failed under concurrent requests"
RUNNER = ["sh", "-c", "echo child-work-done"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def normalize(text):
    if text is None:
        return None
    s = text.replace("\r\n", "\n")
    # Generated UUIDs (threads, etc.).
    s = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<ID>", s, flags=re.I)
    # RFC3339 / ISO timestamps.
    s = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", "<TIME>", s)
    # JSON ids/re/thread/cursor and numeric string IDs in needs arrays.
    s = re.sub(r'("(?:id|re|thread|cursor)":)"[^"]*"', r'\1"<ID>"', s)
    s = re.sub(r'"(?:\d+|<ID>)"', '"<ID>"', s)
    # Human #message/task references and bare IDs on confirmation lines.
    s = re.sub(r"#\d+\b", "#<ID>", s)
    s = re.sub(r"^(completed|failed|blocked|unblocked|reopened|released|canceled) (?:#?[A-Za-z0-9_-]+)$", r"\1 <ID>", s, flags=re.M)
    s = re.sub(r"^\d+$", "<ID>", s, flags=re.M)
    # Relative durations in human rows (`· 2s`, `yours for 15m`, `15m left`).
    s = re.sub(r"\b(?:\d+(?:d|h|m|s))+\b", "<DURATION>", s)
    return s


class SetupError(RuntimeError):
    pass


class LocalBoard:
    def __init__(self, prefix, node, reference):
        self.prefix = list(prefix)
        self.tmp = tempfile.TemporaryDirectory(prefix="atlas-swarm-guide-")
        root = pathlib.Path(self.tmp.name)
        self.home = root / "home"
        self.work = root / "work"
        self.data = root / "board"
        self.home.mkdir()
        self.work.mkdir()
        (self.work / "plan.json").write_text(json.dumps(PLAN, indent=2) + "\n")
        port = free_port()
        base_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        self.proc = subprocess.Popen(
            [node, str(reference), "serve", "--port", str(port), "--dir", str(self.data), "--no-inspect", "--no-open"],
            env=base_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
        self.email = None
        deadline = time.time() + 30
        token = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate()
                raise RuntimeError(f"pinned Board serve exited {self.proc.returncode}: {out[-500:]} {err[-500:]}")
            files = glob.glob(str(self.home / ".config/board/local/*.json"))
            if files:
                saved = json.loads(pathlib.Path(files[0]).read_text())
                token = saved["token"]
                url = saved["url"]
                break
            time.sleep(0.05)
        if token is None:
            self.stop()
            raise RuntimeError("pinned Board serve did not write its local token")
        self.env = {**base_env, "BOARD_URL": url, "BOARD_TOKEN": token}

    def run(self, argv, extra_env=None, timeout=60):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        started = time.time()
        result = subprocess.run(
            [*self.prefix, *argv], cwd=self.work, env=env, capture_output=True, text=True, timeout=timeout,
        )
        return {
            "exit": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "seconds": round(time.time() - started, 3),
        }

    def setup(self, argv, extra_env=None):
        result = self.run(argv, extra_env)
        if result["exit"] != 0:
            raise SetupError(f"setup `{' '.join(argv)}` exited {result['exit']}: {result['stderr'][-400:] or result['stdout'][-400:]}")
        return result

    def stop(self):
        if getattr(self, "proc", None) is None:
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=5)
        self.proc = None
        self.tmp.cleanup()


# Each step carries the pinned guide line and command template. `readiness` is
# the current native CLI boundary: every guide command is an authenticated
# Board command, so each stops at the bearer gate until bearer routes exist.
# None of the guide commands needs a missing native command; none is unauthed.
STEPS = [
    {"id": "tasks-create-plan", "line": 52, "readiness": "needs bearer",
     "template": "vercel board tasks create work/checkout --file plan.json --idempotency-key checkout-limiter --as lead",
     "mode": "human"},
    {"id": "tasks-list-checkout", "line": 53, "readiness": "needs bearer",
     "template": "vercel board tasks work/checkout --json", "mode": "json"},
    {"id": "worker-claim", "line": 80, "readiness": "needs bearer",
     "template": "vercel board tasks claim --ready work/checkout --label role=worker --wait 10m --as <name> --json", "mode": "json"},
    {"id": "worker-read-brief", "line": 81, "readiness": "needs bearer",
     "template": 'vercel board read "<id>"', "mode": "human"},
    {"id": "worker-renew", "line": 85, "readiness": "needs bearer",
     "template": 'vercel board tasks renew "<id>"', "mode": "human"},
    {"id": "worker-block", "line": 87, "readiness": "needs bearer",
     "template": 'vercel board tasks block "<id>" "<the question>" --kind needs_input', "mode": "human"},
    {"id": "worker-complete", "line": 90, "readiness": "needs bearer",
     "template": 'vercel board tasks complete "<id>" "<what now exists, and the command that shows it>"', "mode": "human"},
    {"id": "worker-fail", "line": 91, "readiness": "needs bearer",
     "template": 'vercel board tasks fail "<id>" "<reason>"', "mode": "human"},
    {"id": "worker-run", "line": 99, "readiness": "needs bearer",
     "template": "BOARD_PROFILE=worker-1 vercel board tasks run --ready work/checkout --label role=worker --wait 10m -- <cmd>", "mode": "human"},
    {"id": "actors", "line": 113, "readiness": "needs bearer",
     "template": "vercel board actors", "mode": "human"},
    {"id": "lead-read-cursor", "line": 122, "readiness": "needs bearer",
     "template": "vercel board read work/checkout --as lead --json", "mode": "json"},
    {"id": "lead-tasks-all", "line": 123, "readiness": "needs bearer",
     "template": "vercel board tasks work/checkout --state all --json", "mode": "json"},
    {"id": "lead-wait", "line": 125, "readiness": "needs bearer",
     "template": "vercel board wait work/checkout --label 'board.task=completed|blocked|failed' --after \"<cursor>\" --as lead --json", "mode": "json"},
    {"id": "lead-unblock", "line": 137, "readiness": "needs bearer",
     "template": 'vercel board tasks unblock "<id>"', "mode": "human"},
    {"id": "lead-decision-create", "line": 158, "readiness": "needs bearer",
     "template": 'vercel board tasks create work/decisions "Open decision: ship the limiter at 100 or 500 requests a minute? Recommendation: 100, the store is untested above it." --as lead',
     "mode": "human"},
    {"id": "lead-decision-block", "line": 159, "readiness": "needs bearer",
     "template": 'vercel board tasks block "<id>" "waiting for the owner" --kind awaiting_approval --as lead', "mode": "human"},
    {"id": "lead-tasks-final", "line": 179, "readiness": "needs bearer",
     "template": "vercel board tasks work/checkout --state all --json", "mode": "json"},
]


def prepare_step(step, pass_obj, ctx, reference_output):
    """Run setup/preconditions and return (argv, extra_env)."""
    sid = step["id"]
    worker_env = {"BOARD_PROFILE": "worker-1"}
    if sid == "tasks-create-plan":
        return ["tasks", "create", "work/checkout", "--file", "plan.json", "--idempotency-key", "checkout-limiter", "--as", "lead"], None
    if sid == "tasks-list-checkout":
        return ["tasks", "work/checkout", "--json"], None
    if sid == "worker-claim":
        return ["tasks", "claim", "--ready", "work/checkout", "--label", "role=worker", "--wait", "10m", "--as", "worker-1", "--json"], None
    if sid == "worker-read-brief":
        return ["read", str(ctx["limiter_id"])], worker_env
    if sid == "worker-renew":
        return ["tasks", "renew", str(ctx["limiter_id"])], worker_env
    if sid == "worker-block":
        return ["tasks", "block", str(ctx["limiter_id"]), QUESTION, "--kind", "needs_input"], worker_env
    if sid == "worker-complete":
        made = pass_obj.setup(["tasks", "create", "work/checkout", "complete fixture", "--claim", "--json", "--as", "worker-1"])
        tid = json.loads(made["stdout"])["task"]["id"]
        return ["tasks", "complete", str(tid), COMPLETE_RESULT], worker_env
    if sid == "worker-fail":
        made = pass_obj.setup(["tasks", "create", "work/checkout", "fail fixture", "--claim", "--json", "--as", "worker-1"])
        tid = json.loads(made["stdout"])["task"]["id"]
        return ["tasks", "fail", str(tid), FAIL_REASON], worker_env
    if sid == "worker-run":
        pass_obj.setup(["tasks", "create", "work/checkout", "run fixture", "--label", "role=worker", "--json", "--as", "worker-1"])
        return ["tasks", "run", "--ready", "work/checkout", "--label", "role=worker", "--wait", "10m", "--", *RUNNER], worker_env
    if sid == "actors":
        return ["actors"], None
    if sid == "lead-read-cursor":
        return ["read", "work/checkout", "--as", "lead", "--json"], None
    if sid == "lead-tasks-all":
        return ["tasks", "work/checkout", "--state", "all", "--json"], None
    if sid == "lead-wait":
        # A completed task after the cursor gives wait a matching event.
        made = pass_obj.setup(["tasks", "create", "work/checkout", "wait fixture", "--claim", "--json", "--as", "worker-1"])
        tid = json.loads(made["stdout"])["task"]["id"]
        pass_obj.setup(["tasks", "complete", str(tid), "wait fixture done", "--json", "--as", "worker-1"], worker_env)
        return ["wait", "work/checkout", "--label", "board.task=completed|blocked|failed", "--after", str(ctx["cursor"]), "--as", "lead", "--json"], None
    if sid == "lead-unblock":
        return ["tasks", "unblock", str(ctx["limiter_id"])], None
    if sid == "lead-decision-create":
        return ["tasks", "create", "work/decisions", DECISION, "--as", "lead"], None
    if sid == "lead-decision-block":
        return ["tasks", "block", str(ctx["decision_id"]), "waiting for the owner", "--kind", "awaiting_approval", "--as", "lead"], None
    if sid == "lead-tasks-final":
        return ["tasks", "work/checkout", "--state", "all", "--json"], None
    raise AssertionError(f"unknown step {sid}")


def capture(step, result, ctx):
    sid = step["id"]
    if result["exit"] != 0:
        return
    if sid == "worker-claim":
        ctx["limiter_id"] = json.loads(result["stdout"])["task"]["id"]
    elif sid == "lead-read-cursor":
        page = json.loads(result["stdout"])
        ctx["cursor"] = page["cursor"]
    elif sid == "lead-decision-create":
        ctx["decision_id"] = result["stdout"].strip()


def run_pass(name, prefix, node, reference, stop_on_mismatch=None):
    board = LocalBoard(prefix, node, reference)
    ctx = {}
    results = []
    try:
        for index, step in enumerate(STEPS, 1):
            try:
                argv, extra_env = prepare_step(step, board, ctx, None)
                raw = board.run(argv, extra_env)
            except SetupError as error:
                failure = {
                    "index": index,
                    "id": step["id"],
                    "line": step["line"],
                    "template": step["template"],
                    "reason": str(error),
                }
                results.append({"index": index, "id": step["id"], "line": step["line"],
                                "template": step["template"], "mode": step["mode"],
                                "readiness": step["readiness"], "argv": None,
                                "plasma": None, "ok": False, "setup_error": str(error)})
                return results, failure, ctx
            normalized = {
                "exit": raw["exit"],
                "stdout": normalize(raw["stdout"]),
                "stderr": normalize(raw["stderr"]),
            }
            row = {
                "index": index,
                "id": step["id"],
                "line": step["line"],
                "template": step["template"],
                "mode": step["mode"],
                "readiness": step["readiness"],
                "argv": argv,
                "env": extra_env or {},
                "raw": raw,
                "normalized": normalized,
            }
            if stop_on_mismatch is not None:
                expected = stop_on_mismatch[index - 1]
                same = normalized == expected["normalized"]
                row["ok"] = same
                results.append(row)
                if not same:
                    reason = compare_reason(expected, row)
                    failure = {
                        "index": index,
                        "id": step["id"],
                        "line": step["line"],
                        "template": step["template"],
                        "reason": reason,
                    }
                    return results, failure, ctx
            else:
                row["ok"] = raw["exit"] == 0
                results.append(row)
                if raw["exit"] != 0:
                    failure = {
                        "index": index,
                        "id": step["id"],
                        "line": step["line"],
                        "template": step["template"],
                        "reason": f"reference exited {raw['exit']}: {raw['stderr'][-300:] or raw['stdout'][-300:]}",
                    }
                    return results, failure, ctx
            capture(step, raw, ctx)
        return results, None, ctx
    finally:
        board.stop()


def compare_reason(expected, actual):
    e = expected["normalized"]
    a = actual["normalized"]
    if e["exit"] != a["exit"]:
        detail = a["stderr"] or a["stdout"]
        return f"exit {a['exit']} != reference {e['exit']}; stderr={detail[-400:]!r}"
    if e["stdout"] != a["stdout"]:
        return "normalized stdout differs from pinned reference"
    if e["stderr"] != a["stderr"]:
        return "normalized stderr differs from pinned reference"
    return "normalized result differs"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=pathlib.Path, help="native plasma binary")
    parser.add_argument("--reference", type=pathlib.Path, default=REPO / "tests/parity/node_modules/@vercel/board/dist/cli.mjs")
    parser.add_argument("--node", default="node")
    parser.add_argument("--report", type=pathlib.Path)
    args = parser.parse_args()
    binary = args.binary.resolve()
    reference = args.reference.resolve()
    if not binary.is_file():
        raise SystemExit(f"plasma binary not found: {binary}")
    if not reference.is_file():
        raise SystemExit(f"pinned Board CLI not found: {reference}")

    ref_results, ref_failure, _ = run_pass("reference", [args.node, str(reference)], args.node, reference)
    if ref_failure:
        report = {
            "ok": False,
            "guide": f"{GUIDE_PIN} {GUIDE_PATH}",
            "stage": "reference",
            "reference": str(reference),
            "plasma": str(binary),
            "first_failure": ref_failure,
            "steps": strip_raw(ref_results),
        }
        emit(report, args.report)
        return 2

    plasma_results, plasma_failure, _ = run_pass("plasma", [str(binary)], args.node, reference, ref_results)
    # Fill report rows for all guide steps in order; steps after the first
    # failure are reported as not run, with their readiness classification.
    rows = []
    by_index = {row["index"]: row for row in ref_results}
    p_by_index = {row["index"]: row for row in plasma_results}
    for index, step in enumerate(STEPS, 1):
        ref = by_index[index]
        p = p_by_index.get(index)
        row = {
            "index": index,
            "id": step["id"],
            "line": step["line"],
            "template": step["template"],
            "mode": step["mode"],
            "readiness": step["readiness"],
            "argv": p["argv"] if p else None,
            "reference": {k: ref["normalized"][k] for k in ("exit", "stdout", "stderr")},
            "plasma": ({k: p["normalized"][k] for k in ("exit", "stdout", "stderr")} if p else None),
            "ok": p["ok"] if p else False,
            "ran": p is not None,
        }
        rows.append(row)
    ok = plasma_failure is None
    report = {
        "ok": ok,
        "guide": f"{GUIDE_PIN} {GUIDE_PATH}",
        "reference": str(reference),
        "plasma": str(binary),
        "first_failure": plasma_failure,
        "steps": rows,
    }
    emit(report, args.report)
    return 0 if ok else 1


def strip_raw(rows):
    return [{k: v for k, v in row.items() if k != "raw"} for row in rows]


def emit(report, out):
    text = json.dumps(report, indent=2)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    sys.exit(main())
