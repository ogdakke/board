#!/usr/bin/env python3
"""Run path-selected behavior suites from the small .github/ci/suites.json table."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque

PLACEHOLDER = re.compile(r"\{[a-z0-9_]+\}")


def unresolved(value) -> list[str]:
    if isinstance(value, str):
        return PLACEHOLDER.findall(value)
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(unresolved(item))
        return out
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(unresolved(item))
        return out
    return []


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_evidence(path: str | pathlib.Path, evidence: dict) -> None:
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")


_ACTIVE_PROCESSES: set[subprocess.Popen] = set()
_ACTIVE_PROCESSES_LOCK = threading.Lock()
_PRINT_LOCK = threading.Lock()
_ACTIVE_RUNS: dict[int, dict] = {}
_ACTIVE_RUNS_LOCK = threading.Lock()
_SIGNAL_SNAPSHOT: list[dict] = []


class RunnerInterrupted(Exception):
    def __init__(self, signum: int) -> None:
        super().__init__(f"interrupted by signal {signum}")
        self.signum = signum


def emit(text: str) -> None:
    with _PRINT_LOCK:
        sys.stdout.write(text)
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()


def _signal_process_group(pgid: int, signum: int) -> None:
    try:
        os.killpg(pgid, signum)
    except (ProcessLookupError, PermissionError):
        pass


def _terminate_process(proc: subprocess.Popen, grace: float = 5.0) -> None:
    if proc.poll() is None:
        _signal_process_group(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
    # Kill any remaining descendants in the command's own process group.
    _signal_process_group(proc.pid, signal.SIGKILL)
    if proc.poll() is None:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def _terminate_active_processes() -> None:
    with _ACTIVE_PROCESSES_LOCK:
        active = list(_ACTIVE_PROCESSES)
    for proc in active:
        _terminate_process(proc)


def run_captured_capture(event: dict, cwd: pathlib.Path,
                         backend: str) -> tuple[int, list[str], float]:
    """Run one command, write its output live to its own file while running,
    print start/finish lines immediately and print its full output on finish.
    """
    argv = [str(v) for v in event["argv"]]
    env = event["env"]
    output_path = pathlib.Path(event["output_path"])
    tail: deque[str] = deque(maxlen=80)
    state = {
        "event": event,
        "proc": None,
        "tail": tail,
        "output_path": output_path,
        "finished": False,
    }
    key = id(event)
    with _ACTIVE_RUNS_LOCK:
        _ACTIVE_RUNS[key] = state
    started = time.monotonic()
    emit(
        f"RUN suite={event['suite_id']} backend={backend} index={event['index']} "
        f"cmd={event['label']}\n"
    )
    proc = None
    try:
        with output_path.open("w", encoding="utf-8") as output:
            proc = subprocess.Popen(
                argv, cwd=str(cwd), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                start_new_session=True,
            )
            state["proc"] = proc
            with _ACTIVE_PROCESSES_LOCK:
                _ACTIVE_PROCESSES.add(proc)
            assert proc.stdout is not None
            for line in proc.stdout:
                output.write(line)
                output.flush()
                tail.append(line.rstrip("\r\n")[:1000])
            rc = proc.wait()
        duration = round(time.monotonic() - started, 3)
        emit(
            f"FINISH suite={event['suite_id']} backend={backend} "
            f"index={event['index']} exit={rc} seconds={duration:.3f}\n"
        )
        # Print the command's complete output when it finishes.
        try:
            full_output = output_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            full_output = ""
        if full_output:
            emit(full_output)
        return rc, list(tail), duration
    finally:
        with _ACTIVE_PROCESSES_LOCK:
            if proc is not None:
                _ACTIVE_PROCESSES.discard(proc)
        if proc is not None:
            if proc.poll() is None:
                _terminate_process(proc)
            else:
                _signal_process_group(proc.pid, signal.SIGKILL)
            if proc.stdout is not None:
                proc.stdout.close()
        with _ACTIVE_RUNS_LOCK:
            state["finished"] = True
            _ACTIVE_RUNS.pop(key, None)


def substitute(value, mapping):
    if isinstance(value, str):
        for key, replacement in mapping.items():
            value = value.replace("{" + key + "}", str(replacement))
        return value
    if isinstance(value, list):
        return [substitute(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: substitute(v, mapping) for k, v in value.items()}
    return value


def command_key(argv: list[str]) -> tuple[str, ...]:
    """Normalize argv for dedupe, ignoring --out output paths only."""
    out: list[str] = []
    skip = False
    for value in argv:
        if skip:
            skip = False
            continue
        if value == "--out":
            out.append(value)
            skip = True
            continue
        out.append(value)
    return tuple(out)


def execute_task(event: dict, root: pathlib.Path, backend: str) -> dict:
    rc, tail, duration = run_captured_capture(event, root, backend)
    return {"rc": rc, "tail": tail, "durationSeconds": duration}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=pathlib.Path, required=True)
    parser.add_argument("--table", type=pathlib.Path, default=pathlib.Path(".github/ci/suites.json"))
    parser.add_argument("--backend", choices=["sqlite", "postgres"], required=True)
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--binary", type=pathlib.Path, required=True)
    parser.add_argument("--venv", type=pathlib.Path, required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--pg-native", default="/bin/false")
    parser.add_argument("--weed", default="/bin/false")
    parser.add_argument("--libpq-include", default="/usr/include/postgresql")
    parser.add_argument("--libpq-so", default="/bin/false")
    parser.add_argument("--binary-sha256", default="")
    parser.add_argument("--fixtures-root", type=pathlib.Path, action="append")
    parser.add_argument("--expected-toolchain-id")
    parser.add_argument("--revision", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--shard", help="run only suites assigned to this risk shard")
    parser.add_argument("--evidence-out", type=pathlib.Path, help="write per-shard suite evidence JSON")
    parser.add_argument("--jobs", type=int, default=2,
                        help="number of independent suite-command workers (default 2; 1 = serial)")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")

    root = args.root.resolve()
    plan = json.loads(args.plan.read_text())
    selected = plan.get("selectedSuites", [])
    table_path = args.table if args.table.is_absolute() else root / args.table
    table = json.loads(table_path.read_text())
    suites = {row["id"]: row for row in table["suites"]}
    if args.shard:
        selected = [suite_id for suite_id in selected
                    if suites.get(suite_id, {}).get("shard") == args.shard]

    venv_python = str(args.venv / "bin" / "python")
    binary_sha = args.binary_sha256
    if not binary_sha and args.binary.is_file():
        binary_sha = hashlib.sha256(args.binary.read_bytes()).hexdigest()
    mapping = {
        "python": sys.executable,
        "venv_python": venv_python,
        "binary": str(args.binary.resolve()),
        "repo": str(root),
        "revision": args.revision,
        "scratch": str(args.scratch.resolve()),
        "venv": str(args.venv.resolve()),
        "pg_native": args.pg_native,
        "weed": args.weed,
        "libpq_include": args.libpq_include,
        "libpq_so": args.libpq_so,
        "binary_sha256": binary_sha,
    }
    for fixtures_root in args.fixtures_root or []:
        manifest_path = fixtures_root / "manifest.json"
        if not manifest_path.is_file():
            print(f"missing fixture manifest: {manifest_path}", file=sys.stderr)
            return 1
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("schemaVersion") != 1:
            print(f"unsupported fixture manifest schema: {manifest_path}", file=sys.stderr)
            return 1
        manifest_toolchain = manifest.get("toolchainId")
        if not isinstance(manifest_toolchain, str) or not manifest_toolchain.strip():
            print(f"fixture manifest missing toolchain id: {manifest_path}", file=sys.stderr)
            return 1
        if args.expected_toolchain_id is not None and manifest_toolchain != args.expected_toolchain_id:
            print(
                f"fixture toolchain mismatch: manifest={manifest_toolchain} "
                f"expected={args.expected_toolchain_id} manifest_path={manifest_path}",
                file=sys.stderr,
            )
            return 1
        if args.revision and manifest.get("candidate") != args.revision:
            print(
                f"fixture candidate mismatch: manifest={manifest.get('candidate')} expected={args.revision}",
                file=sys.stderr,
            )
            return 1
        for fixture_id, entry in manifest.get("fixtures", {}).items():
            for field, suffix in (("binary", "bin"), ("helper", "helper"), ("provider", "provider")):
                value = entry.get(field)
                if not value:
                    if field == "provider":
                        continue
                    print(f"fixture manifest incomplete for {fixture_id}: {field}", file=sys.stderr)
                    return 1
                path = fixtures_root / value
                if not path.is_file():
                    print(f"fixture file missing for {fixture_id}: {path}", file=sys.stderr)
                    return 1
                expected_hash = entry.get(f"{field}Sha256")
                if not expected_hash or sha256_file(path) != expected_hash:
                    print(f"fixture {field} digest mismatch for {fixture_id}: {path}", file=sys.stderr)
                    return 1
                if field == "binary":
                    # Artifact extraction does not preserve the POSIX execute bit.
                    # Bytes were just independently checked against the manifest.
                    path.chmod(path.stat().st_mode | 0o100)
                mapping[f"fixture_{fixture_id}_{suffix}"] = str(path.resolve())
            if entry.get("binarySha256"):
                mapping[f"fixture_{fixture_id}_sha256"] = entry["binarySha256"]
    lines = [
        "## Selected behavior suites",
        f"- backend: `{args.backend}`; shard: `{args.shard or 'all'}`",
        f"- selected suites: `{', '.join(selected) if selected else 'none'}`",
        f"- unmapped source fallback: `{plan.get('unmappedFallback', False)}`",
        "",
    ]
    evidence = {
        "schemaVersion": 1,
        "candidate": args.revision,
        "runId": int(os.environ.get("GITHUB_RUN_ID") or 0),
        "runAttempt": int(os.environ.get("GITHUB_RUN_ATTEMPT") or 0),
        "shard": args.shard,
        "backend": args.backend,
        "planSha256": sha256_file(args.plan),
        "tableSha256": sha256_file(table_path),
        "selectedSuites": list(selected),
        "suites": {},
        "result": "fail",
        "ran": 0,
        "skipped": 0,
        "failed": 0,
        "failure": None,
    }
    base_env = dict(os.environ)
    base_env.pop("GITHUB_TOKEN", None)
    base_env["PYTHONDONTWRITEBYTECODE"] = "1"
    reservation_dir = pathlib.Path(
        base_env.get("PLASMA_PORT_RESERVATION_DIR")
        or f"/tmp/plasma-suite-ports-{os.getuid()}"
    )
    reservation_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(reservation_dir, 0o700)
    except OSError:
        pass
    base_env["PLASMA_PORT_RESERVATION_DIR"] = str(reservation_dir)

    scratch_root = args.scratch.resolve()
    scratch_root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(scratch_root, 0o700)
    except OSError:
        pass

    plan_mapping = dict(mapping)
    plan_mapping["scratch"] = "__PLASMA_SCRATCH__"
    seen: dict[tuple[str, ...], tuple[str, int]] = {}
    tasks: list[dict] = []
    suites_plan: list[dict] = []
    preparation_error: tuple[str, list[str]] | None = None
    for suite_id in selected:
        suite = suites.get(suite_id)
        if suite is None:
            suites_plan.append({"kind": "blocked", "suite_id": suite_id})
            continue
        commands = suite.get(args.backend) or []
        if not commands:
            suites_plan.append({"kind": "no-commands", "suite_id": suite_id})
            continue
        events: list[dict] = []
        for index, command in enumerate(commands, 1):
            spec = command if isinstance(command, dict) else {"argv": command}
            if spec.get("if_file"):
                target = root / spec["if_file"]
                if not target.is_file():
                    events.append({
                        "kind": "skip",
                        "index": index,
                        "missing": spec["if_file"],
                    })
                    continue
            plan_argv = substitute(spec["argv"], plan_mapping)
            plan_env = substitute(spec.get("env") or {}, plan_mapping)
            left = unresolved(plan_argv) + unresolved(plan_env)
            if left:
                preparation_error = (suite_id, sorted(set(left)))
                break
            key = command_key([str(v) for v in plan_argv])
            if key in seen:
                target_suite, target_index = seen[key]
                events.append({
                    "kind": "dedupe",
                    "index": index,
                    "target_suite": target_suite,
                    "target_index": target_index,
                })
                continue
            seen[key] = (suite_id, index)
            safe_suite = re.sub(r"[^a-z0-9-]+", "-", suite_id.lower()).strip("-") or "suite"
            task_dir = scratch_root / f"cmd-{len(suites_plan) + 1:02d}-{safe_suite}-{args.backend}-{index}"
            task_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(task_dir, 0o700)
            tmp_dir = task_dir / "tmp"
            tmp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(tmp_dir, 0o700)
            command_mapping = dict(mapping)
            command_mapping["scratch"] = str(task_dir)
            argv = substitute(spec["argv"], command_mapping)
            env = substitute(spec.get("env") or {}, command_mapping)
            full_env = dict(base_env)
            full_env.update(env)
            full_env["TMPDIR"] = str(tmp_dir)
            label = " ".join(str(v) for v in argv)
            event = {
                "kind": "run",
                "index": index,
                "argv": argv,
                "env": full_env,
                "label": label,
                "task_id": len(tasks),
                "suite_id": suite_id,
                "output_path": str(task_dir / "output.log"),
            }
            tasks.append(event)
            events.append(event)
        if preparation_error is not None:
            break
        suites_plan.append({
            "kind": "suite",
            "suite_id": suite_id,
            "events": events,
        })
    if preparation_error is not None:
        suite_id, left = preparation_error
        print(
            f"unresolved placeholders in suite {suite_id}: {left}",
            file=sys.stderr,
        )
        evidence.update({"ran": 0, "skipped": 0, "failed": 0})
        if args.evidence_out:
            write_evidence(args.evidence_out, evidence)
        return 1


    def handle_signal(signum, _frame):
        snapshot = []
        with _ACTIVE_RUNS_LOCK:
            for state in _ACTIVE_RUNS.values():
                if not state.get("finished"):
                    snapshot.append({
                        "event": dict(state["event"]),
                        "tail": list(state["tail"]),
                        "output_path": str(state["output_path"]),
                    })
        _SIGNAL_SNAPSHOT[:] = snapshot
        _terminate_active_processes()
        raise RunnerInterrupted(signum)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, handle_signal)

    executed: dict[int, dict] = {}
    try:
        if args.jobs == 1:
            failed_suites: set[str] = set()
            for suite_plan in suites_plan:
                if suite_plan["kind"] != "suite":
                    continue
                suite_id = suite_plan["suite_id"]
                for event in suite_plan["events"]:
                    if event["kind"] != "run" or suite_id in failed_suites:
                        continue
                    result = execute_task(event, root, args.backend)
                    if result is not None:
                        executed[event["task_id"]] = result
                        if result["rc"] != 0:
                            failed_suites.add(suite_id)
        else:
            pending = deque(
                event
                for suite_plan in suites_plan if suite_plan["kind"] == "suite"
                for event in suite_plan["events"] if event["kind"] == "run"
            )
            failed_suites = set()
            serial_suites = {
                suite_id for suite_id, suite in suites.items()
                if isinstance(suite, dict) and suite.get("serial") is True
            }
            running: dict[concurrent.futures.Future, dict] = {}
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
                while pending or running:
                    if pending and pending[0]["suite_id"] in serial_suites:
                        while running:
                            done, _ = concurrent.futures.wait(
                                running, return_when=concurrent.futures.FIRST_COMPLETED,
                            )
                            for future in done:
                                event = running.pop(future)
                                result = future.result()
                                if result is not None:
                                    executed[event["task_id"]] = result
                                    if result["rc"] != 0:
                                        failed_suites.add(event["suite_id"])
                        event = pending.popleft()
                        if event["suite_id"] in failed_suites:
                            continue
                        result = execute_task(event, root, args.backend)
                        if result is not None:
                            executed[event["task_id"]] = result
                            if result["rc"] != 0:
                                failed_suites.add(event["suite_id"])
                        continue
                    while pending and len(running) < args.jobs:
                        if pending[0]["suite_id"] in serial_suites:
                            break
                        event = pending.popleft()
                        if event["suite_id"] in failed_suites:
                            continue
                        running[pool.submit(execute_task, event, root, args.backend)] = event
                    if not running:
                        continue
                    done, _ = concurrent.futures.wait(
                        running, return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    for future in done:
                        event = running.pop(future)
                        result = future.result()
                        if result is not None:
                            executed[event["task_id"]] = result
                            if result["rc"] != 0:
                                failed_suites.add(event["suite_id"])
    except RunnerInterrupted as exc:
        _terminate_active_processes()
        interrupted_tails = []
        for item in _SIGNAL_SNAPSHOT:
            event = item["event"]
            tail = list(item["tail"])
            if not tail:
                try:
                    tail = pathlib.Path(item["output_path"]).read_text(
                        encoding="utf-8", errors="replace"
                    ).splitlines()[-80:]
                except OSError:
                    tail = []
            emit(
                f"INTERRUPTED suite={event['suite_id']} backend={args.backend} "
                f"index={event['index']} cmd={event['label']}\n"
            )
            for line in tail:
                emit(line.rstrip("\r\n") + "\n")
            interrupted_tails.append({
                "suite": event["suite_id"],
                "index": event["index"],
                "output": item["output_path"],
                "lastErrorLines": tail,
            })
        evidence.update({
            "result": "interrupted",
            "status": "interrupted",
            "signal": exc.signum,
            "interruptedCommands": interrupted_tails,
        })
        if args.evidence_out:
            write_evidence(args.evidence_out, evidence)
        return 128 + exc.signum

    ran = 0
    skipped = 0
    failed = 0
    not_run_after_failure = 0
    planned = 0
    for suite_plan in suites_plan:
        kind = suite_plan["kind"]
        suite_id = suite_plan["suite_id"]
        if kind == "blocked":
            planned += 1
            lines.append(f"- BLOCKED unknown suite id `{suite_id}`")
            failed += 1
            evidence["suites"][suite_id] = {"status": "blocked", "commands": []}
            if evidence["failure"] is None:
                evidence["failure"] = {
                    "suite": suite_id,
                    "backend": args.backend,
                    "command": "",
                    "exitCode": 1,
                    "lastErrorLines": [f"unknown suite id {suite_id}"],
                }
            continue
        if kind == "no-commands":
            lines.append(f"- skip `{suite_id}` on `{args.backend}` (no backend command)")
            evidence["suites"][suite_id] = {"status": "no-commands", "commands": []}
            continue
        suite_evidence = {"status": "pass", "commands": []}
        evidence["suites"][suite_id] = suite_evidence
        suite_failed = False
        for event in suite_plan["events"]:
            if event["kind"] == "skip":
                planned += 1
                lines.append(
                    f"- skip `{suite_id}` [{args.backend} {event['index']}] "
                    f"missing optional lane test `{event['missing']}`"
                )
                emit(f"SKIP suite={suite_id} backend={args.backend} missing={event['missing']}\n")
                skipped += 1
                suite_evidence["commands"].append({
                    "index": event["index"], "status": "skip", "missing": event["missing"],
                })
                suite_evidence["status"] = "skip"
                continue
            if event["kind"] == "dedupe":
                planned += 1
                target_suite = event["target_suite"]
                target_index = event["target_index"]
                lines.append(
                    f"- dedupe `{suite_id}` [{args.backend} {event['index']}] "
                    f"identical command already run by `{target_suite}`"
                )
                emit(
                    f"DEDUPE suite={suite_id} backend={args.backend} "
                    f"matches={target_suite}\n"
                )
                skipped += 1
                suite_evidence["commands"].append({
                    "index": event["index"],
                    "status": "dedupe",
                    "dedupedTo": {"suite": target_suite, "index": target_index},
                })
                continue
            planned += 1
            if suite_failed:
                not_run_after_failure += 1
                suite_evidence["commands"].append({
                    "index": event["index"], "status": "not-run-after-failure",
                })
                continue
            label = event["label"]
            result = executed.get(event["task_id"])
            if result is None:
                failed += 1
                message = (
                    f"planned command never ran: suite={suite_id} backend={args.backend} "
                    f"index={event['index']} cmd={label}"
                )
                emit(f"FAIL suite={suite_id} exit=1\n")
                emit(message + "\n")
                suite_evidence["commands"].append({
                    "index": event["index"], "status": "fail", "exitCode": 1,
                    "error": "planned command never ran",
                })
                suite_evidence["status"] = "fail"
                lines.append(
                    f"- FAIL `{suite_id}` [{args.backend} {event['index']}] "
                    f"exit=1: `{label}` (planned command never ran)"
                )
                if evidence["failure"] is None:
                    evidence["failure"] = {
                        "suite": suite_id,
                        "backend": args.backend,
                        "command": label,
                        "exitCode": 1,
                        "lastErrorLines": ["planned command never ran"],
                        "error": "planned command never ran",
                    }
                suite_failed = True
                continue
            if result["rc"] != 0:
                failed += 1
                oom = result["rc"] in (-9, 137)
                command_evidence = {
                    "index": event["index"], "status": "fail", "exitCode": result["rc"],
                }
                tail = list(result["tail"])
                oom_line = (
                    f"OOM: suite={suite_id} backend={args.backend} command exited "
                    f"{result['rc']} (SIGKILL; possible memory limit OOM)"
                    if oom else ""
                )
                if oom:
                    command_evidence["oom"] = True
                    tail.append(oom_line)
                suite_evidence["commands"].append(command_evidence)
                suite_evidence["status"] = "fail"
                lines.append(
                    f"- FAIL `{suite_id}` [{args.backend} {event['index']}] "
                    f"exit={result['rc']}: `{label}`"
                )
                emit(f"FAIL suite={suite_id} exit={result['rc']}\n")
                if oom:
                    lines.append(f"- {oom_line}")
                    emit(oom_line + "\n")
                if evidence["failure"] is None:
                    evidence["failure"] = {
                        "suite": suite_id,
                        "backend": args.backend,
                        "command": label,
                        "exitCode": result["rc"],
                        "lastErrorLines": tail,
                    }
                    if oom:
                        evidence["failure"]["oom"] = True
                suite_failed = True
                continue
            ran += 1
            suite_evidence["commands"].append({
                "index": event["index"], "status": "pass", "exitCode": 0,
            })
            lines.append(
                f"- PASS `{suite_id}` [{args.backend} {event['index']}]: `{label}`"
            )
    lines.append(
        f"- totals: ran={ran} skipped={skipped} failed={failed} "
        f"not-run-after-failure={not_run_after_failure} planned={planned}"
    )
    if planned != ran + skipped + failed + not_run_after_failure:
        raise RuntimeError(
            "suite accounting mismatch: "
            f"planned={planned} ran={ran} skipped={skipped} failed={failed} "
            f"not-run-after-failure={not_run_after_failure}"
        )
    evidence.update({
        "result": "pass" if failed == 0 else "fail",
        "ran": ran,
        "skipped": skipped,
        "failed": failed,
        "notRunAfterFailure": not_run_after_failure,
        "planned": planned,
    })
    if args.evidence_out:
        write_evidence(args.evidence_out, evidence)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
