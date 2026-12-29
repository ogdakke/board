"""Shared F14 build provenance for public v1 and approved synthetic private v2.

The private runner SHA P is never a source candidate SHA S. Only direct
workflow needs metadata and authenticated provider lookup authorize consuming
the same-run build. Environment secrets are removed before any capture child.
"""
from __future__ import annotations
from dataclasses import dataclass
import ctypes,os,shutil,subprocess,tempfile
from pathlib import Path
import sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'verification/fresh'))
import gate as g
import private_context as pc

def common_public(repo,candidate,env):
    g.require(env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REPOSITORY')=='ogdakke/plasma' and
              env.get('GITHUB_SHA')==candidate and env.get('GITHUB_REF')=='refs/heads/main',
              'public capture source/run context mismatch')
    import re
    for k in ('GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT'):
        g.require(re.fullmatch('[1-9][0-9]{0,18}',env.get(k,'')) is not None,'invalid public run identity')
    g.check_checkout(repo,candidate)
    contracts,pins,toolchain=g.pins_for(repo)
    return {'schemaVersion':1,'productSha':candidate,'verificationSha':candidate,'checkoutSha':candidate,
            'runId':int(env['GITHUB_RUN_ID']),'runAttempt':int(env['GITHUB_RUN_ATTEMPT']),'repository':'ogdakke/plasma',
            'contracts':contracts,'pins':pins,'toolchain':toolchain,'status':'pass'}

def trust_metadata(path,repo,ctx):
    g.require(path is not None and not path.is_symlink() and path.is_file() and
              not path.resolve().is_relative_to(repo),'trusted direct build metadata must be external')
    t=g.read_json(path);g.fields(t,{'jobName','artifactId','name','archiveSha256','manifestSha256'},'direct build needs')
    expected=g.expected_artifact_name({'schemaVersion':ctx['schemaVersion'],'candidate':ctx['productSha'],
                                       'runId':ctx['runId'],'runAttempt':ctx['runAttempt']},'build')
    g.require(t['jobName']=='fresh-build' and g.is_nat(t['artifactId']) and t['artifactId']>0 and
              t['name']==expected and g.is_sha(t['archiveSha256']) and g.is_sha(t['manifestSha256']),
              'invalid/mismatched direct build outputs')
    return t

def scrub_environment():
    # Keep only path/runtime configuration needed by pinned disposable fixtures.
    # No CI token, cloud credential, OAuth/user credential or subprocess ambient
    # Python/Node hook inherited. Private verifier retains its token internally.
    base=pc.safe_env()
    for k in ('LD_LIBRARY_PATH','F14_PLAYWRIGHT_ROOT','PLAYWRIGHT_BROWSERS_PATH'):
        if k not in os.environ:continue
        value=os.environ[k]
        g.require(value and (k=='PLAYWRIGHT_BROWSERS_PATH' and value=='0' or
                  all(Path(v).is_absolute() for v in (value.split(':') if k=='LD_LIBRARY_PATH' else [value]))),
                  'invalid capture runtime path')
        base[k]=value
    os.environ.clear();os.environ.update(base)

@dataclass
class Release:
    ctx:dict
    manifest:g.Manifest
    verifier:object|None
    runtime:tuple|None=None
    runtime_dir:object|None=None
    def product(self,ident,kind):
        row=self.manifest.data['products'].get(ident)
        g.fields(row,{'kind','path','sha256'},'selected native/browser product')
        g.require(row['kind']==kind,'wrong selected product kind')
        path=self.manifest.file(row['path'],row['sha256'])
        # upload-artifact does not preserve POSIX executable mode. Restore it
        # only for the already byte-verified native release outside checkout.
        if kind=='native-release':path.chmod(0o700)
        return row,path
    def bind_native_runtime(self,binary,scratch):
        # The verified release artifact's native dependency must be the same
        # maintained libpq shipped by its build, not a random runner library.
        ident='native-expiry-fixture-runtime'
        row=self.manifest.data['products'].get(ident)
        if row is None and self.ctx['schemaVersion']==1:return []
        g.fields(row,{'kind','path','sha256','libpqVersion'},'selected native runtime')
        g.require(row['kind']=='native-fixture-runtime' and g.is_nat(row['libpqVersion']) and
                  row['libpqVersion']>=170000,'invalid selected maintained libpq')
        source=self.manifest.file(row['path'],row['sha256'])
        g.require(scratch.is_dir() and not scratch.is_symlink() and
                  not scratch.resolve().is_relative_to(ROOT),'private runtime scratch required')
        self.runtime_dir=tempfile.TemporaryDirectory(prefix='f14-runtime-',dir=scratch)
        library=Path(self.runtime_dir.name)/'libpq.so.5'
        shutil.copyfile(source,library);library.chmod(0o600);g.check_sha(library,row['sha256'])
        version=ctypes.CDLL(str(library)).PQlibVersion()
        g.require(version==row['libpqVersion'],'verified native runtime version mismatch')
        os.environ['LD_LIBRARY_PATH']=str(library.parent)
        link=subprocess.run(['ldd',str(binary)],capture_output=True,text=True,timeout=10)
        rows=[l.strip().split() for l in link.stdout.splitlines() if l.strip().startswith('libpq.so.5 =>')]
        g.require(link.returncode==0 and 'not found' not in link.stdout and len(rows)==1 and
                  len(rows[0])>=3 and Path(rows[0][2]).resolve()==library.resolve(),
                  'verified native runtime loader mismatch')
        self.runtime=(library,row['sha256'],version)
        # v1 legacy browser checker requires only browser-static relation.
        return [{'artifact':ident,'sha256':row['sha256']}] if self.ctx['schemaVersion']==2 else []
    def runtime_marker(self):
        if self.ctx['schemaVersion']==1:return ""
        g.require(self.runtime is not None,'private capture missing verified native runtime')
        return f"; verified native libpq SHA256={self.runtime[1]}; libpqVersion={self.runtime[2]}"
    def finish(self,cases):
        # Actual visibility preflight is renewed immediately before the private
        # producer manifest. Workflow also repeats this immediately before upload.
        if self.runtime is not None:g.check_sha(self.runtime[0],self.runtime[1])
        if self.ctx['schemaVersion']==2:
            g.require(self.runtime is not None,'private capture missing verified native runtime')
            self.verifier.verify_private_repo()
        return {**self.ctx,'kind':'f14','jobName':'fresh-f14','cases':cases}

def load(repo,candidate,build_dir,trust_file=None):
    repo=repo.resolve(strict=True)
    g.require(repo==ROOT and g.is_sha(candidate,40),'F14 release source must be exact capture checkout')
    g.require(build_dir.is_dir() and not build_dir.is_symlink() and
              not build_dir.resolve().is_relative_to(repo),'build artifact must be external')
    build=build_dir.resolve()
    private=os.environ.get('GITHUB_REPOSITORY')==g.PRIVATE_REPOSITORY
    verifier=None
    if private:
        _,ctx,verifier=pc.context(repo,candidate)
        t=trust_metadata(trust_file,repo,ctx);verifier.verify(t)
    else:
        ctx=common_public(repo,candidate,os.environ)
        t={'jobName':'fresh-build'}
        if trust_file is not None:
            t=trust_metadata(trust_file,repo,ctx)
            verifier=g.GitHubRun(ctx['repository'],ctx['runId'],ctx['runAttempt'],candidate);verifier.verify(t)
    p=g.under(build,'manifest.json')
    if 'manifestSha256' in t:g.check_sha(p,t['manifestSha256'])
    m=g.Manifest('build',build,t,g.read_json(p))
    g.fields(m.data,set(ctx)|{'kind','jobName','products'},'capture build manifest')
    # No coercion or ignored context. Source and runner roles are bound separately.
    g.require(type(m.data['schemaVersion']) is int and m.data['schemaVersion']==ctx['schemaVersion'],
              'capture build context version mismatch')
    g.require(g.is_nat(m.data['runId']) and g.is_nat(m.data['runAttempt']) and
              all(m.data[k]==v for k,v in ctx.items()) and m.data['kind']=='build' and
              m.data['jobName']=='fresh-build','capture build candidate/run/source context mismatch')
    if private:
        g.require(g.is_nat(m.data['runnerRepositoryId']),'invalid private runner repository ID')
        verifier.verify_private_repo()
    g.obj(m.data['products'],'build products')
    # Child processes in private runner (and public release mode) inherit only
    # the explicit allowlist. Capture never reads user-linked accounts/data.
    scrub_environment()
    return Release(ctx,m,verifier)
