#!/usr/bin/env python3
"""Four actual same-run provider QA cases only, not Q3 or full release.
No raw provider transcripts, private DB data or credentials are emitted.
"""
import argparse
import base64
import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import gate as g
import native_challenge_producer as n

LANES={"sqlite-local":"provider-sqlite-local","sqlite-s3":"provider-sqlite-s3",
       "pg-local":"provider-postgres-local","pg-s3":"provider-postgres-s3"}
OCI_CASE="docker-clean-install"
OCI_COMMAND="verification/fresh/oci_clean_install.py exercise (verified release OCI/native/libpq/browser artifacts)"
OCI_LOG=("ACTUAL OCI LOAD, NONROOT PROVIDERS, EXACT NATIVE/LIBPQ/STATIC BYTES PASS\n"
         "ACTUAL FRESH SQLITE LOCAL CONTAINER HEALTH READY\n"
         "ACTUAL_CLEAN_CONTAINER_SIGNED_LOGIN_STATIC_THREAD_TASK_AND_UNAUTHORIZED_DENIAL_PASS\n"
         "ACTUAL_CLEAN_CONTAINER_AFTER_RESTART_PERSISTED_SIGNED_SESSION_THREAD_REPLY_TASK_PASS\n"
         "ISOLATED OCI CLEAN-INSTALL RESOURCES CLEANED\n")
INVALID_PROVIDER_CASE="invalid-provider-no-fallback"
INVALID_PROVIDER_COMMAND="verified native-release binary check-config/migrate invalid-provider matrix (no fallback)"
INVALID_PROVIDER_HEADER="ACTUAL NATIVE INVALID PROVIDER CONFIG NO-FALLBACK PASS"
INVALID_PROVIDER_SECRETS=("fake-secret-for-test-only","fake-secret-s3","fake-db-secret")
MARKER="actual startup/login/channel/post/reply/task/attachment bytes/range/restart and MCP public metadata + unauthenticated denial PASS; actual bearer tool calls separate M2 fixture"

def qa_policy(checkout):
    full=g.read_json(checkout/"verification/fresh/policy.json")
    ids=list(LANES.values())+[INVALID_PROVIDER_CASE]
    if os.environ.get("GITHUB_REF")=="refs/heads/main":ids.append(OCI_CASE)
    return {"requiredQa":{ident:full["requiredQa"][ident] for ident in ids}}


def invalid_provider_cases():
    valid_base={
        "BOARD_GOOGLE_CLIENT_ID":"fixture.apps.googleusercontent.com",
        "BOARD_GOOGLE_CLIENT_SECRET":"fake-secret-for-test-only",
        "BOARD_AUTH_SESSION_KEY":base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("="),
        "BOARD_AUTH_CURSOR_KEY":base64.urlsafe_b64encode(bytes(range(32,64))).decode().rstrip("="),
    }
    return valid_base,[
        ("postgres-missing-url",["check-config"],{"BOARD_DB_DRIVER":"postgres"},[]),
        ("postgres-invalid-scheme",["check-config"],{"BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":"mysql://u:fake-db-secret@example.invalid/db","BOARD_SQLITE_PATH":"fallback.sqlite"},["fake-db-secret"]),
        ("storage-invalid-driver",["check-config"],{"BOARD_STORAGE_DRIVER":"filesystem","BOARD_LOCAL_BLOB_PATH":"fallback-blobs"},[]),
        ("storage-s3-missing-credentials",["check-config"],{"BOARD_STORAGE_DRIVER":"s3","BOARD_S3_ENDPOINT":"http://127.0.0.1:9000","BOARD_S3_REGION":"test","BOARD_S3_BUCKET":"fixture-bucket"},[]),
        ("migrate-postgres-invalid-scheme",["migrate"],{"BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":"mysql://u:fake-db-secret@example.invalid/db","BOARD_SQLITE_PATH":"fallback.sqlite"},["fake-db-secret"]),
        ("migrate-storage-invalid-driver",["migrate"],{"BOARD_STORAGE_DRIVER":"filesystem","BOARD_LOCAL_BLOB_PATH":"fallback-blobs"},[]),
    ]


def invalid_provider_expected_log(case_names):
    lines=[INVALID_PROVIDER_HEADER]
    for name in case_names:
        lines.append(f"{name}: exit=78 no-fallback files-created=0 redacted=true")
    return "\n".join(lines)+"\n"


def run_invalid_provider_cases(binary,env,out):
    valid_base,cases=invalid_provider_cases()
    for name,args,overrides,forbidden in cases:
        with tempfile.TemporaryDirectory(prefix=name+"-",dir=out.parent) as raw:
            case_dir=Path(raw)
            case_env={**env,**valid_base,**overrides}
            case_env["HOME"]=str(case_dir);case_env["TMPDIR"]=str(case_dir)
            p=subprocess.run([str(binary),*args],cwd=case_dir,env=case_env,capture_output=True,text=True,timeout=30)
            g.require(p.returncode==78,f"invalid provider case {name} did not fail closed with config error")
            combined=p.stdout+p.stderr
            for secret in (*INVALID_PROVIDER_SECRETS,*forbidden):
                g.require(secret not in combined,f"invalid provider case {name} leaked a fixture secret")
            for filename in ("fallback.sqlite","fallback-blobs","data"):
                g.require(not (case_dir/filename).exists(),f"invalid provider case {name} created fallback state")
            g.require(not any(case_dir.iterdir()),f"invalid provider case {name} mutated disposable state")
    return invalid_provider_expected_log([name for name,_,_,_ in cases])

def observed_success(lane,returncode,stdout):
    """Preserve exactly the real success marker; never upload raw stdio."""
    g.require(lane in LANES and returncode==0,"provider native case failed")
    marker=f"{lane} {MARKER}"
    g.require(stdout.splitlines()==[marker],"actual provider success marker not exact")
    return marker+"\n"

def version(prog,arguments,pattern,env):
    p=subprocess.run([str(prog),*arguments],capture_output=True,text=True,timeout=15,env=env)
    g.require(p.returncode==0 and re.search(pattern,p.stdout) is not None,"disposable provider version mismatch")

def run(checkout,root,out,trust,google,s3,pg,weed,scratch):
    ms,products=n.load(checkout,root,trust,("build",))
    release=products["native-release"]
    runtime=products["native-expiry-fixture-runtime"]
    g.require(release[0]["kind"]=="native-release","provider test requires release artifact")
    out.mkdir(mode=0o700)
    g.require(scratch.is_dir() and not scratch.is_relative_to(checkout),"disposable scratch required")
    for folder in (google,s3,pg):g.require(folder.is_dir(),"provider dependency missing")
    g.require(weed.is_file(),"SeaweedFS fixture missing")
    rows=[]
    # Install exactly the trusted build's runtime library into a private
    # directory; no ambient libpq fallback or external user data.
    with tempfile.TemporaryDirectory(prefix="provider-runtime-",dir=scratch) as name:
        private=Path(name);library=private/"libpq.so.5"
        shutil.copyfile(runtime[1],library)
        g.check_sha(library,runtime[0]["sha256"])
        version_num=ctypes.CDLL(str(library)).PQlibVersion()
        g.require(version_num==runtime[0]["libpqVersion"],"native runtime version differs")
        env={k:os.environ[k] for k in ("PATH","LANG","LC_ALL") if k in os.environ}
        env.update(HOME=str(private),TMPDIR=str(private),LD_LIBRARY_PATH=str(private),PYTHONDONTWRITEBYTECODE="1")
        link=subprocess.run(["ldd",str(release[1])],capture_output=True,text=True,timeout=10,env=env)
        rows_lib=[l.strip().split() for l in link.stdout.splitlines() if l.strip().startswith("libpq.so.5 =>")]
        g.require(link.returncode==0 and "not found" not in link.stdout and len(rows_lib)==1 and
                  len(rows_lib[0])>=3 and Path(rows_lib[0][2]).resolve()==library.resolve(),"release runtime loader mismatch")
        version(pg/"bin/postgres",["--version"],r"PostgreSQL\) 18\.7(?:\s|$)",dict(env,LD_LIBRARY_PATH=str(pg/"lib")))
        version(weed,["version"],r"\b4\.59(?:\b|\s)",env)
        # One process at a time prevents fixture port/PG/Seaweed contention.
        # Each actual script receives a separate disposable directory.
        for lane,ident in LANES.items():
            case_scratch=private/lane;case_scratch.mkdir(mode=0o700)
            command=[str(s3/"bin/python"),str(checkout/"tests/coordinator/providers.py"),
                    "--binary",str(release[1]),"--revision",trust["candidate"],
                    "--google-venv",str(google),"--s3-venv",str(s3),"--pg-native",str(pg),
                    "--weed",str(weed),"--scratch",str(case_scratch),"--only",lane,"--mode","single"]
            p=subprocess.run(command,cwd=checkout,env=env,capture_output=True,text=True,timeout=240)
            marker=observed_success(lane,p.returncode,p.stdout)
            # Signed fixture, NOT live Google; no multi-server/restore claim.
            log=out/(ident+".txt")
            log.write_text(marker+"mode=single; signed local Google fixture\n"+
                           f"native release sha256={release[0]['sha256']}; libpq={version_num}\n"+
                           ("PostgreSQL 18.7 TLS/SCRAM\n" if lane.startswith("pg-") else "SQLite embedded in pinned native product\n")+
                           ("SeaweedFS 4.59\n" if lane.endswith("-s3") else "local storage\n"))
            rows.append(dict(id=ident,status="pass",passed=1,failed=0,skipped=0,
                artifactRefs=[{"artifact":"native-release","sha256":release[0]["sha256"]}],
                command=f"tests/coordinator/providers.py --only {lane} --mode single (verified release artifact)",
                log=log.name,logSha256=g.digest(log)))
            print(ident,"actual single-mode native case passed",flush=True)
    invalid_text=run_invalid_provider_cases(release[1],env,out)
    invalid_log=out/(INVALID_PROVIDER_CASE+".txt")
    invalid_log.write_text(invalid_text)
    rows.append(dict(id=INVALID_PROVIDER_CASE,status="pass",passed=1,failed=0,skipped=0,
        artifactRefs=[{"artifact":"native-release","sha256":release[0]["sha256"]}],
        command=INVALID_PROVIDER_COMMAND,log=invalid_log.name,logSha256=g.digest(invalid_log)))
    print(INVALID_PROVIDER_CASE,"actual native invalid-provider no-fallback passed",flush=True)
    if OCI_CASE in qa_policy(checkout)["requiredQa"]:
        # Native OCI source already independently binds config/layers to
        # exact release/runtime/browser bytes. Actual clean install executes
        # its reviewed fixture only after same-run artifact authentication.
        import oci_clean_install
        image=products["container-oci"];browser=products["browser-static"]
        log=out/"docker-clean-install.log"
        oci_clean_install.exercise(checkout,image[1],trust["candidate"],image[0]["sha256"],image[0]["imageDigest"],
                                   release[0]["sha256"],runtime[0]["sha256"],runtime[0]["libpqVersion"],
                                   browser[1],browser[0]["sha256"],log)
        g.require(log.read_text()==OCI_LOG,"actual OCI clean-install summary differs")
        refs=[{"artifact":ident,"sha256":products[ident][0]["sha256"]}
              for ident in ("container-oci","native-release","native-expiry-fixture-runtime","browser-static")]
        rows.append(dict(id=OCI_CASE,status="pass",passed=1,failed=0,skipped=0,
            artifactRefs=refs,command=OCI_COMMAND,log=log.name,logSha256=g.digest(log)))
        print(OCI_CASE,"actual isolated clean install passed",flush=True)
    m=n.common(checkout,"product",trust);m["cases"]=rows
    g.check_qa(g.Manifest("product",out,{},m),qa_policy(checkout),products)
    n.check_source(checkout,trust)
    n.write(out/"manifest.json",m)

def verify_product(checkout,root,out,trust):
    ms,products=n.load(checkout,root,trust,("build","product"))
    result=g.check_qa(ms["product"],qa_policy(checkout),products)
    release=products["native-release"][0]["sha256"]
    runtime=products["native-expiry-fixture-runtime"][0]["libpqVersion"]
    cases=g.by_id(ms["product"])
    expected_cases=set(qa_policy(checkout)["requiredQa"])
    g.require(set(cases)==expected_cases,"unexpected partial provider/OCI cases")
    for lane,ident in LANES.items():
        row=cases[ident]
        g.require(row["passed"]==1 and row["artifactRefs"]==[{"artifact":"native-release","sha256":release}],
                  "partial provider case artifact/count mismatch")
        expected=f"{lane} {MARKER}\nmode=single; signed local Google fixture\n" + \
                 f"native release sha256={release}; libpq={runtime}\n" + \
                 ("PostgreSQL 18.7 TLS/SCRAM\n" if lane.startswith("pg-") else "SQLite embedded in pinned native product\n") + \
                 ("SeaweedFS 4.59\n" if lane.endswith("-s3") else "local storage\n")
        g.require(ms["product"].file(row["log"],row["logSha256"]).read_text()==expected,
                  "sanitized actual provider result differs")
        g.require(row["command"]==f"tests/coordinator/providers.py --only {lane} --mode single (verified release artifact)",
                  "unexpected partial provider command")
    if OCI_CASE in expected_cases:
        row=cases[OCI_CASE]
        refs=[{"artifact":ident,"sha256":products[ident][0]["sha256"]}
              for ident in ("container-oci","native-release","native-expiry-fixture-runtime","browser-static")]
        g.require(row["passed"]==1 and row["artifactRefs"]==refs and row["command"]==OCI_COMMAND,
                  "OCI clean-install artifact/count/command mismatch")
        g.require(ms["product"].file(row["log"],row["logSha256"]).read_text()==OCI_LOG,
                  "sanitized actual OCI clean-install result differs")
    if INVALID_PROVIDER_CASE in expected_cases:
        row=cases[INVALID_PROVIDER_CASE]
        g.require(row["passed"]==1 and row["artifactRefs"]==[{"artifact":"native-release","sha256":release}] and
                  row["command"]==INVALID_PROVIDER_COMMAND,
                  "invalid-provider no-fallback artifact/count/command mismatch")
        expected_log=invalid_provider_expected_log([name for name,_,_,_ in invalid_provider_cases()[1]])
        g.require(ms["product"].file(row["log"],row["logSha256"]).read_text()==expected_log,
                  "sanitized actual invalid-provider no-fallback result differs")
    verdict={"candidate":trust["candidate"],"runId":trust["runId"],"runAttempt":trust["runAttempt"],
             "providerQA":result,"cases":sorted(cases),"fullReleaseGate":"not-evaluated"}
    n.check_source(checkout,trust)
    n.write(out,verdict);print(__import__("json").dumps(verdict,sort_keys=True))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    for arg in ("checkout","artifacts","out","trusted-input"):
        p.add_argument("--"+arg,type=Path,required=True)
    for arg in ("google-venv","s3-venv","pg-native","weed","scratch"):
        p.add_argument("--"+arg,type=Path)
    a=p.parse_args()
    try:
        checkout=a.checkout.resolve(strict=True);root=a.artifacts.resolve(strict=True)
        trust=n.candidate();trusted=g.read_json(a.trusted_input)
        g.require(all(trusted[k]==v for k,v in trust.items()),"trusted candidate mismatch")
        n.check_source(checkout,trust)
        out=a.out.resolve()
        g.require(not root.is_relative_to(checkout) and not out.is_relative_to(checkout),"artifact output must be external")
        if a.verify:
            g.require(all(x is None for x in (a.google_venv,a.s3_venv,a.pg_native,a.weed,a.scratch)),
                      "verify may not execute provider fixtures")
            verify_product(checkout,root,out,trusted)
        else:
            g.require(all(x is not None for x in (a.google_venv,a.s3_venv,a.pg_native,a.weed,a.scratch)),
                      "provider dependencies missing")
            run(checkout,root,out,trusted,a.google_venv.resolve(strict=True),a.s3_venv.resolve(strict=True),
                a.pg_native.resolve(strict=True),a.weed.resolve(strict=True),a.scratch.resolve(strict=True))
    except (g.GateError,KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError) as e:
        print("partial actual provider QA blocked: "+type(e).__name__,file=sys.stderr);return 2
    return 0
if __name__=="__main__":
    sys.exit(main())
