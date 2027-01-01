#!/usr/bin/env python3
"""Tests for targeted/resumable local ci-preflight caching and host tools."""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import shlex
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def load_path(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


preflight = load_path("ci_preflight", SCRIPTS / "ci-preflight")
ci_plan = load_path("ci_plan_for_preflight", ROOT / ".github/scripts/ci_plan.py")


class Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    def __iter__(self):
        return iter((self.returncode, self.stdout, self.stderr))


def make_venv(root: pathlib.Path) -> pathlib.Path:
    venv = root / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("")
    return venv


class SchedulingDefaultsTests(unittest.TestCase):
    def test_preflight_default_priority_is_five_and_documented(self):
        self.assertEqual(preflight.DEFAULT_PRIORITY, 5.0)
        docs = (ROOT / "docs/ci/jobs.md").read_text(encoding="utf-8")
        self.assertIn("scripts/ci-preflight --priority 5", docs)
        self.assertIn("--priority 10", docs)
        self.assertIn("2048m", docs)
        self.assertIn("1536m", docs)

    def test_preflight_reservation_and_oom_stage_classification(self):
        self.assertEqual(preflight.PREFLIGHT_MEM_MIB, 3584)
        self.assertEqual(preflight.PREFLIGHT_DOCKER_MEMORY, "3584m")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            runner = preflight.StageRunner(root, dict(os.environ))
            rc, _, _ = runner.run(
                "fake-oom",
                [sys.executable, "-c",
                 "print('OOM: synthetic stage message'); raise SystemExit(137)"],
                root,
            )
            self.assertEqual(rc, 137)
            row = runner.results[-1]
            self.assertTrue(row.get("oom"))
            self.assertEqual(row["firstError"], "OOM: synthetic stage message")
            rc, _, _ = runner.run(
                "fake-normal-fail",
                [sys.executable, "-c", "print('FAIL: ordinary'); raise SystemExit(1)"],
                root,
            )
            self.assertEqual(rc, 1)
            self.assertFalse(runner.results[-1].get("oom"))


class ToolCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)
        self.venv = make_venv(self.tmp)
        self.args = types.SimpleNamespace(venv=None)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def tools(self):
        return {
            "docker": "/fake/bin/docker",
            "blood": "/fake/bin/blood",
            "node": "/fake/bin/node",
        }

    def fake_runner(self, calls):
        def run(argv, timeout=None):
            calls.append([str(x) for x in argv])
            name = pathlib.Path(str(argv[0])).name
            joined = " ".join(str(x) for x in argv)
            if name == "docker" and "version --format" in joined:
                return Result(0, "27.0.0\n")
            if name == "docker" and "image inspect" in joined:
                return Result(0, "sha256:image-id\n")
            if name == "blood":
                return Result(0, "blood 0.0.28 (#deadbeef, store vintage #x)\n")
            if name == "node":
                return Result(0, "v24.0.0\n")
            return Result(0, "")
        return run

    def check(self, missing=None, venv_candidates=None, run_cmd=None, tools=None):
        tools = dict(tools or self.tools())
        if missing:
            tools[missing] = None
        calls = []
        errors, info = preflight.check_required_tools(
            self.args, self.tmp,
            which=lambda name: tools.get(name),
            run_cmd=run_cmd or self.fake_runner(calls),
            expected_blood="0.0.28",
            venv_candidates=[self.venv] if venv_candidates is None else venv_candidates,
        )
        return errors, info, calls

    def test_all_tools_present_returns_info(self):
        errors, info, calls = self.check()
        self.assertEqual(errors, [])
        self.assertEqual(info["toolchainImageId"], "sha256:image-id")
        self.assertEqual(info["venv"], self.venv.resolve())
        self.assertEqual(info["bloodVersion"], "blood 0.0.28 (#deadbeef, store vintage #x)")
        self.assertTrue(any("image inspect" in " ".join(call) for call in calls))
        self.assertTrue(any("blood" in call[0] for call in calls))
        self.assertTrue(any("node" in call[0] for call in calls))

    def test_each_missing_tool_is_named_clearly(self):
        expected = {
            "docker": "missing required host tool 'docker'",
            "blood": "missing required host tool 'blood'",
            "node": "missing required host tool 'node'",
        }
        for tool, message in expected.items():
            with self.subTest(tool=tool):
                errors, info, _ = self.check(missing=tool)
                self.assertTrue(errors)
                self.assertIn(message, "\n".join(errors))
                self.assertNotIn(tool, info)

    def test_missing_python_venv_is_named_clearly(self):
        errors, info, _ = self.check(venv_candidates=[self.tmp / "absent-venv"])
        self.assertTrue(errors)
        self.assertIn("no usable Python preflight venv found", "\n".join(errors))
        self.assertNotIn("venv", info)

    def test_blood_version_and_docker_daemon_failures_are_clear(self):
        def run(argv, timeout=None):
            name = pathlib.Path(str(argv[0])).name
            if name == "blood":
                return Result(1, "", "boom")
            if name == "docker" and "version" in argv:
                return Result(1, "", "daemon unavailable")
            if name == "node":
                return Result(0, "v24.0.0\n")
            return Result(0, "sha256:image-id\n")

        errors, _, _ = self.check(run_cmd=run)
        text = "\n".join(errors)
        self.assertIn("docker is installed but not ready", text)
        self.assertIn("host blood is not runnable", text)

        def run_wrong(argv, timeout=None):
            name = pathlib.Path(str(argv[0])).name
            joined = " ".join(str(x) for x in argv)
            if name == "blood":
                return Result(0, "blood 0.0.27 (#old)\n")
            if name == "docker" and "version --format" in joined:
                return Result(0, "27.0.0\n")
            if name == "docker" and "image inspect" in joined:
                return Result(0, "sha256:image-id\n")
            if name == "node":
                return Result(0, "v24.0.0\n")
            return Result(0, "")

        errors, _, _ = self.check(run_cmd=run_wrong)
        self.assertIn("host blood version mismatch", "\n".join(errors))


class CompileToolchainTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_compile_requirements_exist_only_for_selected_compile_suite(self):
        by_id = {
            "compiles": {
                "id": "compiles",
                "sqlite": [{"argv": ["sh", "x.sh"], "requires": ["clang", "libcurl"]}],
                "postgres": [],
            },
            "plain": {"id": "plain", "sqlite": [{"argv": ["true"]}], "postgres": []},
        }
        self.assertEqual(preflight.required_compile_tools(["compiles"], by_id, ROOT),
                         ["clang", "libcurl"])
        self.assertEqual(preflight.required_compile_tools(["plain"], by_id, ROOT), [])
        table = json.loads((ROOT / ".github/ci/suites.json").read_text(encoding="utf-8"))
        real_by_id = {row["id"]: row for row in table["suites"]}
        # Keyring fixtures are prebuilt in the pinned image; no host compiler.
        self.assertEqual(preflight.required_compile_tools(["auth-keyring"], real_by_id, ROOT), [])

    def test_fixture_reusable_requires_exact_commit_and_toolchain(self):
        fixture = self.tmp / "fixture"
        (fixture / "q").mkdir(parents=True)
        binary = fixture / "q" / "bin"
        helper = fixture / "q" / "helper.py"
        binary.write_text("bin")
        helper.write_text("helper")
        import hashlib
        manifest = {
            "schemaVersion": 1,
            "candidate": "a" * 40,
            "toolchainId": "docker-image:sha256:image",
            "fixtures": {"q": {
                "binary": "q/bin",
                "helper": "q/helper.py",
                "binarySha256": hashlib.sha256(b"bin").hexdigest(),
                "helperSha256": hashlib.sha256(b"helper").hexdigest(),
            }},
        }
        (fixture / "manifest.json").write_text(json.dumps(manifest))
        self.assertTrue(preflight.fixture_reusable(
            fixture, "a" * 40, "docker-image:sha256:image"))
        self.assertFalse(preflight.fixture_reusable(
            fixture, "b" * 40, "docker-image:sha256:image"))
        self.assertFalse(preflight.fixture_reusable(
            fixture, "a" * 40, "docker-image:sha256:other"))

    def test_missing_clang_and_libcurl_headers_are_clear(self):
        errors, _ = preflight.check_compile_toolchain(self.tmp, ["clang", "libcurl"])
        text = "\n".join(errors)
        self.assertIn("missing required compile tool 'clang'", text)
        self.assertIn("missing required libcurl headers", text)

        toolchain = self.tmp / "partial"
        (toolchain / "bin").mkdir(parents=True)
        (toolchain / "wrapper").mkdir(parents=True)
        (toolchain / "bin" / "clang").write_text("#!/bin/sh\nexit 0\n")
        (toolchain / "bin" / "clang").chmod(0o755)
        (toolchain / "wrapper" / "clang").write_text("#!/bin/sh\nexit 0\n")
        (toolchain / "wrapper" / "clang").chmod(0o755)

        def fake_run(argv, timeout=None):
            return Result(0, "clang version 18.1.3 (fake)\n")

        errors, info = preflight.check_compile_toolchain(toolchain, ["clang", "libcurl"], run_cmd=fake_run)
        self.assertEqual(errors, [f"missing required libcurl headers in preflight toolchain: "
                                     f"{toolchain / 'include' / 'curl' / 'curl.h'} "
                                     "(need curl/curl.h)"])
        self.assertEqual(info["clangVersion"], "clang version 18.1.3 (fake)")

    def test_extraction_missing_clang_or_libcurl_headers_gives_clear_message(self):
        cases = (
            ("PREFLIGHT_MISSING_CLANG", "missing required compile tool 'clang'", None),
            ("PREFLIGHT_MISSING_LIBCURL_HEADERS", "missing required libcurl headers", None),
            ("PREFLIGHT_MISSING_CLANG_RESOURCE",
             "clang has no resource include directory", "missing required compile tool 'clang'"),
        )
        for marker, expected, forbidden in cases:
            with self.subTest(marker=marker):
                fake_docker = self.tmp / f"docker-{marker}"
                fake_docker.write_text(f"#!/bin/sh\necho {marker} >&2\nexit 41\n")
                fake_docker.chmod(0o755)
                heavy_root = self.tmp / f"heavy-{marker}"
                errors, info = preflight.prepare_compile_toolchain(
                    heavy_root, "sha256:fakeimage", str(fake_docker), ["clang", "libcurl"]
                )
                self.assertEqual(info, {})
                text = "\n".join(errors)
                self.assertIn(expected, text)
                self.assertIn("sha256:fakeimage", text)
                if forbidden:
                    self.assertNotIn(forbidden, text)

    def test_present_prepared_toolchain_checks_and_runs_suite_command(self):
        payload_dir = self.tmp / "payload"
        (payload_dir / "bin").mkdir(parents=True)
        (payload_dir / "include" / "curl").mkdir(parents=True)
        (payload_dir / "lib" / "clang" / "18" / "include").mkdir(parents=True)
        fake_clang = payload_dir / "bin" / "clang"
        fake_clang.write_text(
            "#!/bin/sh\n"
            "for arg in \"$@\"; do\n"
            "  if [ \"$arg\" = \"--version\" ]; then echo 'clang version 18.1.3 (fake)'; exit 0; fi\n"
            "done\n"
            "exit 0\n"
        )
        fake_clang.chmod(0o755)
        (payload_dir / "include" / "curl" / "curl.h").write_text("/* fake curl header */\n")
        payload = self.tmp / "payload.tar"
        with tarfile.open(payload, "w") as archive:
            archive.add(payload_dir / "bin", arcname="./bin")
            archive.add(payload_dir / "include", arcname="./include")
            archive.add(payload_dir / "lib", arcname="./lib")
        fake_docker = self.tmp / "fake-docker"
        fake_docker.write_text(
            "#!/bin/sh\n"
            "set -eu\n"
            f"cat {str(payload)!r}\n"
        )
        fake_docker.chmod(0o755)
        heavy_root = self.tmp / "heavy"
        errors, info = preflight.prepare_compile_toolchain(
            heavy_root, "sha256:present", str(fake_docker), ["clang", "libcurl"]
        )
        self.assertEqual(errors, [])
        self.assertEqual(info["clangVersion"], "clang version 18.1.3 (fake)")
        self.assertTrue(pathlib.Path(info["libcurlHeader"]).is_file())
        wrapper_dir = pathlib.Path(info["directory"]) / "wrapper"
        env = dict(os.environ)
        env["PATH"] = str(wrapper_dir) + os.pathsep + env.get("PATH", "")
        result = subprocess.run(["clang", "--version"], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("clang version 18.1.3 (fake)", result.stdout)
        suite = self.tmp / "fake-suite.sh"
        suite.write_text("#!/bin/sh\nset -eu\nclang --version >/dev/null\n")
        result = subprocess.run(["sh", str(suite)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_environment_failure_makes_cache_red_and_from_suite_auth_keyring_reruns_only_it(self):
        table = json.loads((ROOT / ".github/ci/suites.json").read_text(encoding="utf-8"))
        by_id = {row["id"]: row for row in table["suites"]}
        selected = ["auth-keyring", "build-provenance"]
        blobs = preflight.git_tracked_blobs(ROOT)
        build_dir = self.tmp / "build"
        build_key = "k" * 64
        commit = "c" * 40
        binary = "b" * 64

        def partition(from_suite=None):
            return preflight.suites_to_run(
                selected, by_id, "sqlite", build_dir,
                commit=commit, tree="t" * 40, binary_sha256=binary,
                build_key=build_key, tracked_blobs=blobs,
                from_suite=from_suite,
            )

        to_run, reused, hashes = partition()
        self.assertEqual(to_run, selected)
        updated = preflight.update_suite_cache(
            build_dir, "sqlite", to_run, hashes,
            "- FAIL `auth-keyring` [sqlite 1] exit=127: `sh tests/keyring/run_profiles.sh http sqlite`\n"
            "- PASS `build-provenance` [sqlite 4]: `python3 -m unittest discover -s tests/c8 -p test_*.py`\n"
            "- totals: ran=1 skipped=0 failed=1\n",
            commit=commit, tree="t" * 40, binary_sha256=binary, build_key=build_key,
        )
        self.assertEqual(updated["failed"], ["auth-keyring"])
        self.assertEqual(updated["passed"], ["build-provenance"])
        self.assertFalse(preflight.suite_cache_path(build_dir, "sqlite", "auth-keyring").exists())
        self.assertTrue(preflight.suite_cache_path(build_dir, "sqlite", "build-provenance").exists())
        to_run, reused, _ = partition(from_suite="auth-keyring")
        self.assertEqual(to_run, ["auth-keyring"])
        self.assertEqual(reused, ["build-provenance"])


class PythonImportCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)
        self.root = self.tmp / "repo"
        (self.root / "tests" / "keyring").mkdir(parents=True)
        (self.root / "tests" / "keyring" / "run_profiles.sh").write_text(
            "#!/bin/sh\nSQLITE_TEST=test_mcp_profiles.py\n", encoding="utf-8",
        )
        self.test_file = self.root / "tests" / "keyring" / "test_mcp_profiles.py"
        self.tracked = [
            "tests/keyring/run_profiles.sh",
            "tests/keyring/test_mcp_profiles.py",
        ]
        self.by_id = {
            "auth-keyring": {
                "id": "auth-keyring",
                "shard": "live-web",
                "paths": ["^tests/keyring/"],
                "sqlite": [{"argv": ["sh", "tests/keyring/run_profiles.sh", "http", "sqlite"]}],
                "postgres": [],
            }
        }
        self.venv = self.tmp / "venv"
        (self.venv / "bin").mkdir(parents=True)
        site = self.tmp / "site"
        site.mkdir()
        (site / "present_fake_module.py").write_text("VALUE = 1\n", encoding="utf-8")
        wrapper = self.venv / "bin" / "python"
        wrapper.write_text(
            "#!/bin/sh\n"
            f"PYTHONPATH={shlex.quote(str(site))} exec {shlex.quote(sys.executable)} \"$@\"\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_missing_third_party_module_names_module_and_importing_file(self):
        self.test_file.write_text(
            "from present_fake_module import VALUE\n"
            "import missing_fake_module\n",
            encoding="utf-8",
        )
        errors, info = preflight.check_suite_python_imports(
            self.root, ["auth-keyring"], self.by_id, self.venv,
            tracked_paths=self.tracked,
        )
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("missing_fake_module", errors[0])
        self.assertIn("tests/keyring/test_mcp_profiles.py", errors[0])
        self.assertNotIn("present_fake_module", "\n".join(errors))
        self.assertEqual(info["modules"], ["missing_fake_module", "present_fake_module"])

    def test_present_third_party_module_passes(self):
        self.test_file.write_text(
            "from present_fake_module import VALUE\n",
            encoding="utf-8",
        )
        errors, info = preflight.check_suite_python_imports(
            self.root, ["auth-keyring"], self.by_id, self.venv,
            tracked_paths=self.tracked,
        )
        self.assertEqual(errors, [])
        self.assertEqual(info["modules"], ["present_fake_module"])

    def test_optional_imports_are_not_required(self):
        self.test_file.write_text(
            "from typing import TYPE_CHECKING\n"
            "try:\n"
            "    import missing_optional_try\n"
            "except ImportError:\n"
            "    pass\n"
            "try:\n"
            "    import missing_optional_tuple\n"
            "except (ImportError, OSError):\n"
            "    pass\n"
            "try:\n"
            "    import missing_optional_module_not_found\n"
            "except ModuleNotFoundError:\n"
            "    pass\n"
            "if TYPE_CHECKING:\n"
            "    import missing_optional_type_check\n"
            "from present_fake_module import VALUE\n",
            encoding="utf-8",
        )
        imports = preflight.discover_suite_python_imports(
            self.root, ["auth-keyring"], self.by_id, tracked_paths=self.tracked,
        )
        self.assertEqual(sorted(imports), ["present_fake_module"])
        errors, info = preflight.check_suite_python_imports(
            self.root, ["auth-keyring"], self.by_id, self.venv,
            tracked_paths=self.tracked,
        )
        self.assertEqual(errors, [])
        self.assertEqual(info["modules"], ["present_fake_module"])


class BuildKeyTests(unittest.TestCase):
    def test_native_build_reuse_requires_source_and_toolchain_image_and_binary(self):
        native_hash = "1" * 64
        image = "sha256:image"
        build_key = preflight.native_build_key(native_hash, image)
        meta = {
            "schemaVersion": 2,
            "commit": "old-commit",
            "nativeInputHash": native_hash,
            "toolchainImageId": image,
            "nativeBuildKey": build_key,
            "binarySha256": "b" * 64,
        }
        self.assertTrue(preflight.build_reusable(meta, "b" * 64, native_hash, image, build_key))
        # A test/docs-only commit may reuse the same product artifact.
        self.assertTrue(preflight.build_reusable(meta, "b" * 64, native_hash, image, build_key))
        self.assertFalse(preflight.build_reusable(meta, "c" * 64, native_hash, image, build_key))
        changed_source_key = preflight.native_build_key("2" * 64, image)
        self.assertNotEqual(changed_source_key, build_key)
        self.assertFalse(preflight.build_reusable(meta, "b" * 64, "2" * 64, image, changed_source_key))
        changed_image_key = preflight.native_build_key(native_hash, "sha256:other")
        self.assertNotEqual(changed_image_key, build_key)
        self.assertFalse(preflight.build_reusable(meta, "b" * 64, native_hash, "sha256:other", changed_image_key))
        self.assertFalse(preflight.build_reusable(dict(meta, schemaVersion=1), "b" * 64, native_hash, image, build_key))

    def test_product_source_change_detection(self):
        self.assertTrue(preflight.product_source_changed({"changedFiles": ["src/main.blood"]}))
        self.assertTrue(preflight.product_source_changed({"changedFiles": ["package.blood"]}))
        self.assertTrue(preflight.product_source_changed({"changedFiles": ["package.lock"]}))
        self.assertTrue(preflight.product_source_changed({"changedFiles": ["toolchain/blood.lock"]}))
        self.assertTrue(preflight.product_source_changed({"changedFiles": ["skills/plasma/SKILL.md"]}))
        self.assertFalse(preflight.product_source_changed({"changedFiles": ["tests/demo/test.py"]}))
        self.assertFalse(preflight.product_source_changed({"changedFiles": ["docs/guide.md"]}))

    def test_changed_source_file_invalidates_all_suite_inputs_but_test_only_targets_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            files = {
                "package.blood": "pkg\n",
                "package.lock": "lock\n",
                "toolchain/blood.lock": "version=0.0.28\n",
                "src/main.blood": "fn main(){}\n",
                "tests/a/test.py": "a1\n",
                "tests/b/test.py": "b1\n",
                "docs/guide.md": "doc1\n",
                ".github/ci/suites.json": json.dumps({"schemaVersion": 1, "suites": []}),
            }
            for rel, text in files.items():
                path = repo / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)

            def commit(message):
                subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
                subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                "commit", "-qm", message], check=True)

            commit("base")
            by_id = {
                "a": {"id": "a", "shard": "live-web", "paths": ["^tests/a/", "^src/a/"], "sqlite": [["true"]]},
                "b": {"id": "b", "shard": "live-web", "paths": ["^tests/b/"], "sqlite": [["true"]]},
            }
            binary = "b" * 64
            native1 = ci_plan.digest_inputs(repo, ci_plan.native_input_path)
            key1 = preflight.native_build_key(native1, "sha256:img")
            blobs1 = preflight.git_tracked_blobs(repo)
            a1 = preflight.suite_input_hash("a", by_id["a"], key1, blobs1, binary)
            b1 = preflight.suite_input_hash("b", by_id["b"], key1, blobs1, binary)

            (repo / "tests/a/test.py").write_text("a2\n")
            commit("test-only change")
            native2 = ci_plan.digest_inputs(repo, ci_plan.native_input_path)
            key2 = preflight.native_build_key(native2, "sha256:img")
            self.assertEqual(native1, native2)
            self.assertEqual(key1, key2)
            blobs2 = preflight.git_tracked_blobs(repo)
            a2 = preflight.suite_input_hash("a", by_id["a"], key2, blobs2, binary)
            b2 = preflight.suite_input_hash("b", by_id["b"], key2, blobs2, binary)
            self.assertNotEqual(a1, a2)
            self.assertEqual(b1, b2)

            (repo / "src/main.blood").write_text("fn main(){1}\n")
            commit("product source change")
            native3 = ci_plan.digest_inputs(repo, ci_plan.native_input_path)
            key3 = preflight.native_build_key(native3, "sha256:img")
            self.assertNotEqual(native2, native3)
            self.assertNotEqual(key2, key3)
            blobs3 = preflight.git_tracked_blobs(repo)
            a3 = preflight.suite_input_hash("a", by_id["a"], key3, blobs3, binary)
            b3 = preflight.suite_input_hash("b", by_id["b"], key3, blobs3, binary)
            self.assertNotEqual(a2, a3)
            self.assertNotEqual(b2, b3)

            (repo / "docs/guide.md").write_text("doc2\n")
            commit("docs only")
            self.assertEqual(
                ci_plan.digest_inputs(repo, ci_plan.native_input_path), native3,
            )


class SuiteCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp_obj.name)
        self.by_id = {
            "a": {"id": "a", "shard": "live-web", "paths": ["^tests/a/"], "sqlite": [["true"]]},
            "b": {"id": "b", "shard": "live-web", "paths": ["^tests/b/"], "sqlite": [["true"]]},
        }
        self.blobs = [("tests/a/test.py", "a1"), ("tests/b/test.py", "b1")]
        self.binary = "1" * 64
        self.key = "k" * 64
        self.commit = "c" * 40
        self.tree = "t" * 40

    def tearDown(self):
        self.tmp_obj.cleanup()

    def partition(self, selected=None, blobs=None, commit=None, from_suite=None,
                  force_all=False, key=None, binary=None,
                  environment_fingerprint="", changed_files=None):
        return preflight.suites_to_run(
            selected or ["a", "b"], self.by_id, "sqlite", self.root,
            commit=commit or self.commit, tree=self.tree,
            binary_sha256=binary or self.binary, build_key=key or self.key,
            tracked_blobs=self.blobs if blobs is None else blobs,
            from_suite=from_suite, force_all=force_all,
            environment_fingerprint=environment_fingerprint,
            changed_files=changed_files,
        )

    def cache_passes(self, selected, output_lines=None, blobs=None, key=None, binary=None,
                     commit=None, environment_fingerprint=""):
        to_run, _, hashes = self.partition(
            selected=selected, blobs=blobs, key=key, binary=binary,
            commit=commit, environment_fingerprint=environment_fingerprint,
        )
        lines = output_lines or [f"- PASS `{sid}` [sqlite 1]: `true`" for sid in to_run]
        return preflight.update_suite_cache(
            self.root, "sqlite", to_run, hashes, "\n".join(lines),
            commit=commit or self.commit, tree=self.tree,
            binary_sha256=binary or self.binary, build_key=key or self.key,
            environment_fingerprint=environment_fingerprint,
        )

    def test_cache_skips_unchanged_suites_and_reruns_only_changed_suite(self):
        _, _, before = self.partition()
        self.cache_passes(["a", "b"])
        to_run, reused, after = self.partition()
        self.assertEqual(to_run, [])
        self.assertEqual(reused, ["a", "b"])
        self.assertEqual(before, after)

        changed_blobs = [("tests/a/test.py", "a2"), ("tests/b/test.py", "b1")]
        to_run, reused, _ = self.partition(blobs=changed_blobs)
        self.assertEqual(to_run, ["a"])
        self.assertEqual(reused, ["b"])

        product_changed = self.partition(blobs=changed_blobs, key="n" * 64)
        self.assertEqual(product_changed[0], ["a", "b"])
        self.assertEqual(product_changed[1], [])

        forced = self.partition(force_all=True)
        self.assertEqual(forced[0], ["a", "b"])
        self.assertEqual(forced[1], [])

    def test_shared_unmatched_test_helper_forces_all_suites(self):
        self.cache_passes(["a", "b"])
        to_run, reused, _ = self.partition(changed_files=["tests/shared/helper.py"])
        self.assertEqual(to_run, ["a", "b"])
        self.assertEqual(reused, [])
        # Docs-only changes are provably non-product and do not force cached suites.
        to_run, reused, _ = self.partition(changed_files=["docs/guide.md"])
        self.assertEqual(to_run, [])
        self.assertEqual(reused, ["a", "b"])
        self.assertTrue(preflight.unmatched_changed_file_forces_all(
            ["tests/shared/helper.py"], self.by_id))
        self.assertFalse(preflight.unmatched_changed_file_forces_all(
            ["tests/a/test.py", "docs/guide.md"], self.by_id))

    def test_changed_environment_fingerprint_invalidates_cached_passes(self):
        self.cache_passes(["a", "b"], environment_fingerprint="env-1")
        self.assertEqual(self.partition(environment_fingerprint="env-1")[:2], ([], ["a", "b"]))
        to_run, reused, _ = self.partition(environment_fingerprint="env-2")
        self.assertEqual(to_run, ["a", "b"])
        self.assertEqual(reused, [])

    def test_environment_fingerprint_tracks_venv_blood_and_pg_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            venv = make_venv(root)
            site_pkg = venv / "lib" / "site-packages" / "pkg.py"
            site_pkg.parent.mkdir(parents=True)
            site_pkg.write_text("version = 1\n")
            blood = root / "blood"
            blood.write_text("blood1\n")
            node = root / "node"
            node.write_text("node1\n")
            pg = root / "pg-native"
            (pg / "lib").mkdir(parents=True)
            (pg / "bin").mkdir(parents=True)
            (pg / "lib" / "libpq.so").write_text("libpq1\n")
            (pg / "bin" / "postgres").write_text("pg1\n")
            chromium = root / "chromium"
            chromium.write_text("chromium1\n")
            tool_info = {
                "venv": venv,
                "blood": blood,
                "bloodVersion": "blood 0.0.28 (#one)",
                "node": node,
                "nodeVersion": "v24.0.0",
                "toolchainImageId": "sha256:image",
            }
            fp1 = preflight.preflight_environment_fingerprint(tool_info, pg, chromium)
            site_pkg.write_text("version = 2 changed bytes\n")
            fp2 = preflight.preflight_environment_fingerprint(tool_info, pg, chromium)
            self.assertNotEqual(fp1, fp2)
            blood.write_text("blood2 changed bytes\n")
            fp3 = preflight.preflight_environment_fingerprint(tool_info, pg, chromium)
            self.assertNotEqual(fp2, fp3)
            tool_info["bloodVersion"] = "blood 0.0.29 (#two)"
            fp4 = preflight.preflight_environment_fingerprint(tool_info, pg, chromium)
            self.assertNotEqual(fp3, fp4)
            (pg / "lib" / "libpq.so").write_text("libpq2 changed bytes\n")
            fp5 = preflight.preflight_environment_fingerprint(tool_info, pg, chromium)
            self.assertNotEqual(fp4, fp5)

            # Package metadata/version output also changes the venv fingerprint.
            def fake_python(argv, timeout=None):
                return Result(0, '{"python":"3.14.4","packages":["demo==1"]}\n')

            v1 = preflight.venv_fingerprint(venv, run_cmd=fake_python)
            def fake_python_changed(argv, timeout=None):
                return Result(0, '{"python":"3.14.4","packages":["demo==2"]}\n')

            v2 = preflight.venv_fingerprint(venv, run_cmd=fake_python_changed)
            self.assertNotEqual(v1, v2)

    def test_resume_from_named_suite_requires_same_commit_and_binary_and_reruns_failures(self):
        self.cache_passes(["a", "b"])
        # Different commit or binary must not skip earlier suites on resume.
        to_run, reused, _ = self.partition(commit="d" * 40, from_suite="b")
        self.assertEqual(to_run, ["a", "b"])
        self.assertEqual(reused, [])
        to_run, reused, _ = self.partition(binary="2" * 64, from_suite="b")
        self.assertEqual(to_run, ["a", "b"])
        # Same commit/binary: cached a skips, named b runs when it has no pass cache.
        preflight.clear_suite_cache(preflight.suite_cache_path(self.root, "sqlite", "b"))
        to_run, reused, _ = self.partition(from_suite="b")
        self.assertEqual(to_run, ["b"])
        self.assertEqual(reused, ["a"])
        # A suite that failed on the product has no pass cache and runs even before named suite.
        preflight.clear_suite_cache(preflight.suite_cache_path(self.root, "sqlite", "a"))
        self.cache_passes(["b"])
        preflight.clear_suite_cache(preflight.suite_cache_path(self.root, "sqlite", "a"))
        to_run, reused, _ = self.partition(from_suite="b")
        self.assertEqual(to_run, ["a"])
        self.assertEqual(reused, ["b"])

    def test_failed_suite_cache_is_removed_and_no_cache_written_without_pass(self):
        self.cache_passes(["a", "b"])
        path_a = preflight.suite_cache_path(self.root, "sqlite", "a")
        path_b = preflight.suite_cache_path(self.root, "sqlite", "b")
        self.assertTrue(path_a.is_file() and path_b.is_file())
        # Simulate a earlier cached pass then a product failure on a, pass on b.
        to_run, _, hashes = self.partition(force_all=True)
        updated = preflight.update_suite_cache(
            self.root, "sqlite", to_run, hashes,
            "- FAIL `a` [sqlite 1] exit=1: `true`\n- PASS `b` [sqlite 1]: `true`\n- totals: ran=1 skipped=0 failed=1",
            commit=self.commit, tree=self.tree,
            binary_sha256=self.binary, build_key=self.key,
        )
        self.assertEqual(updated["failed"], ["a"])
        self.assertEqual(updated["passed"], ["b"])
        self.assertFalse(path_a.is_file())
        self.assertTrue(path_b.is_file())
        to_run, reused, _ = self.partition()
        self.assertEqual(to_run, ["a"])
        self.assertEqual(reused, ["b"])

    def test_parse_results_and_dedupe_count_as_pass(self):
        passed, failed, _ = preflight.parse_suite_results(
            "- PASS `a` [sqlite 1]: `x`\n"
            "- dedupe `b` [sqlite 1] identical command already run by `a`\n"
            "- skip `c` [sqlite 1] missing optional lane test `x`\n"
            "- FAIL `d` [sqlite 1] exit=2: `y`\n"
            "- BLOCKED unknown suite id `e`\n"
        )
        self.assertEqual(passed, {"a", "b"})
        self.assertEqual(failed, {"d", "e"})

    def test_from_suite_name_validation(self):
        self.assertIsNone(preflight.validate_from_suite(["a", "b"], self.by_id, "b"))
        self.assertIsNone(preflight.validate_from_suite(["a", "b"], self.by_id, None))
        self.assertIn("not a selected suite", preflight.validate_from_suite(["a"], self.by_id, "b"))
        self.assertIn("not a selected suite", preflight.validate_from_suite(["a"], self.by_id, "missing"))
        self.assertIn("not a selected suite", preflight.validate_from_suite([], self.by_id, "a"))
        bad = {"a": {"id": "a", "shard": "live-web", "paths": [], "sqlite": [], "postgres": []}}
        self.assertIn("not a selected suite", preflight.validate_from_suite(["a"], bad, "a"))


class LaneOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)
        self.heavy_root = self.tmp / "heavy"
        self.worktree_a = self.tmp / "worktree-a"
        self.worktree_b = self.tmp / "worktree-b"
        self.worktree_a.mkdir()
        self.worktree_b.mkdir()

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_wrong_branch_worktree_or_build_dir_lane_is_refused(self):
        build_a = self.heavy_root / "out" / "candidate-lane-a"
        lane_a = "candidate-lane-a"
        branch_a = "swarm/candidate-lane-a"
        self.assertIsNone(preflight.lane_owner_error(
            build_a, lane_a, branch_a, self.worktree_a, self.heavy_root))
        self.assertIn("does not match branch/worktree lane", preflight.lane_owner_error(
            build_a, "candidate-lane-b", branch_a, self.worktree_a, self.heavy_root))
        self.assertIn("belongs to lane 'candidate-lane-a'", preflight.lane_owner_error(
            build_a, "candidate-lane-b", "swarm/candidate-lane-b",
            self.worktree_a, self.heavy_root))

        fd, error = preflight.acquire_lane_lock(
            build_a, lane_a, branch_a, self.worktree_a, self.heavy_root)
        self.assertIsNone(error)
        self.assertIsNotNone(fd)
        try:
            owner = json.loads(preflight.lane_owner_path(build_a).read_text())
            self.assertEqual(owner["lane"], lane_a)
            self.assertEqual(owner["branch"], branch_a)
            self.assertEqual(owner["worktree"], str(self.worktree_a.resolve()))
            self.assertIn("is owned by", preflight.lane_owner_error(
                build_a, lane_a, branch_a, self.worktree_b, self.heavy_root))
        finally:
            os.close(fd)

        # Non-candidate branches derive their lane from the worktree directory.
        worktree_name = self.tmp / "proof-work"
        worktree_name.mkdir()
        self.assertEqual(preflight.derive_lane("work/proof", worktree_name), "proof-work")

    def test_locked_build_dir_is_refused_by_a_second_preflight(self):
        build = self.heavy_root / "out" / "candidate-lane-lock"
        lane = "candidate-lane-lock"
        branch = "swarm/candidate-lane-lock"
        fd, error = preflight.acquire_lane_lock(
            build, lane, branch, self.worktree_a, self.heavy_root)
        self.assertIsNone(error)
        self.assertTrue((build / "preflight" / "lane.lock").is_file())
        self.assertTrue((build / "preflight" / "lane.json").is_file())
        child = (
            "import importlib.machinery, importlib.util, pathlib, sys\n"
            "loader = importlib.machinery.SourceFileLoader('pf', sys.argv[1])\n"
            "spec = importlib.util.spec_from_loader('pf', loader)\n"
            "mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)\n"
            "fd, err = mod.acquire_lane_lock(pathlib.Path(sys.argv[2]), sys.argv[3], "
            "sys.argv[4], pathlib.Path(sys.argv[5]), pathlib.Path(sys.argv[6]))\n"
            "print(err or 'acquired')\n"
            "raise SystemExit(0 if err else 2)\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", child, str(SCRIPTS / "ci-preflight"),
             str(build), lane, branch, str(self.worktree_a), str(self.heavy_root)],
            capture_output=True, text=True,
        )
        try:
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("locked by another ci-preflight run", res.stdout)
        finally:
            os.close(fd)

    def test_missing_recorded_worktree_same_lane_branch_is_taken_over(self):
        build = self.heavy_root / "out" / "candidate-lane-takeover"
        lane = "candidate-lane-takeover"
        branch = "swarm/candidate-lane-takeover"
        old_worktree = self.tmp / "gone-worktree"
        old_worktree.mkdir()
        fd, error = preflight.acquire_lane_lock(
            build, lane, branch, old_worktree, self.heavy_root)
        self.assertIsNone(error)
        os.close(fd)
        old_worktree.rmdir()
        self.assertIsNone(preflight.lane_owner_error(
            build, lane, branch, self.worktree_a, self.heavy_root))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            new_fd, new_error = preflight.acquire_lane_lock(
                build, lane, branch, self.worktree_a, self.heavy_root)
        try:
            self.assertIsNone(new_error)
            self.assertIsNotNone(new_fd)
            self.assertIn("taking over", out.getvalue())
            self.assertIn("missing worktree", out.getvalue())
            owner = json.loads(preflight.lane_owner_path(build).read_text())
            self.assertEqual(owner["worktree"], str(self.worktree_a.resolve()))
            self.assertEqual(owner["lane"], lane)
            self.assertEqual(owner["branch"], branch)
        finally:
            if new_fd is not None:
                os.close(new_fd)

        # A missing worktree does not excuse a branch mismatch.
        owner = json.loads(preflight.lane_owner_path(build).read_text())
        owner["worktree"] = str(old_worktree)
        owner["branch"] = "swarm/candidate-other"
        preflight.lane_owner_path(build).write_text(json.dumps(owner))
        self.assertIn("is owned by", preflight.lane_owner_error(
            build, lane, branch, self.worktree_a, self.heavy_root))

    def test_stale_lock_file_does_not_block_same_lane_resume_after_crash(self):
        build = self.heavy_root / "out" / "candidate-lane-resume"
        lane = "candidate-lane-resume"
        branch = "swarm/candidate-lane-resume"
        fd, error = preflight.acquire_lane_lock(
            build, lane, branch, self.worktree_a, self.heavy_root)
        self.assertIsNone(error)
        # Simulate a crashed process: kernel drops the flock, files stay behind.
        os.close(fd)
        lock_path = build / "preflight" / "lane.lock"
        owner_path = build / "preflight" / "lane.json"
        self.assertTrue(lock_path.is_file() and owner_path.is_file())
        self.assertIsNone(preflight.validate_from_suite(["a", "b"], {
            "b": {"id": "b", "sqlite": [["true"]], "postgres": []},
        }, "b"))
        resume_fd, resume_error = preflight.acquire_lane_lock(
            build, lane, branch, self.worktree_a, self.heavy_root)
        self.assertIsNone(resume_error)
        self.assertIsNotNone(resume_fd)
        try:
            self.assertEqual(json.loads(owner_path.read_text())["lane"], lane)
        finally:
            os.close(resume_fd)

    def test_main_refuses_mismatched_lane_before_writing_build_dir(self):
        build = self.heavy_root / "out" / "candidate-other"
        original_git = preflight.git
        preflight.git = lambda *args: (
            "swarm/candidate-actual"
            if args[:2] == ("rev-parse", "--abbrev-ref")
            else original_git(*args)
        )
        err = io.StringIO()
        out = io.StringIO()
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                rc = preflight.main([
                    "--heavy-root", str(self.heavy_root),
                    "--build-dir", str(build),
                    "--no-heavy",
                ])
        finally:
            preflight.git = original_git
        self.assertEqual(rc, 1)
        self.assertIn(
            "belongs to lane 'candidate-other', not 'candidate-actual'",
            err.getvalue(),
        )
        self.assertFalse(build.exists())


class FastSmokeRecordTests(unittest.TestCase):
    def test_red_fast_smoke_stage_finishes_red_and_writes_red_record(self):
        original_root = preflight.ROOT
        original_check_tools = preflight.check_required_tools
        original_stage_run = preflight.StageRunner.run
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            repo = tmp_path / "repo"
            repo.mkdir()
            subprocess.run(
                ["git", "-C", str(repo), "init", "-q", "-b",
                 "swarm/candidate-test-lane"],
                check=True,
            )
            (repo / ".github" / "ci").mkdir(parents=True)
            (repo / ".github" / "ci" / "suites.json").write_text(
                json.dumps({"extraSuites": [], "suites": []}), encoding="utf-8",
            )
            scripts_dir = repo / ".github" / "scripts"
            scripts_dir.mkdir(parents=True)
            plan_script = scripts_dir / "ci_plan.py"
            plan_script.write_text(
                "import argparse, json, pathlib, subprocess\n"
                "p = argparse.ArgumentParser()\n"
                "p.add_argument('--root')\n"
                "p.add_argument('--out', required=True)\n"
                "a = p.parse_args()\n"
                "commit = subprocess.check_output(['git', '-C', a.root, "
                "'rev-parse', 'HEAD'], text=True).strip()\n"
                "plan = {'candidate': commit, 'selectedSuites': [], "
                "'fixtures': [], 'fallback': False, 'unmappedFallback': False, "
                "'changedFiles': [], 'nativeInputHash': 'n' * 64, "
                "'webInputHash': 'w' * 64}\n"
                "pathlib.Path(a.out).write_text(json.dumps(plan), encoding='utf-8')\n",
                encoding="utf-8",
            )
            smoke_script = scripts_dir / "ci_fast_smoke.py"
            smoke_script.write_text(
                "import sys\n"
                "print('FAST-SMOKE fake red')\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            (scripts_dir / "ci_cheap_gates.py").write_text(
                "import sys\n"
                "if '--phase' in sys.argv and sys.argv[sys.argv.index('--phase') + 1] == 'pack':\n"
                "    print('a' * 64)\n"
                "raise SystemExit(0)\n",
                encoding="utf-8",
            )
            (repo / "toolchain").mkdir()
            (repo / "toolchain" / "blood.lock").write_text("version=0.0.28\n")
            vendor = repo / "vendor" / "libpq"
            (vendor / "include" / "postgresql").mkdir(parents=True)
            (vendor / "lib").mkdir(parents=True)
            (vendor / "include" / "postgresql" / "libpq-fe.h").write_text("h")
            (vendor / "lib" / "libpq.so").write_text("so")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=T",
                 "-c", "user.email=t@example.invalid", "commit", "-qm", "base"],
                check=True,
            )
            commit = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True,
            ).strip()

            heavy_root = tmp_path / "heavy"
            build_dir = heavy_root / "out" / "candidate-test-lane"
            build_dir.mkdir(parents=True)
            binary = build_dir / "plasma"
            binary.write_text("test-binary")
            image = "sha256:testimage"
            native_hash = "n" * 64
            build_key = preflight.native_build_key(native_hash, image)
            (build_dir / "build.json").write_text(json.dumps({
                "schemaVersion": 2,
                "commit": commit,
                "tree": subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"],
                    text=True,
                ).strip(),
                "nativeInputHash": native_hash,
                "toolchainImageId": image,
                "nativeBuildKey": build_key,
                "binarySha256": preflight.sha256_file(binary),
            }), encoding="utf-8")

            preflight.ROOT = repo
            preflight.check_required_tools = lambda args, build_dir: ([], {
                "venv": tmp_path / "venv",
                "toolchainImageId": image,
                "docker": "/bin/false",
                "blood": "/bin/false",
                "node": "/bin/false",
            })

            def stage_run(self, stage, argv, cwd, env=None):
                if stage in ("plan", "fast-smoke"):
                    return original_stage_run(self, stage, argv, cwd, env)
                if stage == "toolchain":
                    return original_stage_run(
                        self, stage,
                        [sys.executable, "-c",
                         "print('blood 0.0.28 (test-stage)')"],
                        cwd, env,
                    )
                if stage in (
                    "libpq-prepare", "pkg-fetch", "typecheck", "lint",
                    "native-unit-tests",
                ):
                    return original_stage_run(
                        self, stage,
                        [sys.executable, "-c", "pass"],
                        cwd, env,
                    )
                return original_stage_run(self, stage, argv, cwd, env)

            preflight.StageRunner.run = stage_run
            try:
                rc = preflight.main([
                    "--no-heavy",
                    "--heavy-root", str(heavy_root),
                    "--build-dir", str(build_dir),
                    "--revision", commit,
                    "--venv", str(tmp_path / "venv"),
                ])
            finally:
                preflight.ROOT = original_root
                preflight.check_required_tools = original_check_tools
                preflight.StageRunner.run = original_stage_run

            record_path = build_dir / "preflight" / "records" / f"{commit}.json"
            self.assertEqual(rc, 1)
            self.assertTrue(record_path.is_file())
            record = json.loads(record_path.read_text(encoding="utf-8"))
            self.assertEqual(record["status"], "red")
            smoke = [r for r in record["results"] if r["stage"] == "fast-smoke"]
            self.assertEqual(len(smoke), 1)
            self.assertEqual(smoke[0]["status"], "fail")
            self.assertEqual(smoke[0]["exitCode"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
