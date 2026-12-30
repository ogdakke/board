#!/usr/bin/env python3
"""Selected actual task lifecycle to current-C2 v3 lease witness.
Material CAS clocks come from same-transaction event/head readback. Unchanged
renew has a justified committed-floor interval strictly inside the lease, and
wrong-token/stale-generation denials are clock-independent; the executable
witness uses representative samples without claiming they were directly read.
No unknown commit, expiry boundary, race, other authorization, or deployment claim.
"""
from __future__ import annotations
import argparse,datetime,hashlib,json,pathlib,re,subprocess
from message_roundtrip import (current_projection,current_projection_matches,V8_FIELDS,require,Rejected,nat,pos,hexsha,same,canonical,sha,strict,fields,TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,OWNER,ATTR,PG_READBACK,literal_terms,native_runtime_base_toolchain,channel_bootstrap_response,require_channel_v4_projection)
P=pathlib.Path
CASES={f'f14.{db}.{client}.task-lifecycle':db for db in ('sqlite','postgres') for client in ('http','browser')}
BROWSER_CASES={f'f14.{db}.browser.task-lifecycle' for db in ('sqlite','postgres')}
BROWSER_ROUTE_PIN='423e614462158b1052dfdde85ef2543179459fb5ad3610aee3e66e9d128040f5'
UI=[{'action':'channelDialog','renderedChannel':True},{'action':'taskComposer','renderedText':'F14 task lifecycle'},{'action':'taskClaim','renderedState':'claimed'},{'action':'taskRenew','renderedState':'claimed'},{'action':'browserFetchWrongToken'},{'action':'taskRelease','renderedState':'ready'},{'action':'taskClaim','renderedState':'claimed'},{'action':'browserFetchStaleGeneration'},{'action':'taskComplete','renderedState':'completed','renderedResult':'done'},{'action':'browserReloadAfterRestart','renderedState':'completed','renderedResult':'done'}]
OPS=['channel.create','task.create','task.claim','task.renew','task.complete','task.release','task.claim','task.complete','task.complete','messages.read']
SNAP={'scope','head','floor','lastWall','authEpoch','owner','channels','messages','tasks','dependencies','eventLog','searchProjection','receiptCount','migrations'}
EVENT_MAP={'task.claimed':'taskClaimed','task.renewed':'taskRenewed','task.released':'taskReleased','task.completed':'taskCompleted'}
TEXT='F14 task lifecycle'

TIMING_SOURCE_PATHS={'src/db/sqlite/tasks.blood','src/db/sqlite/transaction.blood','src/db/sqlite/events.blood','src/db/postgres/tasks.blood','src/db/postgres/transaction.blood','src/db/postgres/events.blood','src/tasks/tasks.blood','src/events/log/tasks.blood'}
def check_source_pins(root,browser=False):
 pins=fields(strict(P(__file__).with_name('task-time-source-pins.json').read_bytes()),TIMING_SOURCE_PATHS,'reviewed source pin fields')
 require(all(hexsha(v) and sha(root/k)==v for k,v in pins.items()),'reviewed CAS/time/event source changed; re-review requested')
 if browser:require(sha(root/'src/api/board/board.blood')==BROWSER_ROUTE_PIN,'reviewed browser default lease parsing changed')

def millis(x):
 require(type(x) is str and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?Z',x) is not None,'invalid UTC deadline')
 delta=datetime.datetime.fromisoformat(x.replace('Z','+00:00'))-datetime.datetime(1970,1,1,tzinfo=datetime.timezone.utc)
 return (delta.days*86400+delta.seconds)*1000+delta.microseconds//1000

def load(path,db,browser=False):
 data=path.read_bytes();require(0<len(data)<=1024*1024,'trace bound');lines=data.splitlines();require(len(lines)==34 and all(0<len(x)<=128*1024 for x in lines),'mandatory trace count')
 rows=[strict(x) for x in lines];h=fields(rows[0]['header'],HEADER_FIELDS,'header')
 require(same(h['version'],1) and h['backend']==db and h['layer']=='clientCapture' and all(hexsha(h[k],40) for k in ('productSha','verificationSha')) and hexsha(h['binarySha256']) and type(h['runId']) is str and h['runId'].startswith(('f14-'+('postgres-' if db=='postgres' else '')+'browser-task-lifecycle-') if browser else 'f14-'+db+'-http-task-lifecycle-'),'wrong scenario/backend header')
 marker='PostgreSQL 18.7 TLS/SCRAM' if db=='postgres' else 'SQLite/local'
 if browser:
  marker='PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction' if db=='postgres' else marker
  require(type(h['toolchain']) is str and re.fullmatch(r'Blood 0\.0\.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; '+re.escape(marker)+r'; no production clock override; task-lifecycle v2 per-operation independent DB readback; browser static tree SHA256=[0-9a-f]{64}; browser artifact mode=(?:release|diagnostic); Chromium [0-9.]+; Playwright 1\.66\.1',native_runtime_base_toolchain(h['toolchain'])),'browser task adapter marker missing')
 else:require(type(h['toolchain']) is str and marker in h['toolchain'] and 'task-lifecycle v2 independent CAS floor/event interval readback' in h['toolchain'],'task adapter marker missing')
 pins=h['contractSha256'];require(type(pins) is list and len(pins)==len(TRACE_PINS) and all(type(x) is list and len(x)==2 and x[0] in TRACE_PINS and hexsha(x[1]) for x in pins) and dict(pins)==TRACE_PINS,'unsupported contract pin')
 complete=set();pending=None
 for i,r in enumerate(rows,1):
  fields(r,TRACE_FIELDS,'trace row');require(same(r['header'],h) and same(r['sequence'],i),'trace identity/order')
  oid=r['opId'];kind=r['kind'];require(type(oid) is str and oid and type(r['args']) is dict and type(r['observation']) is dict and type(r['happensAfter']) is list and all(type(x) is str for x in r['happensAfter']) and len(set(r['happensAfter']))==len(r['happensAfter']) and set(r['happensAfter'])<=complete and oid not in r['happensAfter'],'invalid causal record')
  dt=r['decisionTime']
  if dt is not None:fields(dt,{'lower','upper'},'decision interval');require(nat(dt['lower']) and nat(dt['upper']) and dt['lower']<=dt['upper'] and kind=='response','invalid decision interval')
  if kind=='invocation':
   require(pending is None and oid not in complete and dt is None and r['knowledge'] is None and r['observation']=={},'duplicate/overlap invocation');fields(r['caller'],{'principal','actor','authEpoch'},'caller');require(same(r['caller']['principal'],1) and same(r['caller']['actor'],11) and pos(r['caller']['authEpoch']),'actor substitution');pending=r
  elif kind=='response':
   require(pending is not None and oid==pending['opId'] and r['operation']==pending['operation'] and same(r['caller'],pending['caller']) and r['args']=={} and r['happensAfter']==[] and r['knowledge'] in ('success','denial'),'invalid response pairing');complete.add(oid);pending=None
  else:
   require(kind in ('durableReadback','barrier') and pending is None and oid not in complete and r['caller'] is None and r['knowledge'] is None and r['args']=={} and dt is None and bool(r['observation']),'invalid durable/barrier');complete.add(oid)
 require(pending is None,'unpaired invocation');require_channel_v4_projection(rows);return rows

def readback(s,db,epoch,channel=None,prior=None,browser=False):
 fields(s,SNAP|({'pgReadback'} if db=='postgres' else set())|({'receipts'} if browser else set()),'snapshot fields')
 require(s['scope']=='privileged independent task snapshot, not public event delivery' and same(s['owner'],OWNER) and same(s['authEpoch'],epoch) and same(s['floor'],0) and nat(s['head']) and nat(s['lastWall']) and same(s['receiptCount'],1 if browser and s['tasks'] else 0) and s['dependencies']==[],'scope/authority/retention/dependency mismatch')
 if db=='postgres':require(same(s['pgReadback'],PG_READBACK),'invalid independent PG readback')
 require(same(s['channels'],[] if channel is None else [channel]),'durable channel catalog mismatch')
 for k in ('messages','tasks','eventLog','searchProjection','migrations'):require(type(s[k]) is list,'snapshot collection invalid')
 require(s['head']==len(s['eventLog']) and bool(s['migrations']) and all(type(m) is list and len(m)==3 and pos(m[0]) and m[1]==db and hexsha(m[2]) for m in s['migrations']),'head/migration mismatch')
 v8=current_projection(s['migrations'],db)
 if prior is not None:require(s['lastWall']>=prior['lastWall'] and same(s['migrations'],prior['migrations']) and len(s['eventLog'])>=len(prior['eventLog']) and same(s['eventLog'][:len(prior['eventLog'])],prior['eventLog']),'clock/migration/event prefix reversal')
 if browser:
  digest=hashlib.sha256(canonical(['task.create','new','f14-live',TEXT,'[]','null','']).encode()).hexdigest()
  expected=[] if not s['tasks'] else [{'actor':11,'operation':'post.create','key':1,'digest':digest,'result':s['tasks'][0]['message']}]
  require(same(s['receipts'],expected) and (not prior or not prior['tasks'] or same(s['receipts'],prior['receipts'])),'keyed browser task receipt fingerprint mismatch')
 if not s['tasks']:
  require(s['messages']==s['eventLog']==s['searchProjection']==[],'nonempty bootstrap');return None
 require(channel is not None and len(s['tasks'])==len(s['messages'])==len(s['searchProjection'])==1 and len(s['eventLog'])>=2,'selected one-task scope')
 t=fields(s['tasks'][0],{'message','ownerIsCurrent','byActor','assigned','state','epoch','claimActor','claimToken','untilMs','result','reason','blockedKind'},'task fields')
 require(pos(t['message']) and same(t['ownerIsCurrent'],True) and same(t['byActor'],11) and t['assigned'] is None and t['state'] in ('ready','claimed','completed') and nat(t['epoch']) and t['reason'] is None and t['blockedKind'] is None and t['result']==('done' if t['state']=='completed' else None),'task identity/authority/state/result')
 if t['state']=='claimed':require(same(t['claimActor'],11) and pos(t['claimToken']) and pos(t['epoch']) and pos(t['untilMs']),'durable claim invalid')
 else:require(t['claimActor'] is t['claimToken'] is t['untilMs'] is None,'unclaimed proof retained')
 m=fields(s['messages'][0],{'id','channel','thread','root','replyTo','actor','text','revision','version','deleted','attribution'},'durable message fields')
 require(same(m['id'],t['message']) and same(m['channel'],channel['id']) and pos(m['thread']) and m['root'] is m['replyTo'] is None and same(m['actor'],11) and same(m['revision'],1) and pos(m['version']) and same(m['deleted'],False) and m['text']==TEXT and same(m['attribution'],ATTR),'root identity/version/credential')
 es=s['eventLog'];seen=set();clock=0
 for i,e in enumerate(es,1):
  fields(e,{'seq','id','kind','channel','actor','occurredMs','subjectType','subject','data','policyMatchesChannel'},'event fields')
  require(same(e['seq'],i) and pos(e['id']) and e['id'] not in seen and same(e['channel'],channel['id']) and same(e['actor'],11) and same(e['subject'],m['id']) and same(e['policyMatchesChannel'],True) and nat(e['occurredMs']) and clock<=e['occurredMs']<=s['lastWall'],'event identity/policy/time');seen.add(e['id']);clock=e['occurredMs']
  if i==1:require(e['kind']=='message.created' and e['subjectType']=='message' and same(e['data'],{'rootId':m['id'],'parentId':None,'version':1}),'root created event')
  else:
   kinds={'task.created':'ready','task.claimed':'claimed','task.released':'ready','task.completed':'completed',**({'task.renewed':'claimed'} if browser else {})}
   require(e['kind'] in kinds and e['subjectType']=='task' and same(e['data'],{'state':kinds[e['kind']],'version':i-1}) and (i!=2 or e['kind']=='task.created'),'task event payload/version')
 require(m['version']==len(es)-1 and es[-1]['data']['state']==t['state'],'task/message version or state/event mismatch')
 q=fields(s['searchProjection'][0],V8_FIELDS if v8 else {'message','channel','terms','updatedMs'},'search fields');require(same(q['message'],m['id']) and same(q['channel'],channel['id']) and (current_projection_matches(q,TEXT) if v8 else q['terms']==literal_terms(TEXT)) and same(q['updatedMs'],es[0]['occurredMs']),'durable search projection')
 if prior and prior['tasks']:require(same(s['searchProjection'],prior['searchProjection']) and same(m['thread'],prior['messages'][0]['thread']),'search/thread changed')
 caller={'principal':1,'actor':11,'authEpoch':epoch};claim=None if t['state']!='claimed' else {'actor':11,'epoch':t['epoch'],'token':t['claimToken'],'until':t['untilMs']}
 return {'workspace':1,'task':t['message'],'status':t['state'],'epoch':t['epoch'],'claim':claim,'assigned':None,'workers':[caller],'managers':[caller],'deleters':[caller],'lastWall':s['lastWall']}

def wire(o,s,channel,with_claim=False,renew=False,read=False,browser=False):
 base={'scope','status','privilegedAuthEpochAfter','message'}|({'claim'} if with_claim else set())|({'until'} if renew else set())|({'replies'} if read else set());fields(o,base,'HTTP success fields')
 require(o['scope']==('actual Chromium request response' if browser else 'actual signed HTTP response') and same(o['status'],200) and same(o['privilegedAuthEpochAfter'],s['authEpoch']),'HTTP success/epoch')
 m=s['messages'][0];t=s['tasks'][0];v=fields(o['message'],{'id','channel','root','replyTo','actor','text','revision','version','deleted','task'},'public message fields')
 for k in ('id','root','replyTo','actor','text','revision','version','deleted'):require(same(v[k],m[k]),'public message contradicts SQL')
 require(v['channel']==channel['path'],'public channel mismatch');task=fields(v['task'],{'state','epoch','claim'},'public task');require(task['state']==t['state'] and same(task['epoch'],t['epoch']),'public task state/epoch')
 if t['state']=='claimed':c=fields(task['claim'],{'actor','until'},'public claim');require(same(c['actor'],t['claimActor']) and millis(c['until'])==t['untilMs'],'public claim deadline/actor mismatch')
 else:require(task['claim'] is None,'public lost claim retained')
 if with_claim:c=fields(o['claim'],{'epoch','symbolicClaimToken','until'},'proof response');require(same(c['epoch'],t['epoch']) and same(c['symbolicClaimToken'],t['claimToken']) and millis(c['until'])==t['untilMs'],'claim response proof mismatch')
 if renew:require(millis(o['until'])==t['untilMs'],'renew response deadline mismatch')
 if read:require(o['replies']==[],'unexpected selected task replies')

def witness(path,case):
 require(case in CASES,'unsupported case');browser=case in BROWSER_CASES;check_source_pins(P(__file__).resolve().parents[2],browser);db=CASES[case];r=load(path,db,browser);initial=r[0];require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==[],'initial readback missing')
 epoch=initial['observation']['authEpoch'];require(pos(epoch),'invalid initial authority');prev=initial['observation'];readback(prev,db,epoch,browser=browser);channel=None;caller=None;state=None;initial_state=None;steps=[];done=['snapshot-initial'];idx=1;first=None;second=None
 common={'workspace','method','resource','id','action'}
 for n,op in enumerate(OPS,1):
  if n==10:
   before,barrier=r[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(done) and same(before['observation'],prev),'before-restart readback missing/changed');done.append(before['opId'])
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(done) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'restart barrier missing');done.append('restart')
  inv,res,rb=r[idx:idx+3];idx+=3;oid=f'op{n}';args=inv['args'];o=res['observation'];s=rb['observation'];dt=res['decisionTime'];caller={'principal':1,'actor':11,'authEpoch':epoch}
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==op and same(inv['caller'],caller) and set(inv['happensAfter'])==set(done) and res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'mandatory ordered operation/readback missing')
  if browser:
   require(same(o.get('browserUi'),UI[n-1]),'browser UI action/state evidence mismatch')
   o={k:v for k,v in o.items() if k!='browserUi'}
  if n==1:
   fields(args,{'workspace','method','resource','channel'},'bootstrap args');channel_bootstrap_response(o,res['header']['toolchain'],{'scope','status','channel','privilegedAuthEpochAfter'});require(same(args['workspace'],1) and args['method']=='POST' and args['resource']=='channels' and args['channel']=='f14-live' and o['scope']==('actual Chromium request response' if browser else 'actual signed HTTP response') and res['knowledge']=='success' and dt is None,'channel bootstrap mismatch')
   ch=fields(o['channel'],{'id','path'},'channel identity');require(pos(ch['id']) and ch['path']=='f14-live' and same(o['privilegedAuthEpochAfter'],epoch+1),'channel authority update');channel={**ch,'visibility':'workspace'};epoch+=1;readback(s,db,epoch,channel,prev,browser);require(not s['tasks'],'bootstrap generated task')
  elif n==2:
   require(same(args,{'workspace':1,'method':'POST','resource':'tasks','channel':'f14-live','text':TEXT,**({'symbolicRequestKey':1} if browser else {})}) and res['knowledge']=='success' and dt is None,'task creation args/outcome');state=readback(s,db,epoch,channel,prev,browser);require(state and state['status']=='ready' and state['epoch']==0 and state['claim'] is None and len(s['eventLog'])==2 and s['eventLog'][-1]['occurredMs']==s['lastWall'],'initial ready task missing');wire(o,s,channel,browser=browser);initial_state=state
  elif n==10:
   require(same(args,{'workspace':1,'method':'GET','resource':'messages','id':state['task'],**({'limit':100} if browser else {})}) and res['knowledge']=='success' and dt is None and same(s,prev),'post-restart readback changed');wire(o,s,channel,read=True,browser=browser);readback(s,db,epoch,channel,prev,browser)
  else:
   after=readback(s,db,epoch,channel,prev,browser);require(state and after and same(after['task'],state['task']),'task identity mutation');prior_claim=state['claim'];delta=s['eventLog'][len(prev['eventLog']):];events=[]
   action=op.removeprefix('task.');require(same(args.get('workspace'),1) and args.get('method')=='POST' and args.get('resource')=='tasks' and same(args.get('id'),state['task']) and args.get('action')==action,'task command target mismatch')
   if action=='claim':
    fields(args,common|(set() if browser else {'lease'}),'claim args');lease=900000 if browser else 3600000;require((browser or same(args['lease'],3600)) and prior_claim is None and after['claim'] and res['knowledge']=='success','selected claim missing');c=after['claim'];wire(o,s,channel,with_claim=True,browser=browser);operation={'claim':{'caller':caller,'token':c['token'],'lease':lease}};observed={'accepted':{'value':{'acquired':{'claim':c}}}}
    require(c['until']==s['lastWall']+lease,'authoritative claim deadline not CAS + lease')
    if n==3:first=c
    else:require(first and c['epoch']==first['epoch']+1 and c['token']!=first['token'],'fresh generation missing');second=c
   else:
    fields(args,common|{'epoch','symbolicClaimToken'}|({'lease'} if action=='renew' and not browser else {'result'} if n==9 else set()),'work args');require(pos(args['epoch']) and pos(args['symbolicClaimToken']) and prior_claim,'work proof missing');proof={'epoch':args['epoch'],'token':args['symbolicClaimToken']};operation={'work':{'caller':caller,'proof':proof,'action':{'renew':{'lease':900000 if browser else 30000}} if action=='renew' else action}}
    if n in (5,8):
     require(res['knowledge']=='denial' and same(o,{'scope':'actual Chromium request response' if browser else 'actual signed HTTP response','status':409,'privilegedAuthEpochAfter':epoch,'error':{'code':'claim_lost'}}) and dt is None and same(s,prev),'proof denial changed durable state or fabricated time')
     if n==5:require(first and same(proof['epoch'],first['epoch']) and proof['token']!=first['token'],'wrong-token negative missing')
     else:require(first and second and same(proof,{'epoch':first['epoch'],'token':first['token']}) and proof['epoch']!=second['epoch'],'stale generation negative missing')
     observed={'denied':{'reason':'claimLost'}}
    else:
     require(same(proof,{'epoch':prior_claim['epoch'],'token':prior_claim['token']}) and res['knowledge']=='success','legitimate work proof mismatch');wire(o,s,channel,renew=action=='renew',browser=browser)
     if action=='renew':
      if browser:
       require(same({k:v for k,v in after['claim'].items() if k!='until'},{k:v for k,v in prior_claim.items() if k!='until'}),'renewal changed proof')
       require(after['claim']['until']==max(prior_claim['until'],s['lastWall']+900000) and (delta or s['lastWall']+900000<=prior_claim['until']),'default lease CAS/nonshortening mismatch')
      else:require(same(args['lease'],30) and same(after['claim'],prior_claim) and not delta and s['lastWall']+30000<prior_claim['until'],'renew interval not wholly live/nonshortening')
      observed={'accepted':{'value':{'renewed':{'deadline':after['claim']['until']}}}}
     elif action=='release':observed={'accepted':{'value':'released'}}
     elif action=='complete':require(args['result']=='done','completion result wrong');observed={'accepted':{'value':'completed'}}
     else:raise Rejected('unsupported work action')
   if n in (5,8):sample=prev['lastWall'] # Representative for time-independent proof mismatch, not observed decision time.
   elif n==4 and not delta:
    require(same(dt,{'lower':prev['lastWall'],'upper':s['lastWall']}),'renew interval not tied to durable floors');sample=dt['upper'] # Explanatory candidate endpoint; every time in the interval is live and nonshortening.
   else:
    require(len(delta)==1 and delta[0]['kind'] in EVENT_MAP and delta[0]['occurredMs']==s['lastWall'] and same(dt,{'lower':s['lastWall'],'upper':s['lastWall']}),'CAS/event/floor time not authoritatively observed');sample=dt['lower'];events=[EVENT_MAP[delta[0]['kind']]]
   steps.append({'operation':operation,'sample':sample,'observed':{'after':after,'observation':observed,'events':events}});state=after
  prev=s;done.extend([oid,rb['opId']])
 last=r[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(done) and same(last['observation'],prev) and idx+1==len(r),'final durable restart mismatch');final=readback(last['observation'],db,epoch,channel,prev,browser);require(same(final,state) and state['status']=='completed','final completion missing')
 return {'version':3,'contractC2Sha256':TRACE_PINS['C2'],'rule':'nonShortening','initial':initial_state,'steps':steps,'final':state}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  w=witness(a.trace,a.case);require(a.oracle.is_file() and not a.oracle.is_symlink(),'oracle unavailable')
  result=subprocess.run([str(a.oracle.resolve())],input=(canonical(w)+'\n').encode(),capture_output=True,timeout=60);require(result.returncode==0 and same(strict(result.stdout),{'verdict':'accepted'}),'current-C2 v3 Lean witness rejected')
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(strict(a.witness.read_bytes()),w),'witness not exact reconstruction')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_'+CASES[a.case]+('_browser' if a.case in BROWSER_CASES else '')+'_serial_current_owner_nondeadline_lease_lifecycle_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as err:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(err)[:160] if isinstance(err,Rejected) else type(err).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
