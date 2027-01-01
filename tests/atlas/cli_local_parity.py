#!/usr/bin/env python3
"""Offline top-level `plasma <cmds...>` Board CLI parity checks.

These checks need no bearer-authenticated Board HTTP route, so they run
against today's server while the authenticated command surface waits on
other lanes. They cover version/help,
grouped short flags, option typos and recovery hints, `--` JSON selection,
profile/avatar validation, bare `--mentions` warnings, and local task-run
argument validation. No network or hosted credentials are used.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path)
    a = ap.parse_args()
    exe = a.binary.resolve()
    rows = []

    def run(name, args, env=None, expect=0):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp")}
        if env:
            e.update(env)
        r = subprocess.run([str(exe), *args], env=e, capture_output=True, text=True, timeout=30)
        assert r.returncode == expect, f"{name}: rc={r.returncode} expected={expect} out={r.stdout[-300:]!r} err={r.stderr[-300:]!r}"
        rows.append({"name": name, "status": "passed", "rc": r.returncode})
        return r

    def check(name, fn):
        fn()
        rows.append({"name": name, "status": "passed"})

    def version_plain():
        r = run("version", ["--version"], expect=0)
        assert r.stdout.strip() == "0.89.0", r.stdout
        r = run("version-json", ["--version", "--json"], expect=0)
        assert json.loads(r.stdout) == {"version": "0.89.0"}, r.stdout
        r = run("grouped-hv-version", ["-hv"], expect=0)
        assert r.stdout.strip() == "0.89.0", r.stdout
    check("version and grouped -hv parity", version_plain)

    def help_tree():
        r = run("root-help", ["help"], expect=0)
        assert "usage: plasma <command>" in r.stdout, r.stdout[:400]
        assert "not available in this version:" in r.stdout, r.stdout[:600]
        assert "bearer commands:" in r.stdout and "unimplemented commands:" in r.stdout, r.stdout[:900]
        assert "\n  tasks create " not in r.stdout and "\n  grants create " not in r.stdout and "\n  sync " not in r.stdout, r.stdout[:900]
        tasks = run("tasks-help", ["help", "tasks"], expect=0).stdout
        assert "tasks run" in tasks and "tasks claim" in tasks and "--state" in tasks, tasks[:500]
        assert "not available in this version." in tasks, tasks[-300:]
        grants = run("grants-help", ["help", "grants", "create"], expect=0).stdout
        assert "--user" in grants and "--can" in grants and "--lock-me-out" in grants, grants[:500]
        assert "not available in this version." in grants, grants[-300:]
    check("root, tasks and grants help pages", help_tree)

    def parse_recovery():
        r = run("unknown-option-suggestion", ["--versio"], expect=2)
        text = r.stderr
        assert "Unknown option --versio" in text and "Did you mean --version?" in text, text
        assert "plasma --help" in text, text
        r = run("unknown-command-option-json", ["whoami", "--bogus", "--json"], expect=2)
        doc = json.loads(r.stderr.strip())
        assert doc["reason"] == "unknown_option" and doc["status"] == "error", doc
        assert doc["next"][0]["argv"] == ["plasma", "whoami", "--help"], doc
        r = run("missing-value", ["whoami", "--as"], expect=2)
        assert "--as needs a value." in r.stderr and "plasma whoami --help" in r.stderr, r.stderr
        r = run("json-after-dash-is-human-error", ["--badopt", "--", "--json"], expect=2)
        assert "Unknown option --badopt" in r.stderr and not r.stderr.lstrip().startswith("{"), r.stderr
    check("option typo suggestion, JSON selection and usage recovery", parse_recovery)

    def profile_validation():
        r = run("avatar-needs-as", ["whoami", "--avatar", "https://example.invalid/a.png", "--json"], expect=2)
        doc = json.loads(r.stderr.strip())
        assert doc["reason"] == "missing_arguments" and "--avatar" in doc["message"], doc
        r = run("missing-board", ["whoami", "--json"], expect=2)
        doc = json.loads(r.stderr.strip())
        assert doc["reason"] == "missing_scope" and doc["status"] == "action_required", doc
        assert doc["message"] == "No board to use. Nothing sets one, and this directory isn't in a Vercel project.", doc
        assert doc["next"][0]["argv"] == ["plasma", "whoami", "--json", "--scope", "<TEAM>"], doc
        assert doc["next"][1]["argv"] == ["plasma", "whoami", "--json", "--url", "<URL>"], doc
    check("board/profile validation before any network", profile_validation)

    def bare_mentions_warning():
        r = run("wait-bare-mentions", ["wait", "--mentions", "dev", "--timeout", "1s", "--json"], expect=2)
        doc = json.loads(r.stderr.strip())
        assert doc["reason"] == "missing_scope", doc
        warns = doc.get("warnings") or []
        assert warns and warns[0]["reason"] == "bare_mentions" and "--mentions @dev" in warns[0]["message"], doc
        r = run("wait-bare-mentions-human", ["wait", "--mentions", "dev", "--timeout", "1s"], expect=2)
        assert "error: No board to use." in r.stderr and "warning:" not in r.stderr, r.stderr
    check("bare --mentions warning in JSON result and silent in non-JSON", bare_mentions_warning)

    def bearer_gate():
        env = {"BOARD_URL": "http://127.0.0.1:9/workspaces/test", "BOARD_TOKEN": "pbt_" + "x" * 43}
        for label, argv in (("read", ["read", "dev", "--json"]), ("write", ["post", "dev", "hello", "--json"]), ("tasks", ["tasks", "--json"])):
            r = run(f"bearer-gate-{label}", argv, env=env, expect=1)
            assert r.stdout == "", (label, r.stdout)
            doc = json.loads(r.stderr.strip())
            assert doc["reason"] == "bearer_routes_unavailable", (label, doc)
            msg = doc["message"].lower()
            assert "not available in this version" in msg and "nothing was sent" in msg, (label, doc)
            for bad in ("login", "credential", "unauthorized", "accept your"):
                assert bad not in msg, (label, bad, doc)
        human = run("bearer-gate-human", ["whoami"], env=env, expect=1)
        assert human.stderr.strip().startswith("error: Board bearer commands are not available in this version"), human.stderr
        assert "login" not in human.stderr.lower() and "credential" not in human.stderr.lower(), human.stderr
    check("authenticated commands fail fast with one clear bearer-route message", bearer_gate)

    def unowned_path_errors():
        repo = pathlib.Path(__file__).resolve().parents[2]
        fixture = json.loads((repo / "tests/atlas/cli_format_paths.json").read_text())
        cases = fixture["errors"]
        with tempfile.TemporaryDirectory(prefix="atlas-path-errors-") as tmp:
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": tmp,
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "BOARD_URL": "http://127.0.0.1:9/workspaces/test",
            }
            for case in cases:
                r = subprocess.run(
                    [str(exe), *case["argv"]], env=env, input="", capture_output=True,
                    text=True, timeout=30,
                )
                assert r.returncode == case["rc"], (
                    case["name"], case["argv"], r.returncode, case["rc"],
                    r.stdout[-300:], r.stderr[-500:],
                )
                assert r.stdout == case["stdout"], (
                    case["name"], case["argv"], repr(r.stdout), repr(case["stdout"]),
                )
                assert r.stderr == case["stderr"], (
                    case["name"], case["argv"], repr(r.stderr), repr(case["stderr"]),
                )
        return {"cases": len(cases)}
    check("unowned path validation errors match pinned text and exit codes", unowned_path_errors)

    print(json.dumps({"ok": True, "checks": rows}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001
        print(f"FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
