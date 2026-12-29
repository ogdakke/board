#!/usr/bin/env python3
"""Independent B4 fixture challenge, not release-artifact capture.

The actual compiled variant must accept completion when the scope clock is
pre-expiry but its CAS clock equals the deadline. The handler re-executes the
artifact with privately generated fixture credentials and reads the actual
SQLite database independently. A compiler failure, crash, auth failure or
unexpected denial is NOT a killed mutant.
"""
import argparse
import difflib
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[3]
CASE="native-expiry-comparator-mutant"
REASON="expired-proof-at-equality"
SOURCE="src/db/sqlite/tasks.blood"
OLD="claim_until_ms>$now"
NEW="claim_until_ms>=$now"
RECIPE={"schemaVersion":1,"id":CASE,"layer":"instrumented-native-B4-fixture",
        "mutation":{"file":SOURCE,"function":"finish_claim","before":OLD,"after":NEW},
        "controls":["live-completion","scope-before-CAS-equality-completion"],
        "clock":"only test scope and CAS sample; DB max floor and commit remain real"}

def canonical(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),allow_nan=False).encode()+b"\n"

def mutate(source):
    start=source.index("pub fn finish_claim(")
    end=source.index("\npub fn expire_claim",start)
    segment=source[start:end]
    if segment.count(OLD)!=1 or NEW in segment:
        raise ValueError("unexpected comparator shape")
    return source[:start]+segment.replace(OLD,NEW)+source[end:]

def recipe(product):
    revision=subprocess.check_output(["git","-C",str(product),"rev-parse","HEAD"],text=True).strip()
    status=subprocess.check_output(["git","-C",str(product),"status","--porcelain","--untracked-files=no"],text=True)
    if status: raise ValueError("tracked product checkout modified")
    files=(SOURCE,"tests/b4/main.blood","tests/b4/inject_clock_fixture.py","tests/b4/test_native.py",
           "tests/a2/test_native.py","tests/a2/helper_fixture.py","src/auth/google/helper.py",
           "src/contracts/domain/v1.md","tests/fixture-runtime.sh","package.blood","package.lock",
           "toolchain/blood.lock","toolchain/prepare-libpq.sh")
    return {**RECIPE,"productSha":revision,"sourceSha256":{f:hashlib.sha256((product/f).read_bytes()).hexdigest() for f in files}}

def make_patch(source):
    return "".join(difflib.unified_diff(source.splitlines(True),mutate(source).splitlines(True),
                                        "a/"+SOURCE,"b/"+SOURCE))

def require(ok):
    if not ok:
        raise ValueError("native challenge observation mismatch")

def exercise(binary, mode, product=ROOT):
    # Reuse the existing independently tested fixture transport only; all
    # challenge assertions and positive controls here are independent.
    # Dependency pinning/setup is required by CI. No external Google request.
    binary=binary.resolve(strict=True)
    env=os.environ.copy()
    os.environ["B4_TEST_CLOCK"]="1"
    os.umask(0o077)
    old_argv=sys.argv
    try:
        with tempfile.TemporaryDirectory(prefix="f16-native-private-") as raw:
            root=Path(raw)
            helper=root/"helper_fixture.py"
            shutil.copyfile(product/"tests/a2/helper_fixture.py",helper)
            shutil.copyfile(product/"src/auth/google/helper.py",root/"provider.py")
            sys.argv=[str(product/"tests/b4/test_native.py"),str(binary),str(helper),sys.executable]
            spec=importlib.util.spec_from_file_location("f16_native_b4",product/"tests/b4/test_native.py")
            mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
            fixture=mod.NativeTasks()
            try:
                fixture.setUp()
                owner,member,ws,_,_=fixture.setup_board()
                def observe(sql, args=()):
                    with sqlite3.connect(fixture.db.as_uri()+"?mode=ro", uri=True) as db:
                        db.execute("PRAGMA query_only=ON")
                        db.execute("BEGIN")
                        return db.execute(sql,args).fetchall()
                # A live successful operation proves auth, protocol, mutation
                # plumbing and durable state+events are functional in this exact
                # artifact, independent from the defect case.
                def check_case(at_boundary):
                    task=fixture.create(owner,ws)
                    claim=fixture.proof(member,ws,task["id"],lease_ms=30000)
                    until=claim["task"]["claim"]["until_ms"]
                    before=observe("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
                    epoch=claim["epoch"];ident=task["id"]
                    require(type(until) is int and type(before) is int and type(epoch) is int and before<until)
                    require(observe("SELECT state,epoch,claim_until_ms,claim_token_digest IS NOT NULL FROM tasks WHERE workspace_id=? AND root_message_id=?",(ws,ident))==[("claimed",epoch,until,1)])
                    kinds=lambda: [row[0] for row in observe("SELECT kind FROM events WHERE workspace_id=? AND subject_id=? AND kind LIKE 'task.%' ORDER BY seq",(ws,ident))]
                    pre=kinds();require(pre==["task.created","task.claimed"])
                    sample=until if at_boundary else until-1
                    fixture.clock(before,sample)
                    response=fixture.work("complete",member,ws,claim)
                    after=observe("SELECT state,epoch,claim_until_ms,claim_token_digest FROM tasks WHERE workspace_id=? AND root_message_id=?",(ws,ident))
                    floor=observe("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))
                    require(floor==[(sample,)])
                    should_accept=not at_boundary or mode=="mutant"
                    if should_accept:
                        require(response.get("error") is None and response.get("task",{}).get("state")=="completed")
                        require(after==[("completed",epoch,None,None)] and kinds()==pre+["task.completed"])
                    else:
                        require(response.get("error")=="CLAIM_LOST" and response.get("token") is None)
                        require(after==[("ready",epoch,None,None)] and kinds()==pre+["task.expired"])
                    return {"boundary":at_boundary,"decisionSampleEqualsDeadline":sample==until,
                            "publicOutcome":"accepted" if should_accept else "claimLost",
                            "durableState":after[0][0],"eventDelta":kinds()[len(pre):]}
                live=check_case(False)
                boundary=check_case(True)
                return {"live":live,"boundary":boundary}
            finally:
                fixture.doCleanups()
    finally:
        sys.argv=old_argv
        os.environ.clear();os.environ.update(env)

def exercise_bound(mutant, baseline, runtime, source_patch, runtime_version, product=ROOT):
    """Actual independent baseline and mutant from the same trusted build.
    Caller has checked every artifact digest and the distinct native release.
    Never accept a manifest-selected loader path or an ambient libpq.
    """
    require(source_patch.read_bytes()==make_patch((product/SOURCE).read_text()).encode())
    require(type(runtime_version) is int and runtime_version>=170000)
    require(hashlib.sha256(mutant.read_bytes()).digest()!=hashlib.sha256(baseline.read_bytes()).digest())
    env=os.environ.copy()
    try:
        with tempfile.TemporaryDirectory(prefix="f16-native-runtime-") as raw:
            root=Path(raw)
            private=root/"libpq.so.5"
            shutil.copyfile(runtime,private)
            require(hashlib.sha256(private.read_bytes()).digest()==hashlib.sha256(runtime.read_bytes()).digest())
            require(ctypes.CDLL(str(private)).PQlibVersion()==runtime_version)
            os.environ["LD_LIBRARY_PATH"]=str(root)
            # No ambient fallback. Both tested binaries resolve this exact
            # independently verified runtime file.
            for f in (baseline,mutant):
                p=subprocess.run(["ldd",str(f.resolve())],capture_output=True,text=True,timeout=10)
                require(p.returncode==0 and "not found" not in p.stdout)
                matches=[line.strip().split() for line in p.stdout.splitlines()
                         if line.strip().startswith("libpq.so.5 =>")]
                require(len(matches)==1 and len(matches[0])>=3 and
                        Path(matches[0][2]).resolve()==private.resolve())
            control=exercise(baseline,"baseline",product)
            broken=exercise(mutant,"mutant",product)
            return {"baseline":control,"mutant":broken}
    finally:
        os.environ.clear();os.environ.update(env)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--case",choices=[CASE],default=CASE)
    parser.add_argument("--input",type=Path)
    parser.add_argument("--artifact",type=Path)
    parser.add_argument("--emit",type=Path)
    parser.add_argument("--patch",type=Path)
    parser.add_argument("--mutate-copy",type=Path)
    parser.add_argument("--baseline",action="store_true")
    parser.add_argument("--baseline-artifact",type=Path)
    parser.add_argument("--runtime-artifact",type=Path)
    parser.add_argument("--source-patch",type=Path)
    parser.add_argument("--runtime-version",type=int)
    parser.add_argument("--product",type=Path,default=ROOT)
    a=parser.parse_args()
    try:
        product=a.product.resolve(strict=True)
        if a.emit:
            with a.emit.open("xb") as f: f.write(canonical(recipe(product)))
        elif a.patch:
            with a.patch.open("x") as f: f.write(make_patch((product/SOURCE).read_text()))
        elif a.mutate_copy:
            # Caller must copy into an isolated fixture checkout. Reject the
            # original tracked path, symlink or unexpected preimage.
            target=a.mutate_copy.resolve(strict=True)
            require(ROOT not in target.parents and product not in target.parents and not a.mutate_copy.is_symlink())
            require(target.name=="tasks.blood" and target.parent.name=="sqlite" and target.parent.parent.name=="db")
            require(not any((parent/".git").exists() for parent in target.parents))
            source=target.read_text()
            require(source==(product/SOURCE).read_text())
            target.write_text(mutate(source))
        else:
            require(a.input is not None and a.artifact is not None)
            require(a.input.stat().st_size<=65536)
            raw=a.input.read_bytes();require(raw==canonical(recipe(product)))
            bound=(a.baseline_artifact,a.runtime_artifact,a.source_patch,a.runtime_version)
            if any(x is not None for x in bound):
                require(all(x is not None for x in bound) and not a.baseline)
                result=exercise_bound(a.artifact,*bound,product)
            else:
                result=exercise(a.artifact,"baseline" if a.baseline else "mutant",product)
            if a.baseline:
                print(json.dumps({"id":CASE,"fixtureBaseline":"pass","observations":result},sort_keys=True))
            else:
                print(json.dumps({"id":CASE,"verdict":"rejected","reason":REASON,
                                  "inputSha256":hashlib.sha256(raw).hexdigest()}))
    except Exception as e:
        # Never disclose fixture token, auth helper stderr, DB path or raw
        # response on failure. Failure is inconclusive, not a mutant kill.
        print("native challenge blocked: "+type(e).__name__,file=sys.stderr)
        return 2
    return 0
if __name__=="__main__":
    sys.exit(main())
