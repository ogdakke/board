#!/usr/bin/env python3
"""Independently authored symbolic task history and timing/fencing controls.
Optional actual private trace inputs are separate and do not produce release evidence.
"""
import argparse,copy,datetime,hashlib,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/task_lifecycle.py';S='f14.sqlite.http.task-lifecycle';G='f14.postgres.http.task-lifecycle'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('challenge.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
TEXT='F14 task lifecycle'
def fixture(db,browser=False,material=True):
 ui=[{'action':'channelDialog','renderedChannel':True},{'action':'taskComposer','renderedText':TEXT},{'action':'taskClaim','renderedState':'claimed'},{'action':'taskRenew','renderedState':'claimed'},{'action':'browserFetchWrongToken'},{'action':'taskRelease','renderedState':'ready'},{'action':'taskClaim','renderedState':'claimed'},{'action':'browserFetchStaleGeneration'},{'action':'taskComplete','renderedState':'completed','renderedResult':'done'},{'action':'browserReloadAfterRestart','renderedState':'completed','renderedResult':'done'}]
 lease_ms=900000 if browser else 3600000
 rows=[];done=[];h=copy.deepcopy(base.HEADER);h.update(backend=db,runId=f'f14-{db}-http-task-lifecycle-SYNTHETIC-ONLY',toolchain='SYNTHETIC ONLY; '+('SQLite/local' if db=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM')+'; task-lifecycle v2 independent CAS floor/event interval readback (simulated)')
 state={'scope':'privileged independent task snapshot, not public event delivery','head':0,'floor':0,'lastWall':100,'authEpoch':4,'owner':base.OWNER,'channels':[],'messages':[],'tasks':[],'dependencies':[],'eventLog':[],'searchProjection':[],'receiptCount':0,'migrations':[[1,db,'4'*64]]}
 if db=='postgres':state['pgReadback']=copy.deepcopy(PG)
 if browser:
  h.update(runId='f14-'+('postgres-' if db=='postgres' else '')+'browser-task-lifecycle-SYNTHETIC-ONLY',toolchain='Blood 0.0.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; '+('SQLite/local' if db=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction')+'; no production clock override; task-lifecycle v2 per-operation independent DB readback; browser static tree SHA256='+'c'*64+'; browser artifact mode=diagnostic; Chromium 158.0.8127.0; Playwright 1.66.1')
  state['receipts']=[]
 mid=7;channel={'id':5,'path':'f14-live','visibility':'workspace'}
 def append(kind,oid,op,args,obs,knowledge,caller,pred,dt=None):rows.append({'header':copy.deepcopy(h),'sequence':len(rows)+1,'kind':kind,'opId':oid,'operation':op,'args':copy.deepcopy(args),'observation':copy.deepcopy(obs),'knowledge':knowledge,'caller':caller,'decisionTime':dt,'happensAfter':list(pred)})
 def snap(oid,pred):append('durableReadback',oid,'readback',{},state,None,None,pred);done.append(oid)
 def event(kind,time,version,st=None):
  i=len(state['eventLog'])+1;state['head']=i;state['eventLog'].append({'seq':i,'id':i,'kind':kind,'channel':5,'actor':11,'occurredMs':time,'subjectType':'message' if st is None else 'task','subject':mid,'policyMatchesChannel':True,'data':{'rootId':mid,'parentId':None,'version':version} if st is None else {'state':st,'version':version}})
 def create():
  state['lastWall']=110;state['messages']=[{'id':mid,'channel':5,'thread':3,'root':None,'replyTo':None,'actor':11,'text':TEXT,'revision':1,'version':1,'deleted':False,'attribution':base.ATTR}];state['tasks']=[{'message':mid,'ownerIsCurrent':True,'byActor':11,'assigned':None,'state':'ready','epoch':0,'claimActor':None,'claimToken':None,'untilMs':None,'result':None,'reason':None,'blockedKind':None}];event('message.created',110,1);event('task.created',110,1,'ready');state['searchProjection']=[{'message':mid,'channel':5,'terms':' '.join('t'+w.lower().encode().hex() for w in TEXT.split()),'updatedMs':110}]
  if browser:
   state['receiptCount']=1;state['receipts']=[{'actor':11,'operation':'post.create','key':1,'digest':hashlib.sha256(json.dumps(['task.create','new','f14-live',TEXT,'[]','null',''],separators=(',',':')).encode()).hexdigest(),'result':mid}]
 def wire_time(n):return (datetime.datetime(1970,1,1,tzinfo=datetime.timezone.utc)+datetime.timedelta(milliseconds=n)).isoformat(timespec='milliseconds').replace('+00:00','Z')
 def view():
  m=state['messages'][0];t=state['tasks'][0];return {**{k:v for k,v in m.items() if k not in ('thread','attribution')},'channel':'f14-live','task':{'state':t['state'],'epoch':t['epoch'],'claim':None if t['claimToken'] is None else {'actor':11,'until':wire_time(t['untilMs'])}}}
 def claim_reply():
  t=state['tasks'][0];return {'message':view(),'claim':{'epoch':t['epoch'],'symbolicClaimToken':t['claimToken'],'until':wire_time(t['untilMs'])}}
 def transition(st,gen,token,time,kind):
  state['lastWall']=time;state['tasks'][0].update(state=st,epoch=gen,claimActor=11 if token else None,claimToken=token,untilMs=time+lease_ms if token else None,result='done' if st=='completed' else None);state['messages'][0]['version']+=1;event(kind,time,state['messages'][0]['version'],st)
 def call(n,op,args,resp,mut=None,dt=None):
  oid=f'op{n}';caller={'principal':1,'actor':11,'authEpoch':state['authEpoch']};append('invocation',oid,op,args,{},None,caller,done)
  if mut:mut()
  ob=resp();denied='error' in ob;append('response',oid,op,{}, {'scope':'actual Chromium request response' if browser else 'actual signed HTTP response','status':409 if denied else 200,'privilegedAuthEpochAfter':state['authEpoch'],**ob,**({'browserUi':ui[n-1]} if browser else {})},'denial' if denied else 'success',caller,[],dt);done.append(oid);snap('readback-'+oid,[oid])
 def bootstrap():state['channels']=[channel];state['authEpoch']=5;state['lastWall']=105
 snap('snapshot-initial',[]);call(1,'channel.create',{'workspace':1,'method':'POST','resource':'channels','channel':'f14-live'},lambda:{'channel':{'id':5,'path':'f14-live'}},bootstrap)
 call(2,'task.create',{'workspace':1,'method':'POST','resource':'tasks','channel':'f14-live','text':TEXT,**({'symbolicRequestKey':1} if browser else {})},lambda:{'message':view()},create)
 common={'workspace':1,'method':'POST','resource':'tasks','id':mid}
 call(3,'task.claim',dict(common,action='claim',**({} if browser else {'lease':3600})),claim_reply,lambda:transition('claimed',1,21,120,'task.claimed'),{'lower':120,'upper':120})
 if browser and material:
  call(4,'task.renew',dict(common,action='renew',epoch=1,symbolicClaimToken=21),lambda:{'message':view(),'until':wire_time(state['tasks'][0]['untilMs'])},lambda:transition('claimed',1,21,125,'task.renewed'),{'lower':125,'upper':125})
 elif browser:
  call(4,'task.renew',dict(common,action='renew',epoch=1,symbolicClaimToken=21),lambda:{'message':view(),'until':wire_time(state['tasks'][0]['untilMs'])},None,{'lower':120,'upper':120})
 else:call(4,'task.renew',dict(common,action='renew',epoch=1,symbolicClaimToken=21,lease=30),lambda:{'message':view(),'until':wire_time(state['tasks'][0]['untilMs'])},lambda:state.update(lastWall=125),{'lower':120,'upper':125})
 bad=lambda:{'error':{'code':'claim_lost'}}
 call(5,'task.complete',dict(common,action='complete',epoch=1,symbolicClaimToken=22),bad)
 call(6,'task.release',dict(common,action='release',epoch=1,symbolicClaimToken=21),lambda:{'message':view()},lambda:transition('ready',1,None,130,'task.released'),{'lower':130,'upper':130})
 call(7,'task.claim',dict(common,action='claim',**({} if browser else {'lease':3600})),claim_reply,lambda:transition('claimed',2,23,140,'task.claimed'),{'lower':140,'upper':140})
 call(8,'task.complete',dict(common,action='complete',epoch=1,symbolicClaimToken=21),bad)
 call(9,'task.complete',dict(common,action='complete',epoch=2,symbolicClaimToken=23,result='done'),lambda:{'message':view()},lambda:transition('completed',2,None,150,'task.completed'),{'lower':150,'upper':150})
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 call(10,'messages.read',{'workspace':1,'method':'GET','resource':'messages','id':mid,**({'limit':100} if browser else {})},lambda:{'message':view(),'replies':[]});snap('snapshot-after-restart',done);assert len(rows)==34;return rows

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
  mutate('invented claim sample',lambda r:r[ix(r,'op3','response')].update(decisionTime={'lower':119,'upper':119}))
  mutate('no claim sample',lambda r:r[ix(r,'op3','response')].update(decisionTime=None))
  mutate('claim deadline mismatch',lambda r:r[ix(r,'readback-op3','durableReadback')]['observation']['tasks'][0].update(untilMs=1))
  mutate('invalid renew interval',lambda r:r[ix(r,'op4','response')].update(decisionTime={'lower':119,'upper':125}))
  mutate('renew interval reaches expiry',lambda r:r[ix(r,'readback-op4','durableReadback')]['observation'].update(lastWall=3600120))
  mutate('renew shortened SQL proof',lambda r:r[ix(r,'readback-op4','durableReadback')]['observation']['tasks'][0].update(untilMs=130))
  mutate('fabricated wrong-token time',lambda r:r[ix(r,'op5','response')].update(decisionTime={'lower':125,'upper':125}))
  mutate('correct token replaces wrong-token',lambda r:r[ix(r,'op5','invocation')]['args'].update(symbolicClaimToken=21))
  mutate('denial changes clock floor',lambda r:r[ix(r,'readback-op5','durableReadback')]['observation'].update(lastWall=126))
  mutate('denial changes durable claim',lambda r:r[ix(r,'readback-op5','durableReadback')]['observation']['tasks'][0].update(epoch=2))
  mutate('stale generation replaced',lambda r:r[ix(r,'op8','invocation')]['args'].update(epoch=2,symbolicClaimToken=23))
  mutate('lost release event',lambda r:r[ix(r,'readback-op6','durableReadback')]['observation']['eventLog'].pop())
  mutate('event policy false',lambda r:r[ix(r,'readback-op7','durableReadback')]['observation']['eventLog'][-1].update(policyMatchesChannel=False))
  mutate('unexpected dependency',lambda r:r[ix(r,'readback-op2','durableReadback')]['observation']['dependencies'].append({'task':7,'needs':9}))
  mutate('wrong completion result',lambda r:r[ix(r,'readback-op9','durableReadback')]['observation']['tasks'][0].update(result='other'))
  mutate('unknown commit misclassified',lambda r:r[ix(r,'op9','response')].update(knowledge='unknownCommit'))
  mutate('restart invalid',lambda r:r[ix(r,'restart','barrier')]['observation'].update(firstExit=1))
  mutate('post-restart missing result',lambda r:r[-1]['observation']['tasks'][0].update(result=None))
  mutate('bad PG readback',lambda r:r[-1]['observation']['pgReadback'].update(tls=False),pgrows,G)
  mutate('wrong authorization attribution',lambda r:r[ix(r,'readback-op7','durableReadback')]['observation']['messages'][0]['attribution'].update(credentialActor=99))
  mutate('wrong search projection',lambda r:r[ix(r,'readback-op9','durableReadback')]['observation']['searchProjection'][0].update(terms='tff'))
  sys.path.insert(0,str(ROOT/'Replay'));import task_lifecycle as adapter
  adapter.check_source_pins(ROOT.parent)
  pinroot=root/'source-pin-negative';pins=json.loads((ROOT/'Replay/task-time-source-pins.json').read_text())
  for name in pins:
   target=pinroot/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((ROOT.parent/name).read_bytes())
  adapter.check_source_pins(pinroot)
  first=next(iter(pins));(pinroot/first).write_bytes((pinroot/first).read_bytes()+b'\n')
  try:adapter.check_source_pins(pinroot)
  except adapter.Rejected:count.append('reviewed timing source drift')
  else:raise AssertionError('changed timing source accepted')
  print(json.dumps({'scope':'authored symbolic controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_sqlite:
   run(S,a.actual_sqlite,root/'actual-sq',True);run(G,a.actual_pg,root/'actual-pg',True);run(S,a.actual_pg,root/'actual-wrong-sq',False);run(G,a.actual_sqlite,root/'actual-wrong-pg',False)
   print('4/4 private actual positive and cross-backend checks (not same-S release)')
if __name__=='__main__':main()
