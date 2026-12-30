#!/usr/bin/env python3
"""Selected official MCP HTTP SDK delegated post/reply/retry/conflict/read.
No edit tool, CLI/stdio substitution, hidden visibility race or general C3 proof.
A real grant/credential snapshot and actual result ID plus independent SQL
readback support the selected current-agent message model projection.
"""
from __future__ import annotations
import argparse,pathlib,re,subprocess
from message_roundtrip import (current_projection,current_projection_matches,V8_FIELDS,require,Rejected,nat,pos,hexsha,same,canonical,sha,strict,fields,TRACE_FIELDS,HEADER_FIELDS,TRACE_PINS,PG_READBACK,literal_terms,receipt_digest)
P=pathlib.Path
CASES={f'f14.{b}.mcp-http.message-roundtrip':b for b in ('sqlite','postgres')}
OPS=['board_post','board_post','board_post','board_reply','board_thread_get','board_thread_get']
CHANNEL='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY_TEXT='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
AUTH={'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'board-access','credentialRevoked':False,'resourceMatches':True,'issuerMatches':True,'clientMatches':True,'scopes':['board:read','message:write']}
CATALOG=['board_channel_messages','board_channels_list','board_post','board_reply','board_thread_get','board_workspace_get']
V8_HTTP_CATALOG=['board_attachment_download_url', 'board_attachment_get', 'board_channel_messages', 'board_channels_list', 'board_guide', 'board_message_delete', 'board_message_edit', 'board_post', 'board_reply', 'board_schema_get', 'board_schemas_list', 'board_search', 'board_thread_get', 'board_typing', 'board_typing_list', 'board_workspace_get']
V8_STDIO_CATALOG=['board_channel_messages', 'board_channels_list', 'board_guide', 'board_message_delete', 'board_message_edit', 'board_post', 'board_reply', 'board_schema_get', 'board_schemas_list', 'board_search', 'board_thread_get', 'board_workspace_get']
V8_EMPTY_DECORATIONS={"reactions":[],"attachments":[],"labels":[],"blocks":[],"reactions_more":False}
SDK={'scope':'actual official MCP SDK response','sdk':'2.6.0','protocol':'2026-07-28','catalog':CATALOG,'methods':['server/discover','tools/list','tools/call'],'statuses':[200,200,200]}
def selected_sdk(snapshot,backend,legacy,stdio=False):
 # Preserve historical catalog grammar; require the full actual authorized
 # catalog for the selected current projection format.
 if current_projection(snapshot['migrations'],backend):
  return dict(legacy,catalog=V8_STDIO_CATALOG if stdio else V8_HTTP_CATALOG)
 return legacy
def require_current_dcr(snapshot,backend,observed,expected):
 require(not current_projection(snapshot['migrations'],backend) or same(observed,expected),'current delegated capture requires exact DCR bootstrap')
BOOT={'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True}
DCR_BOOT={**{k:v for k,v in BOOT.items() if k!='operatorProvisioned'},
          'scope':BOOT['scope'].replace('actual native provision','actual DCR registration'),
          'dynamicRegistered':True}
DCR_AUTH=dict(AUTH,grantUnrestricted=False,grantChannelsMatch=True)
SNAP={'scope','head','floor','lastWall','authEpoch','authority','channels','messages','eventLog','receipts','searchProjection','migrations'}
MSG={'id','channel','root','replyTo','actor','text','revision','version','deleted'}
SQL_MSG=MSG|{'thread','attribution','createdMs'}

def require_sdk_toolchain(header,db,v8,stdio=False):
 # A selected delegated trace cannot claim both adapter versions or carry the
 # independent browser/HTTP channel-create v4 marker. Retain the exact old
 # producer grammar and the explicitly synthetic model fixture grammar.
 transport='stdio' if stdio else 'HTTP';client='mcp-stdio' if stdio else 'mcp-http'
 sdk='actual official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP '+transport
 database='PostgreSQL 18.7 TLS/SCRAM' if db=='postgres' else 'SQLite'
 adapter=client+' message-roundtrip '+('v3 per-operation independent DB readback; selected post/reply/read only' if v8 else 'v2 per-operation independent DB readback; no edit tool')
 auth='signed A2 owner-local credential and disposable grant' if stdio else 'signed A2/OAuth PKCE disposable owner-agent grant'
 actual='Blood 0.0.26 immutable native artifact; '+sdk+'; '+auth+'; '+database+'/local; '+adapter
 runtime=r'(?:; verified native libpq SHA256=[0-9a-f]{64}; libpqVersion=[1-9][0-9]{5,8})?'
 authored='SYNTHETIC ONLY; '+sdk+' (simulated); '+(database if db=='postgres' else database+'/local')+'; '+adapter
 run='f14-'+db+'-'+client+'-message-roundtrip-';toolchain=header['toolchain'];ident=header['runId']
 require(type(toolchain) is str and (ident==run+'SYNTHETIC-ONLY' and toolchain==authored or re.fullmatch(re.escape(run)+r'[a-f0-9]{32}',ident) is not None and re.fullmatch(re.escape(actual)+runtime,toolchain) is not None),'SDK/adapter marker missing or inconsistent')

def load(path,db):
 raw=path.read_bytes();require(0<len(raw)<=1024*1024,'trace bound');lines=raw.splitlines();require(len(lines)==23 and all(0<len(x)<=128*1024 for x in lines),'mandatory MCP trace count')
 rows=[strict(x) for x in lines];h=fields(rows[0]['header'],HEADER_FIELDS,'header')
 require(same(h['version'],1) and h['backend']==db and h['layer']=='clientCapture' and hexsha(h['productSha'],40) and hexsha(h['verificationSha'],40) and hexsha(h['binarySha256']) and type(h['runId']) is str and h['runId'].startswith('f14-'+db+'-mcp-http-message-roundtrip-'),'backend/scenario/header mismatch')
 require_sdk_toolchain(h,db,current_projection(rows[1]['observation']['migrations'],db))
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

def snapshot(s,db,epoch,channel,key_text,prior=None,*,authority=AUTH,reply_fingerprints=None):
 reply_fingerprints={} if reply_fingerprints is None else reply_fingerprints
 fields(s,SNAP|({'pgReadback'} if db=='postgres' else set()),'snapshot fields')
 require(s['scope']=='privileged independent delegated message snapshot, not public event delivery' and same(s['authEpoch'],epoch) and same(s['floor'],0) and nat(s['head']) and nat(s['lastWall']) and same(s['channels'],[channel]),'durable scope/epoch/floor/channel')
 if db=='postgres':require(same(s['pgReadback'],PG_READBACK),'invalid independent PG readback')
 a=fields(s['authority'],set(authority)|{'checkedAt','credentialUntil','grantUntil'},'authority snapshot');require(all(same(a[k],v) for k,v in authority.items()) and all(nat(a[k]) for k in ('checkedAt','credentialUntil','grantUntil')) and s['lastWall']<=a['checkedAt']<a['credentialUntil']<=a['grantUntil'],'inactive/expired/substituted delegated authority')
 for k in ('messages','eventLog','receipts','searchProjection','migrations'):require(type(s[k]) is list,'snapshot collection invalid')
 require(s['head']==len(s['eventLog']) and bool(s['migrations']) and all(type(m) is list and len(m)==3 and pos(m[0]) and m[1]==db and hexsha(m[2]) for m in s['migrations']),'head/migrations invalid')
 v8=current_projection(s['migrations'],db)
 if prior is not None:
  require(a['checkedAt']>=prior['authority']['checkedAt'] and same(a['credentialUntil'],prior['authority']['credentialUntil']) and same(a['grantUntil'],prior['authority']['grantUntil']) and s['lastWall']>=prior['lastWall'] and same(s['migrations'],prior['migrations']) and len(s['eventLog'])>=len(prior['eventLog']) and same(s['eventLog'][:len(prior['eventLog'])],prior['eventLog']),'authority/clock/migration/event prefix reversed')
 msgs=[];byid={};threads={}
 for m in s['messages']:
  fields(m,SQL_MSG,'SQL message fields');require(pos(m['id']) and m['id'] not in byid and same(m['channel'],channel['id']) and pos(m['thread']) and same(m['actor'],22) and same(m['revision'],1) and same(m['version'],1) and same(m['deleted'],False) and m['replyTo'] is None and (m['root'] is None or pos(m['root'])) and m['text'] in (ROOT_TEXT,REPLY_TEXT) and nat(m['createdMs']) and m['createdMs']<=s['lastWall'] and same(m['attribution'],{'credentialMatches':True,'grantMatches':True,'ownerMatches':True}),'delegated message identity/attribution')
  if m['root'] is None:require(m['thread'] not in threads,'duplicate root thread');threads[m['thread']]=m['id']
  byid[m['id']]=m;msgs.append({k:m[k] for k in MSG})
 for m in s['messages']:require(threads.get(m['thread'])==(m['id'] if m['root'] is None else m['root']),'thread/root mismatch')
 require(len(byid)<=2 and len(threads)<=1,'selected one-thread scope');msgs.sort(key=lambda m:m['id'])
 events=[];seen=set();subjects=set();clock=0
 for i,e in enumerate(s['eventLog'],1):
  fields(e,{'seq','id','kind','channel','actor','occurredMs','subjectType','subject','data','policyMatchesChannel'},'event fields');mid=e['subject'];require(same(e['seq'],i) and pos(e['id']) and e['id'] not in seen and pos(mid) and mid in byid and mid not in subjects and same(e['channel'],channel['id']) and same(e['actor'],22) and e['kind']=='message.created' and e['subjectType']=='message' and same(e['policyMatchesChannel'],True) and nat(e['occurredMs']) and clock<=e['occurredMs']<=s['lastWall'] and same(e['occurredMs'],byid[mid]['createdMs']),'event identity/actor/policy/time');seen.add(e['id']);subjects.add(mid);clock=e['occurredMs'];root=byid[mid]['root'];require(same(e['data'],{'rootId':mid if root is None else root,'parentId':root,'version':1}),'event parent/version mismatch');events.append({'seq':i,'actor':22,'channel':channel['id'],'subject':mid,'kind':'message.created','root':mid if root is None else root,'parent':root,'version':1,'revision':None})
 require(subjects==set(byid),'message/event completeness');receipt=[];keys=set()
 for r in s['receipts']:
  fields(r,{'actor','digest','key','operation','result'},'receipt fields');k=r['key'];mid=r['result'];require(same(r['actor'],22) and r['operation']=='post.create' and pos(k) and k not in keys and k in key_text and pos(mid) and mid in byid and ((byid[mid]['root'] is not None and hexsha(reply_fingerprints[k]) and r['digest']==reply_fingerprints[k]) if k in reply_fingerprints else (byid[mid]['root'] is None and r['digest']==receipt_digest(channel['path'],key_text[k]))),'wrong delegated receipt fingerprint/actor/result');keys.add(k);receipt.append({'actor':22,'key':k,'result':mid})
 require(len(receipt)<=1+len(reply_fingerprints),'duplicate receipt');receipt.sort(key=lambda r:r['key']);projection=[]
 for q in s['searchProjection']:
  fields(q,V8_FIELDS if v8 else {'message','channel','terms','updatedMs'},'search fields');mid=q['message'];require(pos(mid) and mid in byid and mid not in projection and same(q['channel'],channel['id']) and same(q['updatedMs'],byid[mid]['createdMs']) and (current_projection_matches(q,byid[mid]['text']) if v8 else q['terms']==literal_terms(byid[mid]['text'])),'invalid search projection');projection.append(mid)
 require(set(projection)==set(byid),'projection completeness');return {'messages':msgs,'events':events,'receipts':receipt,'projection':sorted(projection)}

def wire(v,s,channel):
 v8=current_projection(s['migrations'],s['migrations'][0][1])
 fields(v,MSG|{'thread','createdMs','onBehalfMatchesOwner'}|({'decorations'} if v8 else set()),'delegated public fields')
 if v8:require(same(v['decorations'],V8_EMPTY_DECORATIONS),'unexpected selected public decorations')
 m=next((x for x in s['messages'] if same(x['id'],v['id'])),None);require(m is not None and same(v['onBehalfMatchesOwner'],True) and v['channel']==channel['path'],'public delegation mismatch')
 require(all(same(v[k],m[k]) for k in (MSG-{'channel'})|{'thread','createdMs'}),'public read contradicts independent SQL')
 return {k:m[k] for k in MSG}

def build(path,case):
 require(case in CASES,'unsupported case');db=CASES[case];r=load(path,db);auth,initial=r[:2]
 require(auth['kind']=='barrier' and auth['opId']=='oauth' and auth['operation']=='oauth.bootstrap' and auth['happensAfter']==[] and (same(auth['observation'],BOOT) or same(auth['observation'],DCR_BOOT)),'actual native OAuth setup missing')
 authority=DCR_AUTH if same(auth['observation'],DCR_BOOT) else AUTH
 require(initial['kind']=='durableReadback' and initial['opId']=='snapshot-initial' and initial['operation']=='readback' and initial['happensAfter']==['oauth'],'authenticated empty readback missing')
 prev=initial['observation'];epoch=prev['authEpoch'];require(pos(epoch),'invalid current authority');channel=fields(prev['channels'][0],{'id','path','visibility'},'channel');require(pos(channel['id']) and channel['path']==CHANNEL and channel['visibility']=='workspace','channel mismatch');keys={};empty=snapshot(prev,db,epoch,channel,keys,authority=authority);require(empty=={'messages':[],'events':[],'receipts':[],'projection':[]},'bootstrap not empty');done=['oauth','snapshot-initial'];records=[];idx=2;root=None;reply=None;first_key=None;pre=None;read=None
 require_current_dcr(prev,db,auth['observation'],DCR_BOOT)
 sdk=selected_sdk(prev,db,SDK)
 for n,op in enumerate(OPS,1):
  if n==6:
   before,barrier=r[idx:idx+2];idx+=2
   require(before['kind']=='durableReadback' and before['opId']=='snapshot-before-restart' and before['operation']=='readback' and set(before['happensAfter'])==set(done),'before restart readback missing');pre=snapshot(before['observation'],db,epoch,channel,keys,prev,authority=authority);require(same(pre,records[-1]['readback']),'before restart state changed');prev=before['observation'];done.append('snapshot-before-restart')
   require(barrier['kind']=='barrier' and barrier['opId']=='restart' and barrier['operation']=='server.restart' and set(barrier['happensAfter'])==set(done) and same(barrier['observation'],{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0}),'actual restart missing');done.append('restart')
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
  print(canonical({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'selected_'+CASES[a.case]+'_official_mcp_sdk_delegated_message_roundtrip_v2'}));return 0
 except (Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,OSError,subprocess.SubprocessError) as err:
  print(canonical({'id':a.case,'verdict':'rejected','reason':str(err)[:160] if isinstance(err,Rejected) else type(err).__name__}));return 1
if __name__=='__main__':raise SystemExit(main())
