#!/usr/bin/env python3
"""Selected F14 SQLite and PostgreSQL HTTP message-roundtrip raw→exact Lean witness.
No unknown commits or fabricated observations. Outer fresh join separately
validates trusted same-run release artifact provenance. Local model verdict
is not an implementation-wide or release acceptance claim.
"""
from __future__ import annotations
import argparse,hashlib,json,pathlib,re,subprocess
from projection_format import literal_variant,V8_FIELDS,literal_row_matches
P=pathlib.Path
CASE='f14.sqlite.http.message-roundtrip'
PG_CASE='f14.postgres.http.message-roundtrip'
RESTART_SQLITE='f14.sqlite.http.restart-readback'
RESTART_PG='f14.postgres.http.restart-readback'
REASON='selected_current_owner_serial_message_roundtrip_exact_db_readback_v2'
PG_REASON='selected_current_owner_serial_message_roundtrip_exact_pg_readback_v2'
BACKENDS={CASE:'sqlite',PG_CASE:'postgres',RESTART_SQLITE:'sqlite',RESTART_PG:'postgres'}
REASONS={CASE:REASON,PG_CASE:PG_REASON,RESTART_SQLITE:'selected_sqlite_restart_before_retry_exact_db_readback_v2',RESTART_PG:'selected_postgres_restart_before_retry_exact_db_readback_v2'}
RESTART_CASES={RESTART_SQLITE,RESTART_PG}
PG_READBACK={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
C2='3e388898132c93a4783dbb8a988f11ab0390567c54b8ff38cb17cfc0810a006a'
C8='e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26'
TRACE_PINS={'C2':C2,'C3':'d6f8933986d73882b138b9b4d6aecfeaa465a70b00f04403da25d50ada4e004e','C4':'4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb','C6':'28413700ede39da08e2c146e793a80309fdadc812b7db8384e69bed9209dc6bc','C8':C8}
TRACE_FIELDS={'header','sequence','kind','opId','caller','operation','args','observation','knowledge','decisionTime','happensAfter'}
HEADER_FIELDS={'version','runId','layer','backend','productSha','binarySha256','verificationSha','contractSha256','toolchain'}
SNAP_FIELDS={'scope','head','floor','lastWall','authEpoch','owner','channels','messages','tasks','eventLog','receipts','searchProjection','migrations'}
MSG_FIELDS={'id','channel','root','replyTo','actor','text','revision','version','deleted'}
SQL_MSG_FIELDS=MSG_FIELDS|{'thread','attribution'}
OWNER={'principal':1,'actor':11,'role':'owner','active':True}
ATTR={'credentialActor':11,'credentialKind':'browser-session','credentialSymbol':1,'grantAbsent':True,'hasBrowserSession':True,'onBehalfAbsent':True,'onBehalfIsOwner':False}
OPS=['channel.create','message.create','message.reply','message.create','message.create','message.create','message.edit','message.edit','messages.read']
RESTART_OPS=['channel.create','message.create','message.reply','message.edit','messages.read','message.create','message.create','message.edit','messages.read']
class Rejected(ValueError):pass

def require(c,reason):
 if not c:raise Rejected(reason)
def current_projection(migrations,backend):
 try:return literal_variant(migrations,backend)
 except ValueError as exc:raise Rejected(str(exc)) from exc
def current_projection_matches(row,text):
 try:return literal_row_matches(row,text)
 except ValueError as exc:raise Rejected(str(exc)) from exc
def nat(v):return type(v) is int and v>=0
def pos(v):return nat(v) and v>0
def hexsha(v,n=64):return isinstance(v,str) and re.fullmatch('[a-f0-9]{%s}'%n,v) is not None
CHANNEL_CREATE_V4='; channel-create-wire=201-created-true-v4'
def channel_create_toolchain(value):
 # Fresh private join checks actual native runtime artifact digest/version;
 # the replay independently requires exact current/historical wire marker.
 if type(value) is not str:return value,False
 base=re.sub(r'; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8}$','',value)
 if 'channel-create-wire=' not in base:return base,False
 require(base.endswith(CHANNEL_CREATE_V4) and base.count('channel-create-wire=')==1,'unsupported channel creation wire marker')
 return base[:-len(CHANNEL_CREATE_V4)],True

def native_runtime_base_toolchain(value):return channel_create_toolchain(value)[0]

def channel_bootstrap_response(observation,toolchain,base):
 _,current=channel_create_toolchain(toolchain)
 o=fields(observation,base|({'created'} if current else set()),'channel bootstrap response')
 require(same(o['status'],201 if current else 200) and (not current or o['created'] is True),'channel bootstrap wire mismatch')
 return o

def require_channel_v4_projection(records):
 _,current=channel_create_toolchain(records[0]['header']['toolchain'])
 if current:
  for row in records:
   if row['kind']=='durableReadback':
    require(current_projection(row['observation'].get('migrations'),row['header']['backend']),'v4 requires exact V8 projection')

def fields(x,w,reason):require(type(x) is dict and set(x)==set(w),reason);return x
def same(a,b):return canonical(a)==canonical(b)
def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha_bytes(b):return hashlib.sha256(b).hexdigest()
def sha(p):return sha_bytes(p.read_bytes())
def strict(b):
 def pairs(xs):
  out={}
  for k,v in xs:require(k not in out,'duplicate JSON field');out[k]=v
  return out
 def integer(x):require(len(x.lstrip('-'))<=20,'integer bound');return int(x)
 def reject(_):raise Rejected('nonintegral or nonfinite numeric value')
 return json.loads(b,object_pairs_hook=pairs,parse_int=integer,parse_float=reject,parse_constant=reject)
def check_text(t):
 require(isinstance(t,str) and t.strip() and '\x00' not in t and '@' not in t and len(t.encode('utf-16-le'))//2<=10000,'unsupported/invalid text')
 return t

def literal_terms(t):
 # Independent byte regex for documented portable literal-token encoding;
 # not a copy of native scanner; not general Unicode search/ranking proof.
 return ' '.join('t'+m.hex() for m in re.findall(rb'[a-z0-9\x80-\xff]+',t.encode('utf-8').lower()))
def receipt_digest(channel,text):return sha_bytes(json.dumps(['post.create','channel',channel,text],ensure_ascii=False,separators=(',',':')).encode('utf-8'))

def message(m,channel,sql=False):
 fields(m,SQL_MSG_FIELDS if sql else MSG_FIELDS,'message fields mismatch')
 require(all(pos(m[k]) for k in ('id','actor','revision','version')) and m['actor']==11 and m['revision']<=m['version'] and type(m['deleted']) is bool and not m['deleted'],'invalid selected message fields')
 require(m['root'] is None or pos(m['root']),'message root invalid');require(m['replyTo'] is None,'nested reply unsupported');check_text(m['text'])
 if sql:
  require(m['channel']==channel['id'] and type(m['channel']) is int,'SQL channel mismatch')
  require(m['thread']==(m['root'] if m['root'] is not None else m['id']) and type(m['thread']) is int,'independent SQL thread identity mismatch')
  require(same(m['attribution'],ATTR),'independent SQL browser credential attribution mismatch')
 else:require(m['channel']==channel['path'],'HTTP channel mismatch')
 out={k:m[k] for k in MSG_FIELDS};out['channel']=channel['id'];return out

def snapshot(s,channel,epoch,receipts_by_key,prior=None,backend='sqlite',reply_fingerprints=None):
 # Browser-only exact keyed-reply commitment. Legacy HTTP captures require
 # independent normalized channel/text digest and never pass this override.
 reply_fingerprints={} if reply_fingerprints is None else reply_fingerprints
 require(backend in ('sqlite','postgres'),'unsupported database backend')
 pg=backend=='postgres'
 fields(s,SNAP_FIELDS|({'pgReadback'} if pg else set()),'durable snapshot fields mismatch')
 scope='privileged independent read-only repeatable-read PostgreSQL transaction, not public event delivery' if pg else 'privileged independent query-only SQLite transaction, not public event delivery'
 require(s['scope']==scope,'readback origin marker missing')
 if pg:require(same(s['pgReadback'],PG_READBACK),'PostgreSQL TLS/SCRAM/independent readback provenance mismatch')
 require(same(s['owner'],OWNER) and same(s['authEpoch'],epoch),'authority snapshot mismatch')
 require(same(s['channels'],[] if channel is None else [channel]),'durable channel catalog mismatch')
 require(nat(s['lastWall']) and same(s['floor'],0) and nat(s['head']),'retention/clock invalid')
 for k in ('messages','tasks','eventLog','receipts','searchProjection','migrations'):require(type(s[k]) is list,'snapshot collection invalid')
 require(s['tasks']==[] and s['head']==len(s['eventLog']),'unexpected task/head effect')
 require(channel is not None or not any(s[k] for k in ('messages','eventLog','receipts','searchProjection')),'nonempty bootstrap state')
 require(bool(s['migrations']) and all(type(m) is list and len(m)==3 and pos(m[0]) and m[1]==backend and hexsha(m[2]) for m in s['migrations']),'invalid migration observations')
 v8=current_projection(s['migrations'],backend)
 if prior is not None:
  require(s['lastWall']>=prior['lastWall'] and same(s['migrations'],prior['migrations']),'clock floor or migration reversal')
  require(len(s['eventLog'])>=len(prior['eventLog']) and same(s['eventLog'][:len(prior['eventLog'])],prior['eventLog']),'event prefix changed')
 msgs=[message(m,channel,True) for m in s['messages']];ids=[m['id'] for m in msgs]
 require(len(set(ids))==len(ids),'duplicate message ID');msgs.sort(key=lambda m:m['id']);byid={m['id']:m for m in msgs}
 evs=[];last=0;eventids=set();latest={}
 for i,e in enumerate(s['eventLog'],1):
  fields(e,{'seq','id','actor','channel','kind','occurredMs','payloadSymbol','subject','subjectType','data','payloadFields'},'raw event fields mismatch')
  require(same(e['seq'],i) and pos(e['id']) and e['id'] not in eventids and pos(e['payloadSymbol']) and same(e['actor'],11) and channel and same(e['channel'],channel['id']) and e['subjectType']=='message' and pos(e['subject']) and e['subject'] in byid,'event identity/order/authorization invalid')
  eventids.add(e['id']);require(nat(e['occurredMs']) and last<=e['occurredMs']<=s['lastWall'],'event clock order/floor invalid');last=e['occurredMs'];latest[e['subject']]=last
  require(e['kind'] in {'message.created','message.updated'},'unsupported event kind')
  created=e['kind']=='message.created';keys={'rootId','version','parentId' if created else 'revision'};fields(e['data'],keys,'event payload schema mismatch');require(same(e['payloadFields'],sorted(keys)),'event payload extra fields')
  d=e['data'];require(pos(d['rootId']) and pos(d['version']) and d['rootId'] in byid,'event root/version invalid')
  if created:require(d['parentId'] is None or pos(d['parentId']),'event parent invalid')
  else:require(pos(d['revision']),'event revision invalid')
  evs.append({'seq':i,'actor':11,'channel':channel['id'],'subject':e['subject'],'kind':e['kind'],'root':d['rootId'],'parent':d.get('parentId'),'version':d['version'],'revision':d.get('revision')})
 receipt=[];keys=set()
 for r in s['receipts']:
  fields(r,{'actor','operation','key','digestSymbol','result','syntheticRequestSha256'},'receipt fields mismatch')
  k=r['key'];require(r['operation']=='post.create' and same(r['actor'],11) and pos(k) and k not in keys and pos(r['digestSymbol']) and pos(r['result']) and r['result'] in byid and hexsha(r['syntheticRequestSha256']),'receipt identity invalid')
  keys.add(k);require(k in receipts_by_key and channel is not None and r['syntheticRequestSha256']==(reply_fingerprints[k] if k in reply_fingerprints else receipt_digest(channel['path'],receipts_by_key[k])),'receipt digest not bound to observed normalized request')
  receipt.append({'actor':11,'key':k,'result':r['result']})
 receipt.sort(key=lambda r:r['key']);projection=[]
 for q in s['searchProjection']:
  fields(q,V8_FIELDS if v8 else {'message','channel','termSymbol','updatedMs','syntheticLiteralTerms'},'projection fields mismatch')
  mid=q['message'];require(pos(mid) and mid in byid and mid not in projection and (v8 or pos(q['termSymbol'])) and same(q['channel'],channel['id']) and mid in latest and same(q['updatedMs'],latest[mid]),'projection identity/time mismatch')
  require(current_projection_matches(q,byid[mid]['text']) if v8 else q['syntheticLiteralTerms']==literal_terms(byid[mid]['text']),'literal search projection text mismatch');projection.append(mid)
 require(set(projection)==set(ids),'projection completeness mismatch')
 return {'messages':msgs,'events':evs,'receipts':receipt,'projection':sorted(projection)}

def observe(inv,res,channel,seen_keys):
 args=inv['args'];op=inv['operation'];o=res['observation'];base={'scope','status','privilegedAuthEpochAfter'}
 require(o.get('scope')=='actual signed HTTP response' and same(o.get('privilegedAuthEpochAfter'),res['caller']['authEpoch']),'HTTP context mismatch')
 common={'workspace','method','resource'};require(same(args.get('workspace'),1) and args.get('resource')=='messages','wrong workspace/resource')
 status=o.get('status');require(type(status) is int and status in (200,409),'unknown/unsupported response outcome');require(res['knowledge']==('success' if status==200 else 'denial'),'response knowledge mismatch')
 if op=='message.create':
  fields(args,common|{'channel','text'}|({'symbolicRequestKey'} if 'symbolicRequestKey' in args else set()),'post argument shape')
  require(args['method']=='POST' and args['channel']==channel['path'],'post wrong channel/method');text=check_text(args['text']);key=args.get('symbolicRequestKey');require(key is None or pos(key),'bad symbolic key');allocated=None
  if status==200:
   fields(o,base|{'message'},'post success shape');m=message(o['message'],channel);obs={'written':{'message':m}}
   if key is None or key not in seen_keys:allocated=m['id']
  else:
   fields(o,base|{'error'},'post denial shape');require(same(o['error'],{'code':'duplicate_id'}),'post wrong error');obs='duplicateId'
  if key is not None and key not in seen_keys and status==200:seen_keys[key]=text
  return {'post':{'key':key,'text':text,'allocated':allocated}},obs
 if op=='message.reply':
  fields(args,common|{'root','text'},'reply argument shape');require(args['method']=='POST' and pos(args['root']) and status==200,'unsupported reply outcome')
  fields(o,base|{'message'},'reply success shape');m=message(o['message'],channel)
  return {'reply':{'root':args['root'],'text':check_text(args['text']),'allocated':m['id']}},{'written':{'message':m}}
 if op=='message.edit':
  fields(args,common|{'id','action','text','revision'},'edit argument shape');require(args['method']=='POST' and args['action']=='edit' and pos(args['id']) and pos(args['revision']),'unsupported edit input')
  if status==200:
   fields(o,base|{'message'},'edit success shape');obs={'written':{'message':message(o['message'],channel)}}
  else:
   fields(o,base|{'error'},'edit denial shape');require(same(o['error'],{'code':'revision_conflict'}),'edit wrong error');obs='revisionConflict'
  return {'edit':{'id':args['id'],'revision':args['revision'],'text':check_text(args['text'])}},obs
 if op=='messages.read':
  fields(args,common|{'id'},'read argument shape');require(args['method']=='GET' and pos(args['id']) and status==200,'unsupported thread read')
  fields(o,base|{'message','replies'},'thread read shape');require(type(o['replies']) is list,'reply list invalid');root=message(o['message'],channel);replies=[message(r,channel) for r in o['replies']]
  return {'read':{'id':args['id']}},{'thread':{'root':root,'replies':replies}}
 raise Rejected('unsupported operation')

def load_trace(path,case=CASE):
 require(case in BACKENDS,'unsupported case');backend=BACKENDS[case];scenario='restart-readback' if case in RESTART_CASES else 'message-roundtrip'
 data=path.read_bytes();require(0<len(data)<=1024*1024,'selected trace bound')
 lines=data.splitlines();require(len(lines)==31 and all(0<len(l)<=128*1024 for l in lines),'mandatory per-operation capture count missing')
 records=[strict(l) for l in lines];header=fields(records[0].get('header'),HEADER_FIELDS,'trace header')
 require(same(header['version'],1) and header['backend']==backend and header['layer']=='clientCapture' and hexsha(header['productSha'],40) and hexsha(header['verificationSha'],40) and hexsha(header['binarySha256']) and isinstance(header['runId'],str) and header['runId'].startswith(('f14-postgres-http-' if backend=='postgres' else 'f14-http-')+scenario+'-'),'trace header invalid')
 require(isinstance(header['toolchain'],str) and 'actual Python signed HTTP client (not browser)' in header['toolchain'] and scenario+' v2 per-operation independent DB readback' in header['toolchain'],'unsupported capture adapter')
 if backend=='postgres':require('PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction' in header['toolchain'],'PostgreSQL capture marker missing')
 pins=header['contractSha256'];require(type(pins) is list and len(pins)==len(TRACE_PINS) and all(type(p) is list and len(p)==2 and p[0] in TRACE_PINS and hexsha(p[1]) for p in pins) and dict(pins)==TRACE_PINS,'unsupported contract pin')
 complete=set();opids=set();waiting=None
 for i,r in enumerate(records,1):
  fields(r,TRACE_FIELDS,'trace row fields');require(same(r['header'],header) and same(r['sequence'],i) and r['decisionTime'] is None,'trace order or unsupported decision time')
  oid=r['opId'];kind=r['kind'];require(isinstance(oid,str) and bool(oid) and kind in ('invocation','response','durableReadback','barrier') and type(r['args']) is dict and type(r['observation']) is dict,'trace kind/args invalid')
  pred=r['happensAfter'];require(type(pred) is list and all(isinstance(p,str) for p in pred) and len(pred)==len(set(pred)) and set(pred)<=complete and oid not in pred,'causal predecessor not complete')
  if kind=='invocation':
   require(waiting is None and oid not in opids and oid not in complete and r['knowledge'] is None and r['observation']=={},'duplicate/overlapping invocation')
   fields(r['caller'],{'principal','actor','authEpoch'},'invocation caller');require(same(r['caller']['principal'],1) and same(r['caller']['actor'],11) and pos(r['caller']['authEpoch']),'unexpected actor');waiting=r;opids.add(oid)
  elif kind=='response':
   require(waiting is not None and oid==waiting['opId'] and r['operation']==waiting['operation'] and same(r['caller'],waiting['caller']) and r['args']=={} and pred==[] and r['knowledge'] in ('success','denial'),'response operation/caller/knowledge mismatch');complete.add(oid);waiting=None
  else:
   require(waiting is None and oid not in complete and oid not in opids and r['caller'] is None and r['knowledge'] is None and r['args']=={} and bool(r['observation']),'invalid independent readback/barrier');complete.add(oid)
 require(waiting is None,'unpaired invocation');require_channel_v4_projection(records);return records

def build_witness(trace,case=CASE):
 require(case in BACKENDS,'unsupported case');backend=BACKENDS[case];rows=load_trace(trace,case);initial=rows[0];require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==[],'missing initial readback')
 epoch=initial['observation'].get('authEpoch');require(pos(epoch),'invalid initial epoch');empty=snapshot(initial['observation'],None,epoch,{},backend=backend)
 prior=initial['observation'];seen_keys={};records=[];completed=['snapshot-initial'];idx=1;channel=None;before_state=None;raw_ops=[]
 restarted=case in RESTART_CASES
 for i,op in enumerate(RESTART_OPS if restarted else OPS):
  if i==(4 if restarted else 8):
   before=rows[idx];barrier=rows[idx+1];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(completed),'missing before-restart readback or causal chain')
   before_state=snapshot(before['observation'],channel,epoch,seen_keys,prior,backend);require(same(before_state,records[-1]['readback']),'state changed before restart');prior=before['observation'];completed.append(before['opId'])
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(completed) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual graceful restart barrier missing');completed.append('restart')
  inv,res,rb=rows[idx:idx+3];idx+=3;oid=f'op{i+1}'
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==op and same(inv['caller'],{'principal':1,'actor':11,'authEpoch':epoch}) and set(inv['happensAfter'])==set(completed),'mandatory ordered operation missing')
  require(res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'independent per-operation snapshot missing')
  if i==0:
   args=fields(inv['args'],{'workspace','method','resource','channel'},'channel bootstrap args');o=channel_bootstrap_response(res['observation'],res['header']['toolchain'],{'scope','status','channel','privilegedAuthEpochAfter'})
   require(same(args['workspace'],1) and args['method']=='POST' and args['resource']=='channels' and isinstance(args['channel'],str) and bool(re.fullmatch('[a-z0-9][a-z0-9_-]*',args['channel'])) and res['knowledge']=='success' and o['scope']=='actual signed HTTP response','invalid bootstrap')
   ch=fields(o['channel'],{'id','path'},'bootstrap channel identity');require(pos(ch['id']) and ch['path']==args['channel'] and same(o['privilegedAuthEpochAfter'],epoch+1),'bootstrap epoch/channel mismatch')
   channel={'id':ch['id'],'path':ch['path'],'visibility':'workspace'};epoch+=1;require(same(snapshot(rb['observation'],channel,epoch,seen_keys,prior,backend),empty),'bootstrap introduced message effects')
  else:
   cmd,obs=observe(inv,res,channel,seen_keys);snap=snapshot(rb['observation'],channel,epoch,seen_keys,prior,backend)
   records.append({'command':cmd,'observed':obs,'readback':snap});raw_ops.append((cmd,obs))
  prior=rb['observation'];completed.extend([oid,rb['opId']])
 # All required scenario operations must actually occur; an arbitrary legal
 # history is insufficient to discharge this exact case.
 if restarted:
  # The distinct scenario has the material edit before restart; read, same-key
  # recovery, conflicting key, stale revision, final read occur after restart.
  a,b,c,d,e,f,g,h=raw_ops
  root=a[0]['post'];reply=b[0]['reply'];edit=c[0]['edit'];r1=d[0]['read'];retry=e[0]['post'];conflict=f[0]['post'];stale=g[0]['edit'];r2=h[0]['read']
  require(pos(root['key']) and root['allocated'] is not None and reply['root']==root['allocated'],'keyed root/direct reply missing')
  require(edit['id']==stale['id']==r1['id']==r2['id']==root['allocated'] and edit['revision']==stale['revision'] and edit['text']!=root['text'] and stale['text']!=edit['text'] and isinstance(c[1],dict) and g[1]=='revisionConflict','material edit or stale denial missing')
  require(root['key']==retry['key']==conflict['key'] and root['text']==retry['text'] and root['text']!=conflict['text'] and retry['allocated'] is None and conflict['allocated'] is None and same(e[1],c[1]) and f[1]=='duplicateId','post-restart exact key recovery/conflict missing')
  require(isinstance(d[1],dict) and same(d[1],h[1]),'post-restart authoritative reads differ')
 else:
  a,b,c,d,e,f,g,h=raw_ops
  require(a[0]['post']['key'] is None and a[0]['post']['allocated'] is not None and b[0]['reply']['root']==a[0]['post']['allocated'],'root/direct reply case missing')
  pc,pd,pe=c[0]['post'],d[0]['post'],e[0]['post'];require(pos(pc['key']) and pc['allocated'] is not None and pc['key']==pd['key']==pe['key'] and pc['text']==pd['text'] and pc['text']!=pe['text'] and pd['allocated'] is None and pe['allocated'] is None and isinstance(c[1],dict) and same(c[1],d[1]) and e[1]=='duplicateId','keyed retry/conflict scenario absent')
  ef,eg=f[0]['edit'],g[0]['edit'];require(ef['id']==eg['id']==a[0]['post']['allocated']==h[0]['read']['id'] and ef['revision']==eg['revision'] and ef['text']!=eg['text'] and ef['text']!=a[0]['post']['text'] and isinstance(f[1],dict) and g[1]=='revisionConflict' and isinstance(h[1],dict),'revision conflict/restart scenario absent')
 last=rows[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(completed),'final independent restart readback missing')
 final=snapshot(last['observation'],channel,epoch,seen_keys,prior,backend);require(same(final,records[-1]['readback']) and same(final,before_state),'restart state differs')
 require(idx+1==len(rows),'unconsumed raw records');return {'version':1,'contractC2Sha256':C2,'contractC8Sha256':C8,'actor':11,'channel':channel['id'],'initialReadback':empty,'records':records,'restartReadback':final}

def run_oracle(oracle,witness):
 require(oracle.is_file() and not oracle.is_symlink(),'oracle missing')
 r=subprocess.run([str(oracle.resolve())],input=(canonical(witness)+'\n').encode(),capture_output=True,timeout=60)
 require(r.returncode==0 and len(r.stdout)<=4096,'oracle failed')
 result=strict(r.stdout);require(same(result,{'verdict':'accepted'}),'Lean exact witness rejected')

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  require(a.case in BACKENDS,'unsupported case');w=build_witness(a.trace,a.case);run_oracle(a.oracle,w)
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:
   require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024,'witness missing/oversized');require(same(w,strict(a.witness.read_bytes())),'supplied witness not exact reconstruction of raw observations')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':REASONS[a.case]}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as e:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(e)[:160] if isinstance(e,Rejected) else type(e).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
