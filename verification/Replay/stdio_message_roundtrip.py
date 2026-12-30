#!/usr/bin/env python3
"""Selected official MCP stdio SDK delegated post/reply/retry/conflict/read.
No edit tool, CLI/HTTP substitution, hidden visibility race, active stream or general C3 proof.
A real grant/credential snapshot and actual result ID plus independent SQL
readback support the selected current-agent message model projection.
"""
from __future__ import annotations
import argparse,pathlib,subprocess
from message_roundtrip import (current_projection,require,Rejected,nat,pos,hexsha,same,canonical,sha,strict,fields,TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,PG_READBACK,literal_terms,receipt_digest)
from mcp_message_roundtrip import snapshot as domain_snapshot,wire,selected_sdk,require_current_dcr
P=pathlib.Path
CASES={f'f14.{b}.mcp-stdio.message-roundtrip':b for b in ('sqlite','postgres')}
OPS=['board_post','board_post','board_post','board_reply','board_thread_get','board_thread_get']
CHANNEL='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY_TEXT='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
AUTH={'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'local-cli','credentialRevoked':False,'resourceMatches':True,'digestMatches':True,'noOAuthAccessLink':True,'scopes':['board:read','message:write']}
CATALOG=['board_channel_messages','board_channels_list','board_post','board_reply','board_thread_get','board_workspace_get']
SDK={'scope':'actual official MCP SDK stdio response','sdk':'2.6.0','protocol':'2026-07-28','catalog':CATALOG,'methods':['tools/call'],'correlatedResponse':True,'transport':'stdio'}
BOOT={'scope':'actual native provision + signed fixture owner local credential','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'localCredentialIssued':True,'noStore':True,'httpBearerRejected':True,'protectedFile':True,'sdkDiscovered':True,'setupObservedMethods':['tools/list'],'listenerStopped':True}
DCR_BOOT={**{k:v for k,v in BOOT.items() if k!='operatorProvisioned'},
          'scope':BOOT['scope'].replace('actual native provision','actual DCR registration'),
          'dynamicRegistered':True}
DCR_AUTH=dict(AUTH,grantUnrestricted=False,grantChannelsMatch=True)
SNAP={'scope','head','floor','lastWall','authEpoch','authority','channels','messages','eventLog','receipts','searchProjection','migrations'}
MSG={'id','channel','root','replyTo','actor','text','revision','version','deleted'}
SQL_MSG=MSG|{'thread','attribution','createdMs'}

def load(path,db):
 raw=path.read_bytes();require(0<len(raw)<=1024*1024,'trace bound');lines=raw.splitlines();require(len(lines)==23 and all(0<len(x)<=128*1024 for x in lines),'mandatory MCP trace count')
 rows=[strict(x) for x in lines];h=fields(rows[0]['header'],HEADER_FIELDS,'header')
 require(same(h['version'],1) and h['backend']==db and h['layer']=='clientCapture' and hexsha(h['productSha'],40) and hexsha(h['verificationSha'],40) and hexsha(h['binarySha256']) and type(h['runId']) is str and h['runId'].startswith('f14-'+db+'-mcp-stdio-message-roundtrip-'),'backend/scenario/header mismatch')
 marker='PostgreSQL 18.7 TLS/SCRAM' if db=='postgres' else 'SQLite/local';require(type(h['toolchain']) is str and marker in h['toolchain'] and 'actual official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP stdio' in h['toolchain'] and ('mcp-stdio message-roundtrip v3 per-operation independent DB readback; selected post/reply/read only' if current_projection(rows[1]['observation']['migrations'],db) else 'mcp-stdio message-roundtrip v2 per-operation independent DB readback; no edit tool') in h['toolchain'],'SDK/adapter marker missing')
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

# Shared domain readback constraints; local credential authority is expressly
# distinct, never substituted with HTTP OAuth facts.
def snapshot(s,db,epoch,channel,key_text,prior=None,*,authority=AUTH):
 return domain_snapshot(s,db,epoch,channel,key_text,prior,authority=authority)

def build(path,case):
 require(case in CASES,'unsupported case');db=CASES[case];r=load(path,db);auth,initial=r[:2]
 require(auth['kind']=='barrier' and auth['opId']=='local' and auth['operation']=='local.bootstrap' and auth['happensAfter']==[] and (same(auth['observation'],BOOT) or same(auth['observation'],DCR_BOOT)),'actual native local credential setup missing')
 authority=DCR_AUTH if same(auth['observation'],DCR_BOOT) else AUTH
 require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==['local'],'authenticated empty readback missing')
 prev=initial['observation'];epoch=prev['authEpoch'];require(pos(epoch),'invalid current authority');channel=fields(prev['channels'][0],{'id','path','visibility'},'channel');require(pos(channel['id']) and channel['path']==CHANNEL and channel['visibility']=='workspace','channel mismatch');keys={};empty=snapshot(prev,db,epoch,channel,keys,authority=authority);require(empty=={'messages':[],'events':[],'receipts':[],'projection':[]},'bootstrap not empty');done=['local','snapshot-initial'];records=[];idx=2;root=None;reply=None;first_key=None;pre=None;read=None
 require_current_dcr(prev,db,auth['observation'],DCR_BOOT)
 sdk=selected_sdk(prev,db,SDK,stdio=True)
 for n,op in enumerate(OPS,1):
  if n==6:
   before,barrier=r[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(done),'before restart readback missing');pre=snapshot(before['observation'],db,epoch,channel,keys,prev,authority=authority);require(same(pre,records[-1]['readback']),'before restart state changed');prev=before['observation'];done.append('snapshot-before-restart')
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(done) and same(barrier['observation'],{'scope':'closed and reaped actual SDK stdio server then distinct server PID with same DB','firstSdkClosed':True,'firstProcessGone':True,'newProcessDistinct':True}),'actual restart missing');done.append('restart')
  inv,res,rb=r[idx:idx+3];idx+=3;oid=f'op{n}';args=inv['args'];o=res['observation'];s=rb['observation']
  require(inv['kind']=='invocation' and inv['opId']==oid and inv['operation']==op and same(inv['caller'],{'principal':1,'actor':22,'authEpoch':epoch}) and set(inv['happensAfter'])==set(done) and res['kind']=='response' and res['opId']==oid and rb['kind']=='durableReadback' and rb['operation']=='readback' and rb['opId']=='readback-'+oid and rb['happensAfter']==[oid],'mandatory SDK op/readback missing')
  require(all(same(o.get(k),v) for k,v in sdk.items()),'actual SDK protocol/catalog/one-call evidence mismatch')
  if n<=3:
   fields(args,{'channel','text','key'},'MCP post args');require(args['channel']==CHANNEL and pos(args['key']) and args['text']==(CONFLICT if n==3 else ROOT_TEXT),'selected keyed args')
   if n==1:first_key=args['key'];keys[first_key]=ROOT_TEXT
   else:require(same(args['key'],first_key),'retry used different key')
   snap=snapshot(s,db,epoch,channel,keys,prev,authority=authority)
   if n==3:fields(o,set(SDK)|{'error'},'MCP post denial');require(o['error']=='duplicate_id' and res['knowledge']=='denial','conflicting key not denied');cmd={'post':{'key':first_key,'text':CONFLICT,'allocated':None}};obs='duplicateId'
   else:
    fields(o,set(SDK)|{'messageId','replayed'},'MCP post result');require(res['knowledge']=='success' and pos(o['messageId']) and same(o['replayed'],n==2),'post/retry response mismatch')
    if n==1:root=o['messageId']
    require(same(o['messageId'],root),'replay returned different ID');m=next((m for m in snap['messages'] if m['id']==root),None);require(m is not None,'observed post ID missing from SQL');cmd={'post':{'key':first_key,'text':ROOT_TEXT,'allocated':root if n==1 else None}};obs={'written':{'message':m}}
  elif n==4:
   require(same(args,{'parent':root,'text':REPLY_TEXT}),'direct reply args');snap=snapshot(s,db,epoch,channel,keys,prev,authority=authority);fields(o,set(SDK)|{'messageId','replayed'},'reply result');require(res['knowledge']=='success' and pos(o['messageId']) and o['messageId']!=root and same(o['replayed'],False),'reply ID/replay mismatch');reply=o['messageId'];m=next((m for m in snap['messages'] if m['id']==reply),None);require(m is not None,'reply ID missing from SQL');cmd={'reply':{'root':root,'text':REPLY_TEXT,'allocated':reply}};obs={'written':{'message':m}}
  else:
   require(same(args,{'id':root}),'thread read args');snap=snapshot(s,db,epoch,channel,keys,prev,authority=authority);fields(o,set(SDK)|{'root','replies','nextCursor'},'thread result');require(res['knowledge']=='success' and o['nextCursor'] is None and type(o['replies']) is list and len(o['replies'])==1,'thread read incomplete');rm=wire(o['root'],s,channel);rr=wire(o['replies'][0],s,channel);require(rm['id']==root and rr['id']==reply,'thread IDs mismatch');cmd={'read':{'id':root}};obs={'thread':{'root':rm,'replies':[rr]}}
   if n==5:read=obs
   else:require(same(obs,read),'thread read changed after restart')
  records.append({'command':cmd,'observed':obs,'readback':snap});prev=s;done.extend([oid,rb['opId']])
 last=r[idx];require(last['kind']=='durableReadback' and last['opId']=='snapshot-after-restart' and last['operation']=='readback' and set(last['happensAfter'])==set(done) and idx+1==len(r),'final durable readback missing');final=snapshot(last['observation'],db,epoch,channel,keys,prev,authority=authority);require(same(final,records[-1]['readback']) and same(final,pre),'restart changed durable state')
 return {'version':1,'contractC2Sha256':TRACE_PINS['C2'],'contractC8Sha256':TRACE_PINS['C8'],'actor':22,'channel':channel['id'],'initialReadback':empty,'records':records,'restartReadback':final}

def main():
 p=argparse.ArgumentParser();p.add_argument('--trace',type=P,required=True);p.add_argument('--witness',type=P,required=True);p.add_argument('--oracle',type=P,required=True);p.add_argument('--case',required=True);p.add_argument('--prepare',action='store_true');a=p.parse_args()
 try:
  w=build(a.trace,a.case);require(a.oracle.is_file() and not a.oracle.is_symlink(),'oracle unavailable');r=subprocess.run([str(a.oracle.resolve())],input=(canonical(w)+'\n').encode(),capture_output=True,timeout=60);require(r.returncode==0 and same(strict(r.stdout),{'verdict':'accepted'}),'Lean delegated message witness rejected')
  if a.prepare:require(not a.witness.exists(),'witness already exists');a.witness.write_text(canonical(w)+'\n')
  else:require(a.witness.is_file() and a.witness.stat().st_size<=1024*1024 and same(strict(a.witness.read_bytes()),w),'witness not exact reconstruction')
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_'+CASES[a.case]+'_official_mcp_stdio_sdk_delegated_message_roundtrip_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as err:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(err)[:160] if isinstance(err,Rejected) else type(err).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
