#!/usr/bin/env python3
"""Authored synthetic controls plus optional, separately captured private actual
browser traces. No HTTP trace relabeling, no raw evidence saved to source repo.
Synthetic headers use different product/verification SHA deliberately: the
outer fresh join must never admit these fixture bytes as release evidence."""
import argparse,copy,hashlib,importlib.util,io,json,pathlib,re,subprocess,sys,tarfile,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/browser_uncertain_refresh.py'
S='f14.sqlite.browser.uncertain-refresh';G='f14.postgres.browser.uncertain-refresh'
PIN={'C2':'aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20','C3':'7f57aa141ce9f071c560ce7c0b560c372fa8c918c7f5766741e98bda172a321a','C4':'4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb','C6':'223f3c3bcf2b0a755de0e07145fe43d7890bb7ca6c4997f3a43abfd1acaff553','C8':'e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26'}
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
ATTR={'credentialActor':11,'credentialKind':'browser-session','credentialSymbol':1,'grantAbsent':True,'hasBrowserSession':True,'onBehalfAbsent':True,'onBehalfIsOwner':False}
OWNER={'principal':1,'actor':11,'role':'owner','active':True};channel={'id':1,'path':'f14-live','visibility':'workspace'}
COMMITTED='F14 uncertain committed message';ABSENT='F14 uncertain absent message'
def fingerprint(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def fixture(backend,scenario='uncertain-refresh'):
 marker='PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction' if backend=='postgres' else 'SQLite/local'
 toolchain='Blood 0.0.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; '+marker+'; no production clock override; '+scenario+' v2 per-operation independent DB readback; browser static tree SHA256='+'5'*64+'; browser artifact mode=diagnostic; Chromium 158.0.8127.0; Playwright 1.66.1'
 header={'version':1,'runId':'f14-'+('postgres-' if backend=='postgres' else '')+'browser-'+scenario+'-'+'0'*32,'layer':'clientCapture','backend':backend,'productSha':'1'*40,'verificationSha':'2'*40,'binarySha256':'3'*64,'contractSha256':list(map(list,PIN.items())),'toolchain':toolchain}
 scope='privileged independent read-only repeatable-read PostgreSQL transaction, not public event delivery' if backend=='postgres' else 'privileged independent query-only SQLite transaction, not public event delivery'
 rows=[];done=[];state={'scope':scope,'head':0,'floor':0,'lastWall':100,'authEpoch':1,'owner':OWNER,'channels':[],'messages':[],'tasks':[],'eventLog':[],'receipts':[],'searchProjection':[],'migrations':[[1,backend,'4'*64]]}
 if backend=='postgres':state['pgReadback']=PG
 def append(kind,oid,op,args,obs,knowledge,caller,pred):rows.append({'header':copy.deepcopy(header),'sequence':len(rows)+1,'kind':kind,'opId':oid,'operation':op,'args':copy.deepcopy(args),'observation':copy.deepcopy(obs),'knowledge':knowledge,'caller':caller,'decisionTime':None,'happensAfter':list(pred)})
 def snap(oid,pred):append('durableReadback',oid,'readback',{},state,None,None,pred);done.append(oid)
 def msg(mid,text,root=None,rev=1):return {'id':mid,'channel':1,'actor':11,'root':root,'replyTo':None,'text':text,'revision':rev,'version':rev,'deleted':False,'thread':root or mid,'attribution':ATTR}
 def wire(m):return {**{k:v for k,v in m.items() if k not in ('thread','attribution')},'channel':'f14-live'}
 def add(m,kind):
  if kind=='message.created':state['messages'].append(m)
  else:state['messages']=[m if r['id']==m['id'] else r for r in state['messages']]
  i=len(state['eventLog'])+1;state['head']=i;state['lastWall']+=1
  payload={'rootId':m['root'] or m['id'],'version':m['version']};payload.update({'parentId':m['root']} if kind=='message.created' else {'revision':m['revision']})
  state['eventLog'].append({'seq':i,'id':i,'kind':kind,'channel':1,'actor':11,'subject':m['id'],'subjectType':'message','payloadSymbol':i,'occurredMs':state['lastWall'],'data':payload,'payloadFields':sorted(payload)})
  # Authored reference tokens for the five fixture texts; no handler import.
  tokens=m['text'].lower().split();terms=' '.join('t'+t.encode().hex() for t in tokens)
  doc={'message':m['id'],'channel':1,'termSymbol':m['id'],'updatedMs':state['lastWall'],'syntheticLiteralTerms':terms};state['searchProjection']=[x for x in state['searchProjection'] if x['message']!=m['id']]+[doc]
 def receipt(m,key,dg):state['receipts'].append({'actor':11,'operation':'post.create','key':key,'digestSymbol':key,'result':m['id'],'syntheticRequestSha256':dg});add(m,'message.created')
 def call(n,op,args,obs,knowledge,mutation=None):
  oid=f'op{n}';caller={'principal':1,'actor':11,'authEpoch':state['authEpoch']};append('invocation',oid,op,args,{},None,caller,done)
  if mutation:mutation()
  append('response',oid,op,{},dict(obs,privilegedAuthEpochAfter=state['authEpoch']),knowledge,caller,[]);done.append(oid);snap('readback-'+oid,[oid])
 def bootstrap():state['channels']=[channel];state['authEpoch']=2;state['lastWall']=101
 scope='actual Chromium request response'
 lost={'scope':'actual browser transport failure; no client HTTP response','browserUi':{'action':'composerPostUncertain','editorLocked':True,'postDisabled':True,'refreshRequired':True}}
 first=msg(1,COMMITTED);second=msg(2,ABSENT);p1={'workspace':1,'method':'POST','resource':'messages','channel':'f14-live','text':COMMITTED,'symbolicRequestKey':1};p2=dict(p1,text=ABSENT,symbolicRequestKey=2)
 get={'workspace':1,'method':'GET','resource':'posts'}
 snap('snapshot-initial',[]);call(1,'channel.create',{'workspace':1,'method':'POST','resource':'channels','channel':'f14-live'},{'scope':scope,'status':200,'channel':{'id':1,'path':'f14-live'},'browserUi':{'action':'channelDialog','renderedChannel':True}},'success',bootstrap)
 call(2,'message.create',p1,dict(lost,fault='forwarded-then-reset'),'unknownCommit',lambda:receipt(first,1,fingerprint(['post.create','channel','f14-live',COMMITTED])))
 call(3,'posts.read',dict(get,symbolicRequestKey=1),{'scope':scope,'status':200,'message':wire(first),'browserUi':{'action':'refreshFoundOwnKey','renderedText':COMMITTED,'composerClosed':True}},'success')
 call(4,'message.create',p2,dict(lost,fault='reset-before-forwarding'),'unknownCommit')
 call(5,'posts.read',dict(get,symbolicRequestKey=2),{'scope':scope,'status':404,'error':{'code':'post_not_found'},'browserUi':{'action':'refreshMissingOwnKey','editorLocked':True,'retryEnabled':True}},'denial')
 call(6,'message.create',p2,{'scope':scope,'status':200,'message':wire(second),'browserUi':{'action':'composerRetrySameKey','renderedText':ABSENT,'composerClosed':True}},'success',lambda:receipt(second,2,fingerprint(['post.create','channel','f14-live',ABSENT])))
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 call(7,'threads.read',{'workspace':1,'method':'GET','resource':'threads','channel':'f14-live','limit':30},{'scope':scope,'status':200,'messages':[wire(second),wire(first)],'browserUi':{'action':'browserReloadAfterRestart','renderedTexts':[COMMITTED,ABSENT]}},'success')
 snap('snapshot-after-restart',done);assert len(rows)==25;return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);a=p.parse_args();assert bool(a.actual_sqlite)==bool(a.actual_pg)
 with tempfile.TemporaryDirectory() as d:
  root=P(d);count=[];actual=[]
  def run(case,rows,ok,label,prepared=None):
   path=root/(str(len(list(root.iterdir())))+'.jsonl')
   path.write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in rows))
   wit=prepared or path.with_suffix('.witness')
   cmd=[sys.executable,str(HANDLER),'--case',case,'--trace',str(path),'--witness',str(wit),'--oracle',str(a.oracle.resolve())]
   if prepared is None:cmd.append('--prepare')
   r=subprocess.run(cmd,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case
   assert (r.returncode==0 and out['verdict']=='accepted') if ok else (r.returncode!=0 and out['verdict']=='rejected' and not wit.exists()),(label,r.stdout,r.stderr)
   return wit
  def mutate(rows,label,fn,case=S,counts=count):
   x=copy.deepcopy(rows);fn(x);run(case,x,False,label);counts.append(label)
  def row(rows,oid,kind):return next(r for r in rows if r['opId']==oid and r['kind']==kind)
  def controls(rows,case,counts):
   for label,fn in [
    ('loss relabeled success',lambda x:row(x,'op2','response').update(knowledge='success')),
    ('loss status invented',lambda x:row(x,'op2','response')['observation'].update(status=200)),
    ('pre-forward loss guessed rollback',lambda x:row(x,'op4','response').update(knowledge='denial')),
    ('forward disposition swapped',lambda x:row(x,'op2','response')['observation'].update(fault='reset-before-forwarding')),
    ('missing editor lock',lambda x:row(x,'op2','response')['observation']['browserUi'].update(editorLocked=False)),
    ('missing submit gate',lambda x:row(x,'op2','response')['observation']['browserUi'].update(postDisabled=False)),
    ('wrong first receipt digest',lambda x:row(x,'readback-op2','durableReadback')['observation']['receipts'][0].update(syntheticRequestSha256='0'*64)),
    ('lost committed receipt',lambda x:row(x,'readback-op2','durableReadback')['observation']['receipts'].clear()),
    ('retagged actual refresh',lambda x:row(x,'op3','response')['observation']['browserUi'].update(action='composerRetrySameKey')),
    ('wrong refresh key',lambda x:row(x,'op5','invocation')['args'].update(symbolicRequestKey=1)),
    ('wrong refresh missing code',lambda x:row(x,'op5','response')['observation']['error'].update(code='not_found')),
    ('retry editor mutable',lambda x:row(x,'op5','response')['observation']['browserUi'].update(editorLocked=False)),
    ('retry key changed',lambda x:row(x,'op6','invocation')['args'].update(symbolicRequestKey=3)),
    ('retry text changed',lambda x:row(x,'op6','invocation')['args'].update(text='other')),
    ('missing durable restart',lambda x:row(x,'restart','barrier')['observation'].update(firstExit=1)),
    ('missing refresh readback',lambda x:x.pop(next(i for i,r in enumerate(x) if r['opId']=='readback-op5'))),
    ('post-restart missing UI message',lambda x:row(x,'op7','response')['observation']['messages'].pop()),
    ('wrong scenario header',lambda x:[r['header'].update(runId=r['header']['runId'].replace('uncertain-refresh','message-roundtrip')) for r in x]),
    ('wrong release artifact browser',lambda x:[r['header'].update(toolchain=r['header']['toolchain'].replace('mode=diagnostic','mode=release')) for r in x]),
   ]:mutate(rows,label,fn,case,counts)
  sq=fixture('sqlite');pg=fixture('postgres');w=run(S,sq,True,'authored-sq');p=run(G,pg,True,'authored-pg');assert w.read_bytes()==p.read_bytes();count.append('authored dual-backend uncertainty')
  run(S,sq,True,'same exact witness',w);count.append('exact supplied witness')
  run(S,pg,False,'cross-engine');run(G,sq,False,'cross-engine');count.extend(['SQLite substituted into PostgreSQL','PostgreSQL substituted into SQLite'])
  controls(sq,S,count)
  for label,fn in [
    ('oracle loss forged written',lambda x:x['records'][0].update(observed=x['records'][-1]['observed'])),
    ('oracle retry unreviewed',lambda x:x['records'][3].update(command=x['records'][-1]['command'],observed=x['records'][-1]['observed'],readback=x['records'][-1]['readback'])),
    ('oracle retry key changed',lambda x:x['records'][-1]['command']['retry'].update(key=3)),
    ('oracle retry text changed',lambda x:x['records'][-1]['command']['retry'].update(text='different')),
    ('oracle committed branch called missing',lambda x:x['records'][1].update(observed='missing')),
    ('oracle duplicate receipt',lambda x:x['records'][-1]['readback']['receipts'].append(x['records'][-1]['readback']['receipts'][0])),
  ]:
   v=json.loads(w.read_text());fn(v);r=subprocess.run([str(a.oracle.resolve())],input=(json.dumps(v)+'\n').encode(),capture_output=True,timeout=60);assert json.loads(r.stdout)['verdict']=='rejected',label;count.append(label)
  if a.actual_sqlite:
   xs=[json.loads(line) for line in a.actual_sqlite.read_bytes().splitlines()];xp=[json.loads(line) for line in a.actual_pg.read_bytes().splitlines()]
   sa=run(S,xs,True,'actual SQLite');pa=run(G,xp,True,'actual PostgreSQL');assert sa.read_bytes()==pa.read_bytes();actual.extend(['actual SQLite','actual PostgreSQL'])
   run(S,xp,False,'actual wrong backend');run(G,xs,False,'actual wrong backend');actual.extend(['actual PostgreSQL substituted into SQLite','actual SQLite substituted into PostgreSQL'])
   controls(xs,S,actual)
  print(json.dumps({'authored':len(count),'actualPrivate':len(actual),'controls':count,'actualControls':actual,'scope':'authored symbolic controls and optional independent private actual diagnostics; never same-S evidence'}))
if __name__=='__main__':main()
