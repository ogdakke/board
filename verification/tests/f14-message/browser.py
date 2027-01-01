#!/usr/bin/env python3
"""Authored synthetic controls plus optional, separately captured private actual
browser traces. No HTTP trace relabeling, no raw evidence saved to source repo.
Synthetic headers use different product/verification SHA deliberately: the
outer fresh join must never admit these fixture bytes as release evidence."""
import argparse,copy,hashlib,importlib.util,io,json,pathlib,re,subprocess,sys,tarfile,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/browser_message_roundtrip.py'
S='f14.sqlite.browser.message-roundtrip';G='f14.postgres.browser.message-roundtrip'
PIN={'C2':'aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20','C3':'7f57aa141ce9f071c560ce7c0b560c372fa8c918c7f5766741e98bda172a321a','C4':'4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb','C6':'223f3c3bcf2b0a755de0e07145fe43d7890bb7ca6c4997f3a43abfd1acaff553','C8':'e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26'}
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
ATTR={'credentialActor':11,'credentialKind':'browser-session','credentialSymbol':1,'grantAbsent':True,'hasBrowserSession':True,'onBehalfAbsent':True,'onBehalfIsOwner':False}
OWNER={'principal':1,'actor':11,'role':'owner','active':True};channel={'id':1,'path':'f14-live','visibility':'workspace'}
TEXT=['F14 root · actual Chromium','F14 reply · actual Chromium','F14 keyed message','F14 conflicting keyed message','F14 edited root']
def fingerprint(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def fixture(backend,scenario='message-roundtrip'):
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
 def call(i,op,args,obs,ui,mutation=None):
  oid=f'op{i}';caller={'principal':1,'actor':11,'authEpoch':state['authEpoch']};append('invocation',oid,op,args,{},None,caller,done)
  if mutation:mutation()
  view={'scope':'actual Chromium request response','status':409 if 'error' in obs else 200,'privilegedAuthEpochAfter':state['authEpoch'],'browserUi':ui,**obs};append('response',oid,op,{},view,'denial' if 'error' in obs else 'success',caller,[]);done.append(oid);snap('readback-'+oid,[oid])
 def bootstrap():state['channels']=[channel];state['authEpoch']=2
 snap('snapshot-initial',[]);call(1,'channel.create',{'workspace':1,'method':'POST','resource':'channels','channel':'f14-live'},{'channel':{'id':1,'path':'f14-live'}},{'action':'channelDialog','renderedChannel':True},bootstrap)
 common={'workspace':1,'method':'POST','resource':'messages'};root=msg(1,TEXT[0]);reply=msg(2,TEXT[1],1);keyed=msg(3,TEXT[2]);edit=msg(1,TEXT[4],rev=2)
 call(2,'message.create',dict(common,channel='f14-live',text=TEXT[0],symbolicRequestKey=1),{'message':wire(root)},{'action':'composerPost','renderedText':TEXT[0]},lambda:receipt(root,1,fingerprint(['post.create','channel','f14-live',TEXT[0]])))
 dg=fingerprint(['post.create','reply','disposable-root-id','disposable-root-id',TEXT[1]])
 call(3,'message.reply',dict(common,root=1,after=1,text=TEXT[1],symbolicRequestKey=2,syntheticReplyRequestSha256=dg),{'message':wire(reply)},{'action':'composerReply','renderedText':TEXT[1]},lambda:receipt(reply,2,dg))
 ea=dict(common,id=1,action='edit',text=TEXT[4],revision=1)
 def restart():snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 def readUI(i,action):call(i,'messages.read',{'workspace':1,'method':'GET','resource':'messages','id':1,'limit':100},{'message':wire(edit),'replies':[wire(reply)]},{'action':action,'renderedRoot':TEXT[4],'renderedReply':TEXT[1]})
 if scenario=='restart-readback':
  call(4,'message.edit',ea,{'message':wire(edit)},{'action':'messageEdit','renderedText':TEXT[4]},lambda:add(edit,'message.updated'));restart();readUI(5,'browserReloadAfterRestart')
  ka=dict(common,channel='f14-live',text=TEXT[0],symbolicRequestKey=1)
  call(6,'message.create',ka,{'message':wire(edit)},{'action':'browserFetchSameKey'});call(7,'message.reply',dict(common,root=1,after=1,text=TEXT[3],symbolicRequestKey=1,syntheticReplyRequestSha256='b'*64),{'error':{'code':'duplicate_id'}},{'action':'browserFetchConflictingKey'})
  call(8,'message.edit',dict(ea,text=TEXT[3]),{'error':{'code':'revision_conflict'}},{'action':'browserFetchStaleRevision'});readUI(9,'browserReloadAfterRetry')
 else:
  assert scenario=='message-roundtrip';ka=dict(common,channel='f14-live',text=TEXT[2],symbolicRequestKey=3)
  call(4,'message.create',ka,{'message':wire(keyed)},{'action':'composerPost','renderedText':TEXT[2]},lambda:receipt(keyed,3,fingerprint(['post.create','channel','f14-live',TEXT[2]])))
  call(5,'message.create',ka,{'message':wire(keyed)},{'action':'browserFetchSameKey'});call(6,'message.reply',dict(common,root=1,after=1,text=TEXT[3],symbolicRequestKey=3,syntheticReplyRequestSha256='b'*64),{'error':{'code':'duplicate_id'}},{'action':'browserFetchConflictingKey'})
  call(7,'message.edit',ea,{'message':wire(edit)},{'action':'messageEdit','renderedText':TEXT[4]},lambda:add(edit,'message.updated'));call(8,'message.edit',dict(ea,text=TEXT[3]),{'error':{'code':'revision_conflict'}},{'action':'browserFetchStaleRevision'});restart();readUI(9,'browserReloadAfterRestart')
 snap('snapshot-after-restart',done);assert len(rows)==31;return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);a=p.parse_args();assert bool(a.actual_pg)==bool(a.actual_sqlite);count=[]
 with tempfile.TemporaryDirectory() as d:
  root=P(d);rows=fixture('sqlite');pgrows=fixture('postgres')
  def write(path,rs):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rs))
  def run(case,trace,witness,accept,prepare=True):
   args=[sys.executable,str(HANDLER),'--case',case,'--trace',str(trace),'--witness',str(witness),'--oracle',str(a.oracle.resolve())]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case,(case,r.stdout)
   if accept:assert r.returncode==0 and out['verdict']=='accepted',r.stdout
   else:assert r.returncode!=0 and out['verdict']=='rejected' and (not prepare or not witness.exists()),r.stdout
   return out
  sq=root/'sqlite.jsonl';pg=root/'pg.jsonl';write(sq,rows);write(pg,pgrows);wsq=root/'sqlite.witness';wpg=root/'pg.witness';run(S,sq,wsq,True);run(G,pg,wpg,True);assert wsq.read_bytes()==wpg.read_bytes();count.append('separate authored browser backend controls same model')
  run(S,sq,wsq,True,False);run(G,pg,wpg,True,False);count.append('exact reconstructed browser witnesses')
  run(G,sq,root/'wrong-pg.witness',False);run(S,pg,root/'wrong-sqlite.witness',False);count.extend(['SQLite substituted into PG','PG substituted into SQLite'])
  def mutate(name,fn,source=rows,case=S):
   rr=copy.deepcopy(source);fn(rr);trace=root/(name+'.jsonl');w=root/(name+'.witness');write(trace,rr);run(case,trace,w,False);count.append(name)
  def all_headers(rr,key,value):
   for r in rr:r['header'][key]=value
  mutate('HTTP nonce namespace',lambda rr:all_headers(rr,'runId','f14-http-message-roundtrip-'+'0'*32))
  mutate('HTTP toolchain',lambda rr:all_headers(rr,'toolchain',rr[0]['header']['toolchain'].replace('actual Playwright Chromium browser','actual Python signed HTTP client (not browser)')))
  mutate('wrong scenario namespace',lambda rr:all_headers(rr,'runId',rr[0]['header']['runId'].replace('message-roundtrip','restart-readback')))
  mutate('release wrong browser version',lambda rr:all_headers(rr,'toolchain',rr[0]['header']['toolchain'].replace('mode=diagnostic','mode=release')))
  mutate('missing static tree marker',lambda rr:all_headers(rr,'toolchain',rr[0]['header']['toolchain'].replace('browser static tree SHA256=','bad marker=')))
  mutate('missing root UI evidence',lambda rr:rr[5]['observation'].update(browserUi={'action':'browserFetchSameKey'}))
  mutate('missing reply UI evidence',lambda rr:rr[8]['observation'].update(browserUi={'action':'browserFetchSameKey'}))
  mutate('wrong reply after',lambda rr:rr[7]['args'].update(after=99))
  mutate('reply key collision',lambda rr:rr[7]['args'].update(symbolicRequestKey=1))
  mutate('missing reply receipt',lambda rr:rr[9]['observation']['receipts'].pop())
  mutate('mismatched reply digest',lambda rr:rr[7]['args'].update(syntheticReplyRequestSha256='f'*64))
  mutate('wrong root reply binding',lambda rr:rr[7]['args'].update(root=99))
  mutate('wrong UI edit revision',lambda rr:rr[19]['args'].update(revision=99))
  mutate('missing restart reload UI evidence',lambda rr:rr[-3]['observation'].update(browserUi={'action':'browserFetchSameKey'}))
  mutate('wrong SQL attribution',lambda rr:rr[6]['observation']['messages'][0]['attribution'].update(credentialActor=99))
  mutate('missing SQL readback',lambda rr:rr.pop(9))
  mutate('wrong PG TLS',lambda rr:rr[9]['observation']['pgReadback'].update(tls=False),pgrows,G)
  mutate('wrong PG backend',lambda rr:all_headers(rr,'backend','sqlite'),pgrows,G)
  # Direct independent Lean witness challenges (raw adapter bypassed).
  for name,change in [('oracle wrong after',lambda w:w['records'][1]['command']['keyedReply'].update(after=99)),('oracle reply key collision',lambda w:w['records'][1]['command']['keyedReply'].update(key=1)),('oracle missing reply receipt',lambda w:w['records'][1]['readback']['receipts'].pop()),('oracle root retry reply-key',lambda w:w['records'][2]['command']['base']['command']['post'].update(key=2))]:
   w=json.loads(wsq.read_text());change(w);r=subprocess.run([str(a.oracle.resolve())],input=(json.dumps(w)+'\n').encode(),capture_output=True,timeout=60);assert json.loads(r.stdout)['verdict']=='rejected',name;count.append(name)
  wrong=root/'forged.witness';w=json.loads(wsq.read_text());w['records'][1]['readback']['receipts'].pop();wrong.write_text(json.dumps(w));run(S,sq,wrong,False,False);count.append('unconnected browser witness')
  # Structural fresh join rejects synthetic input independent of semantics.
  spec=importlib.util.spec_from_file_location('fresh_gate',ROOT/'fresh/gate.py');gate=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gate;spec.loader.exec_module(gate);header=rows[0]['header'];case={'traceRunId':header['runId'],'layer':'clientCapture','backend':'sqlite','artifactSha256':header['binarySha256'],'traceToolchain':header['toolchain'],'recordCount':31}
  try:gate.trace_headers(sq,case,{'candidate':header['productSha']},PIN)
  except gate.GateError:count.append('synthetic not same-S')
  else:raise AssertionError('synthetic admitted as same-S')
  arc=root/'static.tar'
  def archive(path,items):
   with tarfile.open(path,'w') as t:
    for name,value in items:
     m=tarfile.TarInfo(name);m.size=len(value);t.addfile(m,io.BytesIO(value))
  archive(arc,[('dist/index.html',b'index'),('dist/assets/app.js',b'asset')])
  hh=hashlib.sha256()
  for name,data in [('assets/app.js',b'asset'),('index.html',b'index')]:hh.update((name+'\0'+hashlib.sha256(data).hexdigest()+'\n').encode())
  release=header['toolchain'].replace('mode=diagnostic','mode=release').replace('158.0.8127.0','161.0.8219.4').replace('5'*64,hh.hexdigest());gate.verify_browser_release_marker(release,'sqlite',arc);count.append('independent verified browser static archive/tree match')
  for name,marker in [('diagnostic marker refused by fresh join',release.replace('mode=release','mode=diagnostic')),('wrong Chromium refused by fresh join',release.replace('161.0.8219.4','158.0.8127.0')),('wrong Playwright refused by fresh join',release.replace('1.66.1','1.65.0')),('wrong tree refused by fresh join',release.replace(hh.hexdigest(),'f'*64))]:
   try:gate.verify_browser_release_marker(marker,'sqlite',arc)
   except gate.GateError:count.append(name)
   else:raise AssertionError(name)
  for name,items in [('duplicate browser archive member',[('index.html',b'a'),('index.html',b'a')]),('ambiguous browser archive root',[('a/index.html',b'a'),('b/index.html',b'b')]),('browser archive traversal',[('../index.html',b'a')])]:
   bad=root/'bad.tar';archive(bad,items)
   try:gate.browser_static_tree_sha(bad)
   except gate.GateError:count.append(name)
   else:raise AssertionError(name)
  print(json.dumps({'scope':'authored synthetic browser controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_pg:
   w1=root/'actual-pg.witness';w2=root/'actual-sqlite.witness';run(G,a.actual_pg,w1,True);run(S,a.actual_sqlite,w2,True);assert w1.read_bytes()==w2.read_bytes();run(G,a.actual_sqlite,root/'actual-cross-sqlite.witness',False);run(S,a.actual_pg,root/'actual-cross-pg.witness',False)
   # Actual browser traces cannot pass when replayed as another scenario or a
   # Python HTTP producer; no raw trace mutation outputs leave the temp dir.
   actual=[json.loads(line) for line in a.actual_sqlite.read_text().splitlines()];mutate('actual wrong scenario',lambda rr:all_headers(rr,'runId',rr[0]['header']['runId'].replace('message-roundtrip','task-lifecycle')),actual,S);mutate('actual wrong reply digest',lambda rr:rr[7]['args'].update(syntheticReplyRequestSha256='f'*64),actual,S);mutate('actual wrong DOM observation',lambda rr:rr[8]['observation'].update(browserUi={'action':'browserFetchSameKey'}),actual,S)
   print('Seven private actual diagnostic browser controls passed (both replay/cross-backend plus scenario/digest/DOM mutations; not same-S release)')
if __name__=='__main__':main()
