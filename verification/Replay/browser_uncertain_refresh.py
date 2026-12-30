#!/usr/bin/env python3
"""Real browser transport reset before/after forwarding, current-owner exact
key reconciliation and same-key retry. Client loss is unknownCommit even
when independent durable readback proves a material commit. The interceptor
never uses the upstream response as the browser-visible response. Only the
selected serial current-authority scope, not generic rollback knowledge.
"""
from __future__ import annotations
import argparse,re,subprocess
from message_roundtrip import (P,Rejected,require,fields,same,canonical,sha,strict,pos,hexsha,
 TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,C2,C8,message,snapshot,run_oracle,native_runtime_base_toolchain,channel_bootstrap_response,require_channel_v4_projection)
CASES={'f14.sqlite.browser.uncertain-refresh':'sqlite','f14.postgres.browser.uncertain-refresh':'postgres'}
COMMITTED='F14 uncertain committed message'
ABSENT='F14 uncertain absent message'
OPS=['channel.create','message.create','posts.read','message.create','posts.read','message.create','threads.read']
LOCKED={'action':'composerPostUncertain','editorLocked':True,'postDisabled':True,'refreshRequired':True}
def load_trace(path,case):
 require(case in CASES,'unsupported browser case');backend=CASES[case];scenario='uncertain-refresh';data=path.read_bytes();require(0<len(data)<=1024*1024,'selected trace bound')
 lines=data.splitlines();require(len(lines)==25 and all(0<len(l)<=128*1024 for l in lines),'mandatory browser per-operation capture count missing')
 records=[strict(l) for l in lines];header=fields(records[0].get('header'),HEADER_FIELDS,'trace header')
 require(same(header['version'],1) and header['backend']==backend and header['layer']=='clientCapture' and hexsha(header['productSha'],40) and hexsha(header['verificationSha'],40) and hexsha(header['binarySha256']) and isinstance(header['runId'],str) and re.fullmatch('f14-'+('postgres-' if backend=='postgres' else '')+'browser-'+scenario+'-[0-9a-f]{32}',header['runId']),'browser trace identity invalid')
 marker='PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction' if backend=='postgres' else 'SQLite/local'
 toolchain=native_runtime_base_toolchain(header['toolchain']);require(isinstance(toolchain,str),'browser toolchain missing')
 match=re.fullmatch(r'Blood 0\.0\.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; '+re.escape(marker)+r'; no production clock override; '+re.escape(scenario)+r' v2 per-operation independent DB readback; browser static tree SHA256=([0-9a-f]{64}); browser artifact mode=(diagnostic|release); Chromium ([0-9.]+); Playwright 1\.66\.1',toolchain)
 require(match is not None,'browser toolchain/artifact boundary mismatch');require(match.group(2)!='release' or match.group(3)=='161.0.8219.4','pinned release Chromium mismatch')
 require(match.group(2)!='release' or header['productSha']==header['verificationSha'],'release revision mismatch')
 pins=header['contractSha256'];require(type(pins) is list and len(pins)==len(TRACE_PINS) and all(type(p) is list and len(p)==2 and p[0] in TRACE_PINS and hexsha(p[1]) for p in pins) and dict(pins)==TRACE_PINS,'unsupported contract pin')
 complete=set();opids=set();waiting=None
 for i,r in enumerate(records,1):
  fields(r,TRACE_FIELDS,'trace row fields');require(same(r['header'],header) and same(r['sequence'],i) and r['decisionTime'] is None,'trace order or unsupported decision time')
  oid=r['opId'];kind=r['kind'];require(isinstance(oid,str) and bool(oid) and kind in ('invocation','response','durableReadback','barrier') and type(r['args']) is dict and type(r['observation']) is dict,'trace kind/args invalid')
  pred=r['happensAfter'];require(type(pred) is list and all(isinstance(p,str) for p in pred) and len(pred)==len(set(pred)) and set(pred)<=complete and oid not in pred,'causal predecessor not complete')
  if kind=='invocation':
   require(waiting is None and oid not in opids and oid not in complete and r['knowledge'] is None and r['observation']=={},'duplicate/overlapping browser invocation')
   fields(r['caller'],{'principal','actor','authEpoch'},'invocation caller');require(same(r['caller']['principal'],1) and same(r['caller']['actor'],11) and pos(r['caller']['authEpoch']),'unexpected browser actor');waiting=r;opids.add(oid)
  elif kind=='response':
   require(waiting is not None and oid==waiting['opId'] and r['operation']==waiting['operation'] and same(r['caller'],waiting['caller']) and r['args']=={} and pred==[] and r['knowledge'] in ('success','denial','unknownCommit'),'response caller/outcome mismatch');complete.add(oid);waiting=None
  else:
   require(waiting is None and oid not in complete and oid not in opids and r['caller'] is None and r['knowledge'] is None and r['args']=={} and bool(r['observation']),'invalid independent readback/barrier');complete.add(oid)
 require(waiting is None,'unpaired browser invocation');require_channel_v4_projection(records);return records

def build_witness(trace,case):
 backend=CASES[case];rows=load_trace(trace,case);initial=rows[0];require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==[],'missing initial browser readback')
 epoch=initial['observation'].get('authEpoch');require(pos(epoch),'invalid initial epoch');empty=snapshot(initial['observation'],None,epoch,{},backend=backend)
 prior=initial['observation'];seen_keys={};records=[];completed=['snapshot-initial'];idx=1;channel=None;before_state=None;previous=empty;first_key=None;second_key=None
 for i,op in enumerate(OPS):
  if i==6:
   before,barrier=rows[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(completed),'missing before-restart readback or causal chain')
   before_state=snapshot(before['observation'],channel,epoch,seen_keys,prior,backend);require(same(before_state,previous),'state changed before restart');prior=before['observation'];completed.append(before['opId'])
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(completed) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual graceful browser restart barrier missing');completed.append('restart')
  inv,res,rb=rows[idx:idx+3];idx+=3;oid=f'op{i+1}'
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==op and same(inv['caller'],{'principal':1,'actor':11,'authEpoch':epoch}) and set(inv['happensAfter'])==set(completed),'mandatory browser operation missing')
  require(res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'independent per-operation snapshot missing')
  a=inv['args'];o=res['observation'];raw=rb['observation'];common={'workspace','method','resource'};base={'scope','status','privilegedAuthEpochAfter','browserUi'}
  require(same(a.get('workspace'),1),'workspace mismatch')
  if i==0:
   fields(a,common|{'channel'},'bootstrap args');channel_bootstrap_response(o,res['header']['toolchain'],base|{'channel'})
   require(a['method']=='POST' and a['resource']=='channels' and a['channel']=='f14-live' and res['knowledge']=='success' and o['scope']=='actual Chromium request response' and same(o['browserUi'],{'action':'channelDialog','renderedChannel':True}),'invalid browser bootstrap')
   ch=fields(o['channel'],{'id','path'},'bootstrap channel identity');require(pos(ch['id']) and ch['path']==a['channel'] and same(o['privilegedAuthEpochAfter'],epoch+1),'bootstrap epoch/channel mismatch')
   channel={'id':ch['id'],'path':ch['path'],'visibility':'workspace'};epoch+=1;require(same(snapshot(raw,channel,epoch,seen_keys,prior,backend),empty),'bootstrap introduced message effects')
  elif i in (1,3):
   fields(a,common|{'channel','text','symbolicRequestKey'},'uncertain post args');key=a['symbolicRequestKey'];text=a['text'];require(a['method']=='POST' and a['resource']=='messages' and a['channel']=='f14-live' and pos(key) and key not in seen_keys and text==(COMMITTED if i==1 else ABSENT),'uncertain selected post identity')
   require(same(o,{'scope':'actual browser transport failure; no client HTTP response','fault':'forwarded-then-reset' if i==1 else 'reset-before-forwarding','browserUi':LOCKED,'privilegedAuthEpochAfter':epoch}) and res['knowledge']=='unknownCommit','loss cannot be relabeled as observed success or rollback')
   seen_keys[key]=text;state=snapshot(raw,channel,epoch,seen_keys,prior,backend);matches=[r['result'] for r in state['receipts'] if r['key']==key]
   if i==1:
    require(len(matches)==1 and len(state['messages'])==1 and len(state['events'])==1,'forwarded lost-response durable effect missing');allocated=matches[0];first_key=key
   else:
    require(not matches and same(state,previous),'pre-forward loss actually mutated durable state');allocated=None;second_key=key
   records.append({'command':{'loss':{'key':key,'text':text,'allocated':allocated}},'observed':'unknownCommit','readback':state});previous=state
  elif i in (2,4):
   fields(a,common|{'symbolicRequestKey'},'own-key refresh args');key=a['symbolicRequestKey'];require(a['method']=='GET' and a['resource']=='posts' and same(key,first_key if i==2 else second_key),'refresh is not actual same key lookup')
   state=snapshot(raw,channel,epoch,seen_keys,prior,backend);require(same(state,previous),'refresh introduced durable mutation')
   if i==2:
    fields(o,base|{'message'},'refresh found response');m=message(o['message'],channel);require(same(o['status'],200) and res['knowledge']=='success' and same(o['browserUi'],{'action':'refreshFoundOwnKey','renderedText':COMMITTED,'composerClosed':True}) and same(m,state['messages'][0]),'refresh did not find actual committed key/UI state');obs={'found':{'message':m}}
   else:
    fields(o,base|{'error'},'refresh missing response');require(same(o['status'],404) and same(o['error'],{'code':'post_not_found'}) and res['knowledge']=='denial' and same(o['browserUi'],{'action':'refreshMissingOwnKey','editorLocked':True,'retryEnabled':True}),'missing refresh did not permit locked same-key retry');obs='missing'
   require(o['scope']=='actual Chromium request response' and same(o['privilegedAuthEpochAfter'],epoch),'refresh authority')
   records.append({'command':{'refresh':{'key':key}},'observed':obs,'readback':state});previous=state
  elif i==5:
   fields(a,common|{'channel','text','symbolicRequestKey'},'retry args');require(a['method']=='POST' and a['resource']=='messages' and a['channel']=='f14-live' and a['text']==ABSENT and same(a['symbolicRequestKey'],second_key),'retry changed original key/text')
   fields(o,base|{'message'},'retry response');require(o['scope']=='actual Chromium request response' and same(o['status'],200) and res['knowledge']=='success' and same(o['privilegedAuthEpochAfter'],epoch) and same(o['browserUi'],{'action':'composerRetrySameKey','renderedText':ABSENT,'composerClosed':True}),'actual UI retry success missing')
   m=message(o['message'],channel);state=snapshot(raw,channel,epoch,seen_keys,prior,backend)
   require(len(state['messages'])==len(state['events'])==len(state['receipts'])==2 and same(state['messages'][-1],m),'retry duplicate or absent durable result')
   records.append({'command':{'retry':{'key':second_key,'text':ABSENT,'allocated':m['id']}},'observed':{'written':{'message':m}},'readback':state});previous=state
  else:
   fields(a,common|{'channel','limit'},'restart UI collection read');require(a['method']=='GET' and a['resource']=='threads' and a['channel']=='f14-live' and same(a['limit'],30),'wrong restart read')
   fields(o,base|{'messages'},'restart UI response');require(o['scope']=='actual Chromium request response' and same(o['status'],200) and res['knowledge']=='success' and same(o['privilegedAuthEpochAfter'],epoch) and same(o['browserUi'],{'action':'browserReloadAfterRestart','renderedTexts':[COMMITTED,ABSENT]}),'actual restart UI content missing')
   state=snapshot(raw,channel,epoch,seen_keys,prior,backend);require(same(state,previous) and same(state,before_state) and same(sorted([message(m,channel) for m in o['messages']],key=lambda m:m['id']),state['messages']),'restart actual collection contradicts durable DB')
  prior=raw;completed.extend([oid,rb['opId']])
 last=rows[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(completed),'final independent restart readback missing')
 final=snapshot(last['observation'],channel,epoch,seen_keys,prior,backend);require(same(final,previous) and same(final,before_state) and idx+1==len(rows),'unconsumed/changed final browser readback')
 return {'version':2,'contractC2Sha256':C2,'contractC8Sha256':C8,'actor':11,'channel':channel['id'],'initialReadback':empty,'records':records,'restartReadback':final}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  require(a.case in CASES,'unsupported browser case');w=build_witness(a.trace,a.case);run_oracle(a.oracle,w)
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(w,strict(a.witness.read_bytes())),'supplied witness not exact reconstruction of actual browser observations')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_actual_'+CASES[a.case]+'_chromium_unknown_commit_own_key_refresh_same_key_retry_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as e:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(e)[:160] if isinstance(e,Rejected) else type(e).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
