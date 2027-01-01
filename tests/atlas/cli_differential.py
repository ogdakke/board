#!/usr/bin/env python3
"""Serverless CLI differential over every command in Board's CLI metadata.

For each top-level command and subcommand, run the same probes against the
pinned @vercel/board 0.89.0 CLI (`tests/parity/node_modules`) and the native
`plasma` binary:

  help     --help on the command path
  unknown  an unknown long option on the command path
  missing  the command path without its first required argument
  bad      one invalid value for a string/boolean option the command takes

Only the CLI name prefix is normalized (`vb`/`board` vs `plasma`). Exit code,
stdout and stderr are compared byte for byte after normalization. Fixture
cases also compare isolated temp-HOME hook files (Pi malformed/unreadable
extension stays untouched), with no server or credentials.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
META_RE = re.compile(r'^\s*"(\{.*\})"\s*;?\s*$', re.M)

BAD_VALUES = {
    "N": "nope",
    "duration": "soon",
    "time": "soon",
    "state": "bogus",
    "kind": "bogus",
    "schema": "not-a-schema",
    "k[=v|w]": "=bad",
    "k=v": "bad",
    "k": "bad!key",
    "email": "not-an-email",
    "pattern=perms": "bad",
    "owner/repo|id": "bad",
    "name|id": "bad-name",
    "issuer": "not-a-url",
    "url": "not-a-url",
    "domain|id": "bad-domain",
    "name": "bad name",
    "profile": "1bad",
    "host": "bad host!",
    "environment": "bad env!",
    "branch": "bad branch!",
    "file": "missing-file",
    "path": "missing-file",
    "c": "bad channel!",
    "id": "bad id!",
    "older": "bad cursor!",
    "cursor": "bad cursor!",
    "after": "bad cursor!",
    "k[=v|w]": "=bad",
    "text": "x" * 30000,
    "words": "x" * 30000,
    "version": "bad",
}


def load_metadata():
    text = (REPO / "src/cli/boardmeta.blood").read_text()
    line = next((l.strip() for l in text.splitlines() if l.strip().startswith('"')), None)
    if line is None:
        raise SystemExit("could not read Board CLI metadata from src/cli/boardmeta.blood")
    value = json.loads(line.rstrip(";"))
    if isinstance(value, str):
        value = json.loads(value)
    return value


def option_names_for(meta, top, sub):
    names = []
    sources = []
    if top:
        sources.append(top.get("options", []))
    if sub:
        sources.append(sub.get("options", []))
    if top and top.get("filters"):
        for name in meta.get("filters", []):
            names.append(name)
    for options in sources:
        for option in options:
            if option["name"] not in names:
                names.append(option["name"])
    for name in meta.get("globals", []):
        if name not in names:
            names.append(name)
    return names


def bad_probe(meta, top, sub):
    candidates = []
    if top:
        candidates.extend(top.get("options", []))
    if sub:
        candidates.extend(sub.get("options", []))
    if top and top.get("filters"):
        for name in meta.get("filters", []):
            opt = meta["options"].get(name, {})
            candidates.append({"name": name, **opt})
    if not candidates:
        return None
    for option in candidates:
        if option.get("type") == "string":
            hint = option.get("value", "")
            value = BAD_VALUES.get(hint, "bad")
            return (f"--{option['name']}", value, option["name"], hint)
    for option in candidates:
        if option.get("type") == "boolean":
            return (f"--{option['name']}=maybe", None, option["name"], "boolean")
    return None


def command_entries(meta):
    entries = []
    for top in meta["commands"]:
        entries.append((top["name"], [top["name"]], top, None))
        for sub in top.get("subcommands", []):
            entries.append((f"{top['name']} {sub['name']}", [top["name"], sub["name"]], top, sub))
    return entries


def plasma_fingerprint(side):
    payload = json.dumps(
        {"rc": side["rc"], "stdout": side["stdout"], "stderr": side["stderr"]},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_probes(meta):
    probes = []
    for name, path, top, sub in command_entries(meta):
        record = sub or top
        probes.append({
            "id": f"help|{name}",
            "kind": "help",
            "argv": [*path, "--help"],
        })
        probes.append({
            "id": f"unknown|{name}",
            "kind": "unknown",
            "argv": [*path, "--bogus"],
        })
        required = [a["name"] for a in record.get("arguments", []) if a.get("required")]
        if required:
            probes.append({
                "id": f"missing|{name}",
                "kind": "missing",
                "argv": [*path],
                "argument": required[0],
            })
        bad = bad_probe(meta, top, sub)
        if bad:
            flag, value, opt_name, hint = bad
            argv = [*path, flag]
            if value is not None:
                argv.append(value)
            probes.append({
                "id": f"bad|{name}|{opt_name}",
                "kind": "bad",
                "argv": argv,
                "option": opt_name,
                "value": value,
                "hint": hint,
            })
        else:
            # No command-local option: exercise a bad global option value so
            # every command still has a bad-value probe.
            probes.append({
                "id": f"bad|{name}|--as",
                "kind": "bad",
                "argv": [*path, "--as", "1bad"],
                "option": "as",
                "value": "1bad",
                "hint": "profile",
                "global": True,
            })
    return probes


def normalize_reference(text):
    # Error/recovery output names the standalone CLI `vb`.
    text = re.sub(r"\bvb\b", "@CLI@", text)
    lines = []
    for line in text.splitlines(keepends=True):
        if re.match(r"^board \d", line):
            line = re.sub(r"^board ", "@CLI@ ", line)
        elif line.startswith("usage: board "):
            line = "usage: @CLI@ " + line[len("usage: board "):]
        elif line.startswith("    board "):
            line = "    @CLI@ " + line[len("    board "):]
        elif "help: board " in line:
            line = line.replace("help: board ", "help: @CLI@ ")
        elif ": board help" in line:
            line = line.replace(": board help", ": @CLI@ help")
        elif line.startswith("also: board "):
            line = line.replace("board ", "@CLI@ ")
        line = line.replace("      (also installed as `@CLI@`)", "")
        lines.append(line)
    return "".join(lines)


def normalize_plasma(text):
    text = re.sub(r"\bplasma\b", "@CLI@", text)
    return text


def run_one(cmd, argv, cwd, home, timeout=15):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        "TMPDIR": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    try:
        r = subprocess.run(
            [*cmd, *argv], cwd=str(cwd), env=env, input="", capture_output=True,
            text=True, timeout=timeout,
        )
        return {"rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr, "timed_out": False}
    except subprocess.TimeoutExpired as error:
        return {
            "rc": None, "stdout": error.stdout or "", "stderr": error.stderr or "",
            "timed_out": True,
        }



HOOK_FIXTURES = [
    {
        "id": "hooks|pi-invalid-json",
        "argv": ["hooks", "uninstall", "pi"],
        "path": ".pi/agent/extensions/board.ts",
        "payload": b'const COMMAND = "bad\\q"\nexport default function x() {}\n',
        "mode": 0o600,
        "unchanged": True,
    },
    {
        "id": "hooks|pi-unreadable",
        "argv": ["hooks", "uninstall", "pi"],
        "path": ".pi/agent/extensions/board.ts",
        "payload": b'const COMMAND = "vb hook stop --agent pi"\nexport default function x() {}\n',
        "mode": 0,
        "unchanged": True,
    },
]


def snapshot_tree(root):
    out = {}
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        files.sort()
        basep = pathlib.Path(base)
        for name in dirs + files:
            p = basep / name
            rel = str(p.relative_to(root))
            st = p.lstat()
            if p.is_symlink():
                out[rel] = ("link", os.readlink(p))
            elif p.is_dir():
                out[rel] = ("dir", st.st_mode)
            elif p.is_file():
                try:
                    out[rel] = ("file", p.read_bytes(), st.st_mode)
                except PermissionError:
                    out[rel] = ("file-unreadable", st.st_mode, st.st_size)
            else:
                out[rel] = ("other", st.st_mode)
    return out


def run_hook_fixtures(reference, binary, node, scratch, filt, workers):
    cases = [c for c in HOOK_FIXTURES if not filt or filt in c["id"]]
    if not cases:
        return []
    rows = []
    with tempfile.TemporaryDirectory(prefix="atlas-hook-diff-", **scratch) as raw:
        base = pathlib.Path(raw)
        for case in cases:
            sides = {}
            for side_name, cmd in (("reference", [node, str(reference)]), ("plasma", [str(binary)])):
                home = base / case["id"].replace("|", "-").replace("/", "-") / side_name
                home.mkdir(parents=True, mode=0o700)
                target = home / case["path"]
                target.parent.mkdir(parents=True, mode=0o700)
                target.write_bytes(case["payload"])
                target.chmod(case["mode"])
                before = snapshot_tree(home)
                got = run_one(cmd, case["argv"], home, home)
                after = snapshot_tree(home)
                sides[side_name] = (got, before, after)
            ref, ref_before, ref_after = sides["reference"]
            pl, pl_before, pl_after = sides["plasma"]
            refs = normalize_reference(ref["stdout"])
            refe = normalize_reference(ref["stderr"])
            plas = normalize_plasma(pl["stdout"])
            plae = normalize_plasma(pl["stderr"])
            same = (
                ref["rc"] == pl["rc"]
                and ref["timed_out"] == pl["timed_out"]
                and refs == plas
                and refe == plae
                and ref_before == ref_after == pl_before == pl_after
            )
            rows.append({
                "id": case["id"],
                "kind": "hooks",
                "argv": case["argv"],
                "same": same,
                "reference": {"rc": ref["rc"], "stdout": refs, "stderr": refe},
                "plasma": {"rc": pl["rc"], "stdout": plas, "stderr": plae},
            })
    return rows

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--reference", type=pathlib.Path,
                    default=REPO / "tests/parity/node_modules/@vercel/board/dist/cli.mjs")
    ap.add_argument("--node", default="node")
    ap.add_argument("--scratch", type=pathlib.Path)
    ap.add_argument("--report", type=pathlib.Path)
    ap.add_argument(
        "--classification",
        type=pathlib.Path,
        default=REPO / "tests/atlas/cli_differential_classification.json",
        help="JSON list of mismatch case ids classified as expected/owned elsewhere",
    )
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--filter", default="")
    a = ap.parse_args()
    binary = a.binary.resolve()
    reference = a.reference.resolve()
    if not reference.is_file():
        raise SystemExit(
            f"pinned reference CLI not found: {reference}\n"
            "Install tests/parity dependencies (npm ci --prefix tests/parity) or pass --reference."
        )
    meta = load_metadata()
    probes = build_probes(meta)
    if a.filter:
        probes = [p for p in probes if a.filter in p["id"]]
    scratch_kwargs = {"dir": str(a.scratch.resolve())} if a.scratch else {}
    rows = []
    with tempfile.TemporaryDirectory(prefix="atlas-cli-diff-", **scratch_kwargs) as raw:
        home = pathlib.Path(raw)
        cwd = home / "cwd"
        cwd.mkdir()

        def compare(probe):
            ref = run_one([a.node, str(reference)], probe["argv"], cwd, home)
            plasma = run_one([str(binary)], probe["argv"], cwd, home)
            refs = normalize_reference(ref["stdout"])
            refe = normalize_reference(ref["stderr"])
            plas = normalize_plasma(plasma["stdout"])
            plae = normalize_plasma(plasma["stderr"])
            same = (
                ref["rc"] == plasma["rc"]
                and ref["timed_out"] == plasma["timed_out"]
                and refs == plas
                and refe == plae
            )
            row = {
                "id": probe["id"],
                "kind": probe["kind"],
                "argv": probe["argv"],
                "same": same,
                "reference": {"rc": ref["rc"], "stdout": refs, "stderr": refe},
                "plasma": {"rc": plasma["rc"], "stdout": plas, "stderr": plae},
            }
            for extra in ("argument", "option", "value", "hint", "global"):
                if extra in probe:
                    row[extra] = probe[extra]
            return row

        with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
            for row in pool.map(compare, probes):
                rows.append(row)
    hook_rows = run_hook_fixtures(
        reference, binary, a.node,
        {"dir": str(a.scratch.resolve())} if a.scratch else {}, a.filter, a.workers,
    )
    rows.extend(hook_rows)
    matches = [r for r in rows if r["same"]]
    diffs = [r for r in rows if not r["same"]]
    by_kind = {}
    for kind in ("help", "unknown", "missing", "bad", "hooks"):
        subset = [r for r in rows if r["kind"] == kind]
        by_kind[kind] = {
            "total": len(subset),
            "matched": sum(r["same"] for r in subset),
            "different": sum(not r["same"] for r in subset),
        }
    classification_path = a.classification.resolve()
    classification = json.loads(classification_path.read_text())
    classified = classification["cases"]
    diff_ids = {row["id"] for row in diffs}
    unclassified = []
    fingerprint_mismatches = []
    for row in diffs:
        entry = classified.get(row["id"])
        if entry is None:
            unclassified.append(row)
            continue
        expected = entry.get("plasma_sha256")
        actual = plasma_fingerprint(row["plasma"])
        if not isinstance(expected, str) or expected != actual:
            fingerprint_mismatches.append({
                "id": row["id"],
                "expected": expected,
                "actual": actual,
            })
    stale = sorted(case for case in classified if case not in diff_ids)
    report = {
        "reference": str(reference),
        "binary": str(binary),
        "metadata": {"version": meta["version"], "commands": len(command_entries(meta))},
        "total": len(rows),
        "matched": len(matches),
        "different": len(diffs),
        "classified": len(diffs) - len(unclassified) - len(fingerprint_mismatches),
        "unclassified": len(unclassified),
        "fingerprintMismatches": len(fingerprint_mismatches),
        "stale": len(stale),
        "byKind": by_kind,
        "classificationFile": str(classification_path),
        "unclassifiedCases": [row["id"] for row in unclassified],
        "fingerprintMismatchCases": fingerprint_mismatches,
        "staleClassifications": stale,
        "differences": diffs,
    }
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"serverless differential: {len(matches)}/{len(rows)} probes match after CLI prefix normalization")
    print(f"differences: {len(diffs)} ({report['classified']} classified, {len(unclassified)} unclassified, {len(fingerprint_mismatches)} fingerprint mismatches, {len(stale)} stale)")
    print("by kind: " + json.dumps(by_kind, sort_keys=True))
    for row in diffs:
        def brief(side):
            parts = [f"rc={side['rc']}"]
            if side["stdout"]:
                parts.append("out=" + json.dumps(side["stdout"][:160]))
            if side["stderr"]:
                parts.append("err=" + json.dumps(side["stderr"][:220]))
            return " ".join(parts)
        print(f"DIFF {row['id']} argv={row['argv']}")
        print(f"  ref:  {brief(row['reference'])}")
        print(f"  plas: {brief(row['plasma'])}")
    for row in unclassified:
        print(f"UNCLASSIFIED DIFF {row['id']} argv={row['argv']}")
    for item in fingerprint_mismatches:
        print(f"FINGERPRINT MISMATCH {item['id']} expected={item['expected']} actual={item['actual']}")
    if stale:
        print("stale classifications (no current mismatch): " + ", ".join(stale))
    if unclassified or fingerprint_mismatches or stale:
        raise SystemExit(
            f"{len(unclassified)} unclassified mismatch(es), "
            f"{len(fingerprint_mismatches)} fingerprint mismatch(es), "
            f"{len(stale)} stale classification(s); update or fix the classified list before accepting the differential"
        )


if __name__ == "__main__":
    main()
