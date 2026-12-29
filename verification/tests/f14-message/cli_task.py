#!/usr/bin/env python3
"""Independent authored symbolic native CLI protected task delegation and timing controls.
Optional actual private captures never become fixture or release evidence.
"""
import argparse,copy,hashlib,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/cli_task_lifecycle.py';S='f14.sqlite.mcp-http.message-roundtrip';G='f14.postgres.mcp-http.message-roundtrip'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('challenge.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
CH='f14-mcp';TEXT='F14 CLI task lifecycle'
AUTH={'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'board-access','credentialRevoked':False,'resourceMatches':True,'issuerMatches':True,'clientMatches':True,'scopes':['board:read','task:read','task:work'],'checkedAt':120,'credentialUntil':3600200,'grantUntil':3600300}
SDK={'scope':'actual official MCP SDK response','sdk':'2.6.0','protocol':'2026-07-28','catalog':['board_channel_messages','board_channels_list','board_post','board_reply','board_thread_get','board_workspace_get'],'methods':['server/discover','tools/list','tools/call'],'statuses':[200,200,200]}
BOOT={'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True}
def fixture(db):
 root_dir=P(__file__).resolve().parents[3]
 h=copy.deepcopy(base.HEADER);h.update(backend=db,runId=f'f14-{db}-cli-task-lifecycle-'+'0'*32,toolchain='Blood 0.0.26 immutable native artifact; actual native U4 CLI; official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+('SQLite' if db=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM')+'/local; cli task-lifecycle v2 per-operation independent DB readback; helper SHA256='+hashlib.sha256((root_dir/'cli/client.mjs').read_bytes()).hexdigest()+'; CLI lock SHA256='+hashlib.sha256((root_dir/'cli/package-lock.json').read_bytes()).hexdigest()+'; Node v24.24.0')
 rows=[];done=[];state={'scope':'privileged independent delegated task snapshot, not public event delivery','head':2,'floor':0,'lastWall':110,'authEpoch':7,'authority':copy.deepcopy(AUTH),'channels':[{'id':6,'path':CH,'visibility':'workspace'}],'messages':[{'id':1,'channel':6,'thread':3,'root':None,'replyTo':None,'actor':11,'text':TEXT,'revision':1,'version':1,'deleted':False,'createdMs':110,'attribution':{'actorIsOwner':True,'credentialKind':'browser-session','hasBrowserSession':True,'grantAbsent':True,'onBehalfAbsent':True}}],'tasks':[{'message':1,'ownerIsCurrent':True,'byActor':11,'assigned':None,'state':'ready','epoch':0,'claimActor':None,'claimToken':None,'untilMs':None,'result':None,'reason':None,'blockedKind':None}],'eventLog':[],'receipts':[],'dependencies':[],'searchProjection':[{'message':1,'channel':6,'terms':' '.join('t'+w.lower().encode().hex() for w in TEXT.split()),'updatedMs':110}],'migrations':[[1,db,'4'*64]]}
 if db=='postgres':state['pgReadback']=copy.deepcopy(PG)
 def append(kind,oid,op,args,obs,knowledge,caller,pred,dt=None):rows.append({'header':copy.deepcopy(h),'sequence':len(rows)+1,'kind':kind,'opId':oid,'operation':op,'args':copy.deepcopy(args),'observation':copy.deepcopy(obs),'knowledge':knowledge,'caller':caller,'decisionTime':dt,'happensAfter':list(pred)})
 def snap(oid,pred):append('durableReadback',oid,'readback',{},state,None,None,pred);done.append(oid)
 def event(kind,time,version,st=None):
  i=len(state['eventLog'])+1;state['head']=i;state['eventLog'].append({'seq':i,'id':i,'kind':kind,'channel':6,'actor':11 if i<=2 else 22,'occurredMs':time,'subjectType':'message' if st is None else 'task','subject':1,'policyMatchesChannel':True,'data':{'rootId':1,'parentId':None,'version':version} if st is None else {'state':st,'version':version}})
 event('message.created',110,1);event('task.created',110,1,'ready')
 def transition(st,gen,token,time,kind):
  state['lastWall']=time;state['tasks'][0].update(state=st,epoch=gen,claimActor=22 if token else None,claimToken=token,untilMs=time+900000 if token else None,result='done' if st=='completed' else None);state['messages'][0]['version']+=1;event(kind,time,state['messages'][0]['version'],st)
 def view():
  m=state['messages'][0];t=state['tasks'][0]
  return {'message':1,'channel':CH,'channelId':6,'ownerIsCurrent':True,'byActor':11,'assigned':None,'needs':[],'state':t['state'],'epoch':t['epoch'],'claim':None if t['claimToken'] is None else {'actor':22,'untilMs':t['untilMs']},'blockedKind':None,'result':t['result'],'reason':None,'version':m['version'],'revision':1,'createdMs':110,'text':TEXT}
 def call(n,op,args,resp,mut=None,dt=None):
  oid=f'op{n}';caller={'principal':1,'actor':22,'authEpoch':7};append('invocation',oid,'cli.task.'+op,args,{},None,caller,done)
  if mut:mut()
  state['authority']['checkedAt']=max(state['authority']['checkedAt']+1,state['lastWall']+1)
  ob=resp();denied='error' in ob;append('response',oid,'cli.task.'+op,{}, {'scope':'actual native CLI process stdout','exit':1 if denied else 0,**ob},'denial' if denied else 'success',caller,[],dt);done.append(oid);snap('readback-'+oid,[oid])
 append('barrier','oauth','oauth.bootstrap',{},dict(BOOT,nativeCliAuthenticatedStatus=True),None,None,[]);done.append('oauth')
 append('barrier','owner-preseed','owner.task.create',{}, {'scope':'actual signed owner HTTP task preseed, not CLI creation','status':200,'task':1},None,None,['oauth']);done.append('owner-preseed');snap('snapshot-initial',done)
 common={'id':1};bad=lambda:{'error':'claim_lost','protectedProof':'unchanged-confirmed'}
 call(1,'show',common,lambda:{'task':view()})
 call(2,'claim',dict(common,lease=900),lambda:{'task':view(),'protectedProof':'new-confirmed-0600','symbolicClaimToken':21},lambda:transition('claimed',1,21,130,'task.claimed'),{'lower':130,'upper':130})
 call(3,'renew',dict(common,lease=30,epoch=1,symbolicClaimToken=21),lambda:{'task':view(),'protectedProof':'unchanged-confirmed'},lambda:state.update(lastWall=135),{'lower':130,'upper':135})
 call(4,'complete',dict(common,epoch=1,symbolicClaimToken=22),bad)
 call(5,'release',dict(common,epoch=1,symbolicClaimToken=21),lambda:{'task':view(),'protectedProof':'removed-after-success'},lambda:transition('ready',1,None,140,'task.released'),{'lower':140,'upper':140})
 call(6,'claim',dict(common,lease=900),lambda:{'task':view(),'protectedProof':'new-confirmed-0600','symbolicClaimToken':23},lambda:transition('claimed',2,23,150,'task.claimed'),{'lower':150,'upper':150})
 call(7,'complete',dict(common,epoch=1,symbolicClaimToken=21),bad)
 call(8,'complete',dict(common,epoch=2,symbolicClaimToken=23,result='done'),lambda:{'task':view(),'protectedProof':'removed-after-success'},lambda:transition('completed',2,None,160,'task.completed'),{'lower':160,'upper':160})
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 call(9,'show',common,lambda:{'task':view()});snap('snapshot-after-restart',done);assert len(rows)==33;return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-root',type=P);a=p.parse_args()
 with tempfile.TemporaryDirectory() as d:
  root=P(d);count=[];actual=[]
  def run(case,rows,ok,label,prepared=None):
   path=root/(str(len(list(root.iterdir())))+'.jsonl');path.write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in rows));wit=prepared or path.with_suffix('.witness')
   cmd=[sys.executable,str(HANDLER),'--case',case,'--trace',str(path),'--witness',str(wit),'--oracle',str(a.oracle.resolve())]
   if prepared is None:cmd.append('--prepare')
   r=subprocess.run(cmd,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case
   assert (r.returncode==0 and out['verdict']=='accepted') if ok else (r.returncode!=0 and out['verdict']=='rejected' and not wit.exists()),(label,r.stdout,r.stderr)
   return wit
  def mutate(rows,label,fn,case,counts):
   x=copy.deepcopy(rows);fn(x);run(case,x,False,label);counts.append(label)
  def row(rows,oid,kind):return next(r for r in rows if r['opId']==oid and r['kind']==kind)
  def controls(rows,case,counts):
   for label,fn in [
    ('fictional CLI task creation',lambda x:row(x,'owner-preseed','barrier')['observation'].update(scope='CLI task create')),
    ('wrong owner preseed attribution',lambda x:row(x,'snapshot-initial','durableReadback')['observation']['messages'][0]['attribution'].update(credentialKind='board-access')),
    ('wrong delegated actor',lambda x:row(x,'op2','invocation')['caller'].update(actor=11)),
    ('wrong delegated event actor',lambda x:row(x,'readback-op2','durableReadback')['observation']['eventLog'][-1].update(actor=11)),
    ('wrong scopes',lambda x:row(x,'readback-op2','durableReadback')['observation']['authority'].update(scopes=['board:read'])),
    ('expired credential',lambda x:row(x,'readback-op3','durableReadback')['observation']['authority'].update(credentialUntil=1)),
    ('unsafe proof mode',lambda x:row(x,'op2','response')['observation'].update(protectedProof='new-confirmed-0644')),
    ('wrong protected claim token',lambda x:row(x,'op2','response')['observation'].update(symbolicClaimToken=99)),
    ('wrong lease seconds',lambda x:row(x,'op2','invocation')['args'].update(lease=3600)),
    ('invented claim CAS time',lambda x:row(x,'op2','response')['decisionTime'].update(lower=1)),
    ('unsafe shortening',lambda x:row(x,'readback-op3','durableReadback')['observation']['tasks'][0].update(untilMs=1)),
    ('wrong-token mislabeled accepted',lambda x:row(x,'op4','response').update(knowledge='success')),
    ('lost proof on stale denial',lambda x:row(x,'op7','response')['observation'].update(protectedProof='removed-after-success')),
    ('wrong stale token',lambda x:row(x,'op7','invocation')['args'].update(symbolicClaimToken=999)),
    ('proof retained on completion',lambda x:row(x,'op8','response')['observation'].update(protectedProof='unchanged-confirmed')),
    ('invented CLI token in task public result',lambda x:row(x,'op9','response')['observation']['task'].update(token='secret')),
    ('wrong final restart',lambda x:row(x,'restart','barrier')['observation'].update(firstExit=1)),
    ('wrong native Node pin',lambda x:[r['header'].update(toolchain=r['header']['toolchain'].replace('v24.24.0','v18.0.0')) for r in x]),
   ]:mutate(rows,label,fn,case,counts)
  sq=fixture('sqlite');pg=fixture('postgres');S='f14.sqlite.cli.task-lifecycle';G='f14.postgres.cli.task-lifecycle';w=run(S,sq,True,'authored-sq');p=run(G,pg,True,'authored-pg');assert w.read_bytes()==p.read_bytes();count.append('authored dual-backend delegated task lease')
  run(S,sq,True,'same exact witness',w);count.append('exact supplied witness')
  run(S,pg,False,'cross-engine');run(G,sq,False,'cross-engine');count.extend(['SQLite substituted into PostgreSQL','PostgreSQL substituted into SQLite'])
  controls(sq,S,count)
  if a.actual_root:
   xs=[json.loads(line) for line in (a.actual_root/'cli-task-sqlite-03'/'cli.jsonl').read_bytes().splitlines()];xp=[json.loads(line) for line in (a.actual_root/'cli-task-postgres-03'/'cli.jsonl').read_bytes().splitlines()]
   run(S,xs,True,'actual SQLite');run(G,xp,True,'actual PostgreSQL');actual.extend(['actual SQLite','actual PostgreSQL'])
   run(S,xp,False,'actual wrong backend');run(G,xs,False,'actual wrong backend');actual.extend(['actual PostgreSQL substituted into SQLite','actual SQLite substituted into PostgreSQL']);controls(xs,S,actual)
  print(json.dumps({'authored':len(count),'actualPrivate':len(actual),'scope':'authored symbolic controls and optional independent private actual diagnostics; never same-S evidence'}))
if __name__=='__main__':main()
