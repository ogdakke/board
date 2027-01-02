#!/usr/bin/env python3
"""Compare checked-in token/CAS/tool/contract sources against reviewed pins.

This is a read-only report: it never updates pin files. On mismatch it names
the file with its pinned (old) and current (new) SHA-256 and exits non-zero.
Pin data is read from the existing verification sources; no hashes are copied
into this script.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
BROWSER_ROUTE_PATH = "src/api/plasma/plasma.blood"
PIN_FILE = "verification/Replay/task-time-source-pins.json"
HEX64 = re.compile(r"[0-9a-f]{64}")


def file_sha(root: pathlib.Path, relative: str) -> str | None:
    path = root / relative
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_python_module(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_pin_data(root: pathlib.Path):
    replay_dir = root / "verification/Replay"
    if not replay_dir.is_dir():
        raise FileNotFoundError(f"missing replay pin directory verification/Replay")
    root_text = str(replay_dir)
    inserted = False
    if root_text not in sys.path:
        sys.path.insert(0, root_text)
        inserted = True
    try:
        for name in (
            "message_roundtrip",
            "task_lifecycle",
            "mcp_message_roundtrip",
            "cli_task_lifecycle",
        ):
            sys.modules.pop(name, None)
        task_lifecycle = load_python_module(
            replay_dir / "task_lifecycle.py", "source_pin_task_lifecycle",
        )
        # task_lifecycle imports message_roundtrip by module name; load it from
        # the same target tree first so a copied test tree cannot import ours.
        message_roundtrip = load_python_module(
            replay_dir / "message_roundtrip.py", "message_roundtrip",
        )
        # Reload task_lifecycle now that message_roundtrip is from root.
        task_lifecycle = load_python_module(
            replay_dir / "task_lifecycle.py", "source_pin_task_lifecycle_check",
        )
        cli_task_lifecycle = load_python_module(
            replay_dir / "cli_task_lifecycle.py", "cli_task_lifecycle",
        )
        gate = load_python_module(
            root / "verification/fresh/gate.py", "source_pin_gate",
        )
        return task_lifecycle, cli_task_lifecycle, message_roundtrip, gate
    finally:
        if inserted:
            try:
                sys.path.remove(root_text)
            except ValueError:
                pass


def compare(root: pathlib.Path, relative: str, old: str, errors: list[str]) -> None:
    new = file_sha(root, relative)
    shown = new if new is not None else "missing"
    if not isinstance(old, str) or not HEX64.fullmatch(old):
        errors.append(
            f"invalid pin for {relative}: old={old!r} (expected 64 lowercase hex)"
        )
        return
    if new is None or new != old:
        errors.append(
            f"source-pin mismatch: {relative} old={old} new={shown}"
        )


def check(root: pathlib.Path) -> list[str]:
    errors: list[str] = []
    try:
        task_lifecycle, cli_task_lifecycle, message_roundtrip, gate = load_pin_data(root)
    except Exception as exc:
        return [f"source-pin check failed: cannot load pin data: {type(exc).__name__}: {exc}"]

    pin_path = root / PIN_FILE
    if not pin_path.is_file():
        errors.append(f"missing pin file: {PIN_FILE}")
    else:
        try:
            pins = json.loads(pin_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"invalid pin file {PIN_FILE}: {type(exc).__name__}")
            pins = None
        if isinstance(pins, dict):
            expected_fields = set(task_lifecycle.TIMING_SOURCE_PATHS)
            fields = set(pins)
            for missing in sorted(expected_fields - fields):
                errors.append(f"missing pin for {missing} in {PIN_FILE}")
            for extra in sorted(fields - expected_fields):
                errors.append(f"unexpected pin for {extra} in {PIN_FILE}")
            for relative in sorted(expected_fields & fields):
                compare(root, relative, pins[relative], errors)
        elif pins is not None:
            errors.append(f"invalid pin file {PIN_FILE}: expected object")

    compare(
        root, BROWSER_ROUTE_PATH, getattr(task_lifecycle, "BROWSER_ROUTE_PIN", None),
        errors,
    )
    tool_pins = getattr(cli_task_lifecycle, "CLI_SOURCE_PINS", {})
    if not isinstance(tool_pins, dict) or not tool_pins:
        errors.append("missing tool pins CLI_SOURCE_PINS")
    else:
        for relative, old in sorted(tool_pins.items()):
            compare(root, relative, old, errors)

    trace_pins = getattr(message_roundtrip, "TRACE_PINS", {})
    contract_paths = getattr(gate, "CONTRACT_PATHS", {})
    expected_contracts = set(getattr(gate, "TRACE_CONTRACTS", set()))
    if not isinstance(trace_pins, dict) or not trace_pins:
        errors.append("missing contract trace pins TRACE_PINS")
    else:
        if expected_contracts and set(trace_pins) != expected_contracts:
            for missing in sorted(expected_contracts - set(trace_pins)):
                errors.append(f"missing contract pin {missing} in TRACE_PINS")
            for extra in sorted(set(trace_pins) - expected_contracts):
                errors.append(f"unexpected contract pin {extra} in TRACE_PINS")
        for key, old in sorted(trace_pins.items()):
            relative = contract_paths.get(key)
            if not isinstance(relative, str) or not relative:
                errors.append(f"missing contract path for {key} in gate.CONTRACT_PATHS")
                continue
            compare(root, relative, old, errors)
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    errors = check(root)
    if errors:
        for error in errors:
            print(error)
        return 1
    print("source-pin check: all pinned timing, browser, tool and contract sources match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
