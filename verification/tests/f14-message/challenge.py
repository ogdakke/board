#!/usr/bin/env python3
"""Authored synthetic-only boundary controls; never capture/release evidence.
Fresh temp source has distinct symbolic product/verification SHAs deliberately.
Reference fixture construction is separate from Lean and the normalizer.
"""
import argparse,copy,hashlib,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path
ROOT=P(__file__).resolve().parents[2]
HANDLER=ROOT/'Replay/message_roundtrip.py'
CASE='f14.sqlite.http.message-roundtrip'
PIN={'C2':'aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20','C3':'d6f8933986d73882b138b9b4d6aecfeaa465a70b00f04403da25d50ada4e004e','C4':'4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb','C6':'28413700ede39da08e2c146e793a80309fdadc812b7db8384e69bed9209dc6bc','C8':'e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26'}
HEADER={'version':1,'runId':'f14-http-message-roundtrip-SYNTHETIC-ONLY','layer':'clientCapture','backend':'sqlite','productSha':'1'*40,'verificationSha':'2'*40,'binarySha256':'3'*64,'contractSha256':list(map(list,PIN.items())),'toolchain':'SYNTHETIC ONLY; actual Python signed HTTP client (not browser) schema simulation; message-roundtrip v2 per-operation independent DB readback simulated, never actual capture'}
ATTR={'credentialActor':11,'credentialKind':'browser-session','credentialSymbol':1,'grantAbsent':True,'hasBrowserSession':True,'onBehalfAbsent':True,'onBehalfIsOwner':False}
OWNER={'principal':1,'actor':11,'role':'owner','active':True}
channel={'id':1,'path':'f14-live','visibility':'workspace'}

def fixture(restart=False):
 rows=[];done=[];state={'scope':'privileged independent query-only SQLite transaction, not public event delivery','head':0,'floor':0,'lastWall':100,'authEpoch':1,'owner':OWNER,'channels':[],'messages':[],'tasks':[],'eventLog':[],'receipts':[],'searchProjection':[],'migrations':[[1,'sqlite','4'*64]]}
 header=copy.deepcopy(HEADER)
 if restart:header['runId']='f14-http-restart-readback-SYNTHETIC-ONLY';header['toolchain']=header['toolchain'].replace('message-roundtrip','restart-readback')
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
  # Independently authored simple ASCII fixture terms; no call to handler.
  doc={'message':m['id'],'channel':1,'termSymbol':m['id'],'updatedMs':state['lastWall'],'syntheticLiteralTerms':'t'+m['text'].lower().encode().hex()}
  state['searchProjection']=[x for x in state['searchProjection'] if x['message']!=m['id']]+[doc]
 def call(i,op,args,obs,mutation=None):
  oid=f'op{i}';caller={'principal':1,'actor':11,'authEpoch':state['authEpoch']};append('invocation',oid,op,args,{},None,caller,done)
  if mutation:mutation()
  view={'scope':'actual signed HTTP response','status':409 if 'error' in obs else 200,'privilegedAuthEpochAfter':state['authEpoch'],**obs}
  append('response',oid,op,{},view,'denial' if 'error' in obs else 'success',caller,[]);done.append(oid);snap('readback-'+oid,[oid])
 def bootstrap():state['channels']=[channel];state['authEpoch']=2
 snap('snapshot-initial',[]);call(1,'channel.create',{'workspace':1,'method':'POST','resource':'channels','channel':'f14-live'},{'channel':{'id':1,'path':'f14-live'}},bootstrap)
 common={'workspace':1,'method':'POST','resource':'messages'}
 root=msg(1,'root');reply=msg(2,'reply',1);keyed=msg(3,'keyed');edit=msg(1,'edited',rev=2)
 if restart:
  orig=dict(common,channel='f14-live',text='root',symbolicRequestKey=1)
  def keyed_root():
   add(root,'message.created');dg=hashlib.sha256(b'["post.create","channel","f14-live","root"]').hexdigest();state['receipts']=[{'actor':11,'operation':'post.create','key':1,'digestSymbol':1,'result':1,'syntheticRequestSha256':dg}]
  call(2,'message.create',orig,{'message':wire(root)},keyed_root)
 else:call(2,'message.create',dict(common,channel='f14-live',text='root'),{'message':wire(root)},lambda:add(root,'message.created'))
 call(3,'message.reply',dict(common,root=1,text='reply'),{'message':wire(reply)},lambda:add(reply,'message.created'))
 if restart:
  ea=dict(common,id=1,action='edit',text='edited',revision=1)
  call(4,'message.edit',ea,{'message':wire(edit)},lambda:add(edit,'message.updated'))
  snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
  read={'workspace':1,'method':'GET','resource':'messages','id':1};view={'message':wire(edit),'replies':[wire(reply)]}
  call(5,'messages.read',read,view)
  call(6,'message.create',orig,{'message':wire(edit)})
  # C2 (a): same author and same place replays even after payload/after change;
  # the same key at another place (direct reply root) is duplicate_id.
  call(7,'message.reply',dict(common,root=1,text='conflict',symbolicRequestKey=1),{'error':{'code':'duplicate_id'}})
  call(8,'message.edit',dict(ea,text='stale'),{'error':{'code':'revision_conflict'}})
  call(9,'messages.read',read,view)
  snap('snapshot-after-restart',done);assert len(rows)==31;return rows
 def keyed_mutation():
  add(keyed,'message.created');dg=hashlib.sha256(b'["post.create","channel","f14-live","keyed"]').hexdigest();state['receipts']=[{'actor':11,'operation':'post.create','key':1,'digestSymbol':1,'result':3,'syntheticRequestSha256':dg}]
 ka=dict(common,channel='f14-live',text='keyed',symbolicRequestKey=1)
 call(4,'message.create',ka,{'message':wire(keyed)},keyed_mutation)
 # Changed text at the same author/place replays the landed message.
 call(5,'message.create',dict(ka,text='conflict'),{'message':wire(keyed)})
 # Reusing the same key at a different place is duplicate_id.
 call(6,'message.reply',dict(common,root=1,text='conflict',symbolicRequestKey=1),{'error':{'code':'duplicate_id'}})
 ea=dict(common,id=1,action='edit',text='edited',revision=1)
 call(7,'message.edit',ea,{'message':wire(edit)},lambda:add(edit,'message.updated'))
 call(8,'message.edit',dict(ea,text='stale'),{'error':{'code':'revision_conflict'}})
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 call(9,'messages.read',{'workspace':1,'method':'GET','resource':'messages','id':1},{'message':wire(edit),'replies':[wire(reply)]})
 snap('snapshot-after-restart',done);assert len(rows)==31;return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',type=P,required=True);a=p.parse_args();passed=[]
 with tempfile.TemporaryDirectory() as d:
  root=P(d);trace=root/'raw.jsonl';witness=root/'witness.json';rows=fixture()
  def write(path,rs):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rs))
  def run(t,w,prepare=False):
   args=[sys.executable,str(HANDLER),'--trace',str(t),'--witness',str(w),'--oracle',str(a.oracle),'--case',CASE]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);return r
  write(trace,rows);r=run(trace,witness,True);assert r.returncode==0,r.stdout;passed.append('synthetic semantic baseline')
  assert run(trace,witness).returncode==0;passed.append('independent reconstruction exact witness')
  def mutate(name,fn):
   changed=copy.deepcopy(rows);fn(changed);t=root/(name+'.jsonl');w=root/(name+'.json');write(t,changed);r=run(t,w,True);assert r.returncode!=0 and not w.exists(),name;passed.append(name)
  mutate('operation mismatch',lambda x:x[2].update(operation='message.reply'))
  mutate('caller substitution',lambda x:x[5]['caller'].update(actor=99))
  mutate('future causal edge',lambda x:x[1]['happensAfter'].append('op9'))
  mutate('missing readback',lambda x:x.pop(6))
  mutate('empty readback',lambda x:x[6].update(observation={}))
  mutate('wrong SQL attribution',lambda x:x[6]['observation']['messages'][0]['attribution'].update(credentialActor=99))
  mutate('wrong thread identity',lambda x:x[9]['observation']['messages'][1].update(thread=999))
  mutate('wrong event parent',lambda x:x[9]['observation']['eventLog'][1]['data'].update(parentId=None))
  mutate('wrong projection terms',lambda x:x[9]['observation']['searchProjection'][0].update(syntheticLiteralTerms='tff'))
  mutate('wrong receipt hash',lambda x:x[12]['observation']['receipts'][0].update(syntheticRequestSha256='f'*64))
  mutate('wrong auth epoch',lambda x:x[12]['observation'].update(authEpoch=999))
  mutate('duplicate receipt',lambda x:x[12]['observation']['receipts'].append(x[12]['observation']['receipts'][0]))
  mutate('conflict becomes success',lambda x:x[17].update(knowledge='success'))
  mutate('missing restart',lambda x:x[26]['observation'].update(firstExit=1))
  mutate('final differs',lambda x:x[-1]['observation']['messages'][0].update(text='corrupt'))
  mutate('contract mismatch',lambda x:x[0]['header']['contractSha256'][0].__setitem__(1,'f'*64))
  # Mutation of response and corresponding actual SQL row passes narrow shape
  # but Lean rejects because creation revision/version must both be one.
  def wrong_new_revision(x):
   x[5]['observation']['message'].update(revision=2,version=2)
   x[6]['observation']['messages'][0].update(revision=2,version=2)
   # Every subsequent observed row remains as provided; do not normalize it away.
  mutate('model wrong new revision',wrong_new_revision)
  supplied=json.loads(witness.read_text());supplied['records'][0]['readback']['messages'][0]['text']='forged';wrong=root/'wrong-witness.json';wrong.write_text(json.dumps(supplied));assert run(trace,wrong).returncode!=0;passed.append('unconnected witness')
  # The oracle itself rejects semantically invalid witness independent from raw mapping.
  w=json.loads(witness.read_text());w['records'][0]['observed']['written']['message']['revision']=2
  r=subprocess.run([str(a.oracle.resolve())],input=(json.dumps(w)+'\n').encode(),capture_output=True,timeout=60);assert json.loads(r.stdout)['verdict']=='rejected';passed.append('oracle bad revision')
  # Outer CI gate cannot relabel this synthetic fixture as same-S: distinct
  # symbolic product/verification SHAs by design; no provider artifacts.
  spec=importlib.util.spec_from_file_location('fresh_gate',ROOT/'fresh/gate.py');gate=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gate;spec.loader.exec_module(gate)
  case={'traceRunId':HEADER['runId'],'layer':'clientCapture','backend':'sqlite','artifactSha256':HEADER['binarySha256'],'traceToolchain':HEADER['toolchain'],'recordCount':31}
  try:gate.trace_headers(trace,case,{'candidate':HEADER['productSha']},PIN)
  except gate.GateError:passed.append('synthetic not same-S')
  else:raise AssertionError('synthetic admitted as same-S')
 print(json.dumps({'scope':'synthetic authored controls only; no actual product data','passed':len(passed),'controls':passed},sort_keys=True))
if __name__=='__main__':main()
