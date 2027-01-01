#!/usr/bin/env python3
"""Independent authored symbolic MCP SDK delegation/atomicity controls.
Optional actual private captures never become fixture or release evidence.
"""
import argparse,copy,hashlib,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/mcp_message_roundtrip.py';S='f14.sqlite.mcp-http.message-roundtrip';G='f14.postgres.mcp-http.message-roundtrip'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('challenge.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
CH='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
AUTH={'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'board-access','credentialRevoked':False,'resourceMatches':True,'issuerMatches':True,'clientMatches':True,'scopes':['board:read','message:write'],'checkedAt':120,'credentialUntil':3600200,'grantUntil':3600300}
SDK={'scope':'actual official MCP SDK response','sdk':'2.6.0','protocol':'2026-07-28','catalog':['board_channel_messages','board_channels_list','board_post','board_reply','board_thread_get','board_workspace_get'],'methods':['server/discover','tools/list','tools/call'],'statuses':[200,200,200]}
BOOT={'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True}
def fixture(db):
 h=copy.deepcopy(base.HEADER);h.update(backend=db,runId=f'f14-{db}-mcp-http-message-roundtrip-SYNTHETIC-ONLY',toolchain='SYNTHETIC ONLY; actual official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP (simulated); '+('SQLite/local' if db=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM')+'; mcp-http message-roundtrip v2 per-operation independent DB readback; no edit tool')
 rows=[];done=[];state={'scope':'privileged independent delegated message snapshot, not public event delivery','head':0,'floor':0,'lastWall':110,'authEpoch':7,'authority':copy.deepcopy(AUTH),'channels':[{'id':6,'path':CH,'visibility':'workspace'}],'messages':[],'eventLog':[],'receipts':[],'searchProjection':[],'migrations':[[1,db,'4'*64]]}
 if db=='postgres':state['pgReadback']=copy.deepcopy(PG)
 def append(kind,oid,op,args,obs,knowledge,caller,pred):rows.append({'header':copy.deepcopy(h),'sequence':len(rows)+1,'kind':kind,'opId':oid,'operation':op,'args':copy.deepcopy(args),'observation':copy.deepcopy(obs),'knowledge':knowledge,'caller':caller,'decisionTime':None,'happensAfter':list(pred)})
 def snap(oid,pred):append('durableReadback',oid,'readback',{},state,None,None,pred);done.append(oid)
 def msg(mid,text,root,ms):return {'id':mid,'channel':6,'thread':3,'root':root,'replyTo':None,'actor':22,'text':text,'revision':1,'version':1,'deleted':False,'createdMs':ms,'attribution':{'credentialMatches':True,'grantMatches':True,'ownerMatches':True}}
 def add(m):
  state['messages'].append(m);state['lastWall']=m['createdMs'];i=len(state['eventLog'])+1;state['head']=i;state['eventLog'].append({'seq':i,'id':i,'kind':'message.created','channel':6,'actor':22,'occurredMs':m['createdMs'],'subjectType':'message','subject':m['id'],'data':{'rootId':m['root'] or m['id'],'parentId':m['root'],'version':1},'policyMatchesChannel':True});state['searchProjection'].append({'message':m['id'],'channel':6,'terms':' '.join('t'+w.lower().encode().hex() for w in m['text'].split()),'updatedMs':m['createdMs']})
 def call(n,op,args,obs,mut=None):
  oid=f'op{n}';caller={'principal':1,'actor':22,'authEpoch':7};append('invocation',oid,op,args,{},None,caller,done)
  if mut:mut()
  state['authority']['checkedAt']=max(state['authority']['checkedAt']+1,state['lastWall']+1)
  append('response',oid,op,{},dict(SDK,**obs),'denial' if 'error' in obs else 'success',caller,[]);done.append(oid);snap('readback-'+oid,[oid])
 root=msg(31,ROOT_TEXT,None,130);reply=msg(32,REPLY,31,140);key=5
 def create_root():
  add(root);dg=hashlib.sha256(json.dumps(['post.create','channel',CH,ROOT_TEXT],separators=(',',':')).encode()).hexdigest();state['receipts']=[{'actor':22,'operation':'post.create','key':key,'digest':dg,'result':31}]
 def wire(m):return {**{k:v for k,v in m.items() if k!='attribution'},'channel':CH,'onBehalfMatchesOwner':True}
 append('barrier','oauth','oauth.bootstrap',{},BOOT,None,None,[]);done.append('oauth');snap('snapshot-initial',done)
 args={'channel':CH,'text':ROOT_TEXT,'key':key};call(1,'board_post',args,{'messageId':31,'replayed':False},create_root);call(2,'board_post',args,{'messageId':31,'replayed':True});call(3,'board_post',dict(args,text=CONFLICT),{'messageId':31,'replayed':True});call(4,'board_reply',{'parent':31,'text':REPLY},{'messageId':32,'replayed':False},lambda:add(reply));view={'root':wire(root),'replies':[wire(reply)],'nextCursor':None};call(5,'board_thread_get',{'id':31},view)
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart');call(6,'board_thread_get',{'id':31},view);snap('snapshot-after-restart',done);assert len(rows)==23;return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);a=p.parse_args();assert bool(a.actual_sqlite)==bool(a.actual_pg)
 with tempfile.TemporaryDirectory() as d:
  root=P(d);count=[]
  def write(path,r):path.write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in r))
  def run(case,trace,wit,ok,prepare=True):
   args=[sys.executable,str(HANDLER),'--case',case,'--trace',str(trace),'--witness',str(wit),'--oracle',str(a.oracle.resolve())]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case
   if ok:assert r.returncode==0 and out['verdict']=='accepted',r.stdout
   else:assert r.returncode!=0 and out['verdict']=='rejected' and not wit.exists(),r.stdout
  sq=root/'sq.jsonl';pg=root/'pg.jsonl';rows=fixture('sqlite');pgrows=fixture('postgres');write(sq,rows);write(pg,pgrows);ws=root/'sq.witness';wg=root/'pg.witness';run(S,sq,ws,True);run(G,pg,wg,True);assert ws.read_bytes()==wg.read_bytes();count.append('authored dual-backend accepted')
  run(S,sq,ws,True,False);run(G,pg,wg,True,False);count.append('exact supplied witnesses')
  run(S,pg,root/'wrong-sq',False);run(G,sq,root/'wrong-pg',False);count.append('backend substitution')
  ix=lambda rr,oid,k:next(i for i,x in enumerate(rr) if x['opId']==oid and x['kind']==k)
  def mutate(name,fn,source=rows,case=S):
   rr=copy.deepcopy(source);fn(rr);trace=root/(name+'.jsonl');wit=root/(name+'.witness');write(trace,rr);run(case,trace,wit,False);count.append(name)
  mutate('OAuth setup missing',lambda r:r[0]['observation'].update(wrongPkceRejected=False))
  for key,val in [('grantRevoked',True),('credentialRevoked',True),('credentialMatchesGrant',False),('ownerActive',False),('agentActive',False),('resourceMatches',False),('issuerMatches',False),('scopes',['board:read']),('credentialUntil',1)]:
   mutate('authority-'+key,lambda r,k=key,v=val:r[ix(r,'readback-op2','durableReadback')]['observation']['authority'].update({k:v}))
  mutate('SDK version substitute',lambda r:r[ix(r,'op1','response')]['observation'].update(sdk='1.0'))
  mutate('SDK repeated hidden write',lambda r:r[ix(r,'op1','response')]['observation']['methods'].append('tools/call'))
  mutate('SDK scope catalog wider',lambda r:r[ix(r,'op1','response')]['observation']['catalog'].append('board_task_claim'))
  mutate('SDK tool result wrong transport',lambda r:r[ix(r,'op3','response')]['observation']['statuses'].__setitem__(2,409))
  mutate('grant attribution missing',lambda r:r[ix(r,'readback-op1','durableReadback')]['observation']['messages'][0]['attribution'].update(grantMatches=False))
  mutate('owner attribution missing',lambda r:r[ix(r,'op5','response')]['observation']['root'].update(onBehalfMatchesOwner=False))
  mutate('retry returns other ID',lambda r:r[ix(r,'op2','response')]['observation'].update(messageId=32))
  mutate('retry replay flag false',lambda r:r[ix(r,'op2','response')]['observation'].update(replayed=False))
  mutate('wrong receipt digest',lambda r:r[ix(r,'readback-op1','durableReadback')]['observation']['receipts'][0].update(digest='f'*64))
  mutate('reply event parent absent',lambda r:r[ix(r,'readback-op4','durableReadback')]['observation']['eventLog'][-1]['data'].update(parentId=None))
  mutate('event policy mismatch',lambda r:r[ix(r,'readback-op4','durableReadback')]['observation']['eventLog'][-1].update(policyMatchesChannel=False))
  mutate('search text mismatch',lambda r:r[ix(r,'readback-op4','durableReadback')]['observation']['searchProjection'][0].update(terms='tff'))
  mutate('SDK final cursor present',lambda r:r[ix(r,'op6','response')]['observation'].update(nextCursor='fake'))
  mutate('restart failed',lambda r:r[ix(r,'restart','barrier')]['observation'].update(firstExit=1))
  mutate('PG independent observer TLS missing',lambda r:r[-1]['observation']['pgReadback'].update(tls=False),pgrows,G)
  print(json.dumps({'scope':'authored symbolic controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_sqlite:
   w1=root/'actualsq';w2=root/'actualpg';run(S,a.actual_sqlite,w1,True);run(G,a.actual_pg,w2,True);assert w1.read_bytes()==w2.read_bytes();run(S,a.actual_pg,root/'actual-wrong-sq',False);run(G,a.actual_sqlite,root/'actual-wrong-pg',False);print('4/4 private actual positive and cross-backend checks (not same-S release)')
if __name__=='__main__':main()
