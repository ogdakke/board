#!/usr/bin/env python3
"""Signed root native integration, actual official MCP SDK; disposable DB only.
No raw credential, provider, SQL row identifiers or diagnostics are published."""
from __future__ import annotations
import argparse,contextlib,json,os,pathlib,secrets,select,shutil,sqlite3,subprocess,sys,tempfile
from types import SimpleNamespace
P=pathlib.Path
REPO=P(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'tests/perf'))
sys.path.insert(0,str(REPO/'verification/Capture/Clients'))
import bench
from postgres_readback import fixture
SCOPES=['board:read','message:write']
def check(a,backend):
 database=fixture(REPO,a.pg_native) if backend=='postgres' else contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 os.umask(0o077)
 with database as (db_env,reader,_), tempfile.TemporaryDirectory(prefix='m3-',dir=a.scratch) as td,tempfile.TemporaryDirectory(prefix='m3-provider-',dir=a.scratch) as pd:
  root=P(td);provider=P(pd);bench.create_fixture_provider(SimpleNamespace(fixture_repo=REPO,fixture_venv=a.fixture_venv,revision=a.revision),provider)
  mcp=provider/'mcp';mcp.mkdir();shutil.copytree(a.fixture_venv,mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.fixture_venv and 'lib64' in names else [])
  for f in ('helper.py','authorization.py'):shutil.copyfile(REPO/'src/auth/mcp'/f,mcp/f)
  port=bench.free_port();browser=bench.Browser(port);origin=browser.origin
  env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'HOME':str(root),'BOARD_DATA_DIR':str(root/'data'),**db_env,'BOARD_MODE':'single','BOARD_STORAGE_DRIVER':'local','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
  binary=str(a.binary)
  bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
  provision=subprocess.run([binary,'mcp-client-provision'],cwd=root,env=env,input=json.dumps({'clientId':'m3-local-fixture','displayName':'M3 disposable local fixture','redirectUris':['http://127.0.0.1:38080/callback'],'scopes':SCOPES}).encode(),capture_output=True,timeout=60)
  assert provision.returncode==0,'native actor provision failed';agent=json.loads(provision.stdout)['actorId'];dbfile=root/'data/board.sqlite3'
  def db():return reader() if reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   base,_=browser.login(proof,60);session=browser.json_call('/api/session');ws=session['workspaces'][0]['id'];assert base.endswith('/'+ws)
   grant=browser.json_call('/api/grants/create','POST',{'workspaceId':ws,'actorId':agent,'scopes':SCOPES,'ttlMs':3600000})['grantId']
   browser.json_call(base+'/channels','POST',{'path':'m3-fixture'})
   payload={'workspaceId':ws,'grantId':grant,'scopes':SCOPES,'ttlMs':1800000}
   route='/api/credentials/issue-local'
   unsigned=bench.Browser(port);unsigned.csrf=unsigned.json_call('/api/session')['csrf']
   status,_,_=unsigned.call(route,'POST',payload);assert status==401,('unsigned issue',status)
   status,_,_=bench.request(port,route,'POST',json.dumps(payload).encode(),{'Cookie':browser.headers()['Cookie'],'Origin':origin,'Content-Type':'application/json','X-Board-CSRF':secrets.token_urlsafe(32)},30);assert status==403
   status,_,_=browser.call(route,'POST',{**payload,'audience':'attacker'});assert status==400
   status,raw,headers=browser.call(route,'POST',payload);assert status==201,'credential issue denied';issued=json.loads(raw);assert set(issued)=={'credentialId','token','expiresMs'};token=issued['token'];cid=issued['credentialId'];assert dict((k.lower(),v) for k,v in headers)['cache-control']=='no-store'
   hdr={'Content-Type':'application/json','Accept':'application/json, text/event-stream','Authorization':'Bearer '+token,'MCP-Protocol-Version':'2026-07-28'}
   status,_,_=bench.request(port,'/mcp','POST',rpc('badHttp'),hdr,30);assert status==401,'local token accepted as remote OAuth bearer'
  assert proc.returncode==0
  with db() as c:
   creds=c.execute('SELECT actor_id,kind,audience,grant_id,workspace_id,revoked_ms,digest_or_issuer_ref FROM credentials WHERE credential_id=?',(cid,)).fetchall();assert len(creds)==1
   assert creds[0][:6]==(agent,'local-cli',origin+'/mcp-stdio',grant,ws,None) and creds[0][6]!=token
   owner=c.execute('SELECT user_id FROM users').fetchone()[0]
   assert c.execute('SELECT count(*) FROM messages WHERE workspace_id=?',(ws,)).fetchone()==(0,)
  credential=root/'local.credential';fd=os.open(credential,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(token+'\n')
  local_env=dict(env,BOARD_LOCAL_WORKSPACE=ws,BOARD_LOCAL_CREDENTIAL_FILE=str(credential),BOARD_MIGRATIONS='check')
  key=secrets.token_urlsafe(24)
  def invoke(data,env=local_env):return subprocess.run([binary,'serve','--transport','stdio'],cwd=root,env=env,input=data,capture_output=True,timeout=35)
  def raw_check(data,code,count,env=local_env):
   r=invoke(data,env);assert r.returncode==code,('unexpected exit',r.returncode,code)
   assert token.encode() not in r.stdout+r.stderr
   lines=r.stdout.splitlines();assert len(lines)==count,('unexpected output count',len(lines),count)
   return [json.loads(v) for v in lines]
  # Test live reader: complete line echoed before EOF via actual SDK.
  run=subprocess.run([a.node,str(P(__file__).with_name('sdk.mjs')),str(a.sdk_root)],input=json.dumps({'binary':binary,'cwd':str(root),'env':local_env,'key':key}).encode(),capture_output=True,timeout=80);assert run.returncode==0,'official SDK native stdio failed (raw output withheld)'
  result=json.loads(run.stdout);assert result['passed']==5
  with db() as c:
   ms=c.execute('SELECT message_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,root_id,reply_to_id FROM messages WHERE workspace_id=? ORDER BY created_ms,message_id',(ws,)).fetchall()
   assert len(ms)==2
   rows={m[0]:m[1:] for m in ms};assert rows[result['root']]==(agent,cid,grant,owner,'M3 fixture root',None,None)
   assert rows[result['reply']]==(agent,cid,grant,owner,'M3 fixture reply',result['root'],None)
   ev=c.execute('SELECT kind,actor_id,subject_id FROM events WHERE workspace_id=? AND subject_type=? ORDER BY seq',(ws,'message')).fetchall();assert ev==[('message.created',agent,result['root']),('message.created',agent,result['reply'])]
   assert c.execute('SELECT count(*) FROM idempotency WHERE workspace_id=?',(ws,)).fetchone()==(1,)
  # Raw protocol exercises: malformed JSON/UTF8, bounded frames, cancellation of no outstanding call,
  # multiple request IDs, EOF and no newline. No active streams in this implemented catalog.
  frames=raw_check(rpc(17)+b'\xff\n'+rpc('abc')+b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":17,"reason":"fixture"}}\n',0,3)
  assert frames[0]['id']==17 and frames[2]['id']=='abc' and frames[1]['error']['code']==-32700
  raw_check(b'x'*262145,65,0);raw_check(b'{}',65,0);raw_check(b'',0,0)
  credential.chmod(0o644);raw_check(rpc(1),78,0);credential.chmod(0o600)
  link=root/'symbolic';link.symlink_to(credential);raw_check(rpc(2),78,0,dict(local_env,BOARD_LOCAL_CREDENTIAL_FILE=str(link)))
  wrong=root/'wrong';wrong.write_text(secrets.token_urlsafe(32));wrong.chmod(0o600)
  raw_check(rpc(3),77,0,dict(local_env,BOARD_LOCAL_CREDENTIAL_FILE=str(wrong)))
  raw_check(rpc(4),77,0,dict(local_env,BOARD_LOCAL_WORKSPACE='not-this-workspace'))
  raw_check(rpc(5),77,0,dict(local_env,BOARD_PUBLIC_URL='http://127.0.0.1:1',BOARD_PORT='1'))
  # PG has a shared migration guard: check revocation between actual calls
  # in the SAME live stdio process while the owner HTTP listener is active.
  # SQLite uses exclusive single-instance guard; test revoked restart there.
  live=None
  try:
   if backend=='postgres':
    live=subprocess.Popen([binary,'serve','--transport','stdio'],cwd=root,env=local_env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    live.stdin.write(rpc('beforeRevoke'));live.stdin.flush()
    assert select.select([live.stdout],[],[],20)[0], 'live stdio missing response'
    assert json.loads(live.stdout.readline())['id']=='beforeRevoke'
   env['BOARD_MIGRATIONS']='check'
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    status,_,_=browser.call('/api/credentials/revoke','POST',{'workspaceId':ws,'grantId':grant,'credentialId':cid});assert status==204
    if live:
     output,errors=live.communicate(rpc('afterRevoke'),timeout=20);assert live.returncode==77 and not output and token.encode() not in errors
   assert proc.returncode==0
  finally:
   if live and live.poll() is None:live.kill();live.communicate(timeout=10)
  raw_check(rpc(6),77,0)
  with db() as c:
   assert c.execute('SELECT revoked_ms FROM credentials WHERE credential_id=?',(cid,)).fetchone()[0] is not None
   assert c.execute('SELECT count(*) FROM messages WHERE workspace_id=?',(ws,)).fetchone()==(2,)
 print('M3 actual signed native + official stdio SDK verified:',backend,'(scope: one-shot core, no active streams)')
def rpc(id):
 return (json.dumps({'jsonrpc':'2.0','id':id,'method':'ping','params':{'_meta':{'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}}})+'\n').encode()
def main():
 p=argparse.ArgumentParser();p.add_argument('--binary',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--sdk-root',type=P,required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--pg-native',type=P);p.add_argument('--backend',choices=['sqlite','postgres','both'],default='both');p.add_argument('--node',default='node');a=p.parse_args()
 for k in ('binary','fixture_venv','sdk_root','scratch','pg_native'):
  if getattr(a,k):setattr(a,k,getattr(a,k).resolve())
 assert not a.scratch.is_relative_to(REPO);a.scratch.mkdir(parents=True,exist_ok=True)
 assert all((a.sdk_root/f).read_bytes()==(REPO/'integrations/executor'/f).read_bytes() for f in ('package.json','package-lock.json'))
 for backend in ('sqlite','postgres') if a.backend=='both' else (a.backend,):
  if backend=='postgres':assert a.pg_native
  check(a,backend)
if __name__=='__main__':main()
