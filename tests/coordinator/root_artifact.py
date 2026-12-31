#!/usr/bin/env python3
"""Same-run immutable native-root bundle for CI fan-out, not a release attestation.
Only the root build job packs; consumers use the immutable artifact ID and
inner tar digest from the workflow's direct needs outputs. Never trust an
archive's self-reported candidate/digests without checking against those.
"""
import argparse,ctypes,hashlib,io,json,os,pathlib,platform,re,subprocess,tarfile

FILES={"plasma":128*1024*1024,"libpq.so.5":16*1024*1024,"manifest.json":65536}
def sha(data):return hashlib.sha256(data).hexdigest()
def require(value,reason):
    if not value:raise ValueError(reason)
def strict(data):
    def pairs(xs):
        out={}
        for k,v in xs:
            require(k not in out,"duplicate manifest key");out[k]=v
        return out
    return json.loads(data,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite")))
def content(p,limit):
    require(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<=limit,"invalid input file")
    return p.read_bytes()
def provenance(checkout,candidate,run_id,attempt):
    require(re.fullmatch(r"[a-f0-9]{40}",candidate) and
        subprocess.check_output(["git","-C",str(checkout),"rev-parse","HEAD"],text=True).strip()==candidate,"checkout revision mismatch")
    require(run_id>0 and attempt>0,"invalid workflow run")
    require(subprocess.run(["git","-C",str(checkout),"diff","--quiet","HEAD","--"],check=False).returncode==0,"dirty tracked checkout")
    return {"schemaVersion":1,"candidate":candidate,"runId":run_id,"runAttempt":attempt,
            "bloodLockSha256":sha(content(checkout/"toolchain/blood.lock",65536)),
            "platform":platform.system()+"-"+platform.machine()}
def pack(binary,libpq,out,ctx,libpq_version):
    b=content(binary,FILES["plasma"]);lib=content(libpq,FILES["libpq.so.5"])
    require(type(libpq_version) is int and libpq_version>=170000,"maintained libpq required")
    meta=dict(ctx,binarySha256=sha(b),libpqSha256=sha(lib),libpqVersion=libpq_version)
    require(not out.exists() and not out.is_symlink(),"bundle already exists")
    with tarfile.open(out,"x") as tar:
        for name,value,mode in [("plasma",b,0o755),("libpq.so.5",lib,0o644),("manifest.json",(json.dumps(meta,sort_keys=True)+"\n").encode(),0o644)]:
            info=tarfile.TarInfo(name);info.size=len(value);info.mode=mode;tar.addfile(info,io.BytesIO(value))
    return sha(out.read_bytes())
def restore(bundle,bundle_sha,out,ctx):
    require(re.fullmatch(r"[a-f0-9]{64}",bundle_sha),"invalid trusted bundle SHA")
    raw=content(bundle,sum(FILES.values())+1024*1024)
    require(sha(raw)==bundle_sha,"trusted build bundle digest mismatch")
    data={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as tar:
        for m in tar:
            require(m.name in FILES and m.name not in data and m.isfile() and 0<m.size<=FILES[m.name],"invalid/duplicate archive member")
            with tar.extractfile(m) as f:data[m.name]=f.read()
    require(set(data)==set(FILES),"incomplete root bundle")
    observed=strict(data["manifest.json"])
    require(type(observed) is dict and type(observed.get("libpqVersion")) is int and observed["libpqVersion"]>=170000,"invalid libpq version provenance")
    expected=dict(ctx,binarySha256=sha(data["plasma"]),libpqSha256=sha(data["libpq.so.5"]),libpqVersion=observed["libpqVersion"])
    require(type(observed) is dict and all(type(observed.get(k)) is int for k in ("schemaVersion","runId","runAttempt")) and observed==expected,"bundle candidate/run/toolchain/member provenance mismatch")
    require(not out.exists() and not out.is_symlink(),"restore destination exists")
    out.mkdir(mode=0o700,parents=False)
    for name,value in data.items():
        p=out/name
        with p.open("xb") as f:f.write(value)
        p.chmod(0o700 if name=="plasma" else 0o600)
    return expected
def actual_libpq_version(path):
    lib=ctypes.CDLL(str(path.resolve()));lib.PQlibVersion.restype=ctypes.c_int
    return lib.PQlibVersion()
def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="action",required=True)
    for name in ("pack","restore"):
        q=sub.add_parser(name);q.add_argument("--checkout",type=pathlib.Path,required=True);q.add_argument("--candidate",required=True)
        q.add_argument("--run-id",required=True,type=int);q.add_argument("--attempt",required=True,type=int);q.add_argument("--out",required=True,type=pathlib.Path)
        if name=="pack":q.add_argument("--binary",required=True,type=pathlib.Path);q.add_argument("--libpq",required=True,type=pathlib.Path)
        else:q.add_argument("--bundle",required=True,type=pathlib.Path);q.add_argument("--sha256",required=True)
    a=p.parse_args();ctx=provenance(a.checkout,a.candidate,a.run_id,a.attempt)
    if a.action=="pack":print(pack(a.binary,a.libpq,a.out,ctx,actual_libpq_version(a.libpq)))
    else:
        meta=restore(a.bundle,a.sha256,a.out,ctx)
        require(actual_libpq_version(a.out/"libpq.so.5")==meta["libpqVersion"],"restored libpq runtime version mismatch")
        print(json.dumps(meta,sort_keys=True))
if __name__=="__main__":main()
