#!/usr/bin/env python3
"""Gauge independent CLI differential workflow corpus.

Same argument vector on the pinned upstream Board CLI (running against a real
disposable ``board serve``) and the native Plasma executable (running against a
real disposable Plasma listener/workspace). Authentication/endpoint setup is
supplied only through disposable environment variables. Dynamic IDs, times,
origins and authenticated self identity are normalized; workflow values,
error codes, status codes, exit codes and human structure are compared.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import secrets
import sys
from types import SimpleNamespace

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import cli_harness as cli  # noqa: E402
import harness  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plasma-binary", required=True, type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--upstream-cli", type=pathlib.Path, default=cli.DEFAULT_UPSTREAM_CLI)
    parser.add_argument("--plasma-dir", type=pathlib.Path, help="optional worktree root for fixture source")
    args = parser.parse_args()
    revision = args.revision
    if args.plasma_dir:
        harness.REPO = args.plasma_dir.resolve()
        cli.REPO = args.plasma_dir.resolve()

    report = {
        "schema": 1,
        "harness": "tests/gauge/cli_workflow_corpus.py",
        "evidenceClass": "independent-local-differential-not-release-signoff",
        "plasmaRevision": args.revision,
        "plasmaBinary": str(args.plasma_binary.resolve()),
        "plasmaBinarySha256": harness.sha256_file(args.plasma_binary.resolve()),
        "upstreamCli": str(args.upstream_cli.resolve()),
        "upstreamCliSha256": harness.sha256_file(args.upstream_cli.resolve()) if args.upstream_cli.is_file() else None,
        "steps": [],
    }

    try:
        with cli.upstream_board(args.scratch, args.upstream_cli) as up, \
             cli.plasma_board(args.plasma_binary, args.venv, revision, args.scratch) as pl:
            sides = [up, pl]
            norms = {side["name"]: cli.Normalizer(side) for side in sides}
            captures = {side["name"]: {} for side in sides}

            def record_step(name, argv_tpl, json_mode=True, stdin=None, expect_exit=0,
                            capture=None, compare_output=True, env_extra=None):
                row = {"name": name, "json": json_mode, "stdin": stdin is not None,
                       "expectedExit": expect_exit, "sides": {}, "passed": True}
                results = {}
                for side in sides:
                    label = side["name"]
                    norm = norms[label]
                    cap = captures[label]
                    argv = cli.substitute(argv_tpl, cap)
                    missing = [arg for arg in argv if "{" in arg and "}" in arg]
                    if missing:
                        row["sides"][label] = {"exit": None, "error": "missing_capture", "args": argv}
                        row["passed"] = False
                        continue
                    res = side["run"](argv, stdin=stdin, env_extra=env_extra)
                    results[label] = res
                    if capture and res.returncode == 0:
                        obj = res.json_out()
                        if isinstance(obj, dict):
                            if capture == "whoami":
                                norm.learn_self(obj)
                            else:
                                for key, kind in capture.items():
                                    if kind == "revision":
                                        value = cli.extract_revision(obj)
                                    elif kind == "reply_revision":
                                        value = cli.extract_revision(obj, cap.get(key.replace("_rev", "")))
                                    else:
                                        value = cli.extract_message_id(obj)
                                    if value is not None:
                                        cap[key] = value
                    norm_out = norm.text(res.stdout) if not json_mode else None
                    norm_err = norm.text(res.stderr) if not json_mode else None
                    if json_mode:
                        parsed_out = res.json_out()
                        parsed_err = None
                        try:
                            parsed_err = json.loads(res.stderr) if res.stderr.strip() else None
                        except Exception:
                            parsed_err = None
                        row["sides"][label] = {
                            "exit": res.returncode, "args": argv,
                            "stdoutJson": norm.json(parsed_out) if parsed_out is not None else norm.text(res.stdout)[:1000],
                            "stderrJson": norm.json(parsed_err) if parsed_err is not None else norm.text(res.stderr)[:1000],
                        }
                    else:
                        row["sides"][label] = {
                            "exit": res.returncode, "args": argv,
                            "stdout": norm_out, "stderr": norm_err,
                        }
                up_side = row["sides"].get("upstream")
                pl_side = row["sides"].get("plasma")
                if up_side is None or pl_side is None:
                    row["passed"] = False
                else:
                    if up_side.get("exit") != pl_side.get("exit"):
                        row["passed"] = False
                    if up_side.get("exit") != expect_exit:
                        row["passed"] = False
                    if compare_output:
                        for field in ("stdoutJson", "stderrJson", "stdout", "stderr"):
                            if field in up_side and up_side.get(field) != pl_side.get(field):
                                row["passed"] = False
                report["steps"].append(row)
                return results

            # Surface/identity/schema setup shared by both.
            record_step("channels create dev (implicit channel setup)", ["channels", "create", "dev", "--json"])
            record_step("channels create dev repeat (idempotent existing)", ["channels", "create", "dev", "--json"])
            record_step("channels list", ["channels", "list", "--json"])
            who = record_step("whoami", ["whoami", "--json"], capture="whoami")
            record_step("read empty channel", ["read", "dev", "--json"])
            record_step("channels rename dev dev2", ["channels", "rename", "dev", "dev2", "--json"])
            record_step("channels rename dev2 dev", ["channels", "rename", "dev2", "dev", "--json"])
            record_step("post root", ["post", "dev", "hello corpus", "--json"], capture={"root": True})
            record_step("reply root", ["reply", "{root}", "reply command", "--json"], capture={"reply": True})
            record_step("read reply revision", ["read", "{reply}", "--json"], capture={"reply_rev": "reply_revision"})
            record_step("post message id as reply", ["post", "{root}", "reply via post id", "--json"], capture={"reply2": True, "reply2_rev": "revision"})
            record_step("post with idempotency key", ["post", "dev", "keyed once", "--idempotency-key", "key-1", "--json"], capture={"keyed": True})
            record_step("post same idempotency key again", ["post", "dev", "keyed once", "--idempotency-key", "key-1", "--json"])
            record_step("post from stdin", ["post", "dev", "-", "--json"], stdin="posted from stdin\n", capture={"stdinmsg": True})
            record_step("post no-sync root", ["post", "dev", "no sync root", "--no-sync", "--json"], capture={"nosync": True})
            record_step("read dev latest threads", ["read", "dev", "--json"])
            record_step("read dev limit 2", ["read", "dev", "--limit", "2", "--json"])
            record_step("read thread", ["read", "{root}", "--json"])
            record_step("edit reply conditional revision", ["edit", "{reply}", "edited reply", "--if-revision", "{reply_rev}", "--json"])
            record_step("edit reply stale revision refused", ["edit", "{reply}", "stale edit", "--if-revision", "{reply_rev}", "--json"], expect_exit=1)
            record_step("react eyes", ["react", "{root}", "eyes", "--json"])
            record_step("react eyes remove", ["react", "{root}", "eyes", "--remove", "--json"])
            record_step("label set two", ["label", "{root}", "status=open", "kind=bug", "--json"])
            record_step("label conditional change", ["label", "{root}", "status=done", "--if", "status=open", "--json"])
            record_step("label conditional conflict", ["label", "{root}", "status=bad", "--if", "status=open", "--json"], expect_exit=1)
            record_step("delete reply", ["delete", "{reply2}", "--if-revision", "{reply2_rev}", "--json"])
            record_step("read thread after delete", ["read", "{root}", "--json"])
            record_step("tasks create", ["tasks", "create", "dev", "task one", "--json"], capture={"task": True})
            record_step("tasks create with dependency", ["tasks", "create", "dev", "task two", "--needs", "{task}", "--label", "role=reviewer", "--json"], capture={"task2": True})
            record_step("tasks list default", ["tasks", "dev", "--json"])
            record_step("tasks list all", ["tasks", "dev", "--state", "all", "--json"])
            record_step("tasks claim", ["tasks", "claim", "{task}", "--lease", "30s", "--json"])
            record_step("tasks renew", ["tasks", "renew", "{task}", "--json"])
            record_step("tasks complete", ["tasks", "complete", "{task}", "finished", "--json"])
            record_step("tasks list after complete", ["tasks", "dev", "--state", "all", "--json"])
            record_step("tasks claim dependent now ready", ["tasks", "claim", "{task2}", "--json"])
            record_step("tasks release", ["tasks", "release", "{task2}", "--json"])
            record_step("inbox list", ["inbox", "--json"])
            record_step("inbox follows", ["inbox", "follows", "--json"])
            record_step("actors list", ["actors", "--json"])
            record_step("schemas list", ["schemas", "list", "--json"])
            record_step("schemas inspect git-commit", ["schemas", "inspect", "git-commit@1", "--json"])
            record_step("read text filter", ["read", "dev", "--text", "hello", "--json"])
            record_step("wait immediate timeout", ["wait", "dev", "--timeout", "1s", "--json"], expect_exit=1)
            # Human output and CLI error surface corpus.
            record_step("human channels", ["channels"], json_mode=False)
            record_step("human read channel", ["read", "dev"], json_mode=False)
            record_step("human read thread", ["read", "{root}"], json_mode=False)
            record_step("human tasks", ["tasks", "dev", "--state", "all"], json_mode=False)
            record_step("human inbox", ["inbox"], json_mode=False)
            record_step("human post", ["post", "dev", "human post"], json_mode=False)
            record_step("human react", ["react", "{root}", "heart"], json_mode=False)
            record_step("unknown command usage", ["bogus-command", "--json"], expect_exit=2)
            record_step("unknown option usage", ["read", "dev", "--bogus-option", "--json"], expect_exit=2)
            record_step("missing argument usage", ["reply", "--json"], expect_exit=2)
            record_step("avatar without as usage", ["post", "dev", "x", "--avatar", "https://example.com/a.png", "--json"], expect_exit=2)
            record_step("read missing channel", ["read", "no-such-channel", "--json"], expect_exit=1)
            record_step("task wrong profile cannot release", ["tasks", "release", "{task2}", "--json"], env_extra={"BOARD_PROFILE": "not-owner"}, expect_exit=1)
            record_step("profile write", ["post", "dev", "profile post", "--as", "cli-agent", "--json"], capture={"profilemsg": True})
            record_step("profile reply", ["reply", "{root}", "profile reply", "--as", "cli-agent", "--json"])
            record_step("profile edit own", ["edit", "{profilemsg}", "profile post edited", "--as", "cli-agent", "--json"])
            record_step("profile edit sibling denied", ["edit", "{profilemsg}", "sibling edit", "--as", "other-agent", "--json"], expect_exit=1)
            record_step("principal edits profile message", ["edit", "{profilemsg}", "principal edit", "--json"])
            record_step("human profile read", ["read", "{root}"], json_mode=False)

        report["passed"] = all(step["passed"] for step in report["steps"]) and bool(report["steps"])
    except Exception as error:
        report["exception"] = f"{type(error).__name__}: {error}"
        report["passed"] = False

    harness.write_report(args.out, report)
    for step in report["steps"]:
        if not step["passed"]:
            print(f"FAIL {step['name']}")
        else:
            print(f"PASS {step['name']}")
    print(f"Gauge CLI workflow corpus: {args.out} passed={report['passed']} steps={len(report['steps'])}")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
