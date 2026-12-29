#!/usr/bin/env python3
"""One exact static Plasma build and deterministic browser-static product pack.
This produces a browser-build-fragment, NOT a complete fresh-build manifest.
Coordinator must authenticate this independent same-run job/artifact via direct
needs outputs and GitHub metadata before merging the verified product row.
No database, session, trace or user content is ever included."""
from __future__ import annotations
import argparse,hashlib,os,pathlib,re,subprocess,sys,tarfile
import gate as g
import producer_common as common
P=pathlib.Path
PLAYWRIGHT='1.66.1';CHROMIUM='161.0.8219.4';REVISION='1260'
MAX_BYTES=128*1024*1024;MAX_FILES=100_000
CTX={'schemaVersion','productSha','verificationSha','checkoutSha','repository','contracts','pins','toolchain','status','runId','runAttempt'}
RUNTIME={'nodeVersion','npmVersion','playwrightVersion','chromiumVersion','chromiumRevision','webPackageSha256','webLockSha256','staticTreeSha256','fileCount','staticBytes'}

def context(checkout,candidate,diagnostic):
    root=checkout.resolve();g.require(root==P(__file__).resolve().parents[2],'browser producer source differs from checkout');g.check_checkout(root,candidate)
    contracts,pins,toolchain=g.pins_for(root)
    row={'schemaVersion':1,'productSha':candidate,'verificationSha':candidate,'checkoutSha':candidate,'repository':'ogdakke/plasma','contracts':contracts,'pins':pins,'toolchain':toolchain,'status':'pass'}
    if diagnostic:return root,{**row,'evidenceClass':'local-browser-diagnostic','runId':None,'runAttempt':None}
    if common.is_private_runner():return common.private_context(root,candidate)
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'ogdakke/plasma','GITHUB_SHA':candidate,'GITHUB_REF':'refs/heads/main'}.items():g.require(os.environ.get(key)==value,'not exact main CI context: '+key)
    for key,label in (('GITHUB_RUN_ID','runId'),('GITHUB_RUN_ATTEMPT','runAttempt')):
        raw=os.environ.get(key,'');g.require(re.fullmatch('[1-9][0-9]{0,18}',raw) is not None,'invalid CI run/attempt');row[label]=int(raw)
    return root,row

def clean_web_env():
    # No CI token, OAuth, deployment, npm auth or VITE_* secrets.
    return {**common.env(),'CI':'true','NPM_CONFIG_USERCONFIG':os.devnull,'NPM_CONFIG_REGISTRY':'https://registry.npmjs.org/','NPM_CONFIG_AUDIT':'false','NPM_CONFIG_FUND':'false'}

def checked(cmd,cwd,env,timeout):
    r=subprocess.run(cmd,cwd=cwd,env=env,timeout=timeout);g.require(r.returncode==0,'browser build/toolchain command failed: '+cmd[0])

def version(cmd,cwd,env):return subprocess.check_output(cmd,cwd=cwd,env=env,text=True,timeout=20).strip()

def static_files(root):
    g.require(root.is_dir() and not root.is_symlink(),'missing fresh static build directory');files=[];total=0
    for p in sorted(root.rglob('*')):
        g.require(not p.is_symlink() and (p.is_file() or p.is_dir()),'unsafe static output type')
        if p.is_file():
            size=p.stat().st_size;total+=size;rel=p.relative_to(root)
            g.require(len(files)<MAX_FILES and total<=MAX_BYTES and len(rel.as_posix())<=512 and '\\' not in rel.as_posix(),'static output bound/path')
            files.append((rel,p,size,g.digest(p)))
    names={r.as_posix() for r,_,_,_ in files};g.require({'index.html','landing.html','privacy.html','.vite/manifest.json'}<=names and any(x.startswith('assets/') and x.endswith('.js') for x in names),'static web build incomplete')
    return files,total

def pack(dist,archive):
    files,total=static_files(dist);g.require(not archive.exists() and not archive.is_symlink(),'browser static archive already exists')
    # Archive identity depends only on relative paths and actual file bytes.
    # Omit directory entries; static extractor creates parents. Deterministic
    # USTAR metadata avoids leaking filesystem owners, timestamps and modes.
    tree=hashlib.sha256()
    with tarfile.open(archive,'x',format=tarfile.USTAR_FORMAT) as tar:
        for rel,p,size,digest in files:
            info=tarfile.TarInfo(rel.as_posix());info.size=size;info.mtime=0;info.uid=0;info.gid=0;info.uname='';info.gname='';info.mode=0o644
            with p.open('rb') as f:tar.addfile(info,f)
            g.check_sha(p,digest);tree.update((rel.as_posix()+'\0'+digest+'\n').encode())
    tree=tree.hexdigest();g.require(g.browser_static_tree_sha(archive)==tree,'independent static archive/tree mismatch')
    g.require(static_files(dist)==(files,total),'static build changed during pack')
    return {'kind':'browser-static','path':archive.name,'sha256':g.digest(archive)},tree,len(files),total

PROBE=r'''const fs=require('node:fs');const path=require('node:path');const assert=require('node:assert/strict');
(async()=>{const {chromium}=require('@playwright/test');const playwrightVersion=require('@playwright/test/package.json').version;
const browsers=JSON.parse(fs.readFileSync(path.resolve('node_modules/playwright-core/browsers.json'),'utf8')).browsers;
const pin=browsers.find(x=>x.name==='chromium-headless-shell');assert(pin&&pin.revision==='1260'&&pin.browserVersion==='161.0.8219.4');
const custom=process.argv[1]||undefined;const b=await chromium.launch({executablePath:custom,args:['--no-sandbox','--disable-dev-shm-usage']});
try{const p=await b.newPage();await p.goto('data:text/html,<title>plasma-browser-probe</title>');assert.equal(await p.title(),'plasma-browser-probe');console.log(JSON.stringify({playwrightVersion,chromiumVersion:b.version(),chromiumRevision:pin.revision}));}finally{await b.close()}})().catch(()=>{console.error('Browser runtime probe failed');process.exitCode=1});'''

def verify_runtime(row,pins,release=True):
    g.fields(row,RUNTIME,'browser runtime receipt');g.require(all(isinstance(row[k],str) for k in RUNTIME-{'fileCount','staticBytes'}),'invalid browser runtime receipt field type');g.require(re.fullmatch(r'v24\.[0-9]+\.[0-9]+',row['nodeVersion']) is not None and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',row['npmVersion']) is not None,'unsupported Node/npm runtime')
    g.require(row['playwrightVersion']==PLAYWRIGHT and row['chromiumRevision']==REVISION and re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}',row['chromiumVersion']) is not None,'browser package/revision mismatch')
    g.require(not release or row['chromiumVersion']==CHROMIUM,'actual release Chromium mismatch')
    g.require(row['webPackageSha256']==pins['webPackage'] and row['webLockSha256']==pins['webLock'] and g.is_sha(row['staticTreeSha256']) and g.is_nat(row['fileCount']) and 0<row['fileCount']<=MAX_FILES and g.is_nat(row['staticBytes']) and 0<row['staticBytes']<=MAX_BYTES,'browser runtime/source receipt mismatch')

def verify_fragment(fragment,archive,expected_context):
    """Independent coordinator helper; caller must authenticate source job and
    downloaded artifact ID/digest against direct needs/provider metadata."""
    keys=CTX|g.PRIVATE_FIELDS if expected_context.get('schemaVersion')==2 else CTX
    row=g.read_json(fragment);g.fields(row,keys|{'kind','products','browserRuntime'},'browser products fragment')
    g.require(row['kind']=='browser-build-fragment' and all(row[k]==expected_context[k] for k in keys),'browser fragment exact same-run context mismatch')
    g.require(set(row['products'])=={'browser-static'},'browser product coverage mismatch');product=row['products']['browser-static'];g.fields(product,{'kind','path','sha256'},'browser static product')
    g.require(product['kind']=='browser-static' and product['path']==archive.name=='web.tar','browser static artifact name/kind mismatch');g.check_sha(archive,product['sha256']);receipt=row['browserRuntime'];verify_runtime(receipt,row['pins'],True)
    g.require(g.browser_static_tree_sha(archive)==receipt['staticTreeSha256'],'browser static receipt/archive tree mismatch')
    with tarfile.open(archive,'r:') as tar:
        members=tar.getmembers();names=[P(m.name) for m in members]
        g.require(len(members)==receipt['fileCount'] and sum(m.size for m in members)==receipt['staticBytes'] and names==sorted(names) and all(m.isfile() and m.uid==m.gid==m.mtime==0 and m.mode==0o644 and not m.uname and not m.gname for m in members),'browser archive deterministic member metadata/count mismatch')
    return product

def main():
    p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--diagnostic',action='store_true');p.add_argument('--diagnostic-chromium',type=P);a=p.parse_args()
    try:
        root,ctx=context(a.checkout,a.candidate,a.diagnostic);g.require(a.diagnostic or a.diagnostic_chromium is None,'custom browser forbidden in release')
        web=root/'web';dist=web/'dist';modules=web/'node_modules';g.require(not dist.exists() and not dist.is_symlink() and not modules.exists() and not modules.is_symlink(),'browser producer needs fresh dist and node_modules')
        out=common.outside(root,a.out);out.mkdir(parents=True,exist_ok=True,mode=0o700);g.require(out.is_dir() and not any(out.iterdir()),'browser output must be newly empty')
        env=clean_web_env();node=version(['node','--version'],web,env);npm=version(['npm','--version'],web,env);g.require(re.fullmatch(r'v24\.[0-9]+\.[0-9]+',node) is not None,'Node 24 required')
        checked(['npm','ci','--ignore-scripts','--no-audit','--no-fund'],web,env,600);checked(['npm','run','check'],web,env,300);checked(['npm','run','build'],web,env,600);g.check_checkout(root,a.candidate)
        if a.diagnostic_chromium is None:
            checked(['node','node_modules/playwright/cli.js','install','--with-deps','chromium'],web,env,1200)
        else:
            cp=a.diagnostic_chromium.resolve();g.require(cp.is_file() and os.access(cp,os.X_OK),'diagnostic browser missing')
        runtime=g.strict_json(subprocess.check_output(['node','-e',PROBE,*([str(cp)] if a.diagnostic_chromium else [])],cwd=web,env=env,timeout=60))
        g.fields(runtime,{'playwrightVersion','chromiumVersion','chromiumRevision'},'actual browser probe')
        archive=out/'web.tar';product,tree,count,size=pack(dist,archive);receipt={**runtime,'nodeVersion':node,'npmVersion':npm,'webPackageSha256':ctx['pins']['webPackage'],'webLockSha256':ctx['pins']['webLock'],'staticTreeSha256':tree,'fileCount':count,'staticBytes':size};verify_runtime(receipt,ctx['pins'],not a.diagnostic)
        fragment=out/('browser-products.diagnostic.json' if a.diagnostic else 'browser-products.json');g.check_checkout(root,a.candidate)
        if not a.diagnostic:common.trust_for_context(root,ctx)
        common.write_json(fragment,dict(ctx,kind='browser-build-fragment',products={'browser-static':product},browserRuntime=receipt))
        if not a.diagnostic:verify_fragment(fragment,archive,ctx)
        print(f'Packed exact browser static build: {count} files, {size} bytes, actual Chromium {receipt["chromiumVersion"]}; '+('local diagnostic only' if a.diagnostic else 'same-run fragment requires independent coordinator metadata verification'))
    except (g.GateError,ValueError,OSError,tarfile.TarError,subprocess.SubprocessError) as err:
        print('Browser artifact producer blocked: '+str(err),file=sys.stderr);return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
