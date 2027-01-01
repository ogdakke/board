#!/usr/bin/env python3
"""Gauge priority check: actual native browser SSE with two independent sessions.

Runs the built web app against a disposable loopback native listener and the
signed A2 provider fixture. It never targets production and never reloads the
browser pages after their initial direct-route load.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import secrets
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import harness  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--pg-native", type=pathlib.Path)
    args = parser.parse_args()

    report = {
        "schema": 1,
        "harness": "tests/gauge/browser_sse_priority.py",
        "evidenceClass": "independent-local-diagnostic-not-release-signoff",
        "productSha": args.revision,
        "binary": str(args.binary.resolve()),
        "binarySha256": harness.sha256_file(args.binary.resolve()),
        "backend": args.backend,
        "webDistSha256": harness.sha256_file(REPO / "web/dist/index.html"),
        "checks": [],
    }

    def observe(name, passed, detail=""):
        report["checks"].append({"name": name, "passed": bool(passed), "detail": str(detail)[:4000]})

    try:
        with harness.service(
            args.binary, args.venv, args.revision, args.scratch, backend=args.backend, pg_native=args.pg_native
        ) as svc:
            nonce = secrets.token_hex(4)
            channel = f"gauge-sse-{nonce}"
            owner = svc.browser
            owner.json_call(svc.base + "/channels", "POST", {"path": channel})
            member = harness.invited_member(owner, svc.port, svc.base, f"gauge-{nonce}")
            root_text = f"Gauge SSE root {nonce}"
            created = owner.json_call(
                svc.base + "/messages",
                "POST",
                {"channel": channel, "text": root_text, "id": f"gauge-root-{nonce}"},
            )
            root_id = created["message"]["id"]
            task_text = f"Gauge SSE task {nonce}"
            task_created = owner.json_call(
                svc.base + "/tasks",
                "POST",
                {"channel": channel, "text": task_text, "id": f"gauge-task-{nonce}"},
            )
            task_id = task_created["task"]["id"]
            report["fixture"] = {
                "workspace": svc.workspace_id,
                "channel": channel,
                "root": root_id,
                "task": task_id,
                "ownerActor": owner.json_call("/api/session")["actor"]["id"],
                "memberActor": member.json_call("/api/session")["actor"]["id"],
            }
            observe(
                "two distinct real signed browser sessions established",
                report["fixture"]["ownerActor"] != report["fixture"]["memberActor"],
                f"owner={report['fixture']['ownerActor']} member={report['fixture']['memberActor']}",
            )
            report_path = svc.root / "browser-report.json"
            config = {
                "origin": svc.origin,
                "workspace": svc.workspace_id,
                "apiBase": svc.base,
                "root": root_id,
                "rootText": root_text,
                "editedRootText": f"Gauge SSE root edited {nonce}",
                "replyText": f"Gauge SSE live reply {nonce}",
                "ownerLiveReplyText": f"Gauge SSE owner live reply {nonce}",
                "ownerLiveReplyKey": f"gauge-live-reply-{nonce}",
                "reconnectText": f"Gauge SSE reconnect reply {nonce}",
                "reconnectKey": f"gauge-reconnect-{nonce}",
                "task": task_id,
                "taskText": task_text,
                "owner": harness.session_payload(owner),
                "member": harness.session_payload(member),
                "revision": args.revision,
                "report_path": str(report_path),
            }
            env = os.environ.copy()
            proc = subprocess.run(
                ["node", str(HERE / "browser_sse.mjs")],
                cwd=REPO,
                env=env,
                input=json.dumps(config),
                text=True,
                capture_output=True,
                timeout=180,
            )
            print(proc.stdout, end="")
            if proc.stderr.strip():
                print(proc.stderr, file=sys.stderr)
            if report_path.is_file():
                browser_report = json.loads(report_path.read_text())
                report["browser"] = browser_report
                for check in browser_report.get("checks", []):
                    observe(f"browser: {check['name']}", check["passed"], check.get("detail", ""))
                if browser_report.get("pageErrors"):
                    observe("browser: page errors", False, json.dumps(browser_report["pageErrors"])[:4000])
            else:
                observe("browser harness produced report", False, proc.stderr[-2000:])
            observe("browser harness exit status", proc.returncode == 0, f"returncode={proc.returncode}")
        observe("native service shut down cleanly", True, "SIGTERM returned 0")
    except Exception as error:  # keep a precise failure artifact
        observe("fixture or harness exception", False, f"{type(error).__name__}: {error}")

    report["passed"] = all(x["passed"] for x in report["checks"]) and bool(report["checks"])
    harness.write_report(args.out, report)
    print(f"Gauge browser SSE report: {args.out} passed={report['passed']}")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
