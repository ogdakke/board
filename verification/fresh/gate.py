#!/usr/bin/env python3
"""Same-S fresh release evidence join. Historical evidence is not a release pass."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from dataclasses import dataclass

CONTRACT_PATHS = {
    "C1": "toolchain/blood.lock", "C2": "src/contracts/domain/v1.md",
    "C2.routes": "src/contracts/domain/routes.v1.json", "C3":"src/contracts/auth/v1.md",
    "C4":"src/contracts/db/CONTRACT.md", "C5":"src/contracts/blob/v1.md",
    "C6":"src/contracts/mcp/v1.md", "C7":"src/contracts/runtime/v1.md",
    "C8":"src/contracts/events/v1.md", "C9":"design/v1.md",
    "C9.schema":"design/contract.v1.json",
}
PIN_PATHS = {
    "bloodLock":"toolchain/blood.lock", "leanToolchain":"verification/lean-toolchain",
    "leanProvenance":"verification/toolchain.json",
    "proofInventory":"verification/proof-inventory.tsv",
    "productPackage":"package.blood", "productLock":"package.lock",
    "webPackage":"web/package.json", "webLock":"web/package-lock.json",
    "lakePackage":"verification/lakefile.toml", "freshPolicy":"verification/fresh/policy.json",
}
TRACE_CONTRACTS = {"C2", "C3", "C4", "C6", "C8"}
MAX_MANIFEST = 8*1024*1024
MAX_LINE = 4*1024*1024
MAX_TRACE = 128*1024*1024
MAX_RECORDS = 100_000

class GateError(Exception): pass

def require(cond, reason):
    if not cond: raise GateError(reason)

def is_nat(x): return type(x) is int and x >= 0
def is_sha(x,n=64): return isinstance(x,str) and re.fullmatch(r"[0-9a-f]{%d}"%n,x) is not None
def safe(x): return isinstance(x,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}",x) is not None
def text(x): return isinstance(x,str) and bool(x) and len(x)<=4096
def obj(x, what):
    require(type(x) is dict, f"{what}: expected object")
    return x
def arr(x, what):
    require(type(x) is list, f"{what}: expected array")
    return x
def fields(d,required,what,optional=()):
    obj(d,what)
    require(set(required)<=set(d)<=set(required)|set(optional),f"{what}: missing or unknown fields")

def strict_json(data):
    def pairs(xs):
        out={}
        for k,v in xs:
            require(k not in out,"duplicate JSON key")
            out[k]=v
        return out
    def bad(_): raise GateError("nonfinite JSON value")
    def integer(value):
        require(len(value.lstrip("-"))<=128,"integer bound")
        return int(value)
    def decimal(value):
        require(len(value)<=128,"number bound")
        n=float(value);require(math.isfinite(n),"nonfinite JSON value")
        return n
    return json.loads(data,object_pairs_hook=pairs,parse_constant=bad,
                      parse_int=integer,parse_float=decimal)

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
def under(root,relative):
    require(text(relative) and len(relative)<=512,"invalid artifact path")
    p=pathlib.PurePosixPath(relative)
    require(not p.is_absolute() and "\\" not in relative and
            all(x not in {"",".",".."} for x in relative.split("/")),"unsafe artifact path")
    result=root
    for part in p.parts:
        result=result/part
        require(not result.is_symlink(),"artifact symlink refused")
    require(result.is_file() and result.resolve().is_relative_to(root.resolve()),
            "artifact file missing or outside root")
    return result
def check_sha(path,sha):
    require(is_sha(sha),"invalid expected SHA256")
    require(digest(path)==sha,"file digest mismatch")
def read_json(path):
    require(path.is_file() and path.stat().st_size<=MAX_MANIFEST,"manifest missing/oversized")
    return obj(strict_json(path.read_bytes()),"manifest")

def pins_for(checkout):
    contracts={k:digest(under(checkout,p)) for k,p in CONTRACT_PATHS.items()}
    pins={k:digest(under(checkout,p)) for k,p in PIN_PATHS.items()}
    pairs=[l.split("=",1) for l in under(checkout,"toolchain/blood.lock").read_text().splitlines()
           if l and not l.startswith("#")]
    blood=dict(pairs)
    require(len(blood)==len(pairs),"duplicate compiler pin")
    lean=read_json(under(checkout,"verification/toolchain.json"))
    toolchain={"bloodVersion":blood["version"],"bloodCommit":blood["commit"],
               "bloodLinuxX86Sha256":blood["linux_x86_64_sha256"],
               "leanToolchain":lean["leanToolchain"],"leanKernelCommit":lean["leanKernelCommit"],
               "leanReleaseSha256":lean["observedAssetSha256"]}
    require(under(checkout,"verification/lean-toolchain").read_text().strip()==toolchain["leanToolchain"],
            "Lean pin files disagree")
    return contracts,pins,toolchain

def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True,timeout=30).strip()
def check_checkout(root,candidate,final=False):
    require(is_sha(candidate,40) and git(root,"rev-parse","HEAD")==candidate,"checkout SHA mismatch")
    require(git(root,"status","--porcelain=v1","--untracked-files=all")=="","checkout not clean")
    if final:
        require(git(root,"ls-remote","--exit-code","origin","refs/heads/main")==candidate+"\trefs/heads/main",
                "origin/main moved; rerun")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
class GitHubRun:
    """Trusted workflow supplies direct same-run needs outputs; authenticate
    against provider metadata, never against a trace's self-reported origin."""
    def __init__(self,repo,run_id,attempt,candidate):
        require(os.environ.get("GITHUB_ACTIONS")=="true","release gate must run inside Actions")
        require(repo=="ogdakke/plasma","unexpected repository")
        for key,value in {"GITHUB_REPOSITORY":repo,"GITHUB_RUN_ID":str(run_id),"GITHUB_RUN_ATTEMPT":str(attempt),
                          "GITHUB_SHA":candidate,"GITHUB_REF":"refs/heads/main"}.items():
            require(os.environ.get(key)==value,f"CI environment mismatch: {key}")
        self.repo,self.run_id,self.candidate=repo,run_id,candidate
        self.token=os.environ.get("GITHUB_TOKEN")
        require(bool(self.token),"CI metadata token missing")
        self.opener=urllib.request.build_opener(NoRedirect)
        self.jobs=arr(self.get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100").get("jobs"),"CI jobs")
    def get(self,suffix):
        req=urllib.request.Request(f"https://api.github.com/repos/{self.repo}"+("/"+suffix if suffix else ""),
            headers={"Authorization":f"Bearer {self.token}","Accept":"application/vnd.github+json",
                     "X-GitHub-Api-Version":"2022-11-28"})
        try:
            with self.opener.open(req,timeout=20) as r: body=r.read(MAX_MANIFEST+1)
        except (urllib.error.URLError,TimeoutError):
            raise GateError("authenticated CI artifact metadata unavailable") from None
        require(len(body)<=MAX_MANIFEST,"CI metadata too large")
        return obj(strict_json(body),"CI metadata")
    def verify(self,t):
        jobs=[j for j in self.jobs if j.get("name")==t["jobName"]]
        require(len(jobs)==1 and jobs[0].get("conclusion")=="success","producer job missing/ambiguous/non-success")
        a=self.get(f"actions/artifacts/{t['artifactId']}")
        w=obj(a.get("workflow_run"),"artifact workflow run")
        require(a.get("id")==t["artifactId"] and a.get("name")==t["name"] and a.get("expired") is False and
                a.get("digest")=="sha256:"+t["archiveSha256"] and w.get("id")==self.run_id and
                w.get("head_sha")==self.candidate,"artifact provider provenance mismatch")

PRIVATE_REPOSITORY="ogdakke/plasma-verification"
PRIVATE_WORKFLOW=".github/workflows/plasma-verification.yml"
PRIVATE_SCOPE="synthetic-only"
PRIVATE_FIELDS={"runnerRepository","runnerRepositoryId","runnerSha","runnerWorkflowPath","fixtureScope"}

def private_trust(trust):
    return type(trust.get("schemaVersion")) is int and trust["schemaVersion"]==2

def check_private_source(root,trust,final=False):
    """S is the public product AND verification source, never the CI runner P."""
    require(private_trust(trust),"private source context required")
    check_checkout(root,trust["candidate"])
    require(git(root,"remote","get-url","origin") in
            {"https://github.com/ogdakke/plasma","https://github.com/ogdakke/plasma.git"},
            "private verification source is not exact public Plasma origin")
    if final:check_checkout(root,trust["candidate"],final=True)

class PrivateGitHubRun(GitHubRun):
    """v2 private runner provenance. Public candidate S and private workflow
    commit P are distinct identities. Never substitutes P for S in traces.
    Every producer must preflight before capture and immediately before upload;
    repo visibility/id checks are repeated for each artifact and final verdict.
    """
    def __init__(self,trust):
        check_trust(trust)
        require(private_trust(trust),"private verifier requires v2 trust")
        self.repo=trust["runnerRepository"]
        self.run_id=trust["runId"]
        self.candidate=trust["runnerSha"] # provider metadata uses P, not source S
        self.source_candidate=trust["candidate"]
        self.repo_id=trust["runnerRepositoryId"]
        self.attempt=trust["runAttempt"]
        self.workflow=trust["runnerWorkflowPath"]
        for key,value in {
            "GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":self.repo,
            "GITHUB_REPOSITORY_ID":str(self.repo_id),
            # Independently configured after owner verifies private repo ID.
            "PLASMA_PRIVATE_REPO_ID":str(self.repo_id),"PLASMA_FIXTURE_SCOPE":PRIVATE_SCOPE,
            "GITHUB_SHA":self.candidate,"GITHUB_REF":"refs/heads/main",
            "GITHUB_WORKFLOW_REF":self.repo+"/"+self.workflow+"@refs/heads/main",
            "GITHUB_WORKFLOW_SHA":self.candidate,"GITHUB_EVENT_NAME":"workflow_dispatch",
            "GITHUB_RUN_ID":str(self.run_id),"GITHUB_RUN_ATTEMPT":str(self.attempt),
            # Direct resolver job output, exact public source S.
            "PLASMA_SOURCE_SHA":self.source_candidate
        }.items():
            require(os.environ.get(key)==value,f"private CI environment mismatch: {key}")
        self.token=os.environ.get("GITHUB_TOKEN")
        require(bool(self.token),"private CI metadata token missing")
        self.opener=urllib.request.build_opener(NoRedirect)
        self.verify_private_repo()
        run=self.get(f"actions/runs/{self.run_id}")
        require(is_nat(run.get("id")) and is_nat(run.get("run_attempt")) and
                run["id"]==self.run_id and run["run_attempt"]==self.attempt and
                run.get("head_sha")==self.candidate and run.get("head_branch")=="main" and
                run.get("event")=="workflow_dispatch" and run.get("path")==self.workflow,
                "private runner workflow/run/head mismatch")
        for field in ("repository","head_repository"):
            repo=obj(run.get(field),"private runner repository identity")
            require(is_nat(repo.get("id")) and repo["id"]==self.repo_id and repo.get("full_name")==self.repo and
                    repo.get("private") is True,"private runner run repository mismatch")
        self.jobs=arr(self.get(f"actions/runs/{self.run_id}/attempts/{self.attempt}/jobs?per_page=100").get("jobs"),"private CI jobs")
    def verify_private_repo(self):
        # Actual authenticated success proves current access; no public
        # fallback, API redirect, user-provided visibility assertion or
        # matching name alone suffices.
        repo=self.get("")
        require(is_nat(repo.get("id")) and repo["id"]==self.repo_id and repo.get("full_name")==self.repo and
                obj(repo.get("owner"),"private repository owner").get("login")=="ogdakke" and
                repo.get("private") is True and repo.get("visibility")=="private" and
                repo.get("fork") is False and repo.get("archived") is False and repo.get("disabled") is False,
                "private repository identity/visibility/access mismatch")
    def verify(self,t):
        self.verify_private_repo()
        jobs=[j for j in self.jobs if j.get("name")==t["jobName"]]
        require(len(jobs)==1 and jobs[0].get("conclusion")=="success","private producer job missing/ambiguous/non-success")
        a=self.get(f"actions/artifacts/{t['artifactId']}")
        w=obj(a.get("workflow_run"),"private artifact workflow run")
        require(is_nat(a.get("id")) and is_nat(w.get("id")) and is_nat(w.get("repository_id")) and is_nat(w.get("head_repository_id")) and
                a["id"]==t["artifactId"] and a.get("name")==t["name"] and a.get("expired") is False and
                a.get("digest")=="sha256:"+t["archiveSha256"] and w["id"]==self.run_id and
                w.get("head_sha")==self.candidate and w.get("head_branch")=="main" and
                w["repository_id"]==self.repo_id and w["head_repository_id"]==self.repo_id,
                "private artifact provider provenance mismatch")

def check_context_checkout(root,trust,final=False):
    if private_trust(trust):check_private_source(root,trust,final)
    else:check_checkout(root,trust["candidate"],final)

@dataclass
class Manifest:
    slot:str
    root:pathlib.Path
    trusted:dict
    data:dict
    def file(self,p,sha):
        path=under(self.root,p);check_sha(path,sha);return path

def check_trust(trust):
    base={"candidate","repository","runId","runAttempt","artifacts"}
    if private_trust(trust):
        fields(trust,base|PRIVATE_FIELDS|{"schemaVersion"},"private trusted CI input")
        require(trust["runnerRepository"]==PRIVATE_REPOSITORY and
                is_nat(trust["runnerRepositoryId"]) and trust["runnerRepositoryId"]>0 and
                is_sha(trust["runnerSha"],40) and trust["runnerSha"]!=trust["candidate"] and
                trust["runnerWorkflowPath"]==PRIVATE_WORKFLOW and trust["fixtureScope"]==PRIVATE_SCOPE,
                "invalid private runner identity/synthetic scope")
    else:
        fields(trust,base,"trusted CI input")
    require(is_sha(trust["candidate"],40) and trust["repository"]=="ogdakke/plasma" and
            is_nat(trust["runId"]) and trust["runId"]>0 and is_nat(trust["runAttempt"]) and
            trust["runAttempt"]>0,"invalid CI candidate/run")
    obj(trust["artifacts"],"trusted artifacts")

def expected_artifact_name(trust,slot):
    if private_trust(trust):
        return f"plasma-private-fresh-{slot}-{trust['candidate']}-{trust['runId']}-{trust['runAttempt']}"
    return f"plasma-fresh-{slot}-{trust['runId']}-{trust['runAttempt']}"

ERR=(GateError,KeyError,ValueError,TypeError,OSError)
def load_trusted(root,trust,jobs,verify):
    check_trust(trust)
    require(set(trust["artifacts"])<=set(jobs),"unknown producer slots")
    result,errors={},[]
    ids,names=set(),set()
    for slot,job in jobs.items():
        try:
            t=trust["artifacts"].get(slot);require(t is not None,"mandatory producer artifact missing")
            fields(t,{"jobName","artifactId","name","archiveSha256","manifestSha256"},slot)
            expected_name=expected_artifact_name(trust,slot)
            require(t["jobName"]==job and is_nat(t["artifactId"]) and t["artifactId"]>0 and
                    t["name"]==expected_name and is_sha(t["archiveSha256"]) and
                    is_sha(t["manifestSha256"]),"invalid trusted producer output")
            require(t["artifactId"] not in ids and t["name"] not in names,"artifact reused across slots")
            ids.add(t["artifactId"]);names.add(t["name"])
            verify(t)
            sub=root/slot
            require(sub.is_dir() and not sub.is_symlink(),"producer directory missing")
            p=under(sub,"manifest.json");check_sha(p,t["manifestSha256"])
            result[slot]=Manifest(slot,sub,t,read_json(p))
        except ERR as e: errors.append({"slot":slot,"status":"blocked","reason":str(e)})
    return result,errors

COMMON={"schemaVersion","kind","productSha","verificationSha","checkoutSha","runId",
        "runAttempt","repository","jobName","contracts","pins","toolchain","status"}
def manifest_common(m):
    version=m.data.get("schemaVersion")
    require(type(version) is int and version in (1,2),"unsupported manifest context version")
    return COMMON|PRIVATE_FIELDS if version==2 else COMMON

def check_common(m,trust,contracts,pins,toolchain):
    d=m.data
    require(manifest_common(m)<=set(d),"common provenance fields missing")
    if private_trust(trust):
        require(d["schemaVersion"]==2 and is_nat(d.get("runnerRepositoryId")) and
                all(d.get(k)==trust[k] for k in PRIVATE_FIELDS),
                "private manifest runner/synthetic scope mismatch")
    else:
        require(d["schemaVersion"]==1,"public/private manifest context version mismatch")
    require(d["kind"]==m.slot and
            d["productSha"]==d["verificationSha"]==d["checkoutSha"]==trust["candidate"] and
            is_nat(d["runId"]) and d["runId"]==trust["runId"] and is_nat(d["runAttempt"]) and
            d["runAttempt"]==trust["runAttempt"] and d["repository"]==trust["repository"] and
            d["jobName"]==m.trusted["jobName"],"manifest candidate/run/producer mismatch")
    require(d["contracts"]==contracts,"contract hash map differs from candidate")
    require(d["pins"]==pins and d["toolchain"]==toolchain,"toolchain/package/proof pins differ")
    require(d["status"]=="pass","producer failed/skipped/unsupported")

def verify_oci(path,image_digest):
    require(is_sha(image_digest),"OCI image digest missing")
    # Inspect the archive in place. Bind the selected actual image manifest,
    # its complete config and all its layer descriptors to present bytes.
    # This is content-address integrity, not a runtime/OS compatibility test.
    try:
        with tarfile.open(path,"r:*") as t:
            members={}
            for n,m in enumerate(t,1):
                require(n<=100_000,"OCI archive member bound")
                name=m.name.removeprefix("./")
                if name in ("",".") and m.isdir():continue
                require(name not in members,"duplicate OCI archive member")
                members[name]=m
            def member_bytes(name,max_bytes):
                m=members.get(name)
                require(m is not None and m.isfile() and m.size<=max_bytes,"invalid OCI index/manifest member")
                with t.extractfile(m) as f:return f.read()
            def descriptor(d,expected_types=None):
                obj(d,"OCI descriptor")
                require(type(d.get("digest")) is str and d["digest"].startswith("sha256:") and
                        is_sha(d["digest"][7:]) and is_nat(d.get("size")) and
                        text(d.get("mediaType")),"invalid OCI descriptor")
                if expected_types is not None:require(d["mediaType"] in expected_types,"unexpected OCI descriptor media type")
                return d["digest"][7:],d["size"]
            def checked_blob(d,expected_types=None,decode=False):
                h,size=descriptor(d,expected_types);m=members.get("blobs/sha256/"+h)
                require(m is not None and m.isfile() and m.size==size,"OCI referenced blob missing or size mismatch")
                if decode:
                    require(size<=MAX_MANIFEST,"oversized OCI JSON blob")
                    with t.extractfile(m) as f:raw=f.read()
                    require(hashlib.sha256(raw).hexdigest()==h,"OCI referenced blob digest mismatch")
                    return obj(strict_json(raw),"OCI JSON blob")
                dig=hashlib.sha256()
                with t.extractfile(m) as f:
                    for part in iter(lambda:f.read(1024*1024),b""):dig.update(part)
                require(dig.hexdigest()==h,"OCI referenced blob digest mismatch")
            image_types={"application/vnd.oci.image.manifest.v1+json","application/vnd.docker.distribution.manifest.v2+json"}
            config_types={"application/vnd.oci.image.config.v1+json","application/vnd.docker.container.image.v1+json"}
            layer_types={"application/vnd.oci.image.layer.v1.tar","application/vnd.oci.image.layer.v1.tar+gzip",
                         "application/vnd.oci.image.layer.v1.tar+zstd","application/vnd.oci.image.layer.nondistributable.v1.tar",
                         "application/vnd.oci.image.layer.nondistributable.v1.tar+gzip","application/vnd.oci.image.layer.nondistributable.v1.tar+zstd",
                         "application/vnd.docker.image.rootfs.diff.tar","application/vnd.docker.image.rootfs.diff.tar.gzip",
                         "application/vnd.docker.image.rootfs.foreign.diff.tar.gzip"}
            index=obj(strict_json(member_bytes("index.json",MAX_MANIFEST)),"OCI index")
            require(type(index.get("schemaVersion")) is int and index["schemaVersion"]==2,"invalid OCI index schema")
            desc=arr(index.get("manifests"),"OCI manifests")
            selected=[x for x in desc if isinstance(x,dict) and x.get("digest")=="sha256:"+image_digest]
            require(len(selected)==1,"OCI digest not in index or ambiguous")
            manifest=checked_blob(selected[0],image_types,decode=True)
            require(type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"]==2,"invalid OCI manifest schema")
            config=checked_blob(manifest.get("config"),config_types,decode=True)
            layers=arr(manifest.get("layers"),"OCI layers")
            require(len(layers)<=100_000,"OCI layer bound")
            rootfs=obj(config.get("rootfs"),"OCI image rootfs")
            diffids=arr(rootfs.get("diff_ids"),"OCI image diff IDs")
            require(text(config.get("os")) and text(config.get("architecture")) and rootfs.get("type")=="layers" and
                    len(diffids)==len(layers) and all(type(x) is str and x.startswith("sha256:") and is_sha(x[7:]) for x in diffids),
                    "invalid OCI config/rootfs")
            # A blob can be shared by multiple layer descriptors. Verify each
            # unique digest only once, while still checking every descriptor.
            checked={}
            for d in layers:
                h,size=descriptor(d,layer_types)
                if h in checked:require(checked[h]==size,"conflicting repeated OCI layer descriptor")
                else:checked_blob(d,layer_types);checked[h]=size
    except (tarfile.TarError,AttributeError): raise GateError("invalid OCI archive") from None

def product_index(build,policy):
    fields(build.data,manifest_common(build)|{"products"},"build manifest")
    products=obj(build.data["products"],"build products")
    require(set(policy["requiredBuildProducts"])<=set(products),"mandatory built products missing")
    out={}
    for ident,row in products.items():
        require(safe(ident),"invalid product id")
        fields(row,{"kind","path","sha256"},ident,{"imageDigest","baselineProduct","mutationId","sourcePatch","sourcePatchSha256","runtimeProduct","releaseProduct","libpqVersion"})
        actual=build.file(row["path"],row["sha256"])
        if ident in policy["requiredBuildProducts"]:
            require(row["kind"]==policy["requiredBuildProducts"][ident],"wrong required artifact kind")
        if row["kind"]=="container-oci": verify_oci(actual,row.get("imageDigest"))
        if row["kind"]=="native-mutant":
            require(all(safe(row.get(k)) for k in ("baselineProduct","mutationId","runtimeProduct","releaseProduct")),
                    "mutation provenance missing")
            build.file(row.get("sourcePatch"),row.get("sourcePatchSha256"))
        if row["kind"]=="native-fixture-runtime":
            require(is_nat(row.get("libpqVersion")) and row["libpqVersion"]>=170000,"maintained fixture runtime version missing")
        out[ident]=(row,actual)
    for _,(row,_) in out.items():
        if row["kind"]=="native-mutant":
            base=out.get(row["baselineProduct"]);runtime=out.get(row["runtimeProduct"]);release=out.get(row["releaseProduct"])
            require(base is not None and base[0]["kind"]=="native-fixture-baseline" and
                    runtime is not None and runtime[0]["kind"]=="native-fixture-runtime" and
                    release is not None and release[0]["kind"]=="native-release",
                    "native mutant fixture artifact kind mismatch")
            require(len({row["sha256"],base[0]["sha256"],runtime[0]["sha256"],release[0]["sha256"]})==4,
                    "mutant confused with baseline, release or runtime")
    # Artifact extraction may reset executable modes to 0644. Restore the
    # owner execute bit only after all product bytes, kinds and mutation
    # bindings have been verified. This is external evidence, not checkout
    # or unverified executable content.
    for row,path in out.values():
        if row["kind"] in {"native-release","native-mutant","native-fixture-baseline","lean-oracle"}:
            path.chmod(0o700)
    return out

def check_ref(products,ref,sha,kind=None):
    require(isinstance(ref,str) and ref in products,"unknown/unbuilt artifact")
    row,path=products[ref]
    require(is_sha(sha) and sha==row["sha256"],"artifact digest reference mismatch")
    if kind: require(row["kind"]==kind,"artifact evidence layer mismatch")
    return path

def by_id(m):
    result={}
    for r in arr(m.data.get("cases"),"cases"):
        obj(r,"case");ident=r.get("id")
        require(safe(ident) and ident not in result,"duplicate/malformed case id")
        result[ident]=r
    return result

# Current F14 projection format is selected by the immutable migration, not
# by the presence of conveniently shaped rows. Historical adapter 1/2
# evidence retains its original grammar and never substitutes for adapter 3/4.
# Adapter 4 keeps the literal projection and binds actual fresh channel wire.
F14_V8_MARKERS = {
    "sqlite":"cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de",
    "postgres":"448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208",
}
F14_V8_FIELDS = {"message","channel","projectionFormat","textLower","updatedMs","mentionCount"}
F14_CHANNEL_CREATE_V4 = "; channel-create-wire=201-created-true-v4"

def check_f14_channel_wire_marker(toolchain, adapter, client):
    require(type(toolchain) is str,"missing F14 channel wire toolchain marker")
    if adapter=="4":
        require(client in {"http","browser"} and toolchain.endswith(F14_CHANNEL_CREATE_V4) and toolchain.count("channel-create-wire=")==1,"current F14 v4 channel wire marker missing or invalid")
        return toolchain[:-len(F14_CHANNEL_CREATE_V4)]
    require("channel-create-wire=" not in toolchain,"historical F14 capture cannot declare v4 channel wire")
    return toolchain

def check_f14_channel_bootstrap(observation,adapter):
    # The raw response is observed, not a created value inferred from SQL.
    current=adapter=="4"
    require(type(observation.get("status")) is int and observation["status"]==(201 if current else 200) and (observation.get("created") is True if current else "created" not in observation),"F14 channel bootstrap wire mismatch")

def check_f14_v8_snapshot(observation, backend):
    require(backend in F14_V8_MARKERS,"unsupported V8 backend")
    migrations=arr(observation.get("migrations"),"V8 migration observations")
    require(all(type(row) is list and len(row)==3 and type(row[0]) is int and row[0]>0 and row[1]==backend and is_sha(row[2]) for row in migrations),"malformed V8 migration observations")
    require([row for row in migrations if row[0]==8]==[[8,backend,F14_V8_MARKERS[backend]]],"current F14 snapshot lacks exact V8 migration marker")
    rows=arr(observation.get("searchProjection"),"V8 projection rows")
    for row in rows:
        fields(row,F14_V8_FIELDS,"V8 projection row")
        require(row["projectionFormat"]=="unicode17-ecmascript-literal-v1" and type(row["textLower"]) is str and is_nat(row["mentionCount"]) and is_nat(row["updatedMs"]),"invalid current F14 projection format")

def trace_headers(trace,case,trust,contracts):
    require(0<trace.stat().st_size<=MAX_TRACE,"empty/oversized trace")
    if case.get("id","").startswith("f14."):
        # Exact native artifact is checked in check_capture; the raw grammar
        # independently checks the channel version marker, including direct
        # pure replay-boundary tests.
        raw_marker=re.sub(r"; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8}$","",case["traceToolchain"])
        check_f14_channel_wire_marker(raw_marker,case["adapterVersion"],case["client"])
    invocations={};responses=set();completed=set();ancillary=set();counts={};seq=0;channel_bootstraps=0
    with trace.open("rb") as f:
        while True:
            line=f.readline(MAX_LINE+1)
            if not line:break
            require(len(line)<=MAX_LINE and line.strip(),"empty/oversized record")
            seq+=1;require(seq<=MAX_RECORDS,"trace record bound")
            r=obj(strict_json(line),"raw trace record")
            fields(r,{"header","sequence","kind","opId","caller","operation","args","observation",
                      "knowledge","decisionTime","happensAfter"},"trace record")
            h=obj(r["header"],"header")
            fields(h,{"version","runId","layer","backend","productSha","binarySha256",
                      "verificationSha","contractSha256","toolchain"},"trace header")
            require(type(h["version"]) is int and h["version"]==1 and
                    h["productSha"]==h["verificationSha"]==trust["candidate"] and
                    h["runId"]==case["traceRunId"] and h["layer"]==case["layer"] and
                    h["backend"]==case["backend"] and h["binarySha256"]==case["artifactSha256"] and
                    h["toolchain"]==case["traceToolchain"],"raw trace provenance mismatch")
            pairs=arr(h["contractSha256"],"trace contracts")
            require(all(type(p) is list and len(p)==2 and isinstance(p[0],str) and is_sha(p[1]) for p in pairs),
                    "malformed trace contracts")
            hm=dict(pairs)
            require(len(hm)==len(pairs) and TRACE_CONTRACTS<=set(hm) and
                    all(contracts.get(k)==v for k,v in hm.items()),"trace contract pins mismatch")
            require(type(r["sequence"]) is int and r["sequence"]==seq and text(r["operation"]) and text(r["opId"]),
                    "trace sequence/operation invalid")
            kind=r["kind"];op=r["opId"]
            require(kind in {"invocation","response","durableReadback","emittedFrame","barrier"},"unsupported raw kind")
            counts[kind]=counts.get(kind,0)+1
            caller=r["caller"]
            if caller is not None:
                fields(caller,{"principal","actor","authEpoch"},"symbolic caller")
                require(all(is_nat(caller[k]) for k in ("principal","actor","authEpoch")),"invalid symbolic caller")
            # Every predecessor must already be an observed completed operation
            # or independent earlier marker. Merely having a future ID in the
            # same file does not establish real-time precedence. A marker on
            # an active operation is an annotation, never its completion.
            pre=arr(r["happensAfter"],"trace predecessors")
            require(all(text(x) for x in pre) and len(pre)==len(set(pre)) and op not in pre,"invalid predecessor list")
            require(set(pre)<=completed,"trace predecessor missing or not earlier completed")
            require(type(r["args"]) is dict and type(r["observation"]) is dict,"trace argument/observation shape")
            if kind=="invocation":
                require(op not in invocations and op not in ancillary and caller is not None and r["knowledge"] is None,"invalid invocation")
                invocations[op]=(r["operation"],caller)
            elif kind=="response":
                require(op in invocations and op not in responses and r["knowledge"] in {"success","denial","unknownCommit"},
                        "invalid/missing/inconclusive response pairing")
                require(invocations[op]==(r["operation"],caller),"response operation/caller mismatch")
                require(bool(r["observation"]),"missing response observation")
                if case.get("id","").startswith("f14.") and r["operation"]=="channel.create":
                    check_f14_channel_bootstrap(r["observation"],case["adapterVersion"])
                    require(r["knowledge"]=="success","F14 channel bootstrap was not successful")
                    channel_bootstraps+=1
                responses.add(op);completed.add(op)
            else:
                require(r["knowledge"] is None,"unexpected nonresponse knowledge")
                require(bool(r["observation"]),"missing durable readback or nonoperation observation")
                if kind=="durableReadback" and case["adapterVersion"] in ("3","4"):
                    check_f14_v8_snapshot(r["observation"],case["backend"])
                if kind=="barrier" and op in invocations and op not in responses:
                    # Historical and current capture protocols may attach an
                    # in-flight marker to an operation ID. It does not become
                    # a causal predecessor until that operation's response.
                    pass
                else:
                    require(op not in invocations and op not in ancillary,"duplicate nonoperation ID")
                    ancillary.add(op);completed.add(op)
            dt=r["decisionTime"]
            if dt is not None:
                fields(dt,{"lower","upper"},"decision interval")
                require(is_nat(dt["lower"]) and is_nat(dt["upper"]) and dt["lower"]<=dt["upper"],"invalid time interval")
    require(seq==case["recordCount"] and set(invocations)==responses and invocations and
            counts.get("durableReadback",0)>0,"trace count/pairing/readback/predecessor missing")
    if case["adapterVersion"]=="4":require(case.get("id","").startswith("f14.") and channel_bootstraps==1,"current F14 v4 requires exactly one observed fresh channel bootstrap")
    return counts

CAP_FIELDS={"id","scenario","adapter","adapterVersion","backend","storage","client","layer",
            "artifact","artifactSha256","traceRunId","traceToolchain","trace","traceSha256",
            "recordCount","evidenceClass","status","command","relatedArtifacts"}
def browser_static_tree_sha(archive):
    """Independent archive-to-tree digest for the real selected browser lane.
    No extraction or trust in the capture-reported static tree. Reject unsafe
    member types, duplicate paths and ambiguous index roots."""
    try:
        files={};seen=set();total=0
        with tarfile.open(archive,"r:*") as tar:
            for i,m in enumerate(tar,1):
                require(i<=100_000,"browser static member bound")
                path=pathlib.Path(m.name)
                if not path.parts and m.name in (".","./") and m.isdir():continue
                require(path.parts and not path.is_absolute() and ".." not in path.parts and "\\" not in m.name and (m.isdir() or m.isfile()),"unsafe browser static archive member")
                require(path not in seen,"duplicate browser static archive member");seen.add(path)
                if m.isfile():
                    require(m.size>=0,"invalid browser static file size");total+=m.size
                    require(total<=128*1024*1024,"browser static archive bound")
                    h=hashlib.sha256()
                    with tar.extractfile(m) as f:
                        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
                    files[path]=h.hexdigest()
        roots=[p.parent for p in files if p.name=="index.html"]
        require(len(roots)==1,"ambiguous browser static root");root=roots[0]
        inner={p.relative_to(root):v for p,v in files.items() if p.is_relative_to(root)}
        h=hashlib.sha256()
        for p,v in sorted(inner.items()):h.update((p.as_posix()+"\0"+v+"\n").encode())
        return h.hexdigest()
    except (tarfile.TarError,AttributeError,OSError):raise GateError("invalid browser static archive") from None

def verify_browser_release_marker(toolchain,backend,archive,scenario="message-roundtrip"):
    require(scenario in {"message-roundtrip","restart-readback","task-lifecycle","uncertain-refresh"},"unsupported browser release scenario")
    marker="PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction" if backend=="postgres" else "SQLite/local"
    match=re.fullmatch(r"Blood 0\.0\.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; "+re.escape(marker)+r"; no production clock override; "+re.escape(scenario)+r" v2 per-operation independent DB readback; browser static tree SHA256=([0-9a-f]{64}); browser artifact mode=release; Chromium 161\.0\.8219\.4; Playwright 1\.66\.1",toolchain)
    require(match is not None,"selected browser release artifact/toolchain marker mismatch")
    require(match.group(1)==browser_static_tree_sha(archive),"browser static tree does not match verified build archive")

def check_f14_runtime_relation(c,trust,products,related_names):
    """Private v2 only: bind actual native capture loader marker to exact
    build runtime artifact, in addition to the selected browser archive."""
    toolchain=c["traceToolchain"]
    if not private_trust(trust):return toolchain
    ident="native-expiry-fixture-runtime"
    expected={ident}|({"browser-static"} if c["client"]=="browser" else set())
    require(related_names==expected,"private F14 runtime/static related artifacts missing or substituted")
    row=products.get(ident)
    require(row is not None and row[0]["kind"]=="native-fixture-runtime" and
            is_sha(row[0]["sha256"]) and is_nat(row[0].get("libpqVersion")) and
            row[0]["libpqVersion"]>=170000,"private F14 maintained runtime product invalid")
    suffix=f"; verified native libpq SHA256={row[0]['sha256']}; libpqVersion={row[0]['libpqVersion']}"
    require(toolchain.endswith(suffix) and "verified native libpq SHA256=" not in toolchain[:-len(suffix)],
            "private F14 exact native runtime marker mismatch")
    return toolchain[:-len(suffix)]

def verify_cli_release_marker(toolchain):
    require(type(toolchain) is str and toolchain.count("; CLI bundle mode=release;")==1 and
            re.search(r"; CLI bundle mode=release; CLI package SHA256=[0-9a-f]{64}; Node binary SHA256=[0-9a-f]{64}; CLI bundle tree SHA256=[0-9a-f]{64}(?:; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8})?$",toolchain) is not None,
            "selected CLI installed release bundle provenance missing")

def check_capture(m,c,req,trust,contracts,products):
    fields(c,CAP_FIELDS,"capture")
    require(m.slot==req["captureJob"] and all(c[k]==req[k] for k in
            {"scenario","adapter","adapterVersion","backend","storage","client","layer","artifact"}),
            "unsupported adapter/scenario/layer")
    require(c["evidenceClass"]=="release-artifact" and c["status"]=="captured" and text(c["traceRunId"]) and
            is_nat(c["recordCount"]) and 0<c["recordCount"]<=MAX_RECORDS and text(c["traceToolchain"]) and text(c["command"]),
            "capture missing/skipped/instrumented/unsupported")
    check_ref(products,c["artifact"],c["artifactSha256"],"native-release")
    related=arr(c["relatedArtifacts"],"related artifacts")
    related_names=set()
    for ref in related:
        fields(ref,{"artifact","sha256"},"related capture artifact")
        check_ref(products,ref["artifact"],ref["sha256"])
        require(ref["artifact"] not in related_names,"duplicate related capture artifact")
        related_names.add(ref["artifact"])
    marker=check_f14_runtime_relation(c,trust,products,related_names) if m.slot=="f14" else c["traceToolchain"]
    if m.slot=="f14":marker=check_f14_channel_wire_marker(marker,c["adapterVersion"],c["client"])
    if c["client"]=="browser": require("browser-static" in related_names,"browser bundle provenance missing")
    if c["id"] in {"f14.sqlite.browser.message-roundtrip","f14.postgres.browser.message-roundtrip","f14.sqlite.browser.restart-readback","f14.postgres.browser.restart-readback","f14.sqlite.browser.task-lifecycle","f14.postgres.browser.task-lifecycle","f14.sqlite.browser.uncertain-refresh","f14.postgres.browser.uncertain-refresh"} and c["adapterVersion"] in ("2","3","4"):
        require(related_names==({"browser-static","native-expiry-fixture-runtime"} if private_trust(trust) else {"browser-static"}),"selected browser static artifact reference mismatch")
        verify_browser_release_marker(marker,c["backend"],products["browser-static"][1],c["scenario"])
    if c["client"]=="cli" and c["adapterVersion"] in ("2","3"):verify_cli_release_marker(c["traceToolchain"])
    trace=m.file(c["trace"],c["traceSha256"])
    return trace,trace_headers(trace,c,trust,contracts)

REPLAY_FIELDS={"id","captureJob","captureManifestSha256","traceRunId","traceSha256","artifactSha256",
               "adapter","adapterVersion","handler","handlerSha256","modelFiles","oracleArtifact","oracleSha256",
               "witness","witnessSha256","assumptions","assumptionsSha256","bounds","verdict","reason","command","relatedArtifacts"}
def run_registered(checkout,handler,args):
    source=under(checkout,handler)
    # Only the reviewed policy source path, not manifest commands; no tokens in subprocess env.
    env={k:os.environ[k] for k in ("PATH","LANG","LC_ALL","HOME") if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"]="1"
    try:
        p=subprocess.run([sys.executable,str(source),*map(str,args)],cwd=checkout,env=env,
                         capture_output=True,timeout=120,check=False)
    except subprocess.TimeoutExpired: raise GateError("registered replay timed out") from None
    require(p.returncode==0 and len(p.stdout)<=MAX_MANIFEST,"registered replay failed")
    return obj(strict_json(p.stdout),"registered replay")

def check_replay(checkout,m,r,cm,c,trace,req,products):
    fields(r,REPLAY_FIELDS,"replay")
    for k in ("traceRunId","traceSha256","artifactSha256","adapter","adapterVersion","relatedArtifacts"):
        require(r[k]==c[k],"replay provenance mismatch")
    require(r["captureJob"]==cm.slot and r["captureManifestSha256"]==cm.trusted["manifestSha256"],
            "replay capture provenance mismatch")
    h=req["handler"]
    require(type(h) is dict,"unsupported live raw-to-witness mapping; no reviewed handler registered")
    fields(h,{"path","modelFiles","oracleArtifact"},"reviewed handler")
    require(r["handler"]==h["path"] and r["oracleArtifact"]==h["oracleArtifact"],"unexpected checker/normalizer")
    check_sha(under(checkout,h["path"]),r["handlerSha256"])
    models={p:digest(under(checkout,p)) for p in h["modelFiles"]}
    require(models and r["modelFiles"]==models,"model digest mismatch")
    oracle=check_ref(products,r["oracleArtifact"],r["oracleSha256"],"lean-oracle")
    witness=m.file(r["witness"],r["witnessSha256"]);m.file(r["assumptions"],r["assumptionsSha256"])
    require(r["verdict"]=="accepted" and isinstance(r["bounds"],dict) and r["bounds"] and text(r["command"]) and text(r["reason"]),
            "replay rejected/inconclusive/unsupported or missing bounds")
    out=run_registered(checkout,h["path"],["--trace",trace,"--witness",witness,"--oracle",oracle,"--case",r["id"]])
    require(out=={"id":r["id"],"traceSha256":c["traceSha256"],"witnessSha256":r["witnessSha256"],
                  "verdict":r["verdict"],"reason":r["reason"]},"registered raw-to-witness rerun differs")
    return {"verdict":"accepted","traceSha256":c["traceSha256"],"witnessSha256":r["witnessSha256"],
            "modelFiles":models,"bounds":r["bounds"],"assumptionsSha256":r["assumptionsSha256"],
            "checker":h["path"],"command":r["command"]}

def check_proof(checkout,m):
    fields(m.data,manifest_common(m)|{"audit","auditSha256","proofInventorySha256","auditCommand",
                          "historicalRegression","modelChallengeCount"},"proof manifest")
    d=m.data; inv=under(checkout,"verification/proof-inventory.tsv")
    check_sha(inv,d["proofInventorySha256"]); audit=m.file(d["audit"],d["auditSha256"])
    expected={}
    for line in inv.read_text().splitlines():
        if not line or line.startswith("#"):continue
        name,allowed=line.split("\t");require(name not in expected,"duplicate proof inventory name")
        expected[name]=set() if allowed=="-" else set(allowed.split(","))
    require(expected,"empty proof inventory")
    found={}
    for line in audit.read_text().splitlines():
        mt=re.fullmatch(r"'([^']+)' (?:does not depend on any axioms|depends on axioms: \[(.*)\])",line)
        require(mt is not None and mt[1] not in found,"invalid/duplicate proof audit line")
        found[mt[1]]=set() if mt[2] is None else set(mt[2].replace(" ","").split(","))
    require(found.keys()==expected.keys() and all(v<=expected[k] and v<={"propext","Quot.sound"} for k,v in found.items()),
            "proof inventory or axiom audit mismatch")
    require(d["historicalRegression"]=="pass" and is_nat(d["modelChallengeCount"]) and d["modelChallengeCount"]>0 and
            text(d["auditCommand"]),"mandatory model challenge/historical regression missing")
    return {"audited":len(found),"auditSha256":d["auditSha256"],"command":d["auditCommand"],
            "modelChallengeCount":d["modelChallengeCount"]}

def check_qa(m,policy,products):
    fields(m.data,manifest_common(m)|{"cases"},"QA manifest")
    cases=by_id(m);require(set(policy["requiredQa"])<=cases.keys(),"mandatory product QA missing")
    for ident,kinds in policy["requiredQa"].items():
        r=cases[ident]
        fields(r,{"id","status","passed","failed","skipped","artifactRefs","command","log","logSha256"},"QA case")
        require(r["status"]=="pass" and all(is_nat(r[k]) for k in ("passed","failed","skipped")) and
                r["passed"]>0 and r["failed"]==r["skipped"]==0 and text(r["command"]),"required QA failed/skipped")
        refs=arr(r["artifactRefs"],"QA refs");found=set()
        for ref in refs:
            fields(ref,{"artifact","sha256"},"QA ref");check_ref(products,ref["artifact"],ref["sha256"])
            found.add(products[ref["artifact"]][0]["kind"])
        require(set(kinds)<=found,"required QA release artifact kinds missing")
        m.file(r["log"],r["logSha256"])
    return {"requiredCases":len(policy["requiredQa"])}

def check_challenge(checkout,m,policy,products,build):
    fields(m.data,manifest_common(m)|{"cases"},"challenge manifest")
    cases=by_id(m);out={}
    for ident,req in policy["requiredChallenges"].items():
        r=cases.get(ident);require(r is not None,"mandatory independent challenge missing")
        fields(r,{"id","kind","expectedReason","observedReason","verdict","artifact","artifactSha256",
                  "input","inputSha256","handler","handlerSha256","command"},"challenge case")
        require(r["kind"]==req["kind"] and r["expectedReason"]==r["observedReason"]==req["reason"] and
                r["verdict"]=="rejected","challenge did not fail for intended reason")
        artifact=check_ref(products,r["artifact"],r["artifactSha256"],
                           "native-mutant" if req["kind"]=="implementation-mutant" else "lean-oracle")
        data=m.file(r["input"],r["inputSha256"]);handler=req["handler"]
        require(isinstance(handler,str) and handler==r["handler"],"unsupported independent challenge handler")
        require(text(req.get("artifact")) and req["artifact"]==r["artifact"],"unexpected independent challenge artifact")
        check_sha(under(checkout,handler),r["handlerSha256"])
        args=["--input",data,"--artifact",artifact,"--case",ident]
        if req["kind"]=="implementation-mutant":
            binding=req.get("nativeFixture")
            fields(binding,{"baseline","runtime","release","mutationId"},"independent fixture binding")
            row=products[r["artifact"]][0]
            require(binding=={"baseline":row["baselineProduct"],"runtime":row["runtimeProduct"],
                             "release":row["releaseProduct"],"mutationId":row["mutationId"]},
                    "unexpected native fixture binding")
            baseline=products[binding["baseline"]][1]
            runtime=products[binding["runtime"]]
            source_patch=build.file(row["sourcePatch"],row["sourcePatchSha256"])
            args+=["--baseline-artifact",baseline,"--runtime-artifact",runtime[1],
                   "--source-patch",source_patch,"--runtime-version",runtime[0]["libpqVersion"]]
        result=run_registered(checkout,handler,args)
        require(result=={"id":ident,"verdict":"rejected","reason":req["reason"],"inputSha256":r["inputSha256"]},
                "independent challenge rerun differs")
        out[ident]={"verdict":"rejected","reason":req["reason"]}
    return out

def historical(checkout):
    p=checkout/"verification/evidence/f0/combined-manifest.json"
    n=read_json(p).get("namedAxiomReports") if p.is_file() else None
    return {"evidenceClass":"historical-or-model","acceptedForRelease":False,
            "namedAxiomReportsAtRecordedRevision":n,"reason":"not same-run release capture"}

def evaluate(checkout,root,trust,policy,verify):
    contracts,pins,tools=pins_for(checkout)
    manifests,errors=load_trusted(root,trust,policy["jobs"],verify)
    report={"schemaVersion":1,"candidate":trust["candidate"],"runId":trust["runId"],"runAttempt":trust["runAttempt"],
            "contracts":contracts,"pins":pins,"toolchain":tools,"historical":historical(checkout),
            "producerArtifacts":{},"properties":{},"blockers":errors}
    if private_trust(trust):
        report["schemaVersion"]=2
        report.update({k:trust[k] for k in PRIVATE_FIELDS})
    valid={}
    for slot,m in manifests.items():
        try:
            check_common(m,trust,contracts,pins,tools);valid[slot]=m
            report["producerArtifacts"][slot]={k:m.trusted[k] for k in ("artifactId","archiveSha256","manifestSha256","jobName")}
        except ERR as e: errors.append({"slot":slot,"status":"blocked","reason":str(e)})
    def attempt(label,fn):
        try:return fn()
        except ERR as e:errors.append({"slot":label,"status":"blocked","reason":str(e)});return None
    products=attempt("build",lambda:product_index(valid["build"],policy)) or {}
    report["buildProducts"]={k:{field:v[0][field] for field in ("sha256","kind","imageDigest") if field in v[0]} for k,v in products.items()}
    report["proof"]=attempt("proof",lambda:check_proof(checkout,valid["proof"]))
    report["productQA"]=attempt("product",lambda:check_qa(valid["product"],policy,products))
    report["independentChallenge"]=attempt("challenge",lambda:check_challenge(checkout,valid["challenge"],policy,products,valid["build"]))
    def read_cases(slot):
        fields(valid[slot].data,manifest_common(valid[slot])|{"cases"},f"{slot} manifest")
        return by_id(valid[slot])
    caprows={k:attempt(k,lambda k=k:read_cases(k)) or {} for k in ("f12","f13","f14") if k in valid}
    replayrows=attempt("replay",lambda:read_cases("replay")) or {} if "replay" in valid else {}
    report["additionalCaptures"]=[{"slot":slot,"id":ident,"acceptedForRelease":False}
        for slot,rows in caprows.items() for ident in rows if ident not in policy["requiredCaptures"]]
    used_runs=set()
    for ident,req in policy["requiredCaptures"].items():
        try:
            slot=req["captureJob"];c=caprows.get(slot,{}).get(ident)
            require(c is not None,"required fresh release capture missing")
            trace,counts=check_capture(valid[slot],c,req,trust,contracts,products)
            require(c["traceRunId"] not in used_runs,"duplicate independent capture run ID")
            used_runs.add(c["traceRunId"])
            r=replayrows.get(ident);require(r is not None,"fresh replay verdict/witness missing")
            out=check_replay(checkout,valid["replay"],r,valid[slot],c,trace,req,products)
            report["properties"][ident]={"status":"pass","rawCounts":counts,**out}
        except ERR as e:
            report["properties"][ident]={"status":"blocked","reason":str(e)}
            errors.append({"case":ident,"status":"blocked","reason":str(e)})
    report["verificationVerdict"]="blocked" if errors else "pass"
    report["counts"]={"requiredProperties":len(policy["requiredCaptures"]),
                      "passedProperties":sum(p["status"]=="pass" for p in report["properties"].values()),
                      "blockers":len(errors)}
    return report

def cli():
    p=argparse.ArgumentParser()
    for flag in ("checkout","artifacts","trusted-input","out"):p.add_argument("--"+flag,type=pathlib.Path,required=True)
    a=p.parse_args()
    require(all(not x.resolve().is_relative_to(a.checkout.resolve()) for x in (a.artifacts,a.trusted_input,a.out)),
            "evidence must be outside clean checkout")
    try:
        trust=read_json(a.trusted_input);check_trust(trust)
        candidate=trust["candidate"];check_context_checkout(a.checkout,trust)
        policy=read_json(a.checkout/"verification/fresh/policy.json")
        verifier=PrivateGitHubRun(trust) if private_trust(trust) else GitHubRun(trust["repository"],trust["runId"],trust["runAttempt"],candidate)
        report=evaluate(a.checkout,a.artifacts,trust,policy,verifier.verify)
        try:
            if private_trust(trust):verifier.verify_private_repo()
            check_context_checkout(a.checkout,trust,final=True)
        except (GateError,subprocess.SubprocessError,OSError) as exc:
            report["blockers"].append({"slot":"candidate","status":"blocked","reason":str(exc)})
            report["verificationVerdict"]="blocked";report["counts"]["blockers"]=len(report["blockers"])
    except ERR+(subprocess.SubprocessError,) as exc:
        report={"schemaVersion":1,"verificationVerdict":"blocked","blockers":[{"slot":"CI trust","reason":str(exc)}],
                "historical":{"acceptedForRelease":False},"candidate":os.environ.get("PLASMA_SOURCE_SHA",os.environ.get("GITHUB_SHA"))}
        if os.environ.get("GITHUB_REPOSITORY")==PRIVATE_REPOSITORY:
            report.update(schemaVersion=2,runnerRepository=PRIVATE_REPOSITORY,runnerSha=os.environ.get("GITHUB_SHA"))
    report["signoff"]="F0 verification verdict only; implementation coordinator must independently join and verify same candidate"
    a.out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print("Fresh candidate verification:",report["verificationVerdict"],report.get("counts"))
    return 0 if report["verificationVerdict"]=="pass" else 1

if __name__=="__main__":
    try:sys.exit(cli())
    except ERR+(subprocess.SubprocessError,) as e:
        print("Fresh gate blocked:",str(e),file=sys.stderr);sys.exit(2)
