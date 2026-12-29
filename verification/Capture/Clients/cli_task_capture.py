#!/usr/bin/env python3
"""Actual native U4 CLI delegated task lease work over real TCP, signed disposable owner/agent OAuth.
No external endpoints, raw bearer/credential IDs/output or synthetic release data.
Native CLI subprocess outputs only; no direct SDK relabel or raw credentials.
"""
from __future__ import annotations
import argparse,base64,contextlib,hashlib,importlib.util,json,os,pathlib,re,secrets,shlex,shutil,sqlite3,subprocess,sys,tempfile,uuid
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import urlsplit,parse_qs,urlencode
from capture import sha,strict,exact,artifact,TRACE_CONTRACTS
P=pathlib.Path;sys.dont_write_bytecode=True
CLIENT='f14-message-fixture';REDIRECT='http://127.0.0.1:38080/callback';SCOPES=['board:read','task:read','task:work'];CHANNEL='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY_TEXT='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
class Page(HTMLParser):
 def __init__(self):super().__init__();self.inputs={};self.options=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='input' and 'name' in a:self.inputs[a['name']]=a.get('value','')
  if tag=='option':self.options.append(a.get('value'))
from mcp_message_capture import Recorder
from cli_message_capture import CliRecorder
TEXT='F14 CLI task lifecycle'
class CliTaskRecorder(CliRecorder):
 def __init__(self,*args,owner_actor,tid,**kw):
  super().__init__(*args,**kw);self.owner_actor=owner_actor;self.tid=tid;self.maps['actor'][owner_actor]=11;self.maps['token']={};assert self.sym('message',tid)==1;self.proofs=self.root/'proofs';self.proofs.mkdir(mode=0o700);self.good=self.proofs/'current.json';self.bad=self.proofs/'wrong.json';self.stale=self.proofs/'stale.json'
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
   digest=hashlib.sha256(b'board-mcp:access\0'+self.token.encode()).hexdigest()
   credentials=db.execute('SELECT c.credential_id,c.actor_id,c.kind,c.audience,c.scopes_json,c.expires_ms,c.revoked_ms,c.workspace_id,c.grant_id,a.client_id,a.issuer FROM credentials c JOIN mcp_oauth_access a ON c.credential_id=a.credential_id WHERE c.digest_or_issuer_ref=?',(digest,)).fetchall();assert len(credentials)==1;cred,aid,kind,aud,scopes,cred_exp,revoked,cws,cgid,client,issuer=credentials[0];assert (aid,kind,aud,revoked,cws,cgid,client,issuer)==(self.agent,'board-access',self.origin+'/mcp',None,ws,self.grant,CLIENT,self.origin) and sorted(strict(scopes))==sorted(SCOPES)
   assert checked<cred_exp<=grant_exp;assert self.cred is None or self.cred==cred;self.cred=cred
   channels=[{'id':self.sym('channel',cid),'path':p,'visibility':v} for cid,p,v in q('SELECT channel_id,path,visibility FROM channels WHERE workspace_id=? ORDER BY path')];assert channels==[{'id':1,'path':CHANNEL,'visibility':'workspace'}]
   messages=[]
   for mid,ch,thread,root,reply,aid,text,rev,ver,dead,cr,gid,behalf,created,ca,ck,session in q('SELECT m.message_id,m.channel_id,m.thread_id,m.root_id,m.reply_to_id,m.actor_id,m.text,m.revision,m.version,m.deleted,m.credential_id,m.grant_id,m.on_behalf_of_user_id,m.created_ms,c.actor_id,c.kind,b.credential_id FROM messages m JOIN credentials c ON c.credential_id=m.credential_id LEFT JOIN browser_sessions b ON b.credential_id=c.credential_id WHERE m.workspace_id=? ORDER BY m.message_id'):
    messages.append({'id':self.sym('message',mid),'channel':self.sym('channel',ch),'thread':self.sym('thread',thread),'root':self.sym('message',root),'replyTo':self.sym('message',reply),'actor':self.sym('actor',aid),'text':text,'revision':rev,'version':ver,'deleted':bool(dead),'createdMs':created,'attribution':{'actorIsOwner':ca==self.owner_actor,'credentialKind':ck,'hasBrowserSession':session==cr,'grantAbsent':gid is None,'onBehalfAbsent':behalf is None}})
   tokens={hashlib.sha256(k.encode()).hexdigest():v for k,v in self.maps['token'].items()};tasks=[]
   for mid,owner,by,assigned,state,gen,ca,dg,until,result,reason,kind in q('SELECT root_message_id,owner_user_id,by_actor_id,assigned_actor_id,state,epoch,claim_actor_id,claim_token_digest,claim_until_ms,result,reason,blocked_kind FROM tasks WHERE workspace_id=? ORDER BY root_message_id'):
    assert dg is None or dg in tokens,'unknown claim digest'
    tasks.append({'message':self.sym('message',mid),'ownerIsCurrent':owner==self.owner,'byActor':self.sym('actor',by),'assigned':self.sym('actor',assigned),'state':state,'epoch':gen,'claimActor':self.sym('actor',ca),'claimToken':tokens.get(dg),'untilMs':until,'result':result,'reason':reason,'blockedKind':kind})
   events=[]
   for seq,eid,kind,ch,aid,ms,stype,subject,raw,policy in q('SELECT seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref FROM events WHERE workspace_id=? ORDER BY seq'):
    data=strict(raw);assert type(data) is dict and set(data)<={'rootId','parentId','state','version'}
    for k in ('rootId','parentId'):
     if k in data:data[k]=self.sym('message',data[k])
    events.append({'seq':seq,'id':self.sym('event',eid),'kind':kind,'channel':self.sym('channel',ch),'actor':self.sym('actor',aid),'occurredMs':ms,'subjectType':stype,'subject':self.sym('message',subject),'data':data,'policyMatchesChannel':policy==ch})
   search=[{'message':self.sym('message',mid),'channel':self.sym('channel',ch),'terms':terms,'updatedMs':ms} for mid,ch,terms,ms in q('SELECT message_id,channel_id,terms,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id')]
   assert q('SELECT count(*) FROM task_dependencies WHERE workspace_id=?')==[(0,)] and q('SELECT count(*) FROM idempotency WHERE workspace_id=?')==[(0,)]
   migrations=db.execute('SELECT version,driver,checksum FROM schema_migrations ORDER BY version').fetchall()
  return {'scope':'privileged independent delegated task snapshot, not public event delivery','head':head,'floor':floor,'lastWall':wall,'authEpoch':epoch,'authority':{'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'board-access','credentialRevoked':False,'resourceMatches':True,'issuerMatches':True,'clientMatches':True,'scopes':sorted(SCOPES),'checkedAt':checked,'credentialUntil':cred_exp,'grantUntil':grant_exp},'channels':channels,'messages':messages,'tasks':tasks,'eventLog':events,'receipts':[],'dependencies':[],'searchProjection':search,'migrations':migrations,**({'pgReadback':provenance} if self.reader else {})}
 def public_task(self,t):
  assert set(t)=={'id','channel','channel_id','owner','by','assigned','needs','state','epoch','claim','blocked','result','reason','version','revision','created_ms','text'} and t['id']==self.tid and t['owner']==self.owner and t['by']==self.owner_actor
  return {'message':self.sym('message',t['id']),'channel':t['channel'],'channelId':self.sym('channel',t['channel_id']),'ownerIsCurrent':True,'byActor':self.sym('actor',t['by']),'assigned':self.sym('actor',t['assigned']),'needs':[self.sym('message',n) for n in t['needs']],'state':t['state'],'epoch':t['epoch'],'claim':None if t['claim'] is None else {'actor':self.sym('actor',t['claim']['actor']),'untilMs':t['claim']['until_ms']},'blockedKind':t['blocked'],'result':t['result'],'reason':t['reason'],'version':t['version'],'revision':t['revision'],'createdMs':t['created_ms'],'text':t['text']}
 def proof(self,path):
  assert path.is_file() and not path.is_symlink() and path.stat().st_mode&0o777==0o600
  p=strict(path.read_bytes());assert set(p)=={'version','origin','credential_digest','workspace','id','token','epoch','state'} and p['version']==1 and p['origin']==self.origin and p['credential_digest']==hashlib.sha256(b'plasma-cli-lease\0'+self.token.encode()).hexdigest() and p['workspace']==self.ws and p['id']==self.tid and p['state']=='confirmed' and type(p['epoch']) is int and p['epoch']>0 and re.fullmatch('[A-Za-z0-9_-]{43}',p['token'])
  return p
 def save_proof(self,path,p):
  assert not path.exists();path.write_text(json.dumps(p)+'\n');path.chmod(0o600)
 def call_task(self,op,path=None,lease=None,result=None,deny=False):
  self.count+=1;oid='op'+str(self.count);before=self.readback();caller={'principal':1,'actor':22,'authEpoch':before['authEpoch']}
  args={'id':1};argv=['task',op,self.tid];p=None
  if op!='show':
   assert path is not None;argv+=['--proof-file',str(path)]
   if op=='claim':assert not path.exists();args['lease']=lease;argv+=['--lease-seconds',str(lease)]
   else:
    p=self.proof(path);args.update(epoch=p['epoch'],symbolicClaimToken=self.sym('token',p['token']))
    if lease is not None:assert op=='renew';args['lease']=lease;argv+=['--lease-seconds',str(lease)]
    if result is not None:assert op=='complete';args['result']=result;argv+=['--result',result]
  base={'opId':oid,'operation':'cli.task.'+op,'decisionTime':None,'caller':caller};self.rows.append({**base,'kind':'invocation','args':args,'observation':{},'knowledge':None,'happensAfter':list(self.done)})
  code,raw=self.native(argv)
  if deny:
   assert code==1 and raw['error']['code']=='claim_lost' and self.proof(path)==p;view={'error':'claim_lost','protectedProof':'unchanged-confirmed'};knowledge='denial'
  else:
   assert code==0 and set(raw)=={'task'};view={'task':self.public_task(raw['task'])};knowledge='success'
   if op=='claim':
    p=self.proof(path);view.update(protectedProof='new-confirmed-0600',symbolicClaimToken=self.sym('token',p['token']));assert p['epoch']==view['task']['epoch']
   elif op=='renew':assert self.proof(path)==p;view['protectedProof']='unchanged-confirmed'
   elif op in ('release','complete'):assert not path.exists();view['protectedProof']='removed-after-success'
  snap=self.readback();dt=None
  if op in ('claim','release','complete') and not deny:
   t=snap['eventLog'][-1]['occurredMs'];assert t==snap['lastWall'] and t>=before['lastWall'] and len(snap['eventLog'])==len(before['eventLog'])+1;dt={'lower':t,'upper':t}
  elif op=='renew':
   lo,hi=before['lastWall'],snap['lastWall'];assert hi>=lo and snap['eventLog']==before['eventLog'] and snap['tasks'][0]['untilMs']>hi+30000;dt={'lower':lo,'upper':hi}
  self.rows.append({**base,'decisionTime':dt,'kind':'response','args':{},'observation':{'scope':'actual native CLI process stdout','exit':code,**view},'knowledge':knowledge,'happensAfter':[]});self.done.append(oid);self.snap('readback-'+oid,snap,[oid]);return p
def main():
 p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--client-root',type=P,required=True);p.add_argument('--node-sha256');p.add_argument('--build-trust',type=P);p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--backend',choices=('sqlite','postgres'),required=True);p.add_argument('--pg-native',type=P);p.add_argument('--binary',type=P);p.add_argument('--binary-sha256');p.add_argument('--build-dir',type=P);a=p.parse_args();repo=a.checkout.resolve();helper=a.client_root.resolve();out=a.out.resolve();scratch=a.scratch.resolve()
 assert not out.is_relative_to(repo) and not scratch.is_relative_to(repo) and not out.exists();os.umask(0o077);out.mkdir(parents=True);scratch.mkdir(parents=True,exist_ok=True)
 assert re.fullmatch('[a-f0-9]{40}',a.revision) and subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision and not subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()
 # Exact native same-run private/public producer, or explicitly diagnostic.
 release=a.build_dir is not None
 if release:
  assert not a.binary and not a.binary_sha256
  from release_build import load
  rc=load(repo,a.revision,a.build_dir,a.build_trust)
  meta,binary=rc.product('native-release','native-release');binary_sha=meta['sha256'];contracts=rc.ctx['contracts'];runtime_related=rc.bind_native_runtime(binary,scratch)
 else:
  assert not a.build_trust and a.binary and a.binary_sha256
  binary=a.binary.resolve();binary_sha=a.binary_sha256;exact(binary,binary_sha);contracts={k:sha(repo/v) for k,v in TRACE_CONTRACTS.items()}
 from cli_bundle import inspect,marker
 bundle=inspect(repo,helper,release,a.node_sha256);helper_pin=bundle['helper'];lock_pin=bundle['lock'];node_version=bundle['nodeVersion']
 if a.backend=='postgres':
  assert a.pg_native;from postgres_readback import fixture;database=fixture(repo,a.pg_native.resolve())
 else:assert not a.pg_native;database=contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 sys.path.insert(0,str(repo/'tests/perf'));import bench
 verify_sha=a.revision if release else subprocess.check_output(['git','-C',str(P(__file__).parent),'rev-parse','HEAD'],text=True).strip()
 runid=f'f14-{a.backend}-cli-task-lifecycle-{uuid.uuid4().hex}'
 tc='Blood 0.0.26 immutable native artifact; actual native U4 CLI; official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+('PostgreSQL 18.7 TLS/SCRAM' if a.backend=='postgres' else 'SQLite')+'/local; cli '+'task-lifecycle'+' v2 per-operation independent DB readback; helper SHA256='+helper_pin+'; CLI lock SHA256='+lock_pin+'; Node '+node_version
 if release:tc+=marker(bundle)+rc.runtime_marker()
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
   verifier=secrets.token_urlsafe(48);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=');q={'response_type':'code','client_id':CLIENT,'redirect_uri':REDIRECT,'scope':' '.join(SCOPES),'state':secrets.token_urlsafe(24),'resource':resource,'code_challenge':challenge,'code_challenge_method':'S256'}
   def form(path,data,auth=False):
    h={'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'}
    if auth:h.update(browser.headers());h['Origin']=origin
    return bench.request(port,path,'POST',urlencode(data).encode(),h,30)
   status,raw,_=browser.call('/oauth/authorize?'+urlencode(q));pg=Page();pg.feed(raw.decode());assert status==200 and pg.inputs.get('review') and '0' in pg.options
   status,_,headers=form('/oauth/authorize',{'review':pg.inputs['review'],'query':urlencode(q),'choice':'0','decision':'approve','csrf':browser.csrf},True);loc=urlsplit(dict((k.lower(),v) for k,v in headers)['location']);back=parse_qs(loc.query);assert status==303 and loc.hostname=='127.0.0.1' and loc.path=='/callback' and back['state']==[q['state']] and back['iss']==[origin];auth_code=back['code'][0]
   f={'grant_type':'authorization_code','client_id':CLIENT,'redirect_uri':REDIRECT,'code':auth_code,'code_verifier':verifier,'resource':resource};status,raw,_=form('/oauth/token',dict(f,code_verifier=secrets.token_urlsafe(48)));assert status==400 and strict(raw)['error']=='invalid_grant';status,raw,_=form('/oauth/token',f);assert status==200;token=strict(raw)['access_token']
   owner_actor=browser.json_call('/api/session')['actor']['id'];status,raw,_=browser.call(base+'/tasks','POST',{'channel':CHANNEL,'text':TEXT});assert status==200;tid=strict(raw)['task']['id'];br=CliTaskRecorder(dbfile,reader,ws,agent,owner,grant,token,origin,None,None,ch['id'],binary=binary,root=root,helper=helper,env={k:env[k] for k in ('PATH','HOME','LD_LIBRARY_PATH')},owner_actor=owner_actor,tid=tid);code,st=br.native(['status']);assert code==0 and st['workspace']['id']==ws and {'board_task_get','board_task_claim','board_task_renew','board_task_release','board_task_complete'}<=set(st['tools']);initial=br.readback();assert len(initial['tasks'])==1 and initial['tasks'][0]['state']=='ready' and len(initial['eventLog'])==2
   br.rows.append({'kind':'barrier','opId':'oauth','operation':'oauth.bootstrap','args':{},'observation':{'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True,'nativeCliAuthenticatedStatus':True},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':[]});br.done.append('oauth');br.rows.append({'kind':'barrier','opId':'owner-preseed','operation':'owner.task.create','args':{},'observation':{'scope':'actual signed owner HTTP task preseed, not CLI creation','status':200,'task':1},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':['oauth']});br.done.append('owner-preseed');br.snap('snapshot-initial',initial,br.done)
   br.call_task('show');first=br.call_task('claim',br.good,lease=900);br.save_proof(br.stale,first);br.save_proof(br.bad,dict(first,token='x'*43));br.call_task('renew',br.good,lease=30);br.call_task('complete',br.bad,deny=True);br.call_task('release',br.good);second=br.call_task('claim',br.good,lease=900);assert second['epoch']==first['epoch']+1 and second['token']!=first['token'];br.call_task('complete',br.stale,deny=True);br.call_task('complete',br.good,result='done');before=br.readback();br.snap('snapshot-before-restart',before,br.done)
  assert proc.returncode==0;br.rows.append({'kind':'barrier','opId':'restart','operation':'server.restart','args':{},'observation':{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':list(br.done)});br.done.append('restart');env['BOARD_MIGRATIONS']='check'
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   br.call_task('show');after=br.readback();assert all(before[k]==after[k] for k in ('messages','tasks','eventLog','receipts','searchProjection','head','floor','authEpoch','channels','migrations'));br.snap('snapshot-after-restart',after,br.done)
  assert proc.returncode==0 and (not reader or not dbfile.exists()) and len(br.rows)==33
  raw=''.join(json.dumps({**r,'header':header,'sequence':i},separators=(',',':'),sort_keys=True)+'\n' for i,r in enumerate(br.rows,1));assert all(x not in raw for x in (proof,token,auth_code,verifier,grant,agent,owner,ws,br.cred,owner_actor,*br.maps['token'],env['BOARD_GOOGLE_CLIENT_SECRET'],env['BOARD_AUTH_SESSION_KEY'],env['BOARD_AUTH_CURSOR_KEY'],*secrets_db,*br.maps['message'],*br.maps['thread'],*br.maps['event']))
  assert inspect(repo,helper,release,a.node_sha256)==bundle,'CLI bundle changed during capture'
  trace=out/'cli.jsonl';trace.write_text(raw);exact(binary,binary_sha)
  if release:
   scenario='task-lifecycle';case_id=f'f14.{a.backend}.cli.{scenario}';rule=strict((repo/'verification/fresh/policy.json').read_bytes())['requiredCaptures'][case_id]
   case={'id':case_id,'scenario':scenario,'adapter':rule['adapter'],'adapterVersion':rule['adapterVersion'],'backend':a.backend,'storage':'local','client':'cli','layer':'clientCapture','artifact':'native-release','artifactSha256':binary_sha,'relatedArtifacts':runtime_related,'traceRunId':runid,'traceToolchain':tc,'trace':trace.name,'traceSha256':sha(trace),'recordCount':len(br.rows),'evidenceClass':'release-artifact','status':'captured','command':shlex.join([sys.executable,*sys.argv])}
   manifest=rc.finish([case]);(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  else:
   (out/'diagnostic.json').write_text(json.dumps({'evidenceClass':'local-diagnostic-not-release','productSha':a.revision,'verificationSha':verify_sha,'nativeBinarySha256':binary_sha,'traceSha256':sha(trace),'records':len(br.rows),'backend':a.backend,'scope':'actual native U4 CLI delegated protected proof work with actual signed owner HTTP preseed; no CLI task create'},indent=2)+'\n')
 print(f'Actual native CLI {'task-lifecycle'} {a.backend}: {len(br.rows)} raw records; '+('release-format capture' if release else 'local diagnostic'))
if __name__=='__main__':main()
