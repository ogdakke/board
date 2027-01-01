#!/usr/bin/env python3
"""Selected genuine Chromium UI/browser-fetch roundtrip to separate Lean model.
HTTP traces are categorically ineligible; browser root+reply+keyed creation and
edit via product UI have exact DOM observations, with three explicit browser
fetch adverse probes. Each response is followed by independent SQL readback.
Fresh join binds same-run release artifact and browser static archive digests;
local diagnostic mode is not release acceptance. Reply digest commitment is
computed independently at capture from transient actual opaque IDs, not inferred
from symbolic ID numbers or retained raw IDs."""
from __future__ import annotations
import argparse,re,subprocess
from message_roundtrip import (P,Rejected,require,fields,same,canonical,sha,strict,pos,hexsha,
 TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,C2,C8,message,snapshot,run_oracle,check_text,native_runtime_base_toolchain)
RESTART_CASES={'f14.sqlite.browser.restart-readback':'sqlite','f14.postgres.browser.restart-readback':'postgres'}
BROWSER_RESTART_OPS=['channel.create','message.create','message.reply','message.edit','messages.read','message.create','message.reply','message.edit','messages.read']
BROWSER_OPS=['channel.create','message.create','message.reply','message.create','message.create','message.reply','message.edit','message.edit','messages.read']
CASES={'f14.sqlite.browser.message-roundtrip':'sqlite','f14.postgres.browser.message-roundtrip':'postgres',**RESTART_CASES}
TEXTS={'root':'F14 root · actual Chromium','reply':'F14 reply · actual Chromium','keyed':'F14 keyed message','conflict':'F14 conflicting keyed message','edited':'F14 edited root'}
UI=[{'action':'channelDialog','renderedChannel':True},{'action':'composerPost','renderedText':TEXTS['root']},{'action':'composerReply','renderedText':TEXTS['reply']},{'action':'composerPost','renderedText':TEXTS['keyed']},{'action':'browserFetchSameKey'},{'action':'browserFetchConflictingKey'},{'action':'messageEdit','renderedText':TEXTS['edited']},{'action':'browserFetchStaleRevision'},{'action':'browserReloadAfterRestart','renderedRoot':TEXTS['edited'],'renderedReply':TEXTS['reply']}]
RESTART_UI=[UI[0],UI[1],UI[2],UI[6],UI[8],UI[4],UI[5],UI[7],{**UI[8],'action':'browserReloadAfterRetry'}]
REASON={'f14.sqlite.browser.message-roundtrip':'selected_actual_chromium_ui_keyed_message_roundtrip_exact_db_readback_v2','f14.postgres.browser.message-roundtrip':'selected_actual_chromium_ui_keyed_message_roundtrip_exact_pg_readback_v2','f14.sqlite.browser.restart-readback':'selected_actual_chromium_ui_restart_before_retry_exact_db_readback_v2','f14.postgres.browser.restart-readback':'selected_actual_chromium_ui_restart_before_retry_exact_pg_readback_v2'}
def load_trace(path,case):
 require(case in CASES,'unsupported browser case');backend=CASES[case];scenario='restart-readback' if case in RESTART_CASES else 'message-roundtrip';data=path.read_bytes();require(0<len(data)<=1024*1024,'selected trace bound')
 lines=data.splitlines();require(len(lines)==31 and all(0<len(l)<=128*1024 for l in lines),'mandatory browser per-operation capture count missing')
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
   require(waiting is not None and oid==waiting['opId'] and r['operation']==waiting['operation'] and same(r['caller'],waiting['caller']) and r['args']=={} and pred==[] and r['knowledge'] in ('success','denial'),'response caller/outcome mismatch');complete.add(oid);waiting=None
  else:
   require(waiting is None and oid not in complete and oid not in opids and r['caller'] is None and r['knowledge'] is None and r['args']=={} and bool(r['observation']),'invalid independent readback/barrier');complete.add(oid)
 require(waiting is None,'unpaired browser invocation');return records

def browser_observe(ui_evidence,inv,res,channel,seen_keys,reply_fingerprints):
 args=inv['args'];op=inv['operation'];o=res['observation'];base={'scope','status','privilegedAuthEpochAfter','browserUi'}
 require(o.get('scope')=='actual Chromium request response' and same(o.get('privilegedAuthEpochAfter'),res['caller']['authEpoch']) and same(o.get('browserUi'),ui_evidence),'browser actual response/DOM observation mismatch')
 common={'workspace','method','resource'};require(same(args.get('workspace'),1) and args.get('resource')=='messages','wrong workspace/resource')
 status=o.get('status');require(type(status) is int and status in (200,409) and res['knowledge']==('success' if status==200 else 'denial'),'unsupported browser response outcome')
 if op=='message.create':
  fields(args,common|{'channel','text','symbolicRequestKey'},'browser post argument shape');key=args['symbolicRequestKey'];text=check_text(args['text']);require(args['method']=='POST' and args['channel']==channel['path'] and pos(key),'browser post wrong channel/method/key')
  allocated=None;obs=None
  if status==200:
   fields(o,base|{'message'},'browser post success shape');m=message(o['message'],channel);obs={'written':{'message':m}}
   if key not in seen_keys and key not in reply_fingerprints:allocated=m['id'];seen_keys[key]=text
  else:
   fields(o,base|{'error'},'browser post denial shape');require(same(o['error'],{'code':'duplicate_id'}),'post wrong error');obs='duplicateId'
  return {'base':{'command':{'post':{'key':key,'text':text,'allocated':allocated}}}},obs
 if op=='message.reply':
  fields(args,common|{'root','after','text','symbolicRequestKey','syntheticReplyRequestSha256'},'browser keyed reply argument shape');key=args['symbolicRequestKey'];digest=args['syntheticReplyRequestSha256'];text=check_text(args['text']);require(args['method']=='POST' and pos(args['root']) and pos(args['after']) and pos(key) and hexsha(digest),'unsupported keyed direct reply')
  if key in reply_fingerprints:
   require(status==200,'same-place keyed reply must replay')
   fields(o,base|{'message'},'keyed reply replay shape');m=message(o['message'],channel)
   return {'keyedReply':{'root':args['root'],'after':args['after'],'key':key,'text':text,'allocated':None}},{'written':{'message':m}}
  if key in seen_keys:
   require(status==409,'cross-author/other-place way key must conflict')
   fields(o,base|{'error'},'keyed reply denial shape');require(same(o['error'],{'code':'duplicate_id'}),'keyed reply wrong error')
   return {'keyedReply':{'root':args['root'],'after':args['after'],'key':key,'text':text,'allocated':None}},'duplicateId'
  require(status==200,'unsupported keyed direct reply')
  fields(o,base|{'message'},'keyed reply success shape');m=message(o['message'],channel);seen_keys[key]=text;reply_fingerprints[key]=digest
  return {'keyedReply':{'root':args['root'],'after':args['after'],'key':key,'text':text,'allocated':m['id']}},{'written':{'message':m}}
 if op=='message.edit':
  fields(args,common|{'id','action','text','revision'},'browser edit argument shape');require(args['method']=='POST' and args['action']=='edit' and pos(args['id']) and pos(args['revision']),'unsupported edit input')
  if status==200:fields(o,base|{'message'},'edit success shape');obs={'written':{'message':message(o['message'],channel)}}
  else:fields(o,base|{'error'},'edit denial shape');require(same(o['error'],{'code':'revision_conflict'}),'edit wrong error');obs='revisionConflict'
  return {'base':{'command':{'edit':{'id':args['id'],'revision':args['revision'],'text':check_text(args['text'])}}}},obs
 if op=='messages.read':
  fields(args,common|{'id','limit'},'browser UI read argument shape');require(args['method']=='GET' and same(args['limit'],100) and pos(args['id']) and status==200,'unsupported UI thread read')
  fields(o,base|{'message','replies'},'thread read shape');require(type(o['replies']) is list,'reply list invalid');root=message(o['message'],channel);replies=[message(r,channel) for r in o['replies']]
  return {'base':{'command':{'read':{'id':args['id']}}}},{'thread':{'root':root,'replies':replies}}
 raise Rejected('unsupported selected browser operation')

def build_witness(trace,case):
 backend=CASES[case];restarted=case in RESTART_CASES;ui_evidence=RESTART_UI if restarted else UI;rows=load_trace(trace,case);initial=rows[0];require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==[],'missing initial browser readback')
 epoch=initial['observation'].get('authEpoch');require(pos(epoch),'invalid initial epoch');empty=snapshot(initial['observation'],None,epoch,{},backend=backend)
 prior=initial['observation'];seen_keys={};reply_fingerprints={};records=[];completed=['snapshot-initial'];idx=1;channel=None;before_state=None;raw_ops=[]
 for i,op in enumerate(BROWSER_RESTART_OPS if restarted else BROWSER_OPS):
  if i==(4 if restarted else 8):
   before=rows[idx];barrier=rows[idx+1];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(completed),'missing before-restart readback or causal chain')
   before_state=snapshot(before['observation'],channel,epoch,seen_keys,prior,backend,reply_fingerprints);require(same(before_state,records[-1]['readback']),'state changed before restart');prior=before['observation'];completed.append(before['opId'])
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(completed) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual graceful browser restart barrier missing');completed.append('restart')
  inv,res,rb=rows[idx:idx+3];idx+=3;oid=f'op{i+1}'
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==op and same(inv['caller'],{'principal':1,'actor':11,'authEpoch':epoch}) and set(inv['happensAfter'])==set(completed),'mandatory browser operation missing')
  require(res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'independent per-operation snapshot missing')
  if i==0:
   args=fields(inv['args'],{'workspace','method','resource','channel'},'channel bootstrap args');o=fields(res['observation'],{'scope','status','channel','privilegedAuthEpochAfter','browserUi'},'channel bootstrap response')
   require(same(args['workspace'],1) and args['method']=='POST' and args['resource']=='channels' and args['channel']=='f14-live' and same(o['status'],200) and res['knowledge']=='success' and o['scope']=='actual Chromium request response' and same(o['browserUi'],UI[0]),'invalid browser bootstrap')
   ch=fields(o['channel'],{'id','path'},'bootstrap channel identity');require(pos(ch['id']) and ch['path']==args['channel'] and same(o['privilegedAuthEpochAfter'],epoch+1),'bootstrap epoch/channel mismatch')
   channel={'id':ch['id'],'path':ch['path'],'visibility':'workspace'};epoch+=1;require(same(snapshot(rb['observation'],channel,epoch,seen_keys,prior,backend,reply_fingerprints),empty),'bootstrap introduced message effects')
  else:
   cmd,obs=browser_observe(ui_evidence[i],inv,res,channel,seen_keys,reply_fingerprints);snap=snapshot(rb['observation'],channel,epoch,seen_keys,prior,backend,reply_fingerprints)
   records.append({'command':cmd,'observed':obs,'readback':snap});raw_ops.append((cmd,obs))
  prior=rb['observation'];completed.extend([oid,rb['opId']])
 # Exact selected UI and adverse probes, not merely arbitrary accepted history.
 def base(x,k):return x[0]['base']['command'][k]
 if restarted:
  a,b,c,d,e,f,g,h=raw_ops;root=base(a,'post');reply=b[0]['keyedReply'];edit=base(c,'edit');r1=base(d,'read');retry=base(e,'post');conflict=f[0]['keyedReply'];stale=base(g,'edit');r2=base(h,'read')
  require(pos(root['key']) and root['allocated'] is not None and root['text']==TEXTS['root'] and reply['root']==reply['after']==root['allocated'] and reply['text']==TEXTS['reply'] and reply['key']!=root['key'],'actual browser root/keyed direct reply missing')
  require(edit['id']==stale['id']==r1['id']==r2['id']==root['allocated'] and edit['revision']==stale['revision'] and edit['text']==TEXTS['edited'] and stale['text']==TEXTS['conflict'] and isinstance(c[1],dict) and g[1]=='revisionConflict','actual browser material edit or stale denial missing')
  require(root['key']==retry['key']==conflict['key'] and conflict['root']==root['allocated'] and conflict['text']==TEXTS['conflict'] and retry['allocated'] is None and conflict['allocated'] is None and same(e[1],c[1]) and f[1]=='duplicateId','actual browser post-restart same-place replay / other-place conflict missing')
  require(isinstance(d[1],dict) and same(d[1],h[1]),'post-restart actual browser authoritative reads differ')
 else:
  a,b,c,d,e,f,g,h=raw_ops;pa=base(a,'post');reply=b[0]['keyedReply'];pc,pd=base(c,'post'),base(d,'post');pe=raw_ops[4][0]['keyedReply'];ef,eg=base(f,'edit'),base(g,'edit');read=base(h,'read')
  require(pos(pa['key']) and pa['allocated'] is not None and pa['text']==TEXTS['root'] and reply['root']==reply['after']==pa['allocated'] and reply['text']==TEXTS['reply'] and reply['key']!=pa['key'],'actual root/keyed direct reply case missing')
  require(pos(pc['key']) and pc['key'] not in (pa['key'],reply['key']) and pc['allocated'] is not None and pc['key']==pd['key']==pe['key'] and pc['text']==pd['text']==TEXTS['keyed'] and pe['root']==pa['allocated'] and pe['text']==TEXTS['conflict'] and pd['allocated'] is None and pe['allocated'] is None and same(c[1],d[1]) and raw_ops[4][1]=='duplicateId','actual browser keyed retry / other-place conflict scenario absent')
  require(ef['id']==eg['id']==pa['allocated']==read['id'] and ef['revision']==eg['revision'] and ef['text']==TEXTS['edited'] and eg['text']==TEXTS['conflict'] and isinstance(f[1],dict) and g[1]=='revisionConflict' and isinstance(h[1],dict),'actual browser edit conflict/restart scenario absent')
 last=rows[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(completed),'final independent restart readback missing')
 final=snapshot(last['observation'],channel,epoch,seen_keys,prior,backend,reply_fingerprints);require(same(final,records[-1]['readback']) and same(final,before_state),'restart state differs')
 require(idx+1==len(rows),'unconsumed raw browser records');return {'version':2,'contractC2Sha256':C2,'contractC8Sha256':C8,'actor':11,'channel':channel['id'],'initialReadback':empty,'records':records,'restartReadback':final}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  require(a.case in CASES,'unsupported browser case');w=build_witness(a.trace,a.case);run_oracle(a.oracle,w)
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(w,strict(a.witness.read_bytes())),'supplied witness not exact reconstruction of actual browser observations')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':REASON[a.case]}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as e:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(e)[:160] if isinstance(e,Rejected) else type(e).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
