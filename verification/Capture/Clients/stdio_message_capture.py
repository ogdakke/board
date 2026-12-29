#!/usr/bin/env python3
"""Actual official SDK MCP stdio message roundtrip, signed disposable local credential.
No external endpoints, raw bearer/credential IDs/output or synthetic release data.
The selected catalog has post/reply/thread read, not message editing.
"""
from __future__ import annotations
import argparse,contextlib,hashlib,importlib.util,json,os,pathlib,re,secrets,shlex,shutil,sqlite3,subprocess,sys,tempfile,uuid
from types import SimpleNamespace
from capture import sha,strict,exact,artifact,TRACE_CONTRACTS
P=pathlib.Path;sys.dont_write_bytecode=True
CLIENT='f14-message-fixture';REDIRECT='http://127.0.0.1:38080/callback';SCOPES=['board:read','message:write'];CHANNEL='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY_TEXT='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
class StdioSDK:
 def __init__(self,node,sdk,binary,root,env):
  import select
  self.select=select
  self.proc=subprocess.Popen([node,str(P(__file__).with_name('stdio_message_sdk.mjs')),str(sdk)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
  try:
   self.send({'binary':str(binary),'cwd':str(root),'env':env})
   self.ready=self.recv();assert set(self.ready)=={'pid','sdk','protocol','catalog','methods','cacheScope','ttlMs'} and self.ready['pid']>0
  except BaseException:
   self.abort();raise
 def send(self,x):
  data=memoryview((json.dumps(x,separators=(',',':'))+'\n').encode())
  while data:
   n=self.proc.stdin.write(data);assert n is not None and n>0
   data=data[n:]
  self.proc.stdin.flush()
 def recv(self):
  assert self.select.select([self.proc.stdout],[],[],25)[0],'SDK message timeout'
  raw=self.proc.stdout.readline(1048577)
  if not raw:
   assert False,'official stdio SDK process ended before complete response'
  assert 0<len(raw)<=1048576 and raw.endswith(b'\n'),'SDK line invalid';return strict(raw)
 def call(self,name,args):self.send({'name':name,'args':args});return self.recv()
 def close(self):
  self.send({'close':True});r=self.recv();assert r=={'closed':True,'pid':self.ready['pid'],'diagnosticBytes':0};self.proc.stdin.close();self.proc.wait(timeout=10);assert self.proc.returncode==0
  try:os.kill(self.ready['pid'],0)
  except ProcessLookupError:return
  raise AssertionError('stdlib SDK server still alive')
 def abort(self):
  if self.proc.poll() is None:self.proc.kill();self.proc.wait(timeout=10)
class Recorder:
 def __init__(self,dbfile,reader,ws,agent,owner,grant,token,origin,node,sdk,channel):
  self.dbfile,self.reader,self.ws,self.agent,self.owner,self.grant,self.token,self.origin,self.node,self.sdk,self.channel=dbfile,reader,ws,agent,owner,grant,token,origin,node,sdk,channel
  self.client=None
  self.maps={'actor':{agent:22},'channel':{channel:1},'message':{},'thread':{},'event':{},'key':{}};self.rows=[];self.done=[];self.count=0;self.cred=None
 def sym(self,kind,value):
  if value is None:return None
  d=self.maps[kind];return d.setdefault(value,len(d)+1)
 def readback(self):
  ws=self.ws
  with (self.reader() if self.reader else sqlite3.connect(self.dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:
   if not self.reader:db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
   def q(sql):return db.execute(sql,(ws,)).fetchall()
   provenance=db.provenance if self.reader else None;head,floor,wall,epoch=q('SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id=?')[0]
   clock=db.execute("SELECT floor(extract(epoch from clock_timestamp())*1000)::BIGINT" if self.reader else "SELECT CAST(unixepoch('subsec')*1000 AS INTEGER)").fetchone()[0]
   global_wall=db.execute('SELECT last_wall_ms FROM auth_clock WHERE singleton=1').fetchone()[0];checked=max(clock,global_wall,wall)
   owner=db.execute('SELECT role,active FROM memberships WHERE workspace_id=? AND user_id=?',(ws,self.owner)).fetchall();assert owner==[('owner',1)]
   actor=db.execute('SELECT kind,active,user_id FROM actors WHERE actor_id=?',(self.agent,)).fetchall();assert actor==[('agent',1,None)]
   grants=q('SELECT grant_id,actor_id,owner_user_id,service_actor_id,scopes_json,restricted_channels,expires_ms,revoked_ms FROM delegations WHERE workspace_id=?');assert len(grants)==1;gid,aid,uid,service,scopes,restricted,grant_exp,revoked=grants[0];assert (gid,aid,uid,service,restricted,revoked)==(self.grant,self.agent,self.owner,None,0,None) and sorted(strict(scopes))==sorted(SCOPES)
   digest=hashlib.sha256(self.token.encode()).hexdigest()
   credentials=db.execute('SELECT c.credential_id,c.actor_id,c.kind,c.audience,c.scopes_json,c.expires_ms,c.revoked_ms,c.workspace_id,c.grant_id FROM credentials c WHERE c.digest_or_issuer_ref=?',(digest,)).fetchall();assert len(credentials)==1;cred,aid,kind,aud,scopes,cred_exp,revoked,cws,cgid=credentials[0];assert (aid,kind,aud,revoked,cws,cgid)==(self.agent,'local-cli',self.origin+'/mcp-stdio',None,ws,self.grant) and sorted(strict(scopes))==sorted(SCOPES)
   assert db.execute('SELECT count(*) FROM mcp_oauth_access WHERE credential_id=?',(cred,)).fetchone()==(0,)
   assert checked<cred_exp<=grant_exp;assert self.cred is None or self.cred==cred;self.cred=cred
   channels=[{'id':self.sym('channel',cid),'path':p,'visibility':v} for cid,p,v in q('SELECT channel_id,path,visibility FROM channels WHERE workspace_id=? ORDER BY path')];assert channels==[{'id':1,'path':CHANNEL,'visibility':'workspace'}]
   messages=[]
   for mid,ch,thread,root,reply,aid,text,rev,ver,dead,cr,gid,behalf,created in q('SELECT message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,text,revision,version,deleted,credential_id,grant_id,on_behalf_of_user_id,created_ms FROM messages WHERE workspace_id=? ORDER BY created_ms,message_id'):
    messages.append({'id':self.sym('message',mid),'channel':self.sym('channel',ch),'thread':self.sym('thread',thread),'root':self.sym('message',root),'replyTo':self.sym('message',reply),'actor':self.sym('actor',aid),'text':text,'revision':rev,'version':ver,'deleted':bool(dead),'createdMs':created,'attribution':{'credentialMatches':cr==cred,'grantMatches':gid==self.grant,'ownerMatches':behalf==self.owner}})
   events=[]
   for seq,eid,kind,ch,aid,ms,stype,subject,raw,policy in q('SELECT seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref FROM events WHERE workspace_id=? ORDER BY seq'):
    data=strict(raw);assert type(data) is dict and set(data)=={'rootId','parentId','version'}
    for key in ('rootId','parentId'):data[key]=self.sym('message',data[key])
    events.append({'seq':seq,'id':self.sym('event',eid),'kind':kind,'channel':self.sym('channel',ch),'actor':self.sym('actor',aid),'occurredMs':ms,'subjectType':stype,'subject':self.sym('message',subject),'data':data,'policyMatchesChannel':policy==ch})
   receipts=[]
   for aid,op,key,dg,ref in q('SELECT actor_id,operation,idempotency_key,request_digest,result_ref FROM idempotency WHERE workspace_id=? ORDER BY operation,idempotency_key'):
    assert key in self.maps['key'] and re.fullmatch('[a-f0-9]{64}',dg)
    receipts.append({'actor':self.sym('actor',aid),'operation':op,'key':self.sym('key',key),'digest':dg,'result':self.sym('message',ref)})
   search=[{'message':self.sym('message',mid),'channel':self.sym('channel',ch),'terms':terms,'updatedMs':ms} for mid,ch,terms,ms in q('SELECT message_id,channel_id,terms,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id')]
   assert q('SELECT count(*) FROM tasks WHERE workspace_id=?')==[(0,)]
   migrations=db.execute('SELECT version,driver,checksum FROM schema_migrations ORDER BY version').fetchall()
  return {'scope':'privileged independent delegated message snapshot, not public event delivery','head':head,'floor':floor,'lastWall':wall,'authEpoch':epoch,'authority':{'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'local-cli','credentialRevoked':False,'resourceMatches':True,'digestMatches':True,'noOAuthAccessLink':True,'scopes':sorted(SCOPES),'checkedAt':checked,'credentialUntil':cred_exp,'grantUntil':grant_exp},'channels':channels,'messages':messages,'eventLog':events,'receipts':receipts,'searchProjection':search,'migrations':migrations,**({'pgReadback':provenance} if self.reader else {})}
 def public(self,m):
  # The actual SDK response is independently decoded, not substituted with SQL.
  assert set(m)=={'id','channel','thread_id','root_id','reply_to_id','actor_id','on_behalf_of','text','deleted','created_ms','revision','version'} and m['actor_id']==self.agent
  return {'id':self.sym('message',m['id']),'channel':m['channel'],'thread':self.sym('thread',m['thread_id']),'root':self.sym('message',m['root_id']),'replyTo':self.sym('message',m['reply_to_id']),'actor':22,'text':m['text'],'revision':m['revision'],'version':m['version'],'deleted':m['deleted'],'createdMs':m['created_ms'],'onBehalfMatchesOwner':m['on_behalf_of']==self.owner}

 def snap(self,label,data,after):
  self.rows.append({'kind':'durableReadback','opId':label,'operation':'readback','args':{},'observation':data,'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':list(after)});self.done.append(label)
 def call(self,name,args):
  self.count+=1;oid='op'+str(self.count);before=self.readback();caller={'principal':1,'actor':22,'authEpoch':before['authEpoch']};symargs={}
  for k,v in args.items():
   if k in ('id','parent'):symargs[k]=self.sym('message',v)
   elif k=='idempotencyKey':symargs['key']=self.sym('key',v)
   else:symargs[k]=v
  base={'opId':oid,'operation':name,'decisionTime':None,'caller':caller};self.rows.append({**base,'kind':'invocation','args':symargs,'observation':{},'knowledge':None,'happensAfter':list(self.done)})
  assert self.client is not None
  res=self.client.call(name,args);result=res['result'];assert res['sdk']=='2.6.0' and res['protocol']=='2026-07-28' and res['methods']==['tools/call']
  if result['isError']:
   assert result['content']==[{'type':'text','text':'duplicate_id'}] and 'structuredContent' not in result;view={'error':'duplicate_id'};knowledge='denial'
  else:
   raw=result['structuredContent'];knowledge='success'
   if name in ('board_post','board_reply'):
    assert set(raw)=={'message_id','replayed'} and type(raw['replayed']) is bool;view={'messageId':self.sym('message',raw['message_id']),'replayed':raw['replayed']}
   else:
    assert set(raw)=={'root','replies','nextCursor'} and raw['nextCursor'] is None;view={'root':self.public(raw['root']),'replies':[self.public(m) for m in raw['replies']],'nextCursor':None}
  self.rows.append({**base,'kind':'response','args':{},'observation':{'scope':'actual official MCP SDK stdio response','sdk':res['sdk'],'protocol':res['protocol'],'catalog':self.client.ready['catalog'],'methods':res['methods'],'correlatedResponse':res['correlatedResponse'],'transport':'stdio',**view},'knowledge':knowledge,'happensAfter':[]});self.done.append(oid);self.snap('readback-'+oid,self.readback(),[oid]);return result

def main():
 p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--sdk-root',type=P,required=True);p.add_argument('--node',default='node');p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--backend',choices=('sqlite','postgres'),required=True);p.add_argument('--pg-native',type=P);p.add_argument('--binary',type=P);p.add_argument('--binary-sha256');p.add_argument('--build-dir',type=P);p.add_argument('--build-trust',type=P,help='trusted direct needs build metadata; mandatory for private v2');a=p.parse_args();repo=a.checkout.resolve();sdk=a.sdk_root.resolve();out=a.out.resolve();scratch=a.scratch.resolve()
 assert not out.is_relative_to(repo) and not scratch.is_relative_to(repo) and not out.exists();os.umask(0o077);out.mkdir(parents=True);scratch.mkdir(parents=True,exist_ok=True)
 assert re.fullmatch('[a-f0-9]{40}',a.revision) and subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision and not subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()
 # SDK pin belongs to verification S; older diagnostic product sources need not
 # contain the later SDK integration. No package substitutions or dynamic latest.
 vr=P(__file__).resolve().parents[3];assert all(sha(sdk/f)==sha(vr/'integrations/executor'/f) for f in ('package.json','package-lock.json'))
 release=a.build_dir is not None
 if release:
  assert not a.binary and not a.binary_sha256
  from release_build import load
  rc=load(repo,a.revision,a.build_dir,a.build_trust)
  meta,binary=rc.product('native-release','native-release');binary_sha=meta['sha256'];contracts=rc.ctx['contracts'];runtime_related=rc.bind_native_runtime(binary,scratch)
 else:assert a.build_trust is None and a.binary and a.binary_sha256;binary=a.binary.resolve();binary_sha=a.binary_sha256;exact(binary,binary_sha);contracts={k:sha(repo/v) for k,v in TRACE_CONTRACTS.items()}
 if a.backend=='postgres':
  assert a.pg_native;from postgres_readback import fixture;database=fixture(repo,a.pg_native.resolve())
 else:assert not a.pg_native;database=contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 sys.path.insert(0,str(repo/'tests/perf'));import bench
 verify_sha=a.revision if release else subprocess.check_output(['git','-C',str(P(__file__).parent),'rev-parse','HEAD'],text=True).strip()
 runid=f'f14-{a.backend}-mcp-stdio-message-roundtrip-{uuid.uuid4().hex}'
 tc='Blood 0.0.26 immutable native artifact; actual official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP stdio; signed A2 owner-local credential and disposable grant; '+('PostgreSQL 18.7 TLS/SCRAM' if a.backend=='postgres' else 'SQLite')+'/local; mcp-stdio message-roundtrip v2 per-operation independent DB readback; no edit tool'
 if release:tc+=rc.runtime_marker()
 header={'version':1,'runId':runid,'layer':'clientCapture','backend':a.backend,'productSha':a.revision,'binarySha256':binary_sha,'verificationSha':verify_sha,'contractSha256':[[k,contracts[k]] for k in TRACE_CONTRACTS],'toolchain':tc}
 with database as (db_env,reader,secrets_db), tempfile.TemporaryDirectory(dir=scratch,prefix='mcp-data-') as td,tempfile.TemporaryDirectory(dir=scratch,prefix='mcp-provider-') as pd:
  root=P(td);provider=P(pd);bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.fixture_venv.resolve(),revision=a.revision),provider);mcp=provider/'mcp';mcp.mkdir();shutil.copytree(a.fixture_venv.resolve(),mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.fixture_venv.resolve() and 'lib64' in names else [])
  for f in ('helper.py','authorization.py'):shutil.copyfile(repo/'src/auth/mcp'/f,mcp/f)
  port=bench.free_port();browser=bench.Browser(port);origin=browser.origin;resource=origin+'/mcp';env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'HOME':str(root),'BOARD_DATA_DIR':str(root/'data'),**db_env,'BOARD_MODE':'single','BOARD_STORAGE_DRIVER':'local','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
  bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
  provision=subprocess.run([binary,'mcp-client-provision'],cwd=root,env=env,input=json.dumps({'clientId':CLIENT,'displayName':'F14 disposable message client','redirectUris':[REDIRECT],'scopes':SCOPES}).encode(),capture_output=True,timeout=60);assert provision.returncode==0;agent=strict(provision.stdout)['actorId'];dbfile=root/'data/board.sqlite3';assert dbfile.is_file() if not reader else not dbfile.exists()
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   base,_=browser.login(proof,60);session=browser.json_call('/api/session');assert session['state']=='signedIn';ws=session['workspaces'][0]['id'];assert base.endswith('/'+ws)
   # Actual authenticated owner session and operator provision; not seeded grants.
   with (reader() if reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:owner=db.execute('SELECT user_id FROM users').fetchone()[0]
   status,raw,_=browser.call('/api/grants/create','POST',{'workspaceId':ws,'actorId':agent,'scopes':SCOPES,'ttlMs':3600000});assert status==201;grant=strict(raw)['grantId']
   ch=browser.json_call(base+'/channels','POST',{'path':CHANNEL})['channel'];assert ch['path']==CHANNEL
   payload={'workspaceId':ws,'grantId':grant,'scopes':SCOPES,'ttlMs':1800000}
   status,raw,headers=browser.call('/api/credentials/issue-local','POST',payload);assert status==201;issued=strict(raw);assert set(issued)=={'credentialId','token','expiresMs'};token=issued['token'];assert dict((k.lower(),v) for k,v in headers)['cache-control']=='no-store'
   hdr={'Content-Type':'application/json','Accept':'application/json, text/event-stream','Authorization':'Bearer '+token,'MCP-Protocol-Version':'2026-07-28'}
   probe={'jsonrpc':'2.0','id':1,'method':'ping','params':{'_meta':{'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}}}
   status,_,_=bench.request(port,'/mcp','POST',json.dumps(probe).encode(),hdr,30);assert status==401,'local credential accepted via HTTP'
  assert proc.returncode==0
  credential=root/'local.credential';fd=os.open(credential,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(token+'\n')
  local_env=dict(env,BOARD_LOCAL_WORKSPACE=ws,BOARD_LOCAL_CREDENTIAL_FILE=str(credential),BOARD_MIGRATIONS='check')
  br=Recorder(dbfile,reader,ws,agent,owner,grant,token,origin,a.node,sdk,ch['id']);initial=br.readback();assert initial['messages']==initial['eventLog']==initial['receipts']==[] and br.cred==issued['credentialId']
  first_client=StdioSDK(a.node,sdk,binary,root,local_env);br.client=first_client
  try:
   ready=first_client.ready;assert ready['sdk']=='2.6.0' and ready['protocol']=='2026-07-28' and ready['methods']==['tools/list'] and ready['cacheScope']=='private' and ready['ttlMs']==0
   br.rows.append({'kind':'barrier','opId':'local','operation':'local.bootstrap','args':{},'observation':{'scope':'actual native provision + signed fixture owner local credential','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'localCredentialIssued':True,'noStore':True,'httpBearerRejected':True,'protectedFile':True,'sdkDiscovered':True,'setupObservedMethods':['tools/list'],'listenerStopped':True},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':[]});br.done.append('local');br.snap('snapshot-initial',initial,br.done)
   key=secrets.token_urlsafe(24);args={'channel':CHANNEL,'text':ROOT_TEXT,'idempotencyKey':key};first=br.call('board_post',args);assert not first['isError'];mid=first['structuredContent']['message_id'];retry=br.call('board_post',args);assert retry['structuredContent']=={'message_id':mid,'replayed':True};conflict=br.call('board_post',dict(args,text=CONFLICT));assert conflict['isError'];reply=br.call('board_reply',{'parent':mid,'text':REPLY_TEXT});assert not reply['isError'];br.call('board_thread_get',{'id':mid});before=br.readback();br.snap('snapshot-before-restart',before,br.done)
   first_client.close()
  finally:first_client.abort()
  second_client=StdioSDK(a.node,sdk,binary,root,local_env);br.client=second_client
  try:
   assert second_client.ready['pid']!=first_client.ready['pid'] and all(second_client.ready[k]==ready[k] for k in ('sdk','protocol','catalog','methods','cacheScope','ttlMs'))
   br.rows.append({'kind':'barrier','opId':'restart','operation':'server.restart','args':{},'observation':{'scope':'closed and reaped actual SDK stdio server then distinct server PID with same DB','firstSdkClosed':True,'firstProcessGone':True,'newProcessDistinct':True},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':list(br.done)});br.done.append('restart')
   br.call('board_thread_get',{'id':mid});after=br.readback();assert all(before[k]==after[k] for k in ('messages','eventLog','receipts','searchProjection','head','floor','authEpoch','channels','migrations'));br.snap('snapshot-after-restart',after,br.done);second_client.close()
  finally:second_client.abort()
  assert (not reader or not dbfile.exists()) and len(br.rows)==23
  raw=''.join(json.dumps({**r,'header':header,'sequence':i},separators=(',',':'),sort_keys=True)+'\n' for i,r in enumerate(br.rows,1));assert all(x not in raw for x in (proof,token,grant,agent,owner,ws,br.cred,key,env['BOARD_GOOGLE_CLIENT_SECRET'],env['BOARD_AUTH_SESSION_KEY'],env['BOARD_AUTH_CURSOR_KEY'],*secrets_db,*br.maps['message'],*br.maps['thread'],*br.maps['event']))
  trace=out/'mcp-stdio.jsonl';trace.write_text(raw);exact(binary,binary_sha)
  if release:
   case_id=f'f14.{a.backend}.mcp-stdio.message-roundtrip';rule=strict((repo/'verification/fresh/policy.json').read_bytes())['requiredCaptures'][case_id];case={'id':case_id,'scenario':'message-roundtrip','adapter':rule['adapter'],'adapterVersion':rule['adapterVersion'],'backend':a.backend,'storage':'local','client':'mcp-stdio','layer':'clientCapture','artifact':'native-release','artifactSha256':binary_sha,'relatedArtifacts':runtime_related,'traceRunId':runid,'traceToolchain':tc,'trace':trace.name,'traceSha256':sha(trace),'recordCount':len(br.rows),'evidenceClass':'release-artifact','status':'captured','command':shlex.join([sys.executable,*sys.argv])};manifest=rc.finish([case]);(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  else:(out/'diagnostic.json').write_text(json.dumps({'evidenceClass':'local-diagnostic-not-release','productSha':a.revision,'verificationSha':verify_sha,'nativeBinarySha256':binary_sha,'traceSha256':sha(trace),'records':len(br.rows),'backend':a.backend,'scope':'actual official MCP STDIO SDK local scoped post/retry/conflict/reply/read/restart; no edit tool'},indent=2)+'\n')
 print(f'Actual official MCP stdio SDK message roundtrip {a.backend}: {len(br.rows)} raw records; '+('release-format capture' if release else 'local diagnostic'))
if __name__=='__main__':main()
