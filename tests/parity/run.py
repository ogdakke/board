#!/usr/bin/env python3
"""Vercel Board's own conformance kit (tests/parity/package.json pins it) against
the actual Plasma server, signed in with a personal access token.

expected.json names every check that does not pass yet, and why. A check that
starts failing fails this run, and so does one that starts passing until it is
taken off the list. Disposable loopback fixtures only.
"""
import argparse,json,os,pathlib,secrets,subprocess,sys,tempfile
from types import SimpleNamespace
repo=pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0,str(repo/'tests/coordinator'))
import providers as fixtures
bench=fixtures.bench
CLI=pathlib.Path(__file__).parent/'node_modules/@vercel/board/dist/cli.mjs'

def token_checks(browser,base):
    """What the kit cannot see: how a personal access token is made, limited and revoked."""
    ws=base.rsplit('/',1)[1]
    def bearer(route,token,method='GET',body=None,**headers):
        head={'Authorization':'Bearer '+token,**headers}
        if body is not None:head['Content-Type']='application/json'
        status,raw,_=bench.request(browser.port,route,method,json.dumps(body).encode() if body is not None else None,head,30)
        return status,(json.loads(raw) if raw else None)
    def issue(name,access='full',days=1,want=201):
        status,raw,_=browser.call('/api/tokens/issue','POST',{'workspaceId':ws,'name':name,'access':access,'days':days})
        assert status==want,(name,status,raw)
        return json.loads(raw)
    issue('forever',days=366,want=400);issue('',want=400);issue('odd',access='admin',want=400)
    csrf,browser.csrf=browser.csrf,'A'*43
    issue('no csrf proof',want=403);browser.csrf=csrf
    made=issue('kit');token=made['token'];assert token.startswith('pbt_')
    reader=issue('reader','read')
    listed=json.loads(browser.call('/api/tokens/'+ws)[1])['tokens']
    assert {(t['name'],t['access']) for t in listed}=={('kit','full'),('reader','read')} and token not in json.dumps(listed)
    status,me=bearer(base+'/me',token);assert status==200 and me['can']['*']==['read','post','react','label','manage'],me
    status,me=bearer(base+'/me',reader['token']);assert status==200 and me['can']['*']==['read'],me
    status,_=bearer(base+'/channels',reader['token'],'POST',{'path':'nope'});assert status==403,status
    for label,want,call in [
        ('wrong secret',401,lambda:bearer(base+'/me','pbt_'+'A'*43)),
        ('no prefix',401,lambda:bearer(base+'/me',token[4:])),
        ('another workspace',401,lambda:bearer('/workspaces/'+'z'*43+'/me',token)),
        ('beside a cookie',403,lambda:bearer(base+'/me',token,Cookie=browser.headers()['Cookie'])),
        ('from another origin',403,lambda:bearer(base+'/me',token,Origin='https://evil.example')),
        ('to make a token',401,lambda:bearer('/api/tokens/issue',token,'POST',{'workspaceId':ws,'name':'x','access':'full','days':1},Origin=browser.origin,**{'X-Board-CSRF':browser.csrf})),
        ('to list tokens',401,lambda:bearer('/api/tokens/'+ws,token)),
    ]:
        status,_=call();assert status==want,(label,status)
    # A browser session is not a bearer, whatever prefix it is given.
    session=next(v for k,v in browser.cookies.items() if k.endswith('session'))
    assert bearer(base+'/me','pbt_'+session)[0]==401
    status,_,_=browser.call('/api/tokens/revoke','POST',{'workspaceId':ws,'credentialId':reader['credentialId']});assert status==204,status
    assert bearer(base+'/me',reader['token'])[0]==401
    status,_,_=browser.call('/api/tokens/revoke','POST',{'workspaceId':ws,'credentialId':reader['credentialId']});assert status==404,status
    return token

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--binary',required=True,type=pathlib.Path);p.add_argument('--revision',required=True)
    p.add_argument('--venv',required=True,type=pathlib.Path);p.add_argument('--scratch',required=True,type=pathlib.Path)
    p.add_argument('--node',default='node');p.add_argument('--pg-native',type=pathlib.Path);p.add_argument('--weed',type=pathlib.Path)
    p.add_argument('--report',type=pathlib.Path);p.add_argument('--expected',type=pathlib.Path,default=pathlib.Path(__file__).with_name('expected.json'))
    a=p.parse_args();os.umask(0o077);binary=a.binary.resolve();scratch=a.scratch.resolve()
    with tempfile.TemporaryDirectory(dir=scratch,prefix='parity-pack-') as pack,tempfile.TemporaryDirectory(dir=scratch,prefix='parity-') as data,\
         fixtures.database(a.pg_native and a.pg_native.resolve(),bool(a.pg_native)) as db,fixtures.storage(a.weed and a.weed.resolve(),bool(a.weed)) as blob:
        packs=pathlib.Path(pack);root=pathlib.Path(data);venv=a.venv.resolve()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=venv,revision=a.revision),packs)
        if a.weed:
            import shutil
            (packs/'s3').mkdir();shutil.copytree(venv,packs/'s3/venv',ignore=lambda path,names:['lib64'] if pathlib.Path(path)==venv and 'lib64' in names else [])
            shutil.copyfile(repo/'src/storage/s3/helper.py',packs/'s3/helper.py')
        port=bench.free_port();browser=bench.Browser(port)
        env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
             'BOARD_DATA_DIR':str(root/'data'),'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,'BOARD_MODE':'single',
             'BOARD_AUTH_PROVIDER_ROOT':str(packs),'BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
             'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
             'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'16',**db,**blob}
        bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
        with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
            base,_=browser.login(proof,60);token=token_checks(browser,base)
            kit=subprocess.run([a.node,CLI,'conformance','--url',browser.origin+base,'--json'],capture_output=True,text=True,timeout=180,cwd=root,
                env={'PATH':env['PATH'],'HOME':str(root),'BOARD_TOKEN':token})
        assert proc.returncode==0,'server did not stop cleanly'
    if not kit.stdout.strip().startswith('{'):sys.exit('the kit did not run: '+kit.stderr[-2000:])
    report=json.loads(kit.stdout)
    if 'checks' not in report:sys.exit('the kit did not run: '+kit.stdout[:2000])
    if a.report:a.report.write_text(json.dumps(report,indent=1)+'\n')
    got={f"[{c['group']}] {c['name']}":c for c in report['checks']};expected=json.loads(a.expected.read_text())
    count={s:sum(c['status']==s for c in got.values()) for s in ('passed','failed','skipped')}
    print(f"personal access tokens PASS; {'postgres' if a.pg_native else 'sqlite'}: {count['passed']} of {len(got)} checks pass, {count['failed']} fail, {count['skipped']} skipped")
    wrong=[]
    for name,c in got.items():
        want=expected.get(name,{}).get('status','passed')
        if c['status']!=want:wrong.append(f"{name}\n    expected {want}, {c['status']}: {(c.get('detail') or '')[:400]}")
    wrong+=[f'{name}: not a check of this kit' for name in expected if name not in got]
    if wrong:sys.exit('\n'.join(wrong))

if __name__=='__main__':main()
