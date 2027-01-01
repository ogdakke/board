#!/usr/bin/env python3
"""Actual native U4 delegated CLI task work. Owner preseed is actual signed
HTTP barrier, not a fictional CLI task creation. Selected current-agent
lease transitions, protected proof file evidence and independently observed
SQL CAS/event time; no deadline boundary/race/unknown commit claim.
"""
from __future__ import annotations
import argparse,pathlib,re,subprocess
from message_roundtrip import (current_projection,current_projection_matches,V8_FIELDS,require,Rejected,nat,pos,hexsha,same,canonical,sha,strict,fields,TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,PG_READBACK,literal_terms,run_oracle)
from mcp_message_roundtrip import (require_current_dcr,AUTH,BOOT,CHANNEL,DCR_AUTH,DCR_BOOT)
from task_lifecycle import check_source_pins,EVENT_MAP
P=pathlib.Path
CASES={f'f14.{b}.cli.task-lifecycle':b for b in ('sqlite','postgres')}
TASK_AUTH=dict(AUTH,scopes=['board:read','task:read','task:work'])
DCR_TASK_AUTH=dict(DCR_AUTH,scopes=TASK_AUTH['scopes'])
TEXT='F14 CLI task lifecycle'
OPS=['show','claim','renew','complete','release','claim','complete','complete','show']
SNAP={'scope','head','floor','lastWall','authEpoch','authority','channels','messages','tasks','eventLog','receipts','dependencies','searchProjection','migrations'}
def load(path,db,scenario):
 raw=path.read_bytes();require(0<len(raw)<=1024*1024,'trace bound');lines=raw.splitlines();require(len(lines)==33 and all(0<len(x)<=128*1024 for x in lines),'mandatory MCP trace count')
 rows=[strict(x) for x in lines];h=fields(rows[0]['header'],HEADER_FIELDS,'header')
 require(same(h['version'],1) and h['backend']==db and h['layer']=='clientCapture' and hexsha(h['productSha'],40) and hexsha(h['verificationSha'],40) and hexsha(h['binarySha256']) and type(h['runId']) is str and re.fullmatch('f14-'+db+'-cli-'+scenario+'-[a-f0-9]{32}',h['runId']),'backend/scenario/header mismatch')
 marker='PostgreSQL 18.7 TLS/SCRAM' if db=='postgres' else 'SQLite'
 base='Blood 0.0.28 immutable native artifact; native Plasma CLI; C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+marker+'/local; cli '+scenario+(' v3' if current_projection(rows[2]['observation']['migrations'],db) else ' v2')+' per-operation independent DB readback'
 release_suffix=r'; CLI binary SHA256='+h['binarySha256']+r'(?:; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8})?'
 require(type(h['toolchain']) is str and (h['toolchain']==base or re.fullmatch(re.escape(base)+release_suffix,h['toolchain'])),'exact native CLI artifact/runtime marker missing')
 pins=h['contractSha256'];require(type(pins) is list and len(pins)==len(TRACE_PINS) and all(type(x) is list and len(x)==2 and x[0] in TRACE_PINS and hexsha(x[1]) for x in pins) and dict(pins)==TRACE_PINS,'unsupported contract pin')
 complete=set();pending=None
 for i,r in enumerate(rows,1):
  fields(r,TRACE_FIELDS,'trace row');require(same(r['header'],h) and same(r['sequence'],i),'identity/order or unsupported decision time')
  oid=r['opId'];kind=r['kind'];require(type(oid) is str and oid and type(r['args']) is dict and type(r['observation']) is dict and type(r['happensAfter']) is list and all(type(x) is str for x in r['happensAfter']) and len(set(r['happensAfter']))==len(r['happensAfter']) and set(r['happensAfter'])<=complete and oid not in r['happensAfter'],'causal record invalid')
  dt=r['decisionTime']
  if dt is not None:fields(dt,{'lower','upper'},'decision interval');require(nat(dt['lower']) and nat(dt['upper']) and dt['lower']<=dt['upper'] and kind=='response','invalid CLI task time')
  if kind=='invocation':
   require(pending is None and oid not in complete and r['observation']=={} and r['knowledge'] is None,'duplicate/overlap invocation');fields(r['caller'],{'principal','actor','authEpoch'},'caller');require(same(r['caller']['principal'],1) and same(r['caller']['actor'],22) and pos(r['caller']['authEpoch']),'delegated caller substitution');pending=r
  elif kind=='response':require(pending is not None and oid==pending['opId'] and r['operation']==pending['operation'] and same(r['caller'],pending['caller']) and r['args']=={} and r['happensAfter']==[] and r['knowledge'] in ('success','denial'),'response pairing');complete.add(oid);pending=None
  else:require(kind in ('durableReadback','barrier') and pending is None and oid not in complete and r['caller'] is None and r['knowledge'] is None and r['args']=={} and bool(r['observation']) and dt is None,'invalid durable/barrier');complete.add(oid)
 require(pending is None,'unpaired invocation');return rows

def material(s):
 return {k:v for k,v in s.items() if k!='authority'}
def readback(s,db,epoch,channel,prior=None,*,authority=TASK_AUTH):
 fields(s,SNAP|({'pgReadback'} if db=='postgres' else set()),'snapshot fields')
 require(s['scope']=='privileged independent delegated task snapshot, not public event delivery' and same(s['authEpoch'],epoch) and same(s['floor'],0) and nat(s['head']) and nat(s['lastWall']) and same(s['channels'],[channel]) and s['receipts']==s['dependencies']==[],'durable scope/epoch/floor/channel')
 if db=='postgres':require(same(s['pgReadback'],PG_READBACK),'invalid independent PG readback')
 a=fields(s['authority'],set(authority)|{'checkedAt','credentialUntil','grantUntil'},'authority snapshot');require(all(same(a[k],v) for k,v in authority.items()) and all(nat(a[k]) for k in ('checkedAt','credentialUntil','grantUntil')) and s['lastWall']<=a['checkedAt']<a['credentialUntil']<=a['grantUntil'],'inactive/expired/substituted delegated task authority')
 for k in ('messages','tasks','eventLog','searchProjection','migrations'):require(type(s[k]) is list,'snapshot collection invalid')
 require(s['head']==len(s['eventLog']) and len(s['tasks'])==len(s['messages'])==len(s['searchProjection'])==1 and len(s['eventLog'])>=2 and bool(s['migrations']) and all(type(m) is list and len(m)==3 and pos(m[0]) and m[1]==db and hexsha(m[2]) for m in s['migrations']),'selected one-task/head/migrations invalid')
 v8=current_projection(s['migrations'],db)
 if prior is not None:require(a['checkedAt']>=prior['authority']['checkedAt'] and same(a['credentialUntil'],prior['authority']['credentialUntil']) and same(a['grantUntil'],prior['authority']['grantUntil']) and s['lastWall']>=prior['lastWall'] and same(s['migrations'],prior['migrations']) and len(s['eventLog'])>=len(prior['eventLog']) and same(s['eventLog'][:len(prior['eventLog'])],prior['eventLog']),'authority/clock/migration/event prefix reversed')
 t=fields(s['tasks'][0],{'message','ownerIsCurrent','byActor','assigned','state','epoch','claimActor','claimToken','untilMs','result','reason','blockedKind'},'task fields')
 require(same(t['message'],1) and same(t['ownerIsCurrent'],True) and same(t['byActor'],11) and t['assigned'] is None and t['state'] in ('ready','claimed','completed') and nat(t['epoch']) and t['reason'] is None and t['blockedKind'] is None and t['result']==('done' if t['state']=='completed' else None),'task identity/authority/state/result')
 if t['state']=='claimed':require(same(t['claimActor'],22) and pos(t['claimToken']) and pos(t['epoch']) and pos(t['untilMs']),'durable delegated claim invalid')
 else:require(t['claimActor'] is t['claimToken'] is t['untilMs'] is None,'unclaimed proof retained')
 m=fields(s['messages'][0],{'id','channel','thread','root','replyTo','actor','text','revision','version','deleted','createdMs','attribution'},'durable owner preseed message')
 require(same(m['id'],t['message']) and same(m['channel'],channel['id']) and pos(m['thread']) and m['root'] is m['replyTo'] is None and same(m['actor'],11) and same(m['revision'],1) and pos(m['version']) and same(m['deleted'],False) and m['text']==TEXT and nat(m['createdMs']) and same(m['attribution'],{'actorIsOwner':True,'credentialKind':'browser-session','hasBrowserSession':True,'grantAbsent':True,'onBehalfAbsent':True}),'owner preseed root/credential identity')
 es=s['eventLog'];seen=set();clock=0
 for i,e in enumerate(es,1):
  fields(e,{'seq','id','kind','channel','actor','occurredMs','subjectType','subject','data','policyMatchesChannel'},'event fields')
  require(same(e['seq'],i) and pos(e['id']) and e['id'] not in seen and same(e['channel'],channel['id']) and same(e['actor'],11 if i<=2 else 22) and same(e['subject'],m['id']) and same(e['policyMatchesChannel'],True) and nat(e['occurredMs']) and clock<=e['occurredMs']<=s['lastWall'],'event identity/policy/time/actor');seen.add(e['id']);clock=e['occurredMs']
  if i==1:require(e['kind']=='message.created' and e['subjectType']=='message' and same(e['data'],{'rootId':m['id'],'parentId':None,'version':1}) and same(e['occurredMs'],m['createdMs']),'owner root created event')
  else:
   kinds={'task.created':'ready','task.claimed':'claimed','task.released':'ready','task.completed':'completed'}
   require(e['kind'] in kinds and e['subjectType']=='task' and same(e['data'],{'state':kinds[e['kind']],'version':i-1}) and (e['kind']=='task.created')==(i==2),'task event actor/payload/version')
 require(m['version']==len(es)-1 and es[-1]['data']['state']==t['state'],'task/message version or state/event mismatch')
 q=fields(s['searchProjection'][0],V8_FIELDS if v8 else {'message','channel','terms','updatedMs'},'search fields');require(same(q['message'],m['id']) and same(q['channel'],channel['id']) and (current_projection_matches(q,TEXT) if v8 else q['terms']==literal_terms(TEXT)) and same(q['updatedMs'],es[0]['occurredMs']),'durable search projection')
 if prior:require(same(s['searchProjection'],prior['searchProjection']) and same(m['thread'],prior['messages'][0]['thread']),'search/thread changed')
 caller={'principal':1,'actor':22,'authEpoch':epoch};claim=None if t['state']!='claimed' else {'actor':22,'epoch':t['epoch'],'token':t['claimToken'],'until':t['untilMs']}
 return {'workspace':1,'task':t['message'],'status':t['state'],'epoch':t['epoch'],'claim':claim,'assigned':None,'workers':[caller],'managers':[],'deleters':[],'lastWall':s['lastWall']}

def wire(o,s,channel,proof=None,claim=False):
 fields(o,{'scope','exit','task'}|({'protectedProof'} if proof else set())|({'symbolicClaimToken'} if claim else set()),'CLI success output')
 require(o['scope']=='actual native CLI process stdout' and same(o['exit'],0) and (proof is None or o['protectedProof']==proof),'CLI success/protected proof state')
 t=s['tasks'][0];m=s['messages'][0];v=fields(o['task'],{'message','channel','channelId','ownerIsCurrent','byActor','assigned','needs','state','epoch','claim','blockedKind','result','reason','version','revision','createdMs','text'},'public CLI task fields')
 require(all(same(v[k],t[k]) for k in ('message','ownerIsCurrent','byActor','assigned','state','epoch','blockedKind','result','reason')) and all(same(v[k],m[k]) for k in ('version','revision','createdMs','text')) and v['channel']==channel['path'] and same(v['channelId'],channel['id']) and v['needs']==[],'CLI task projection contradicts SQL')
 require(same(v['claim'],{'actor':22,'untilMs':t['untilMs']} if t['state']=='claimed' else None),'CLI safe current claim differs')
 if claim:require(same(o['symbolicClaimToken'],t['claimToken']),'protected proof symbolic token digest not SQL claim')

CLI_SOURCE_PINS={
 'src/cli/common.blood':'24b8d9efc4571f40100a05e6c2e724a3c467aa867ecf6a150700d185c3b4e717',
 'src/cli/commands.blood':'6eec8e4aca183047ebeb37ce4888f36df8391b9a9687c5be2cb8fc668474fea3',
 'src/cli/workflows.blood':'6f3ed2167b66bf73c758247fb6e7ca61d6a80b2cd25271bf700d02005f877722',
 'src/cli/native.c':'9a52b62f5353ddccf9ac177a370e029e5eb8654ceb3d0702ae982bf86729651f',
 'src/mcp/tools/tools.blood':'ce3ab9dbbdc1a5bf6daab881c6b47e99ebe038fc075119faf67692c65e47c4ce',
}
def check_cli_source_pins(root):
 require(all(sha(root/path)==pin for path,pin in CLI_SOURCE_PINS.items()),
         'reviewed delegated task scope/lease parser/protected proof implementation changed')

def build(path,case):
 require(case in CASES,'unsupported CLI case');root=P(__file__).resolve().parents[2];check_source_pins(root);check_cli_source_pins(root);db=CASES[case];r=load(path,db,'task-lifecycle');auth,seed,initial=r[:3]
 require(auth['kind']=='barrier' and auth['opId']=='oauth' and auth['operation']=='oauth.bootstrap' and auth['happensAfter']==[] and (same(auth['observation'],dict(BOOT,nativeCliAuthenticatedStatus=True)) or same(auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True))),'actual native CLI + OAuth setup missing')
 authority=DCR_TASK_AUTH if same(auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True)) else TASK_AUTH
 require(seed['kind']=='barrier' and seed['opId']=='owner-preseed' and seed['operation']=='owner.task.create' and seed['happensAfter']==['oauth'] and same(seed['observation'],{'scope':'actual signed owner HTTP task preseed, not CLI creation','status':200,'task':1}),'owner preseed must not be relabeled CLI creation')
 require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==['oauth','owner-preseed'],'initial independent task readback missing')
 prev=initial['observation'];epoch=prev['authEpoch'];require(pos(epoch),'invalid current authority');channel=fields(prev['channels'][0],{'id','path','visibility'},'channel');require(pos(channel['id']) and channel['path']==CHANNEL and channel['visibility']=='workspace','channel mismatch')
 state=readback(prev,db,epoch,channel,authority=authority);require(state['status']=='ready' and state['epoch']==0 and state['claim'] is None and len(prev['eventLog'])==2 and prev['eventLog'][-1]['occurredMs']==prev['lastWall'],'owner preseed ready state missing')
 require_current_dcr(prev,db,auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True))
 initial_state=state;done=['oauth','owner-preseed','snapshot-initial'];steps=[];idx=3;first=None;second=None;caller={'principal':1,'actor':22,'authEpoch':epoch};pre=None
 for n,op in enumerate(OPS,1):
  if n==9:
   before,barrier=r[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(done),'before restart readback missing');pre=readback(before['observation'],db,epoch,channel,prev,authority=authority);require(same(pre,state) and same(material(before['observation']),material(prev)),'before restart state changed');prev=before['observation'];done.append('snapshot-before-restart')
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(done) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual restart missing');done.append('restart')
  inv,res,rb=r[idx:idx+3];idx+=3;oid=f'op{n}';args=inv['args'];o=res['observation'];s=rb['observation'];dt=res['decisionTime']
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']=='cli.task.'+op and same(inv['caller'],caller) and set(inv['happensAfter'])==set(done) and res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'mandatory native CLI task op/readback missing')
  after=readback(s,db,epoch,channel,prev,authority=authority);prior_claim=state['claim'];delta=s['eventLog'][len(prev['eventLog']):];events=[]
  if op=='show':
   require(same(args,{'id':1}) and res['knowledge']=='success' and dt is None and same(after,state) and same(material(s),material(prev)),'read-only CLI task show changed state');wire(o,s,channel)
  else:
   require(same(args.get('id'),1),'CLI task target changed')
   if op=='claim':
    fields(args,{'id','lease'},'claim args');require(same(args['lease'],900) and prior_claim is None and after['claim'] and res['knowledge']=='success','selected delegated claim missing');c=after['claim'];wire(o,s,channel,proof='new-confirmed-0600',claim=True);operation={'claim':{'caller':caller,'token':c['token'],'lease':900000}};observed={'accepted':{'value':{'acquired':{'claim':c}}}}
    require(c['until']==s['lastWall']+900000,'authoritative claim deadline not CAS + lease')
    if n==2:first=c
    else:require(first and c['epoch']==first['epoch']+1 and c['token']!=first['token'],'fresh generation missing');second=c
   else:
    fields(args,{'id','epoch','symbolicClaimToken'}|({'lease'} if op=='renew' else {'result'} if n==8 else set()),'work args')
    require(pos(args['epoch']) and pos(args['symbolicClaimToken']) and prior_claim,'work proof missing');proof={'epoch':args['epoch'],'token':args['symbolicClaimToken']};operation={'work':{'caller':caller,'proof':proof,'action':{'renew':{'lease':30000}} if op=='renew' else op}}
    if n in (4,7):
     require(res['knowledge']=='denial' and same(o,{'scope':'actual native CLI process stdout','exit':1,'error':'claim_lost','protectedProof':'unchanged-confirmed'}) and dt is None and same(after,state) and same(material(s),material(prev)),'wrong/stale proof denial changed durable state or fabricated time')
     if n==4:require(first and same(proof['epoch'],first['epoch']) and proof['token']!=first['token'],'wrong-token negative missing')
     else:require(first and second and same(proof,{'epoch':first['epoch'],'token':first['token']}) and proof['epoch']!=second['epoch'],'stale generation negative missing')
     observed={'denied':{'reason':'claimLost'}}
    else:
     require(same(proof,{'epoch':prior_claim['epoch'],'token':prior_claim['token']}) and res['knowledge']=='success','legitimate delegated work proof mismatch');wire(o,s,channel,proof='unchanged-confirmed' if op=='renew' else 'removed-after-success')
     if op=='renew':require(same(args['lease'],30) and same(after['claim'],prior_claim) and not delta and s['lastWall']+30000<prior_claim['until'],'renew interval not wholly live/nonshortening');observed={'accepted':{'value':{'renewed':{'deadline':after['claim']['until']}}}}
     elif op=='release':observed={'accepted':{'value':'released'}}
     else:require(op=='complete' and args['result']=='done','completion result wrong');observed={'accepted':{'value':'completed'}}
   if n in (4,7):sample=prev['lastWall']
   elif n==3:require(same(dt,{'lower':prev['lastWall'],'upper':s['lastWall']}),'renew interval not tied to durable floors');sample=dt['upper']
   else:
    require(len(delta)==1 and delta[0]['kind'] in EVENT_MAP and delta[0]['occurredMs']==s['lastWall'] and same(dt,{'lower':s['lastWall'],'upper':s['lastWall']}),'CAS/event/floor time not authoritatively observed');sample=dt['lower'];events=[EVENT_MAP[delta[0]['kind']]]
   steps.append({'operation':operation,'sample':sample,'observed':{'after':after,'observation':observed,'events':events}});state=after
  prev=s;done.extend([oid,rb['opId']])
 last=r[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(done) and idx+1==len(r),'final durable readback missing');final=readback(last['observation'],db,epoch,channel,prev,authority=authority);require(same(final,state) and same(final,pre) and same(material(last['observation']),material(prev)) and state['status']=='completed','restart changed completed task')
 return {'version':3,'contractC2Sha256':TRACE_PINS['C2'],'rule':'nonShortening','initial':initial_state,'steps':steps,'final':state}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  w=build(a.trace,a.case);run_oracle(a.oracle,w)
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(strict(a.witness.read_bytes()),w),'witness not exact reconstruction')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_'+CASES[a.case]+'_actual_native_cli_delegated_task_lifecycle_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as err:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(err)[:160] if isinstance(err,Rejected) else type(err).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
