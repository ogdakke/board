#!/usr/bin/env python3
"""Actual disposable native root TCP admission checks; no production credential.
Run against exact candidate binary after native build, with pinned signed A2
fixture venv as in mcp_oauth_root.py. Evidence contains status counts only.
"""
import argparse, concurrent.futures, hashlib, json, os, pathlib, secrets, shutil, subprocess, sys, tempfile, time
from types import SimpleNamespace
P=pathlib.Path

def require(ok,label):
    if not ok: raise RuntimeError(label)

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--repo',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--binary',type=P,required=True);p.add_argument('--sha256',required=True);p.add_argument('--venv',type=P,required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);a=p.parse_args()
    for key in ('repo','binary','venv','scratch','out'):setattr(a,key,getattr(a,key).resolve())
    os.umask(0o077)
    require(subprocess.check_output(['git','-C',a.repo,'rev-parse','HEAD'],text=True).strip()==a.revision,'source revision mismatch')
    require(not subprocess.check_output(['git','-C',a.repo,'status','--porcelain'],text=True).strip(),'source tree not pristine')
    require(sha(a.binary)==a.sha256,'binary mismatch')
    sys.path.insert(0,str(a.repo/'tests/perf'));import bench
    # Keep this diagnostic about public auth admission (not the transport
    # connection ceiling). A 100 MiB request envelope reserves only five
    # connections under the 512 MiB aggregate budget; the six independent
    # TCP workers below would otherwise exercise transport resets instead of
    # the 429 category controls. Auth requests need only a small envelope.
    # This explicit fixture setting gives 16 connections / 8 operations;
    # the production 100 MiB default and its separate overload tests remain.
    request_bytes=32*1024*1024;burst_workers=6
    report={'candidate':a.revision,'binarySha256':a.sha256,'status':'inconclusive','fixtureRequestBytes':request_bytes,'burstWorkers':burst_workers,'observations':[]}
    def save():a.out.write_text(json.dumps(report,indent=2)+'\n')
    def check(name,condition,**details):
        report['observations'].append({'name':name,'passed':bool(condition),**details});save();require(condition,name)
    try:
        with tempfile.TemporaryDirectory(dir=a.scratch,prefix='public-admission-') as tmp:
            root=P(tmp);providers=root/'providers';providers.mkdir();binary=root/'plasma';shutil.copyfile(a.binary,binary);binary.chmod(0o700)
            bench.create_fixture_provider(SimpleNamespace(fixture_repo=a.repo,fixture_venv=a.venv,revision=a.revision),providers)
            mcp=providers/'mcp';mcp.mkdir();shutil.copytree(a.venv,mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.venv and 'lib64' in names else [])
            for name in ('helper.py','authorization.py'):shutil.copyfile(a.repo/'src/auth/mcp'/name,mcp/name)
            port=bench.free_port();origin=f'http://127.0.0.1:{port}'
            env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'BOARD_DATA_DIR':str(root/'data'),'BOARD_STORAGE_DRIVER':'local','BOARD_MODE':'single','BOARD_DB_DRIVER':'sqlite','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(providers),'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BOARD_MAX_REQUEST_BYTES':str(request_bytes),'BLOOD_WORKERS':'8'}
            bench.operator(binary,'migrate',root,env,60);bench.operator(binary,'bootstrap-owner',root,env,60)
            def call(path,method='POST',body=b'bad',i=0,headers=None):
                hdr={'Content-Type':'text/plain','X-Forwarded-For':f'198.51.100.{1+i%254}','CF-Connecting-IP':f'203.0.113.{1+i%254}'};hdr.update(headers or {})
                status,raw,hs=bench.request(port,path,method,body,hdr,30)
                return status,{k.lower():v for k,v in hs},raw
            def valid429(row):
                status,h,raw=row
                return status==429 and 'no-store' in h.get('cache-control','') and h.get('retry-after')=='1' and b'rate_limited' in raw
            def flood(path,n=96):
                # No valid auth, all source header strings are synthetic and vary.
                with concurrent.futures.ThreadPoolExecutor(max_workers=burst_workers) as pool:return list(pool.map(lambda i:call(path,i=i),range(n)))
            def counts(rows):
                return {str(k):sum(x[0]==k for x in rows) for k in sorted({x[0] for x in rows})}
            with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
                baseline=call('/oauth/token');check('invalid token form denied natively',baseline[0] in (400,401,403,415),statusCode=baseline[0])
                token=flood('/oauth/token');check('token bucket throttles varied forged forwarding headers',any(valid429(x) for x in token),statuses=counts(token))
                independent=call('/oauth/revoke');check('revoke category remains independent from token flood',independent[0] not in (429,503),statusCode=independent[0])
                revoke=flood('/oauth/revoke',64);check('revoke category independently throttles',any(valid429(x) for x in revoke),statuses=counts(revoke))
                register=flood('/oauth/register',64);check('client registration independently throttles',any(valid429(x) for x in register) and not any(x[0]==201 for x in register),statuses=counts(register))
                sc,h,_=call('/mcp',headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2026-07-28','Mcp-Method':'server/discover'})
                check('MCP still native RFC9728 challenge after OAuth floods',sc==401 and f'resource_metadata="{origin}/.well-known/oauth-protected-resource/mcp"' in h.get('www-authenticate',''),statusCode=sc)
                start=flood('/auth/google/start',64);check('Google login start throttles even forged source headers',any(valid429(x) for x in start),statuses=counts(start))
                callback=call('/auth/google/callback','GET',None);check('callback has independent allowance',callback[0] not in (429,503),statusCode=callback[0])
                # A normal unmetered health/read route should stay available after all bursts.
                status,_,_=call('/api/session','GET',None);check('ordinary session route not consumed by auth bucket',status not in (429,503),statusCode=status)
                time.sleep(1.05);row=call('/oauth/token');check('token allowance refills after bounded delay',row[0] in (400,401,403,415),statusCode=row[0])
            check('actual listener graceful shutdown',proc.returncode==0,exit=proc.returncode)
        report['status']='pass';save();print('Native admission TCP diagnostic PASS',len(report['observations']),'checks')
    except Exception as e:
        report['status']='fail';report['failureType']=type(e).__name__;save();print('Native admission TCP diagnostic FAIL',type(e).__name__);return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
