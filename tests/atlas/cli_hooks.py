#!/usr/bin/env python3
"""Native `plasma hooks uninstall` and hidden `hook` no-op checks.

Every case runs with a temporary HOME directory; the real home directory is
never read or written. No server or network is used. Files are checked for
exact preservation of unrelated bytes, marker-only removal, symlinked
parents/final files with link and mode preservation, malformed/unreadable
config refusals, Pi soft errors, and idempotent second runs.
"""
import argparse
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import traceback


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path)
    a = ap.parse_args()
    exe = a.binary.resolve()
    os.umask(0o077)
    scratch = a.scratch.resolve() if a.scratch else None
    if scratch:
        scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    rows = []

    def run(home, args, env=None, input_text=None, expect=None):
        e = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        }
        if env:
            e.update({k: str(v) for k, v in env.items()})
        r = subprocess.run(
            [str(exe), *args], env=e, input=input_text, capture_output=True, text=True,
            timeout=30, cwd=str(home),
        )
        if expect is not None:
            assert r.returncode == expect, (args, r.returncode, r.stdout, r.stderr)
        rows.append({"args": args, "rc": r.returncode})
        return r

    def check(name, fn):
        try:
            detail = fn()
            rows.append({"name": name, "status": "passed", "detail": detail})
        except Exception as error:  # noqa: BLE001
            rows.append({"name": name, "status": "failed", "detail": f"{type(error).__name__}: {error}"})
            raise

    def with_home(fn):
        kwargs = {"dir": str(scratch)} if scratch else {}
        with tempfile.TemporaryDirectory(prefix="atlas-hooks-", **kwargs) as raw:
            home = pathlib.Path(raw)
            assert home != pathlib.Path.home() and home != pathlib.Path.home().resolve()
            return fn(home)

    def write(path, text, mode=None):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(text, encoding="utf-8")
        if mode is not None:
            path.chmod(mode)
        return text

    def tree_snapshot(home):
        out = {}
        for base, dirs, files in os.walk(home, followlinks=False):
            dirs.sort()
            files.sort()
            basep = pathlib.Path(base)
            for name in dirs + files:
                p = basep / name
                rel = str(p.relative_to(home))
                info = p.lstat()
                if stat.S_ISLNK(info.st_mode):
                    out[rel] = ("symlink", os.readlink(p))
                elif stat.S_ISDIR(info.st_mode):
                    out[rel] = ("dir", info.st_mode)
                elif stat.S_ISREG(info.st_mode):
                    try:
                        out[rel] = ("file", p.read_bytes())
                    except PermissionError:
                        out[rel] = ("file-mode", info.st_mode, info.st_size, info.st_ino)
                else:
                    out[rel] = ("other", info.st_mode)
        return out

    def hook_line(agent, cli="vb"):
        return f"{cli} hook stop --agent {agent} 2>/dev/null || true"

    def fixture_agents(home, claude_cli="vb"):
        at = {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "PI_CODING_AGENT_DIR": str(home / "pi-agent"),
        }
        claude = home / ".claude" / "settings.json"
        codex = home / ".codex" / "hooks.json"
        cursor = home / ".cursor" / "hooks.json"
        cursor_cfg = home / ".cursor" / "cli-config.json"
        pi = home / "pi-agent" / "extensions" / "board.ts"
        # Deliberately compact/nonstandard JSON for claude, with an unrelated
        # nested array that must keep its exact bytes.
        claude_text = (
            '{"model":"opus","permissions":{"allow":["Bash(ls:*)","Bash(${cli} reply:*)",'
            '"Bash(${cli} post:*)","Bash(${cli} read:*)","Bash(${cli} channels:*)",'
            '"Bash(${cli} update:*)"],"deny":["Bash(rm:*)"]},'
            '"hooks":{"Stop":[{"matcher":"unrelated","hooks":[{"type":"command","command":"say done"}]},'
            f'{{"hooks":[{{"type":"command","command":{json.dumps(hook_line("claude", claude_cli))},"timeout":10}}]}}],'
            '"PreToolUse":[]},"custom":{"spacing":[1,  2, 3]}}'
        ).replace("${cli}", claude_cli)
        write(claude, claude_text)
        write(codex, json.dumps({"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": hook_line("codex", "vercel board"), "timeout": 10}
        ]}]}}))
        write(cursor, json.dumps({"version": 1, "hooks": {"stop": [
            {"command": hook_line("cursor", "vb"), "timeout": 10}
        ]}}))
        write(cursor_cfg, json.dumps({"permissions": {"allow": ["Shell(ls)", "Shell(vb)"]}}))
        write(pi, "// Added by `plasma hooks install pi`\n"
                  f"const COMMAND = {json.dumps(hook_line('pi', 'plasma'))}\n"
                  "export default function board() {}\n")
        return at, claude, codex, cursor, cursor_cfg, pi, claude_text

    def hook_noop():
        def body(home):
            at, *files = fixture_agents(home)
            before = tree_snapshot(home)
            for agent in ("claude", "codex", "cursor", "pi"):
                payload = json.dumps({"session_id": "s-1", "cwd": str(home), "stop_hook_active": False})
                r = run(home, ["hook", "stop", "--agent", agent], at, input_text=payload, expect=0)
                assert r.stdout == "" and r.stderr == "", (agent, r.stdout, r.stderr)
            r = run(home, ["hook"], at, input_text="{}", expect=0)
            assert r.stdout == "" and r.stderr == ""
            # Run as a shell hook would, including redirection.
            e = dict(os.environ, HOME=str(home))
            shell = subprocess.run(
                ["/bin/sh", "-c", f"{exe} hook stop --agent claude 2>/dev/null || true"],
                env=e, input="{}", capture_output=True, text=True, timeout=30,
            )
            assert shell.returncode == 0 and shell.stdout == "", (shell.returncode, shell.stdout, shell.stderr)
            assert tree_snapshot(home) == before, "hook no-op changed files"
            return {"agents": 4}
        return with_home(body)
    check("hidden hook is a silent no-op for every agent and changes no files", hook_noop)

    def gone_and_unknown():
        def body(home):
            at, *files = fixture_agents(home)
            before = tree_snapshot(home)
            for argv, action in [
                (["hooks"], ""),
                (["hooks", "install"], "install"),
                (["hooks", "status", "claude"], "status"),
            ]:
                r = run(home, argv, at, expect=2)
                prefix = f"error: `plasma hooks{'' if not action else ' ' + action}` is gone. Turn-end hooks were removed."
                assert r.stderr.startswith(prefix + "\n\n  Clear an earlier install:\n    plasma hooks uninstall\n"), (argv, r.stderr)
                assert r.stdout == "", (argv, r.stdout)
            r = run(home, ["hooks", "--json"], at, expect=2)
            doc = json.loads(r.stderr)
            assert doc["reason"] == "unknown_command" and doc["message"] == "`plasma hooks` is gone. Turn-end hooks were removed.", doc
            assert doc["next"] == [{"command": "plasma hooks uninstall", "argv": ["plasma", "hooks", "uninstall"], "when": "Clear an earlier install"}], doc
            r = run(home, ["hooks", "uninstall", "gemini"], at, expect=2)
            assert r.stderr.startswith("error: Unknown agent gemini. The agents are claude, codex, cursor, pi.\n"), r.stderr
            assert "See how to use it:\n    plasma hooks --help\n" in r.stderr, r.stderr
            r = run(home, ["hooks", "uninstall", "--json", "gemini"], at, expect=2)
            doc = json.loads(r.stderr)
            assert doc["reason"] == "invalid_arguments", doc
            assert doc["message"] == "Unknown agent gemini. The agents are claude, codex, cursor, pi.", doc
            assert doc["next"] == [{"command": "plasma hooks --help", "argv": ["plasma", "hooks", "--help"], "when": "See how to use it"}], doc
            # Validate all names before touching any file.
            r = run(home, ["hooks", "uninstall", "claude", "gemini"], at, expect=2)
            assert "Unknown agent gemini" in r.stderr, r.stderr
            assert tree_snapshot(home) == before, "validation failure changed files"
            # Empty HOME with no directories: all agents unchanged and nothing created.
            empty = home / "empty"
            empty.mkdir()
            r = run(empty, ["hooks", "uninstall"], {"HOME": str(empty)}, expect=0)
            assert r.stdout == (
                "Claude Code  not installed\nCodex        not installed\n"
                "Cursor       not installed\nPi           not installed\n"
            ), r.stdout
            assert tree_snapshot(empty) == {}, tree_snapshot(empty)
            return {"cases": 7}
        return with_home(body)
    check("hooks gone messages, unknown agent validation and empty-home no-op", gone_and_unknown)

    def uninstall_all():
        def body(home):
            at, claude, codex, cursor, cursor_cfg, pi, claude_text = fixture_agents(home)
            r = run(home, ["hooks", "uninstall"], at, expect=0)
            assert r.stderr == "", r.stderr
            assert r.stdout == (
                "Claude Code  removed  ~/.claude/settings.json\n"
                "Codex        removed  ~/.codex/hooks.json\n"
                "Cursor       removed  ~/.cursor/hooks.json\n"
                "Pi           removed  ~/pi-agent/extensions/board.ts\n"
            ), r.stdout
            claude_after = claude.read_text()
            parsed = json.loads(claude_after)
            assert parsed["model"] == "opus", parsed
            assert parsed["permissions"]["deny"] == ["Bash(rm:*)"], parsed
            assert parsed["permissions"]["allow"] == ["Bash(ls:*)"], parsed
            assert parsed["hooks"]["PreToolUse"] == [], parsed
            assert parsed["hooks"]["Stop"][0]["hooks"][0]["command"] == "say done", parsed
            assert len(parsed["hooks"]["Stop"]) == 1, parsed
            # Unrelated entries/bytes survive exactly.
            assert '"model":"opus"' in claude_after, claude_after
            assert '"deny":["Bash(rm:*)"]' in claude_after, claude_after
            assert '{"matcher":"unrelated","hooks":[{"type":"command","command":"say done"}]}' in claude_after, claude_after
            assert '"PreToolUse":[]' in claude_after, claude_after
            assert '"custom":{"spacing":[1,  2, 3]}' in claude_after, claude_after
            assert not codex.exists(), "codex hook file with only our hook should be removed"
            assert not cursor.exists(), "cursor hook file with only our hook should be removed"
            assert not pi.exists(), "pi extension with our marker should be removed"
            assert json.loads(cursor_cfg.read_text()) == {"permissions": {"allow": ["Shell(ls)"]}}, cursor_cfg.read_text()
            after = tree_snapshot(home)
            # Second run is a no-op: no file reads/writes change content.
            r2 = run(home, ["hooks", "uninstall"], at, expect=0)
            assert r2.stdout == (
                "Claude Code  not installed\nCodex        not installed\n"
                "Cursor       not installed\nPi           not installed\n"
            ), r2.stdout
            assert tree_snapshot(home) == after, "second run changed files"
            assert not list(home.rglob("*.board-tmp")) and not list(home.rglob("*tmp*")), "temp files left"
            # Single-agent width and path tilde.
            r3 = run(home, ["hooks", "uninstall", "claude", "pi"], at, expect=0)
            assert r3.stdout == "Claude Code  not installed\nPi           not installed\n", r3.stdout
            return {"all_agents": True, "second_run_noop": True}
        return with_home(body)
    check("uninstall removes exact markers and allow rules, preserves unrelated bytes, second run no-op", uninstall_all)

    def json_output_and_vercel_board_prefix():
        def body(home):
            at = {"HOME": str(home), "CODEX_HOME": str(home / ".codex")}
            # A hook installed by `vercel board`, with matching rules. Board's own
            # marker predicate would remove it, so plasma does too.
            claude = home / ".claude" / "settings.json"
            write(claude, json.dumps({
                "permissions": {"allow": ["Bash(vercel board reply:*)", "Bash(other:*)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": hook_line("claude", "vercel board")}]}]},
            }, indent=2) + "\n")
            codex = home / ".codex" / "hooks.json"
            write(codex, json.dumps({"hooks": {"Stop": [{"hooks": [{"command": hook_line("codex", "plasma")}]}]}}))
            r = run(home, ["hooks", "uninstall", "claude", "--json"], at, expect=0)
            assert r.stdout.startswith("{") and r.stdout.endswith("}\n"), r.stdout
            doc = json.loads(r.stdout)
            assert doc == {"hooks": [{
                "agent": "claude", "outcome": "removed",
                "file": str(claude),
            }]}, doc
            parsed = json.loads(claude.read_text())
            assert parsed["permissions"]["allow"] == ["Bash(other:*)"], parsed
            assert parsed["hooks"] == {}, parsed  # event key removed; file kept because permissions remains
            # Now codex removed with JSON, file deleted.
            r = run(home, ["hooks", "uninstall", "codex", "--json"], at, expect=0)
            doc = json.loads(r.stdout)
            assert doc == {"hooks": [{"agent": "codex", "outcome": "removed", "file": str(codex)}]}, doc
            assert not codex.exists()
            # Nothing installed -> JSON file null.
            r = run(home, ["hooks", "uninstall", "--json"], at, expect=0)
            doc = json.loads(r.stdout)
            assert doc["hooks"] == [
                {"agent": "claude", "outcome": "unchanged", "file": None},
                {"agent": "codex", "outcome": "unchanged", "file": None},
                {"agent": "cursor", "outcome": "unchanged", "file": None},
                {"agent": "pi", "outcome": "unchanged", "file": None},
            ], doc
            return {"json": True}
        return with_home(body)
    check("JSON output and removal of a `vercel board` hook that Board itself would remove", json_output_and_vercel_board_prefix)

    def lookalikes_and_markers():
        def body(home):
            at = {
                "HOME": str(home),
                "CODEX_HOME": str(home / ".codex"),
                "PI_CODING_AGENT_DIR": str(home / "pi-agent"),
            }
            claude = home / ".claude" / "settings.json"
            settings = ("{\"hooks\":{\"Stop\":[{\"hooks\":["
                        "{\"command\":\"reviewbot hook stop --agent reviewer\"},"
                        "{\"command\":\"xhook stop --agent claude\"},"
                        "{\"command\":\"plasma hook stop --agent claudeX\"},"
                        "{\"command\":\"plasma hook stop --agent claude --flag\"}"
                        "]}]}}")
            write(claude, settings)
            pi = home / "pi-agent" / "extensions" / "board.ts"
            extension = 'const COMMAND = "make lint"\nexport default function lint() {}\n'
            write(pi, extension)
            r = run(home, ["hooks", "uninstall", "claude", "pi"], at, expect=0)
            assert r.stdout == "Claude Code  removed  ~/.claude/settings.json\nPi           not installed\n", r.stdout
            kept = json.loads(claude.read_text())["hooks"]["Stop"][0]["hooks"]
            assert [h["command"] for h in kept] == [
                "reviewbot hook stop --agent reviewer",
                "xhook stop --agent claude",
                "plasma hook stop --agent claudeX",
            ], kept
            assert kept[0] == {"command": "reviewbot hook stop --agent reviewer"}, kept
            assert pi.read_text() == extension
            # Exact end-of-string marker and whitespace-after-marker both match.
            for agent in ("claude", "codex"):
                write(claude, json.dumps({"hooks": {"Stop": [{"hooks": [
                    {"command": f"plasma hook stop --agent {agent}"} if agent == "claude"
                    else {"command": "plasma hooks uninstall --agent codex"}
                ]}]}}))
                if agent == "codex":
                    # use a separate file and exact whitespace suffix test
                    codex = home / ".codex" / "hooks.json"
                    write(codex, json.dumps({"hooks": {"Stop": [{"hooks": [
                        {"command": "plasma hook stop --agent codex\t--flag"}
                    ]}]}}))
                    r = run(home, ["hooks", "uninstall", "codex"], at, expect=0)
                    assert r.stdout == "Codex  removed  ~/.codex/hooks.json\n", r.stdout
                    assert not codex.exists()
                else:
                    r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
                    assert r.stdout == "Claude Code  removed  ~/.claude/settings.json\n", r.stdout
                    assert not claude.exists()
            # Nested groups without hooks are dropped by Board's without(); unrelated hooks stay.
            write(claude, json.dumps({"hooks": {"Stop": [
                {"matcher": "nohooks"},
                {"hooks": []},
                {"matcher": "keep", "hooks": [{"command": "say done"}]},
                {"hooks": [{"command": "plasma hook stop --agent claude"}]},
            ]}}))
            r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
            assert r.stdout == "Claude Code  removed  ~/.claude/settings.json\n", r.stdout
            assert json.loads(claude.read_text()) == {
                "hooks": {"Stop": [{"matcher": "keep", "hooks": [{"command": "say done"}]}]}
            }, claude.read_text()
            return {"markers": True}
        return with_home(body)
    check("exact Board marker predicate, lookalikes preserved, Pi guest file preserved", lookalikes_and_markers)

    def refusals():
        def body(home):
            at = {"HOME": str(home), "CODEX_HOME": str(home / ".codex")}
            # Malformed JSON settings: refused, bytes unchanged, no other agent touched.
            claude = home / ".claude" / "settings.json"
            write(claude, '{"hooks":{"Stop":[{"hooks":[{"command":')
            codex = home / ".codex" / "hooks.json"
            write(codex, '{"hooks":{"Stop":[{"hooks":[{"command":"plasma hook stop --agent codex"}]}]}}')
            before = tree_snapshot(home)
            r = run(home, ["hooks", "uninstall", "codex", "claude"], at, expect=1)
            assert r.stdout == "" and r.stderr.startswith("error: "), (r.stdout, r.stderr)
            assert tree_snapshot(home) == before, "malformed refusal changed a file (including earlier codex)"
            # Wrong shapes are refused without changes too.
            for bad in ['{"hooks":[]}', '{"hooks":{"Stop":{}}}', '{"permissions":[],"hooks":{"Stop":[{"hooks":[{"command":"plasma hook stop --agent claude"}]}]}}']:
                write(claude, bad)
                before = tree_snapshot(home)
                r = run(home, ["hooks", "uninstall", "claude"], at, expect=1)
                assert tree_snapshot(home) == before, f"shape refusal changed {bad}"
            # Unreadable regular config (only meaningful when not root) is refused
            # and its bytes stay unchanged.
            if os.geteuid() != 0:
                payload = '{"hooks":{"Stop":[{"hooks":[{"command":"plasma hook stop --agent claude"}]}]}}'
                write(claude, payload, mode=0)
                before = tree_snapshot(home)
                r = run(home, ["hooks", "uninstall", "claude"], at, expect=1)
                assert tree_snapshot(home) == before, "unreadable refusal changed files"
                claude.chmod(0o600)
            return {"malformed": True, "wrong_shape": True, "unreadable": os.geteuid() != 0}
        return with_home(body)
    check("malformed, wrong-shape and unreadable config files are refused without changes", refusals)

    def symlinks_pi_errors_and_modes():
        def body(home):
            at = {"HOME": str(home), "PI_CODING_AGENT_DIR": str(home / "pi-agent")}
            # A symlinked parent directory is a normal dotfiles setup; edit the
            # real settings file, keep the parent link, and preserve its mode.
            outside_dir = home / "outside-dir"
            outside_dir.mkdir()
            real_cfg = outside_dir / "settings.json"
            write(real_cfg, '{"permissions":{"allow":["Bash(plasma reply:*)","Bash(ls:*)"],"deny":["Bash(rm:*)"]},"hooks":{"Stop":[{"hooks":[{"command":"plasma hook stop --agent claude"}]}]},"x":1}', mode=0o640)
            (home / ".claude").symlink_to(outside_dir)
            r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
            assert r.stdout == "Claude Code  removed  ~/.claude/settings.json\n", r.stdout
            assert (home / ".claude").is_symlink(), "parent symlink was replaced"
            assert real_cfg.exists()
            parsed = json.loads(real_cfg.read_text())
            assert parsed["permissions"]["allow"] == ["Bash(ls:*)"], parsed
            assert parsed["hooks"] == {"Stop": []} or parsed["hooks"] == {}, parsed
            assert stat.S_IMODE(real_cfg.stat().st_mode) == 0o640, oct(real_cfg.stat().st_mode)
            (home / ".claude").unlink()

            # Final symlink with someone else's/no hook: not installed, link and
            # target are untouched, exit 0 (never refuse when nothing is ours).
            claude = home / ".claude" / "settings.json"
            claude.parent.mkdir()
            target = home / "real-settings.json"
            write(target, '{"hooks":{"Stop":[{"hooks":[{"command":"other-tool hook stop --agent reviewer"}]}]},"keep":true}')
            claude.symlink_to(target)
            before = tree_snapshot(home)
            r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
            assert r.stdout == "Claude Code  not installed\n", r.stdout
            assert claude.is_symlink(), "unrelated final symlink was replaced"
            assert tree_snapshot(home) == before, "unrelated symlink case changed files"

            # Dangling symlink behaves like a missing settings file.
            claude.unlink()
            claude.symlink_to(home / "missing-target.json")
            before = tree_snapshot(home)
            r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
            assert r.stdout == "Claude Code  not installed\n", r.stdout
            assert claude.is_symlink() and not (home / "missing-target.json").exists()
            assert tree_snapshot(home) == before, "dangling symlink changed files"

            # Final symlink with our hook: edit the target, keep the link, and
            # preserve the target's permission bits.
            target.unlink()
            write(target, '{"permissions":{"allow":["Bash(ls:*)"]},"hooks":{"Stop":[{"hooks":[{"command":"plasma hook stop --agent claude"}]}]},"keep":true}', mode=0o640)
            claude.unlink()
            claude.symlink_to(target)
            before_link = os.readlink(claude)
            r = run(home, ["hooks", "uninstall", "claude"], at, expect=0)
            assert r.stdout == "Claude Code  removed  ~/.claude/settings.json\n", r.stdout
            assert claude.is_symlink() and os.readlink(claude) == before_link, "final symlink was replaced"
            parsed = json.loads(target.read_text())
            assert "Stop" not in parsed["hooks"] and parsed["keep"] is True, parsed
            assert parsed["permissions"]["allow"] == ["Bash(ls:*)"], parsed
            assert stat.S_IMODE(target.stat().st_mode) == 0o640, oct(target.stat().st_mode)
            assert not list(home.rglob("*.board-tmp")) and not list(target.parent.glob(".blood-tmp*")), "temp files left"

            # Pi read/parse errors are "not installed": exit 0, untouched. This
            # matches Board's installedHook catch-return-null behavior.
            pi = home / "pi-agent" / "extensions" / "board.ts"
            for payload in [
                'const COMMAND = "bad\\q"\nexport default function x() {}\n',
                'const COMMAND = "other tool"\nexport default function x() {}\n',
                '// no command line here\n',
            ]:
                write(pi, payload)
                before = tree_snapshot(home)
                r = run(home, ["hooks", "uninstall", "pi"], at, expect=0)
                assert r.stdout == "Pi  not installed\n" and r.stderr == "", (r.stdout, r.stderr)
                assert tree_snapshot(home) == before, "Pi non-ours/error changed the extension"
            # Invalid UTF-8 extension is also not installed and untouched.
            raw = b"const COMMAND = \"\\xff\"\n"
            pi.write_bytes(raw)
            before = tree_snapshot(home)
            r = run(home, ["hooks", "uninstall", "pi"], at, expect=0)
            assert r.stdout == "Pi  not installed\n" and r.stderr == "", (r.stdout, r.stderr)
            assert tree_snapshot(home) == before, "invalid UTF-8 Pi extension changed"
            # Unreadable Pi extension is not installed and untouched.
            if os.geteuid() != 0:
                write(pi, 'const COMMAND = "vb hook stop --agent pi"\n')
                pi.chmod(0)
                before = tree_snapshot(home)
                r = run(home, ["hooks", "uninstall", "pi"], at, expect=0)
                assert r.stdout == "Pi  not installed\n" and r.stderr == "", (r.stdout, r.stderr)
                assert tree_snapshot(home) == before, "unreadable Pi extension changed"
                pi.chmod(0o600)
            return {"parent_symlink": True, "final_symlink": True, "mode_preserved": True, "pi_soft": True}
        return with_home(body)
    check("symlinked parents/files, mode preservation, and Pi read/parse errors", symlinks_pi_errors_and_modes)

    def cursor_version_only_and_extra_keys():
        def body(home):
            at = {"HOME": str(home)}
            cursor = home / ".cursor" / "hooks.json"
            write(cursor, json.dumps({"version": 1, "hooks": {"stop": [
                {"command": "plasma hook stop --agent cursor"}
            ]}}))
            r = run(home, ["hooks", "uninstall", "cursor"], at, expect=0)
            assert r.stdout == "Cursor  removed  ~/.cursor/hooks.json\n", r.stdout
            assert not cursor.exists(), "cursor file with only version+hooks should be removed"
            write(cursor, '{"version":1,"other":  true ,"hooks":{"stop":[{"command":"plasma hook stop --agent cursor"}]}}')
            r = run(home, ["hooks", "uninstall", "cursor"], at, expect=0)
            assert r.stdout == "Cursor  removed  ~/.cursor/hooks.json\n", r.stdout
            assert cursor.read_text() == '{"version":1,"other":  true ,"hooks":{}}', cursor.read_text()
            # Shell(vb) is not removed when the installed cursor hook came from
            # another CLI prefix (Board's allowRules checks cli === "vb").
            cursor_cfg = home / ".cursor" / "cli-config.json"
            write(cursor_cfg, json.dumps({"permissions": {"allow": ["Shell(vb)"]}}))
            write(cursor, json.dumps({"hooks": {"stop": [
                {"command": "plasma hook stop --agent cursor"}
            ]}}))
            r = run(home, ["hooks", "uninstall", "cursor"], at, expect=0)
            assert json.loads(cursor_cfg.read_text()) == {"permissions": {"allow": ["Shell(vb)"]}}, cursor_cfg.read_text()
            return {"cursor_version_only": True}
        return with_home(body)
    check("cursor file deletion with version only, unknown key bytes, and cli-scoped allow rules", cursor_version_only_and_extra_keys)

    print(json.dumps({"ok": True, "checks": rows}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001
        traceback.print_exc()
        print(f"FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
