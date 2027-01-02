#!/usr/bin/env python3
"""Tests for the read-only source-pin check and its CI/preflight wiring."""
from __future__ import annotations

import hashlib
import importlib.util
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECKER = ROOT / "verification/Replay/source_pin_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("source_pin_check_test", CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SourcePinCheckTests(unittest.TestCase):
    def setUp(self):
        self.checker = load_checker()

    def pinned_files(self) -> dict[str, str]:
        task_lifecycle, cli_task_lifecycle, message_roundtrip, gate = (
            self.checker.load_pin_data(ROOT)
        )
        timing = __import__("json").loads(
            (ROOT / "verification/Replay/task-time-source-pins.json").read_text()
        )
        files = dict(timing)
        files["src/api/plasma/plasma.blood"] = task_lifecycle.BROWSER_ROUTE_PIN
        files.update(cli_task_lifecycle.CLI_SOURCE_PINS)
        for key, old in message_roundtrip.TRACE_PINS.items():
            files[gate.CONTRACT_PATHS[key]] = old
        return files

    def copy_tree(self, destination: pathlib.Path, files: list[str]) -> None:
        replay = ROOT / "verification/Replay"
        shutil.copytree(
            replay,
            destination / "verification/Replay",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        fresh = destination / "verification/fresh"
        fresh.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "verification/fresh/gate.py", fresh / "gate.py")
        for relative in files:
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)

    def run_check(self, root: pathlib.Path):
        return subprocess.run(
            [sys.executable, str(CHECKER), "--root", str(root)],
            text=True, capture_output=True, timeout=30,
        )

    def test_matching_tree_passes_and_names_wiring(self):
        files = self.pinned_files()
        self.assertGreaterEqual(len(files), 19)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy_tree(root, list(files))
            res = self.run_check(root)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("all pinned timing, browser, tool and contract sources match",
                          res.stdout)
        preflight = (ROOT / "scripts/ci-preflight").read_text()
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn('"source-pins"', preflight)
        self.assertIn("verification/Replay/source_pin_check.py", preflight)
        native_build = ci.split("  native-root-build:", 1)[1].split(
            "  native-unit-tests:", 1
        )[0]
        self.assertIn("verification/Replay/source_pin_check.py", native_build)

    def test_one_changed_byte_in_each_pinned_file_fails(self):
        files = self.pinned_files()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy_tree(root, list(files))
            for relative, old in sorted(files.items()):
                with self.subTest(file=relative):
                    target = root / relative
                    original = target.read_bytes()
                    changed = bytearray(original)
                    changed[0] ^= 0x01
                    target.write_bytes(bytes(changed))
                    new = sha256(target)
                    self.assertNotEqual(old, new)
                    res = self.run_check(root)
                    output = res.stdout + res.stderr
                    self.assertNotEqual(res.returncode, 0, output)
                    self.assertIn(relative, output)
                    self.assertIn(f"old={old}", output)
                    self.assertIn(f"new={new}", output)
                    # The checker is report-only and never rewrites pins or files.
                    self.assertEqual(target.read_bytes(), bytes(changed))
                    target.write_bytes(original)

    def test_missing_pin_file_fails(self):
        files = self.pinned_files()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy_tree(root, list(files))
            pin_file = root / "verification/Replay/task-time-source-pins.json"
            pin_file.unlink()
            res = self.run_check(root)
            output = res.stdout + res.stderr
            self.assertNotEqual(res.returncode, 0, output)
            self.assertIn("verification/Replay/task-time-source-pins.json", output)
            self.assertIn("missing pin file", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
