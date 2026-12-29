#!/usr/bin/env python3
"""Selected actual signed HTTP task lifecycle, one isolated current owner.
Records committed CAS clock and event timestamps, plus live non-shortening
renew interval. No instrumented binary, no exact-expiry/race/unknown claim.
Local diagnostic never emits a release-format capture manifest.
"""
from __future__ import annotations
import argparse,contextlib,hashlib,importlib.util,json,os,pathlib,re,secrets,shlex,sqlite3,subprocess,sys,tempfile,uuid
from types import SimpleNamespace
from capture import sha,strict,exact,artifact,TRACE_CONTRACTS
from http_recorder import HttpProtocol
sys.dont_write_bytecode=True
P=pathlib.Path

def observe(dbfile,mark,reader,browser=False):
 maps={k:dict(v) for k,v in mark['identityMap'].items()}
 def sym(kind,v):
  if v is None:return None
  d=maps.setdefault(kind,{});return d.setdefault(v,len(d)+(11 if kind=='actor' else 1))
 ws=mark['workspace'];actor=mark['actorId'];assert sym('workspace',ws)==1 and sym('actor',actor)==11
 with (reader() if reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:
  if not reader:db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
  provenance=db.provenance if reader else None
  def q(sql):return db.execute(sql,(ws,)).fetchall()
  head,floor,wall,epoch=q('SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id=?')[0]
  member=db.execute('SELECT a.kind,a.user_id,a.active,m.role,m.active FROM actors a JOIN memberships m ON m.user_id=a.user_id AND m.workspace_id=? WHERE a.actor_id=?',(ws,actor)).fetchall();assert len(member)==1 and member[0][0]=='human' and member[0][2:]==(1,'owner',1);owner_id=member[0][1]
  channels=[{'id':sym('channel',cid),'path':p,'visibility':v} for cid,p,v in q('SELECT channel_id,path,visibility FROM channels WHERE workspace_id=? ORDER BY path')]
  messages=[]
  for mid,ch,thread,root,reply,aid,text,rev,ver,dead,cred,grant,behalf,ca,ck,session in q('SELECT m.message_id,m.channel_id,m.thread_id,m.root_id,m.reply_to_id,m.actor_id,m.text,m.revision,m.version,m.deleted,m.credential_id,m.grant_id,m.on_behalf_of_user_id,c.actor_id,c.kind,b.credential_id FROM messages m JOIN credentials c ON c.credential_id=m.credential_id LEFT JOIN browser_sessions b ON b.credential_id=c.credential_id WHERE m.workspace_id=? ORDER BY m.message_id'):
   messages.append({'id':sym('message',mid),'channel':sym('channel',ch),'thread':sym('thread',thread),'root':sym('message',root),'replyTo':sym('message',reply),'actor':sym('actor',aid),'text':text,'revision':rev,'version':ver,'deleted':bool(dead),'attribution':{'credentialSymbol':sym('credential',cred),'credentialKind':ck,'credentialActor':sym('actor',ca),'hasBrowserSession':session==cred,'grantAbsent':grant is None,'onBehalfAbsent':behalf is None,'onBehalfIsOwner':behalf==owner_id}})
  tokens={hashlib.sha256(k.encode()).hexdigest():v for k,v in maps['token'].items()};tasks=[]
  for mid,owner,by,assigned,state,gen,ca,dg,until,result,reason,kind in q('SELECT root_message_id,owner_user_id,by_actor_id,assigned_actor_id,state,epoch,claim_actor_id,claim_token_digest,claim_until_ms,result,reason,blocked_kind FROM tasks WHERE workspace_id=? ORDER BY root_message_id'):
   assert dg is None or dg in tokens,'unknown claim digest'
   tasks.append({'message':sym('message',mid),'ownerIsCurrent':owner==owner_id,'byActor':sym('actor',by),'assigned':sym('actor',assigned),'state':state,'epoch':gen,'claimActor':sym('actor',ca),'claimToken':tokens.get(dg),'untilMs':until,'result':result,'reason':reason,'blockedKind':kind})
  dependencies=[{'task':sym('message',t),'needs':sym('message',n)} for t,n in q('SELECT task_id,depends_on_id FROM task_dependencies WHERE workspace_id=? ORDER BY task_id,depends_on_id')]
  events=[]
  for seq,eid,kind,ch,aid,ms,stype,subject,raw,policy in q('SELECT seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref FROM events WHERE workspace_id=? ORDER BY seq'):
   data=strict(raw);assert type(data) is dict and set(data)<={'rootId','parentId','state','version'}
   for k in ('rootId','parentId'):
    if k in data:data[k]=sym('message',data[k])
   events.append({'seq':seq,'id':sym('event',eid),'kind':kind,'channel':sym('channel',ch),'actor':sym('actor',aid),'occurredMs':ms,'subjectType':stype,'subject':sym('message',subject),'data':data,'policyMatchesChannel':policy==ch})
  search=[{'message':sym('message',mid),'channel':sym('channel',ch),'terms':terms,'updatedMs':ms} for mid,ch,terms,ms in q('SELECT message_id,channel_id,terms,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id')]
  receipts=[]
  expected_digest=hashlib.sha256(json.dumps(['task.create','new','f14-live','F14 task lifecycle','[]','null',''],separators=(',',':')).encode()).hexdigest()
  for aid,op,key,dg,ref in q('SELECT actor_id,operation,idempotency_key,request_digest,result_ref FROM idempotency WHERE workspace_id=?'):
   assert browser and op=='post.create' and dg==expected_digest and key in maps['key'],'unexpected task request digest/key'
   receipts.append({'actor':sym('actor',aid),'operation':op,'key':sym('key',key),'digest':dg,'result':sym('message',ref)})
  migrations=db.execute('SELECT version,driver,checksum FROM schema_migrations ORDER BY version').fetchall()
  assert all(re.fullmatch(r'(?:t[0-9a-f]+(?: t[0-9a-f]+)*)?',d['terms']) for d in search)
  assert [e['seq'] for e in events]==list(range(floor+1,head+1))
 return {'scope':'privileged independent task snapshot, not public event delivery','head':head,'floor':floor,'lastWall':wall,'authEpoch':epoch,'owner':{'principal':1,'actor':11,'role':'owner','active':True},'channels':channels,'messages':messages,'tasks':tasks,'dependencies':dependencies,'eventLog':events,'searchProjection':search,'receiptCount':len(receipts),**({'receipts':receipts} if browser else {}),'migrations':migrations,**({'pgReadback':provenance} if reader else {})}

def main():
 p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--backend',choices=('sqlite','postgres'),required=True);p.add_argument('--pg-native',type=P);p.add_argument('--build-dir',type=P);p.add_argument('--binary',type=P);p.add_argument('--binary-sha256');p.add_argument('--timeout',type=int,default=120);a=p.parse_args()
 repo=a.checkout.resolve();out=a.out.resolve();scratch=a.scratch.resolve();assert not out.is_relative_to(repo) and not scratch.is_relative_to(repo);assert not out.exists();os.umask(0o077);out.mkdir(parents=True);scratch.mkdir(parents=True,exist_ok=True)
 assert re.fullmatch('[a-f0-9]{40}',a.revision) and subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision and not subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()
 # Exact reviewed material CAS/event source pins from the immutable product.
 timepins=strict((P(__file__).resolve().parents[2]/'Replay/task-time-source-pins.json').read_bytes());assert len(timepins)==8 and all(re.fullmatch(r'src/(?:db/(?:sqlite|postgres)/(?:tasks|transaction|events)\.blood|tasks/tasks\.blood|events/log/tasks\.blood)',k) and sha(repo/k)==v for k,v in timepins.items()),'reviewed CAS/time/event source changed'
 release=a.build_dir is not None
 if release:
  assert not a.binary and not a.binary_sha256 and os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('GITHUB_SHA')==a.revision and os.environ.get('GITHUB_REPOSITORY')=='ogdakke/plasma' and os.environ.get('GITHUB_REF')=='refs/heads/main'
  build=a.build_dir.resolve();m=strict((build/'manifest.json').read_bytes());run_id=int(os.environ['GITHUB_RUN_ID']);attempt=int(os.environ['GITHUB_RUN_ATTEMPT']);assert m['kind']=='build' and m['jobName']=='fresh-build' and m['status']=='pass' and m['repository']=='ogdakke/plasma' and m['runId']==run_id and m['runAttempt']==attempt and all(m[k]==a.revision for k in ('productSha','verificationSha','checkoutSha'))
  meta=m['products']['native-release'];assert meta['kind']=='native-release';binary=artifact(build,meta['path']);binary_sha=meta['sha256'];exact(binary,binary_sha)
  spec=importlib.util.spec_from_file_location('fresh_gate',repo/'verification/fresh/gate.py');gate=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gate;spec.loader.exec_module(gate);contracts,pins,toolchain=gate.pins_for(repo);assert m['contracts']==contracts and m['pins']==pins and m['toolchain']==toolchain
 else:
  assert a.binary and a.binary_sha256;binary=a.binary.resolve();binary_sha=a.binary_sha256;exact(binary,binary_sha);contracts={k:sha(repo/v) for k,v in TRACE_CONTRACTS.items()}
 if a.backend=='postgres':
  assert a.pg_native;from postgres_readback import fixture;database=fixture(repo,a.pg_native.resolve())
 else:assert not a.pg_native;database=contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 sys.path.insert(0,str(repo/'tests/perf'));import bench
 verify_sha=a.revision if release else subprocess.check_output(['git','-C',str(P(__file__).parent),'rev-parse','HEAD'],text=True).strip()
 tag=f'f14-{a.backend}-http-task-lifecycle-{uuid.uuid4().hex}'
 tc='Blood 0.0.26 immutable native artifact; actual Python signed HTTP; isolated '+('PostgreSQL 18.7 TLS/SCRAM' if a.backend=='postgres' else 'SQLite')+'/local; task-lifecycle v2 independent CAS floor/event interval readback; no clock override'
 header={'version':1,'runId':tag,'layer':'clientCapture','backend':a.backend,'productSha':a.revision,'binarySha256':binary_sha,'verificationSha':verify_sha,'contractSha256':[[k,contracts[k]] for k in TRACE_CONTRACTS],'toolchain':tc}
 rows=[]
 def append(r):rows.append({**r,'header':header,'sequence':len(rows)+1})
 def snap(label,obj,after):append({'kind':'durableReadback','opId':'snapshot-'+label,'operation':'readback','args':{},'observation':obj,'knowledge':None,'decisionTime':None,'happensAfter':after,'caller':None})
 def flush(br,start):
  for rr in br.records[start:]:
   r=dict(rr);assert r.pop('callerActor')==11;epoch=r.pop('callerEpoch');r['caller']={'principal':1,'actor':11,'authEpoch':epoch} if r['kind']!='durableReadback' else None;append(r)
  return len(br.records)
 with database as (db_env,reader,secrets_db), tempfile.TemporaryDirectory(dir=scratch,prefix='task-data-') as td,tempfile.TemporaryDirectory(dir=scratch,prefix='task-provider-') as pd:
  root=P(td);provider=P(pd);bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.fixture_venv.resolve(),revision=a.revision),provider)
  port=bench.free_port();origin=f'http://127.0.0.1:{port}';env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'HOME':str(root),'BOARD_DATA_DIR':str(root/'data'),**db_env,'BOARD_MODE':'single','BOARD_STORAGE_DRIVER':'local','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
  bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip();assert re.fullmatch('[A-Za-z0-9_-]{43}',proof)
  dbfile=root/'data/board.sqlite3';assert dbfile.is_file() if not reader else not dbfile.exists()
  def read_epoch(ws):
   with (reader() if reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:return db.execute('SELECT auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,)).fetchone()[0]
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   br=HttpProtocol(bench,port,proof,a.timeout,read_epoch,lambda mark:observe(dbfile,mark,reader),message_v2=True);initial=observe(dbfile,br.mark(),reader);assert not initial['messages'] and not initial['tasks'];snap('initial',initial,[]);br.done.append('snapshot-initial');br.run_task();before=observe(dbfile,br.mark(),reader);pos=flush(br,0);snap('before-restart',before,list(br.done));br.done.append('snapshot-before-restart')
  assert proc.returncode==0
  append({'kind':'barrier','opId':'restart','operation':'server.restart','args':{},'observation':{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},'knowledge':None,'decisionTime':None,'happensAfter':list(br.done),'caller':None});br.done.append('restart')
  env['BOARD_MIGRATIONS']='check'
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   br.resume_task();flush(br,pos);after=observe(dbfile,br.mark(),reader);assert before==after;snap('after-restart',after,list(br.done))
  assert proc.returncode==0 and (not reader or not dbfile.exists())
  # Record exact material CAS event times from durable same-transaction events,
  # and a justified interval for the unchanged renewal. No denial timestamp
  # is invented; wrong proofs reject independently of decision time.
  snapshots={r['opId']:r['observation'] for r in rows if r['kind']=='durableReadback'}
  for r in rows:
   if r['kind']!='response' or r['opId'] not in ('op3','op4','op6','op7','op9'):continue
   n=int(r['opId'][2:]);prior=snapshots['readback-op'+str(n-1)];now=snapshots['readback-'+r['opId']]
   if n==4:lo,hi=prior['lastWall'],now['lastWall'];assert hi>=lo and now['eventLog']==prior['eventLog'] and now['tasks'][0]['untilMs']>hi+30000
   else:lo=hi=now['eventLog'][-1]['occurredMs'];assert lo==now['lastWall'] and lo>=prior['lastWall'] and len(now['eventLog'])==len(prior['eventLog'])+1
   r['decisionTime']={'lower':lo,'upper':hi}
  raw=''.join(json.dumps(r,separators=(',',':'),sort_keys=True)+'\n' for r in rows);assert all(x not in raw for x in (proof,env['BOARD_GOOGLE_CLIENT_SECRET'],env['BOARD_AUTH_SESSION_KEY'],env['BOARD_AUTH_CURSOR_KEY'],*secrets_db,*br.maps['token']));assert len(rows)==34
  trace=out/'http.jsonl';trace.write_text(raw);exact(binary,binary_sha)
  if release:
   policy=strict((repo/'verification/fresh/policy.json').read_bytes());case_id=f'f14.{a.backend}.http.task-lifecycle';rule=policy['requiredCaptures'][case_id]
   case={'id':case_id,'scenario':'task-lifecycle','adapter':rule['adapter'],'adapterVersion':rule['adapterVersion'],'backend':a.backend,'storage':'local','client':'http','layer':'clientCapture','artifact':'native-release','artifactSha256':binary_sha,'relatedArtifacts':[],'traceRunId':tag,'traceToolchain':tc,'trace':trace.name,'traceSha256':sha(trace),'recordCount':len(rows),'evidenceClass':'release-artifact','status':'captured','command':shlex.join([sys.executable,*sys.argv])}
   manifest={'schemaVersion':1,'kind':'f14','productSha':a.revision,'verificationSha':a.revision,'checkoutSha':a.revision,'runId':run_id,'runAttempt':attempt,'repository':'ogdakke/plasma','jobName':'fresh-f14','contracts':contracts,'pins':pins,'toolchain':toolchain,'status':'pass','cases':[case]};(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  else:(out/'diagnostic.json').write_text(json.dumps({'evidenceClass':'local-diagnostic-not-release','productSha':a.revision,'verificationSha':verify_sha,'nativeBinarySha256':binary_sha,'traceSha256':sha(trace),'records':len(rows),'backend':a.backend,'scope':'selected actual signed lease lifecycle; material CAS clock event observations; bounded renewal, no expiry race'},indent=2)+'\n')
 print(f'Actual task lifecycle {a.backend}: {len(rows)} raw records; '+('release-format capture' if release else 'local diagnostic'))
if __name__=='__main__':main()
