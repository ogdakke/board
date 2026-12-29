#!/usr/bin/env python3
"""F14 actual Chromium/HTTP + independent SQLite or selected PostgreSQL readback capture. No product instrumentation.
Local diagnostic mode never issues a release manifest. Release mode binds supplied
native and browser bytes to build-job manifest; F0 join independently authenticates
same CI run/artifact provenance. No credentials in outputs or persisted map.
"""
from __future__ import annotations
import argparse,contextlib,hashlib,importlib.util,json,os,pathlib,re,secrets,select,shlex,shutil,signal,sqlite3,subprocess,sys,tarfile,tempfile,time,uuid
from types import SimpleNamespace
sys.dont_write_bytecode=True
P=pathlib.Path
TRACE_CONTRACTS={'C2':'src/contracts/domain/v1.md','C3':'src/contracts/auth/v1.md','C4':'src/contracts/db/CONTRACT.md','C6':'src/contracts/mcp/v1.md','C8':'src/contracts/events/v1.md'}
SCENARIOS=('message-roundtrip','restart-readback','task-lifecycle')
def sha(p):
 with P(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def strict(raw):
 def pairs(xs):
  out={}
  for k,v in xs:
   assert k not in out,'duplicate input key';out[k]=v
  return out
 return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(ValueError('nonfinite number')))
def exact(path,digest):
 assert re.fullmatch('[0-9a-f]{64}',digest) and sha(path)==digest,'artifact hash mismatch'
def artifact(root,relative):
 p=P(relative);assert not p.is_absolute() and '..' not in p.parts and '\\' not in relative
 f=root
 for part in p.parts:
  f=f/part;assert not f.is_symlink(),'artifact symlink refused'
 assert f.is_file() and f.resolve().is_relative_to(root.resolve())
 return f

def static_archive(archive,dest):
 # Reject symlinks, devices, traversal and huge unpacked content. Static asset
 # archive is a specific verified build artifact, never arbitrary user upload.
 with tarfile.open(archive,'r:*') as tar:
  total=0;seen=set()
  for m in tar.getmembers():
   parts=P(m.name).parts
   if not parts and m.name in ('.','./') and m.isdir():continue
   assert parts and not P(m.name).is_absolute() and '..' not in parts and '\\' not in m.name
   canonical='/'.join(parts);assert m.isdir() or m.isfile();assert canonical not in seen;seen.add(canonical)
   target=dest.joinpath(*parts);assert target.resolve().is_relative_to(dest.resolve())
   if m.isdir():target.mkdir(parents=True,exist_ok=True);continue
   total+=m.size;assert total<=128*1024*1024
   target.parent.mkdir(parents=True,exist_ok=True)
   with tar.extractfile(m) as src, target.open('xb') as out:shutil.copyfileobj(src,out)
  candidates=[x.parent for x in dest.rglob('index.html') if x.is_file()]
  assert len(candidates)==1,'ambiguous browser artifact root';return candidates[0]

class BrowserProtocol:
 def __init__(self,node,script,repo,origin,proof,cwd,timeout,script_args=()):
  self.log=tempfile.TemporaryFile();self.process=subprocess.Popen([node,script,repo,origin,*script_args],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,bufsize=0,start_new_session=True)
  self.buf=b'';self.records=[];self.timeout=timeout;self.send(proof)
 def send(self,s):self.process.stdin.write(s.encode()+b'\n');self.process.stdin.flush()
 def control(self,expected):
  deadline=time.monotonic()+self.timeout
  while True:
   pos=self.buf.find(b'\n')
   if pos<0:
    remain=deadline-time.monotonic();assert remain>0,'browser recorder timeout'
    assert select.select([self.process.stdout],[],[],remain)[0],'browser recorder timeout'
    x=os.read(self.process.stdout.fileno(),65536);assert x,'browser recorder exited before '+expected
    self.buf+=x;assert len(self.buf)<2*1024*1024
    continue
   line,self.buf=self.buf[:pos],self.buf[pos+1:]
   r=strict(line)
   if 'control' in r:
    assert r['control']==expected,'unexpected control marker';return r
   assert set(r)=={'record'},'unexpected recorder output';self.records.append(r['record'])
 def close(self):
  if self.process.stdin and not self.process.stdin.closed:self.process.stdin.close()
  if self.process.poll() is None:
   try:self.process.wait(timeout=10)
   except subprocess.TimeoutExpired:os.killpg(self.process.pid,signal.SIGKILL);self.process.wait(timeout=5)
  self.log.close()

def observer(dbfile,mark,message_v2=False,pg_reader=None):
 maps={k:dict(v) for k,v in mark['identityMap'].items()}
 # Map actual run-local synthetic opaque identifiers using the recorder's
 # private map; never emit concrete actor/workspace/message IDs or key/digest.
 def sym(kind,raw):
  if raw is None:return None
  d=maps.setdefault(kind,{})
  if raw not in d:d[raw]=len(d)+(11 if kind=='actor' else 1)
  return d[raw]
 ws=mark['workspace'];actor=mark['actorId'];assert maps['actor'][actor]==11 and maps['workspace'][ws]==1
 with (pg_reader() if pg_reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:
  if not pg_reader:db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
  provenance=db.provenance if pg_reader else None
  h=db.execute('SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,)).fetchone();assert h
  member=db.execute('SELECT a.kind,a.user_id,a.active,m.role,m.active FROM actors a JOIN memberships m ON m.user_id=a.user_id AND m.workspace_id=? WHERE a.actor_id=?',(ws,actor)).fetchall();assert len(member)==1 and member[0][0]=='human' and member[0][2:]==(1,'owner',1)
  rows=db.execute('SELECT message_id,channel_id,root_id,reply_to_id,actor_id,text,revision,version,deleted FROM messages WHERE workspace_id=? ORDER BY created_ms,message_id',(ws,)).fetchall()
  messages=[{'id':sym('message',mid),'channel':sym('channel',ch),'root':sym('message',root),'replyTo':sym('message',reply),'actor':sym('actor',aid),'text':text,'revision':rev,'version':ver,'deleted':bool(dead)} for mid,ch,root,reply,aid,text,rev,ver,dead in rows]
  events=db.execute('SELECT seq,event_id,kind,actor_id,occurred_ms,subject_type,subject_id,data_json FROM events WHERE workspace_id=? ORDER BY seq',(ws,)).fetchall();assert [e[0] for e in events]==list(range(h[1]+1,h[0]+1))
  projected=[]
  for seq,eventid,kind,aid,ms,subject_type,subject,payload in events:
   data=strict(payload);safe={k:v for k,v in data.items() if k in ('revision','version','state','deleted') and isinstance(v,(int,bool,str))}
   # payload digest is a run-local symbol, not content reconstruction.
   projected.append({'seq':seq,'id':sym('event',eventid),'kind':kind,'actor':sym('actor',aid),'occurredMs':ms,'subjectType':subject_type,'subject':sym('message' if subject_type in ('message','task') else 'subject',subject),'data':safe,'payloadSymbol':sym('payload',hashlib.sha256(payload.encode()).hexdigest())})
  receipts=db.execute('SELECT actor_id,operation,idempotency_key,request_digest,result_ref FROM idempotency WHERE workspace_id=? ORDER BY operation,idempotency_key',(ws,)).fetchall()
  receipts=[{'actor':sym('actor',aid),'operation':op,'key':sym('key',key),'digestSymbol':sym('digest',dg),'result':sym('message',ref)} for aid,op,key,dg,ref in receipts]
  search=db.execute('SELECT message_id,terms,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id',(ws,)).fetchall()
  search=[{'message':sym('message',mid),'termSymbol':sym('search',hashlib.sha256(terms.encode()).hexdigest()),'updatedMs':ms} for mid,terms,ms in search]
  tasks=[]
  for mid,state,epoch,actor,digest,until,result in db.execute('SELECT root_message_id,state,epoch,claim_actor_id,claim_token_digest,claim_until_ms,result FROM tasks WHERE workspace_id=? ORDER BY root_message_id',(ws,)):
   tokens={hashlib.sha256(k.encode()).hexdigest():v for k,v in maps.get('token',{}).items()}
   assert digest is None or digest in tokens,'unknown claim digest; no raw credential emitted'
   tasks.append({'message':sym('message',mid),'state':state,'epoch':epoch,'claimActor':sym('actor',actor),'claimToken':tokens.get(digest),'untilMs':until,'result':result})
  if message_v2:
   # Export only the isolated synthetic corpus and symbolic identities.
   channel_rows=db.execute('SELECT channel_id,path,visibility FROM channels WHERE workspace_id=? ORDER BY path',(ws,)).fetchall()
   channels=[{'id':sym('channel',cid),'path':path,'visibility':visibility} for cid,path,visibility in channel_rows]
   thread_roots={thread:sym('message',mid) for mid,thread in db.execute('SELECT message_id,thread_id FROM messages WHERE workspace_id=? AND root_id IS NULL',(ws,))}
   assert len(thread_roots)==sum(x['root'] is None for x in messages),'duplicate root thread identity'
   owner_id=member[0][1]
   attrs=db.execute('SELECT m.message_id,m.thread_id,m.credential_id,m.grant_id,m.on_behalf_of_user_id,c.actor_id,c.kind,b.credential_id FROM messages m JOIN credentials c ON c.credential_id=m.credential_id LEFT JOIN browser_sessions b ON b.credential_id=c.credential_id WHERE m.workspace_id=?',(ws,)).fetchall()
   byid={m['id']:m for m in messages};assert len(attrs)==len(byid)
   for mid,thread,credential,grant,behalf,credential_actor,kind,session in attrs:
    m=byid[sym('message',mid)];m['thread']=thread_roots.get(thread)
    m['attribution']={'credentialSymbol':sym('credential',credential),'credentialKind':kind,'credentialActor':sym('actor',credential_actor),'hasBrowserSession':session==credential,'grantAbsent':grant is None,'onBehalfAbsent':behalf is None,'onBehalfIsOwner':behalf==owner_id}
   full_events=db.execute('SELECT seq,channel_id,data_json FROM events WHERE workspace_id=? ORDER BY seq',(ws,)).fetchall()
   for ev,(seq,cid,raw_payload) in zip(projected,full_events,strict=True):
    assert ev['seq']==seq;data=strict(raw_payload);ev['channel']=sym('channel',cid)
    if 'rootId' in data:ev['data']['rootId']=sym('message',data['rootId'])
    if 'parentId' in data:ev['data']['parentId']=sym('message',data['parentId'])
    ev['payloadFields']=sorted(data)
   # Synthetic request content fingerprint, never an auth credential digest.
   receipt_hashes=db.execute('SELECT actor_id,operation,idempotency_key,request_digest FROM idempotency WHERE workspace_id=? ORDER BY operation,idempotency_key',(ws,)).fetchall()
   for rr,(aid,op,key,dg) in zip(receipts,receipt_hashes,strict=True):
    assert rr['actor']==sym('actor',aid) and rr['operation']==op and rr['key']==sym('key',key)
    assert re.fullmatch('[0-9a-f]{64}',dg);rr['syntheticRequestSha256']=dg
   search_rows=db.execute('SELECT message_id,channel_id,terms,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id',(ws,)).fetchall()
   for sr,(mid,cid,terms,ms) in zip(search,search_rows,strict=True):
    assert sr['message']==sym('message',mid) and sr['updatedMs']==ms
    assert len(terms)<=4096 and re.fullmatch(r'(?:t[0-9a-f]+(?: t[0-9a-f]+)*)?',terms)
    sr['channel']=sym('channel',cid);sr['syntheticLiteralTerms']=terms
  migrations=db.execute('SELECT version,driver,checksum FROM schema_migrations ORDER BY version').fetchall()
 return {'scope':('privileged independent read-only repeatable-read PostgreSQL transaction, not public event delivery' if pg_reader else 'privileged independent query-only SQLite transaction, not public event delivery'),'head':h[0],'floor':h[1],'lastWall':h[2],'authEpoch':h[3],'owner':{'principal':1,'actor':11,'role':'owner','active':True},'messages':messages,'tasks':tasks,'eventLog':projected,'receipts':receipts,'searchProjection':search,'migrations':migrations,**({'channels':channels} if message_v2 else {}),**({'pgReadback':provenance} if pg_reader else {})}

def static_tree_sha(root):
 h=hashlib.sha256();files=sorted(root.rglob('*'));total=0
 for f in files:
  assert not f.is_symlink() and (f.is_file() or f.is_dir())
  if f.is_file():
   total+=f.stat().st_size;assert total<=128*1024*1024
   h.update((f.relative_to(root).as_posix()+'\0'+sha(f)+'\n').encode())
 return h.hexdigest()

def main():
 p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--scenario',choices=SCENARIOS,required=True);p.add_argument('--node',default='node');p.add_argument('--timeout',type=int,default=120)
 p.add_argument('--backend',choices=('sqlite','postgres'),default='sqlite');p.add_argument('--pg-native',type=P);p.add_argument('--client',choices=('browser','http'),default='browser');p.add_argument('--build-dir',type=P,help='trusted independent CI build artifact directory');p.add_argument('--binary',type=P,help='diagnostic binary only');p.add_argument('--binary-sha256',help='diagnostic producer-pinned digest');p.add_argument('--web-directory',type=P,help='diagnostic built static UI directory')
 a=p.parse_args();browser=a.client=='browser';task=a.scenario=='task-lifecycle';restart_v2=a.scenario=='restart-readback';browser_message=browser and a.scenario in ('message-roundtrip','restart-readback');browser_task=browser and task;message_v2=browser_message or browser_task or not browser and not task;assert (a.backend=='sqlite' and a.pg_native is None) or (a.backend=='postgres' and a.pg_native and message_v2),'only selected PostgreSQL message/restart scenarios supported';repo=a.checkout.resolve();out=a.out.resolve();scratch=a.scratch.resolve()
 assert re.fullmatch('[0-9a-f]{40}',a.revision);assert subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision
 assert subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()==''
 assert not out.is_relative_to(repo) and not scratch.is_relative_to(repo),'capture output must be outside checkout'
 assert not out.exists() or not any(out.iterdir()),'output directory must be fresh';out.mkdir(parents=True,exist_ok=True);scratch.mkdir(parents=True,exist_ok=True)
 release=a.build_dir is not None
 if release:
  assert a.binary is None and a.web_directory is None and a.binary_sha256 is None
  assert os.environ.get('GITHUB_ACTIONS')=='true','local invocation cannot issue release manifest'
  build=a.build_dir.resolve();m=strict((build/'manifest.json').read_bytes());runId=int(os.environ['GITHUB_RUN_ID']);runAttempt=int(os.environ['GITHUB_RUN_ATTEMPT']);assert m['kind']=='build' and m['jobName']=='fresh-build' and m['status']=='pass' and m['repository']=='ogdakke/plasma'
  assert all(m[k]==a.revision for k in ('productSha','verificationSha','checkoutSha')) and m['runId']==runId and m['runAttempt']==runAttempt
  binmeta=m['products']['native-release'];assert binmeta['kind']=='native-release';binary=artifact(build,binmeta['path']);binary_sha=binmeta['sha256'];exact(binary,binary_sha)
  if browser:
   webmeta=m['products']['browser-static'];assert webmeta['kind']=='browser-static';webarchive=artifact(build,webmeta['path']);exact(webarchive,webmeta['sha256'])
  spec=importlib.util.spec_from_file_location('fresh_gate',repo/'verification/fresh/gate.py');gate=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gate;spec.loader.exec_module(gate);contracts,pins,toolchain=gate.pins_for(repo);assert m['contracts']==contracts and m['pins']==pins and m['toolchain']==toolchain
 else:
  assert a.binary and a.binary_sha256 and (not browser or a.web_directory);binary=a.binary.resolve();binary_sha=a.binary_sha256;exact(binary,binary_sha)
  contracts={k:sha(repo/v) for k,v in TRACE_CONTRACTS.items()};pins={};toolchain={}
 runtime=P(os.environ.get('F14_PLAYWRIGHT_ROOT',repo/'web')).resolve()
 if browser:
  for f in ('package.json','package-lock.json'):assert sha(runtime/f)==sha(repo/'web'/f),'browser dependency pin mismatch'
 sys.path.insert(0,str(repo/'tests/perf'));import bench
 trace_toolchain='Blood 0.0.26 supplied immutable native artifact; '+('actual Playwright Chromium browser' if browser else 'actual Python signed HTTP client (not browser)')+'; signed synthetic A2 Google transport; '+('PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction' if a.backend=='postgres' else 'SQLite/local')+'; no production clock override';trace_toolchain+=('; '+a.scenario+' v2 per-operation independent DB readback' if message_v2 else '')
 verification_sha=a.revision if release else subprocess.check_output(['git','-C',str(P(__file__).parent),'rev-parse','HEAD'],text=True).strip()
 runid=f'f14-{"postgres-" if a.backend=="postgres" else ""}{a.client}-{a.scenario}-{uuid.uuid4().hex}'
 header={'version':1,'runId':runid,'layer':'clientCapture','backend':a.backend,'productSha':a.revision,'binarySha256':binary_sha,'verificationSha':verification_sha,'contractSha256':[[k,contracts[k]] for k in TRACE_CONTRACTS],'toolchain':trace_toolchain}
 records=[]
 def append(r):
  q={**r,'header':header,'sequence':len(records)+1};records.append(q)
 def snapshot_record(label,s,after):append({'kind':'durableReadback','opId':'snapshot-'+label,'operation':'readback','args':{},'observation':s,'knowledge':None,'decisionTime':None,'happensAfter':after,'caller':None})
 def flush(br,start_index,epoch):
  for rr in br.records[start_index:]:
   r=dict(rr);assert r.pop('callerActor')==11
   r['caller']={'principal':1,'actor':11,'authEpoch':r.pop('callerEpoch',epoch)} if r['kind']!='durableReadback' else None;r.pop('callerEpoch',None);append(r)
  return len(br.records)
 os.umask(0o077)
 if a.backend=='postgres':
  from postgres_readback import fixture
  database=fixture(repo,a.pg_native.resolve())
 else:database=contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 with database as (db_env,pg_reader,db_secrets), tempfile.TemporaryDirectory(dir=scratch,prefix='f14-provider-') as pr, tempfile.TemporaryDirectory(dir=scratch,prefix='f14-data-') as dr:
  provider=P(pr);root=P(dr);web=root/'web';web.mkdir()
  if browser:
   if release:web=static_archive(webarchive,web)
   else:shutil.copytree(a.web_directory.resolve(),web,dirs_exist_ok=True,symlinks=False)
   if browser_message or browser_task:
    static_sha=static_tree_sha(web);trace_toolchain+='; browser static tree SHA256='+static_sha+'; browser artifact mode='+('release' if release else 'diagnostic');header['toolchain']=trace_toolchain
  prov=bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.fixture_venv.resolve(),revision=a.revision),provider)
  port=bench.free_port();origin=f'http://127.0.0.1:{port}';env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'HOME':str(root),'BOARD_DATA_DIR':str(root/'data'),**db_env,'BOARD_STORAGE_DRIVER':'local','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_WEB_ROOT':str(web),'BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
  if not browser:env.pop('BOARD_WEB_ROOT')
  bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip();assert re.fullmatch('[A-Za-z0-9_-]{43}',proof)
  dbfile=root/'data'/'board.sqlite3';assert dbfile.is_file() if not pg_reader else not dbfile.exists()
  def snapshot(mark):
   if browser_task:
    from task_capture import observe
    return observe(dbfile,mark,pg_reader,browser=True)
   return observer(dbfile,mark,message_v2,pg_reader)
  def read_epoch(ws):
   with (pg_reader() if pg_reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:return db.execute('SELECT auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,)).fetchone()[0]
  br=None
  try:
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    if browser_message:
     from browser_message import BrowserMessageProtocol
     br=BrowserMessageProtocol(a.node,str(P(__file__).with_name('browser_message.mjs').resolve()),str(repo),origin,proof,root,a.timeout,observer=snapshot,scenario=a.scenario)
     boot=br.control('authenticated');assert re.fullmatch(r'[0-9.]+',boot['browserVersion']) and boot['playwrightVersion']=='1.66.1';assert not release or boot['browserVersion']=='161.0.8219.4','pinned release Chromium mismatch';trace_toolchain+=('; Chromium '+boot['browserVersion']+'; Playwright '+boot['playwrightVersion']);header['toolchain']=trace_toolchain;initial=snapshot(boot);assert initial['messages']==[] and initial['channels']==[];snapshot_record('initial',initial,[]);epoch=initial['authEpoch'];br.epoch=epoch;br.done.append('snapshot-initial');pre=br.run()
    elif browser_task:
     from browser_task import BrowserTaskProtocol
     sys.path.insert(0,str(repo/'verification/Replay'));from task_lifecycle import check_source_pins
     check_source_pins(repo,browser=True)
     br=BrowserTaskProtocol(a.node,str(P(__file__).with_name('browser_task.mjs').resolve()),str(repo),origin,proof,root,a.timeout,observer=snapshot)
     boot=br.control('authenticated');assert re.fullmatch(r'[0-9.]+',boot['browserVersion']) and boot['playwrightVersion']=='1.66.1';assert not release or boot['browserVersion']=='161.0.8219.4','pinned release Chromium mismatch';trace_toolchain+=('; Chromium '+boot['browserVersion']+'; Playwright '+boot['playwrightVersion']);header['toolchain']=trace_toolchain;initial=snapshot(boot);assert initial['messages']==[] and initial['channels']==[];snapshot_record('initial',initial,[]);epoch=initial['authEpoch'];br.epoch=epoch;br.prior=initial;br.done.append('snapshot-initial');pre=br.run()
    elif browser:
     br=BrowserProtocol(a.node,str(P(__file__).with_name('browser.mjs').resolve()),str(repo),origin,proof,root,a.timeout)
     boot=br.control('authenticated');assert re.fullmatch(r'[0-9.]+',boot['browserVersion']) and re.fullmatch(r'[0-9.]+',boot['playwrightVersion']);trace_toolchain+=('; Chromium '+boot['browserVersion']+'; Playwright '+boot['playwrightVersion']);header['toolchain']=trace_toolchain;initial=snapshot(boot);assert initial['messages']==[];snapshot_record('initial',initial,[]);epoch=initial['authEpoch'];br.send('GO')
     pre=br.control('restart')
    else:
     from http_recorder import HttpProtocol
     br=HttpProtocol(bench,port,proof,a.timeout,read_epoch,snapshot,message_v2=message_v2);boot=br.mark();initial=snapshot(boot);assert initial['messages']==[];snapshot_record('initial',initial,[]);epoch=initial['authEpoch']
     if message_v2:br.done.append('snapshot-initial')
     (br.run_task if task else br.run_restart if restart_v2 else br.run)();pre=br.mark()
    before=snapshot(pre);assert before['authEpoch']>=epoch;assert not browser or browser_message or browser_task or before['authEpoch']==epoch,'browser capture authority epoch changed without per-operation observation; inconclusive';pos=flush(br,0,epoch)
    if task:assert len(before['tasks'])==1 and before['tasks'][0]['state']=='completed'
    else:
     assert sorted(x['text'] for x in before['messages'])==sorted(['F14 edited root',('F14 reply · actual Chromium' if browser else 'F14 reply · actual HTTP')]+([] if restart_v2 else ['F14 keyed message']))
     assert len(before['receipts'])>=1 and any(x['kind'].startswith('message.') for x in before['eventLog'])
    snapshot_record('before-restart',before,[r['opId'] for r in records if r['kind']=='response' or message_v2 and r['kind']=='durableReadback'])
   assert proc.returncode==0,'first server failed graceful shutdown'
   append({'kind':'barrier','opId':'restart','operation':'server.restart','args':{},'observation':{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},'knowledge':None,'decisionTime':None,'happensAfter':[r['opId'] for r in records if r['kind']=='response' or message_v2 and r['kind']=='durableReadback'],'caller':None})
   if message_v2:br.done.extend(['snapshot-before-restart','restart'])
   env['BOARD_MIGRATIONS']='check'
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    if browser_message or browser_task:final=br.resume()
    elif browser:br.send('RESUME');final=br.control('complete')
    else:(br.resume_task if task else br.resume_restart if restart_v2 else br.resume)();final=br.mark()
    after=snapshot(final);assert after['authEpoch']==before['authEpoch'];flush(br,pos,before['authEpoch'])
    # Auth/session wall clock is allowed to advance; persisted domain/event/
    # projection/receipt identity remains exact after restart/read.
    for key in ('messages','tasks','eventLog','searchProjection','receipts','head','floor','migrations','owner'):assert after[key]==before[key],key
    snapshot_record('after-restart',after,[r['opId'] for r in records if r['kind']=='response' or message_v2 and r['kind'] in ('durableReadback','barrier')])
   assert proc.returncode==0
  finally:
   if br and browser:br.close()
  assert br and (not browser or br.process.returncode==0)
  if pg_reader:assert not dbfile.exists(),'unexpected SQLite fallback'
  if browser_message or browser_task:assert static_tree_sha(web)==static_sha,'browser static tree changed during capture'
  raw=''.join(json.dumps(r,separators=(',',':'),sort_keys=True)+'\n' for r in records)
  assert all(x not in raw for x in (proof,env['BOARD_GOOGLE_CLIENT_SECRET'],env['BOARD_AUTH_SESSION_KEY'],env['BOARD_AUTH_CURSOR_KEY'],*db_secrets))
  if not browser:assert all(token not in raw for token in br.maps['token'])
  if browser_task:assert len(records)==34 and all(v not in raw for v in br.private);assert before==after
  assert all(r['knowledge']!='inconclusive' for r in records),'inconclusive actual response cannot pass capture'
  trace=out/(a.client+'.jsonl');trace.write_text(raw)
  assert sha(binary)==binary_sha,'binary changed during test'
  if release:
   if browser:exact(webarchive,webmeta['sha256'])
   policy=strict((repo/'verification/fresh/policy.json').read_bytes());caseId='f14.'+a.backend+'.'+a.client+'.'+a.scenario;rule=policy['requiredCaptures'][caseId]
   case={'id':caseId,'scenario':a.scenario,'adapter':rule['adapter'],'adapterVersion':rule['adapterVersion'],'backend':a.backend,'storage':'local','client':a.client,'layer':'clientCapture','artifact':'native-release','artifactSha256':binary_sha,'relatedArtifacts':[{'artifact':'browser-static','sha256':webmeta['sha256']}] if browser else [],'traceRunId':runid,'traceToolchain':trace_toolchain,'trace':trace.name,'traceSha256':sha(trace),'recordCount':len(records),'evidenceClass':'release-artifact','status':'captured','command':shlex.join([sys.executable,*sys.argv])}
   manifest={'schemaVersion':1,'kind':'f14','productSha':a.revision,'verificationSha':a.revision,'checkoutSha':a.revision,'runId':runId,'runAttempt':runAttempt,'repository':'ogdakke/plasma','jobName':'fresh-f14','contracts':contracts,'pins':pins,'toolchain':toolchain,'status':'pass','cases':[case]}
   (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  else:
   (out/'diagnostic.json').write_text(json.dumps({'evidenceClass':'local-diagnostic','productSha':a.revision,'verificationSha':verification_sha,'nativeBinarySha256':binary_sha,'traceSha256':sha(trace),'records':len(records),'provider':prov,'status':'captured-not-release','scenario':a.scenario,'limitations':'signed synthetic fixture only; not trusted same-run CI artifact; raw observation only; F4/F10 normalization pending'},indent=2)+'\n')
  assert subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()==''
  print('F14 actual '+a.client+' observations recorded:',len(records),'records',a.scenario,'release-format' if release else 'local diagnostic')
if __name__=='__main__':main()
