#!/usr/bin/env python3
"""Actual native U4 CLI delegated scoped keyed message and distinct restart-before-retry
captures. Native process outputs, not direct SDK substitute. Keyed direct reply
uses actual --after root guard and independent opaque-parent fingerprint proof.
"""
from __future__ import annotations
import argparse,pathlib,re,subprocess
from message_roundtrip import (current_projection,require,Rejected,nat,pos,hexsha,same,canonical,sha,strict,fields,TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,run_oracle)
from mcp_message_roundtrip import (require_current_dcr,snapshot,wire,CHANNEL,ROOT_TEXT,REPLY_TEXT,CONFLICT,BOOT,DCR_BOOT,AUTH,DCR_AUTH)
P=pathlib.Path
CASES={f'f14.{b}.cli.{s}':(b,s) for b in ('sqlite','postgres') for s in ('message-roundtrip','restart-readback')}
OPS=['post','retry','conflict','reply','read','read']
RESTART_OPS=['post','reply','read','retry','conflict','read']
def load(path,db,scenario):
 raw=path.read_bytes();require(0<len(raw)<=1024*1024,'trace bound');lines=raw.splitlines();require(len(lines)==23 and all(0<len(x)<=128*1024 for x in lines),'mandatory MCP trace count')
 rows=[strict(x) for x in lines];h=fields(rows[0]['header'],HEADER_FIELDS,'header')
 require(same(h['version'],1) and h['backend']==db and h['layer']=='clientCapture' and hexsha(h['productSha'],40) and hexsha(h['verificationSha'],40) and hexsha(h['binarySha256']) and type(h['runId']) is str and re.fullmatch('f14-'+db+'-cli-'+scenario+'-[a-f0-9]{32}',h['runId']),'backend/scenario/header mismatch')
 marker='PostgreSQL 18.7 TLS/SCRAM' if db=='postgres' else 'SQLite';root=P(__file__).resolve().parents[2]
 base='Blood 0.0.26 immutable native artifact; actual native U4 CLI; official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+marker+'/local; cli '+scenario+(' v3' if current_projection(rows[1]['observation']['migrations'],db) else ' v2')+' per-operation independent DB readback; helper SHA256='+sha(root/'cli/client.mjs')+'; CLI lock SHA256='+sha(root/'cli/package-lock.json')+'; Node v24.24.0'
 release_suffix=r'; CLI bundle mode=release; CLI package SHA256='+sha(root/'cli/package.json')+r'; Node binary SHA256=[0-9a-f]{64}; CLI bundle tree SHA256=[0-9a-f]{64}(?:; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8})?'
 require(type(h['toolchain']) is str and (h['toolchain']==base or re.fullmatch(re.escape(base)+release_suffix,h['toolchain'])),'exact native CLI/helper/lock/runtime marker missing')
 pins=h['contractSha256'];require(type(pins) is list and len(pins)==len(TRACE_PINS) and all(type(x) is list and len(x)==2 and x[0] in TRACE_PINS and hexsha(x[1]) for x in pins) and dict(pins)==TRACE_PINS,'unsupported contract pin')
 complete=set();pending=None
 for i,r in enumerate(rows,1):
  fields(r,TRACE_FIELDS,'trace row');require(same(r['header'],h) and same(r['sequence'],i) and r['decisionTime'] is None,'identity/order or unsupported decision time')
  oid=r['opId'];kind=r['kind'];require(type(oid) is str and oid and type(r['args']) is dict and type(r['observation']) is dict and type(r['happensAfter']) is list and all(type(x) is str for x in r['happensAfter']) and len(set(r['happensAfter']))==len(r['happensAfter']) and set(r['happensAfter'])<=complete and oid not in r['happensAfter'],'causal record invalid')
  if kind=='invocation':
   require(pending is None and oid not in complete and r['observation']=={} and r['knowledge'] is None,'duplicate/overlap invocation');fields(r['caller'],{'principal','actor','authEpoch'},'caller');require(same(r['caller']['principal'],1) and same(r['caller']['actor'],22) and pos(r['caller']['authEpoch']),'delegated caller substitution');pending=r
  elif kind=='response':require(pending is not None and oid==pending['opId'] and r['operation']==pending['operation'] and same(r['caller'],pending['caller']) and r['args']=={} and r['happensAfter']==[] and r['knowledge'] in ('success','denial'),'response pairing');complete.add(oid);pending=None
  else:require(kind in ('durableReadback','barrier') and pending is None and oid not in complete and r['caller'] is None and r['knowledge'] is None and r['args']=={} and bool(r['observation']),'invalid durable/barrier');complete.add(oid)
 require(pending is None,'unpaired invocation');return rows

def build(path,case):
 require(case in CASES,'unsupported CLI case');db,scenario=CASES[case];r=load(path,db,scenario);auth,initial=r[:2]
 require(auth['kind']=='barrier' and auth['opId']=='oauth' and auth['operation']=='oauth.bootstrap' and auth['happensAfter']==[] and (same(auth['observation'],dict(BOOT,nativeCliAuthenticatedStatus=True)) or same(auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True))),'actual native CLI + OAuth setup missing')
 authority=DCR_AUTH if same(auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True)) else AUTH
 require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==['oauth'],'authenticated empty readback missing')
 prev=initial['observation'];epoch=prev['authEpoch'];require(pos(epoch),'invalid current authority');channel=fields(prev['channels'][0],{'id','path','visibility'},'channel');require(pos(channel['id']) and channel['path']==CHANNEL and channel['visibility']=='workspace','channel mismatch');keys={};reply_fingerprints={};empty=snapshot(prev,db,epoch,channel,keys,authority=authority);require(empty=={'messages':[],'events':[],'receipts':[],'projection':[]},'bootstrap not empty');done=['oauth','snapshot-initial'];records=[];idx=2;root=None;reply=None;first_key=None;pre=None;read=None
 require_current_dcr(prev,db,auth['observation'],dict(DCR_BOOT,nativeCliAuthenticatedStatus=True))
 for n,op in enumerate(RESTART_OPS if scenario=='restart-readback' else OPS,1):
  if n==(4 if scenario=='restart-readback' else 6):
   before,barrier=r[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(done),'before restart readback missing');pre=snapshot(before['observation'],db,epoch,channel,keys,prev,reply_fingerprints=reply_fingerprints,authority=authority);require(same(pre,records[-1]['readback']),'before restart state changed');prev=before['observation'];done.append('snapshot-before-restart')
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(done) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual restart missing');done.append('restart')
  inv,res,rb=r[idx:idx+3];idx+=3;oid=f'op{n}';args=inv['args'];o=res['observation'];s=rb['observation'];actual_op='cli.reply' if op=='reply' else 'cli.thread.show' if op=='read' else 'cli.post'
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==actual_op and same(inv['caller'],{'principal':1,'actor':22,'authEpoch':epoch}) and set(inv['happensAfter'])==set(done) and res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'mandatory native CLI op/readback missing')
  require(o['scope']=='actual native CLI process stdout' and same(o['exit'],1 if op=='conflict' else 0),'actual native CLI stdout/exit mismatch')
  common={'scope','exit'}
  if op in ('post','retry','conflict'):
   fields(args,{'channel','text','key'},'CLI post args');require(args['channel']==CHANNEL and pos(args['key']) and args['text']==(CONFLICT if op=='conflict' else ROOT_TEXT),'selected keyed args')
   if op=='post':first_key=args['key'];keys[first_key]=ROOT_TEXT
   else:require(same(args['key'],first_key),'retry used different key')
   snap=snapshot(s,db,epoch,channel,keys,prev,reply_fingerprints=reply_fingerprints,authority=authority)
   if op=='conflict':fields(o,common|{'error'},'CLI post denial');require(o['error']=='duplicate_id' and res['knowledge']=='denial','conflicting key not denied');cmd={'base':{'command':{'post':{'key':first_key,'text':CONFLICT,'allocated':None}}}};obs='duplicateId'
   else:
    fields(o,common|{'messageId','replayed'},'CLI post result');require(res['knowledge']=='success' and pos(o['messageId']) and same(o['replayed'],op=='retry'),'post/retry response mismatch')
    if op=='post':root=o['messageId']
    require(same(o['messageId'],root),'replay returned different ID');m=next((m for m in snap['messages'] if m['id']==root),None);require(m is not None,'observed post ID missing from SQL');cmd={'base':{'command':{'post':{'key':first_key,'text':ROOT_TEXT,'allocated':root if op=='post' else None}}}};obs={'written':{'message':m}}
  elif op=='reply':
   fields(args,{'root','parent','after','text','key','replyRequestSha256'},'CLI keyed reply args');key=args['key'];require(same(args['root'],root) and same(args['parent'],root) and same(args['after'],root) and args['text']==REPLY_TEXT and pos(key) and key not in keys and hexsha(args['replyRequestSha256']),'CLI keyed direct reply guard missing')
   keys[key]=REPLY_TEXT;reply_fingerprints[key]=args['replyRequestSha256'];snap=snapshot(s,db,epoch,channel,keys,prev,reply_fingerprints=reply_fingerprints,authority=authority);fields(o,common|{'messageId','replayed'},'reply result');require(res['knowledge']=='success' and pos(o['messageId']) and o['messageId']!=root and same(o['replayed'],False),'reply ID/replay mismatch');reply=o['messageId'];m=next((m for m in snap['messages'] if m['id']==reply),None);require(m is not None,'reply ID missing from SQL');cmd={'keyedReply':{'root':root,'after':root,'key':key,'text':REPLY_TEXT,'allocated':reply}};obs={'written':{'message':m}}
  else:
   require(same(args,{'id':root}),'thread read args');snap=snapshot(s,db,epoch,channel,keys,prev,reply_fingerprints=reply_fingerprints,authority=authority);fields(o,common|{'root','replies','nextCursor'},'thread result');require(res['knowledge']=='success' and o['nextCursor'] is None and type(o['replies']) is list and len(o['replies'])==1,'thread read incomplete');rm=wire(o['root'],s,channel);rr=wire(o['replies'][0],s,channel);require(rm['id']==root and rr['id']==reply,'thread IDs mismatch');cmd={'base':{'command':{'read':{'id':root}}}};obs={'thread':{'root':rm,'replies':[rr]}}
   if read is None:read=obs
   else:require(same(obs,read),'thread read changed after restart')
  records.append({'command':cmd,'observed':obs,'readback':snap});prev=s;done.extend([oid,rb['opId']])
 last=r[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(done) and idx+1==len(r),'final durable readback missing');final=snapshot(last['observation'],db,epoch,channel,keys,prev,reply_fingerprints=reply_fingerprints,authority=authority);require(same(final,records[-1]['readback']) and same(final,pre),'restart changed durable state')
 return {'version':2,'contractC2Sha256':TRACE_PINS['C2'],'contractC8Sha256':TRACE_PINS['C8'],'actor':22,'channel':channel['id'],'initialReadback':empty,'records':records,'restartReadback':final}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  w=build(a.trace,a.case);run_oracle(a.oracle,w)
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(strict(a.witness.read_bytes()),w),'witness not exact reconstruction')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_'+CASES[a.case][0]+'_actual_native_cli_'+CASES[a.case][1]+'_keyed_reply_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as err:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(err)[:160] if isinstance(err,Rejected) else type(err).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
