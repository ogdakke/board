#!/usr/bin/env python3
"""Entrypoint safety for the top-level binary after board-CLI dispatch.

`serve`, `check-config`, `migrate`, `bootstrap-owner`, `--config...`,
`--transport...` and no arguments must still reach the server/config path;
`--help` and `--version` are now answered by the Board CLI and must be the
only intentionally changed outputs. Offline only; no listener stays running.
"""
import argparse
import base64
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
    repo = pathlib.Path(__file__).resolve().parents[2]
    cases = json.loads((repo / "tests/c7/config-cases.json").read_text())["base_env"]
    cases["BOARD_AUTH_SESSION_KEY"] = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
    cases["BOARD_AUTH_CURSOR_KEY"] = base64.urlsafe_b64encode(bytes(range(32, 64))).decode().rstrip("=")
    rows = []

    def run(name, argv, env, timeout=20):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": env.get("HOME", "/tmp"), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")}
        for k, v in env.items():
            if k not in ("PATH", "HOME", "LD_LIBRARY_PATH"):
                e[k] = str(v)
        r = subprocess.run([str(exe), *argv], env=e, capture_output=True, text=True, timeout=timeout)
        rows.append({"name": name, "rc": r.returncode})
        return r

    def check(name, fn):
        try:
            detail = fn()
            rows.append({"name": name, "status": "passed", "detail": detail})
        except Exception as error:  # noqa: BLE001
            rows.append({"name": name, "status": "failed", "detail": f"{type(error).__name__}: {error}"})
            raise

    def config_paths():
        empty = run("serve-empty-env", ["serve"], {})
        assert empty.returncode != 0 and "usage: plasma" not in empty.stdout, (empty.returncode, empty.stdout, empty.stderr)
        assert ("config:" in empty.stderr) or ("serve:" in empty.stderr), empty.stderr
        noargs = run("no-args", [], {})
        assert noargs.returncode != 0 and "usage: plasma" not in noargs.stdout, (noargs.returncode, noargs.stdout, noargs.stderr)
        assert ("config:" in noargs.stderr) or ("serve:" in noargs.stderr), noargs.stderr
        missing = run("config-missing", ["--config", "missing.toml", "check-config"], cases)
        assert missing.returncode == 78 and missing.stderr.startswith("config:"), (missing.returncode, missing.stderr)
        transport = run("transport-bad", ["--transport", "bogus"], cases)
        assert transport.returncode == 64 and transport.stderr.startswith("config: CLI_USAGE"), (transport.returncode, transport.stderr)
        stdio = run("transport-stdio", ["--transport", "stdio", "serve"], cases)
        assert stdio.returncode != 0 and stdio.stderr.startswith("config:"), (stdio.returncode, stdio.stderr)
        return {"serve": empty.returncode, "noArgs": noargs.returncode, "config": missing.returncode, "transport": transport.returncode}
    check("serve, no-args, --config and --transport reach config/server path", config_paths)

    def check_and_migrate():
        with tempfile.TemporaryDirectory(prefix="atlas-entry-") as raw:
            root = pathlib.Path(raw)
            env = dict(cases)
            env.update({"HOME": str(root), "BOARD_DATA_DIR": str(root / "data"), "BOARD_MIGRATIONS": "auto", "BOARD_DB_DRIVER": "sqlite", "BOARD_STORAGE_DRIVER": "local"})
            cfg = run("check-config", ["check-config"], env)
            assert cfg.returncode == 0 and "configuration valid" in cfg.stdout and "database=sqlite" in cfg.stdout, (cfg.returncode, cfg.stdout, cfg.stderr)
            mig = run("migrate", ["migrate"], env)
            assert mig.returncode == 0 and "migration: schema version" in mig.stdout, (mig.returncode, mig.stdout, mig.stderr)
            assert (root / "data" / "board.sqlite3").is_file()
            boot = run("bootstrap-owner", ["bootstrap-owner"], env)
            assert boot.returncode != 0 and boot.stderr.startswith("bootstrap:"), (boot.returncode, boot.stderr)
            assert "usage: plasma" not in boot.stdout
            return {"check-config": cfg.returncode, "migrate": mig.returncode, "bootstrap-owner": boot.returncode}
    check("check-config, migrate and bootstrap-owner reach server/config path", check_and_migrate)

    def help_version():
        help_run = run("help", ["--help"], {})
        assert help_run.returncode == 0 and "usage: plasma <command>" in help_run.stdout, (help_run.returncode, help_run.stdout[:300], help_run.stderr)
        assert "not available in this build yet:" in help_run.stdout and "\n  tasks create " not in help_run.stdout, help_run.stdout[:1200]
        ver = run("version", ["--version"], {})
        assert ver.returncode == 0 and ver.stdout == "0.89.0\n", (ver.returncode, ver.stdout)
        verj = run("version-json", ["--version", "--json"], {})
        assert verj.returncode == 0 and json.loads(verj.stdout) == {"version": "0.89.0"}, (ver.returncode, verj.stdout)
        return {"help": help_run.returncode, "version": ver.stdout.strip()}
    check("--help and --version Board CLI outputs", help_version)

    print(json.dumps({"ok": True, "checks": rows}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001
        print(f"FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
