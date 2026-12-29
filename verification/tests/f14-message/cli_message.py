#!/usr/bin/env python3
"""Independent authored symbolic native CLI delegation/atomicity controls.
Optional actual private captures never become fixture or release evidence.
"""
import argparse,copy,hashlib,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/cli_message_roundtrip.py';S='f14.sqlite.mcp-http.message-roundtrip';G='f14.postgres.mcp-http.message-roundtrip'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('challenge.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
CH='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
AUTH={'principal':1,'actor':22,'ownerRole':'owner','ownerActive':True,'agentKind':'agent','agentActive':True,'grantOwnerMatches':True,'grantUnrestricted':True,'grantRevoked':False,'credentialMatchesGrant':True,'credentialKind':'board-access','credentialRevoked':False,'resourceMatches':True,'issuerMatches':True,'clientMatches':True,'scopes':['board:read','message:write'],'checkedAt':120,'credentialUntil':3600200,'grantUntil':3600300}
SDK={'scope':'actual official MCP SDK response','sdk':'2.6.0','protocol':'2026-07-28','catalog':['board_channel_messages','board_channels_list','board_post','board_reply','board_thread_get','board_workspace_get'],'methods':['server/discover','tools/list','tools/call'],'statuses':[200,200,200]}
BOOT={'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True}
def fixture(db,scenario):
 root_dir=P(__file__).resolve().parents[3]
 h=copy.deepcopy(base.HEADER);h.update(backend=db,runId=f'f14-{db}-cli-{scenario}-'+'0'*32,toolchain='Blood 0.0.26 immutable native artifact; actual native U4 CLI; official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+('SQLite' if db=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM')+'/local; cli '+scenario+' v2 per-operation independent DB readback; helper SHA256='+hashlib.sha256((root_dir/'cli/client.mjs').read_bytes()).hexdigest()+'; CLI lock SHA256='+hashlib.sha256((root_dir/'cli/package-lock.json').read_bytes()).hexdigest()+'; Node v24.24.0')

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
  append('response',oid,op,{},dict({'scope':'actual native CLI process stdout','exit':1 if 'error' in obs else 0},**obs),'denial' if 'error' in obs else 'success',caller,[]);done.append(oid);snap('readback-'+oid,[oid])
 root=msg(31,ROOT_TEXT,None,130);reply=msg(32,REPLY,31,140);key=5
 def create_root():
  add(root);dg=hashlib.sha256(json.dumps(['post.create','channel',CH,ROOT_TEXT],separators=(',',':')).encode()).hexdigest();state['receipts']=[{'actor':22,'operation':'post.create','key':key,'digest':dg,'result':31}]
 def wire(m):return {**{k:v for k,v in m.items() if k!='attribution'},'channel':CH,'onBehalfMatchesOwner':True}
 def create_reply():
  add(reply);state['receipts'].append({'actor':22,'operation':'post.create','key':6,'digest':'a'*64,'result':32})
 append('barrier','oauth','oauth.bootstrap',{},dict(BOOT,nativeCliAuthenticatedStatus=True),None,None,[]);done.append('oauth');snap('snapshot-initial',done)
 args={'channel':CH,'text':ROOT_TEXT,'key':key};call(1,'cli.post',args,{'messageId':31,'replayed':False},create_root)
 reply_args={'root':31,'parent':31,'after':31,'text':REPLY,'key':6,'replyRequestSha256':'a'*64}
 view={'root':wire(root),'replies':[wire(reply)],'nextCursor':None}
 def retry(n):call(n,'cli.post',args,{'messageId':31,'replayed':True});call(n+1,'cli.post',dict(args,text=CONFLICT),{'error':'duplicate_id'})
 if scenario=='message-roundtrip':retry(2);call(4,'cli.reply',reply_args,{'messageId':32,'replayed':False},create_reply);call(5,'cli.thread.show',{'id':31},view)
 else:call(2,'cli.reply',reply_args,{'messageId':32,'replayed':False},create_reply);call(3,'cli.thread.show',{'id':31},view)
 snap('snapshot-before-restart',done);append('barrier','restart','server.restart',{}, {'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},None,None,done);done.append('restart')
 if scenario=='restart-readback':retry(4)
 call(6,'cli.thread.show',{'id':31},view);snap('snapshot-after-restart',done);assert len(rows)==23;return rows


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
   reply=next(r for r in rows if r['operation']=='cli.reply' and r['kind']=='invocation')['opId']
   repeat=next(r for r in rows if r['operation']=='cli.post' and r['kind']=='response' and r['observation'].get('replayed') is True)['opId']
   for label,fn in [
    ('not native stdout',lambda x:row(x,'op1','response')['observation'].update(scope='actual official MCP SDK response')),
    ('wrong native exit',lambda x:row(x,'op1','response')['observation'].update(exit=1)),
    ('wrong helper hash',lambda x:[r['header'].update(toolchain=r['header']['toolchain'].replace('helper SHA256=','wrong=')) for r in x]),
    ('wrong Node version',lambda x:[r['header'].update(toolchain=r['header']['toolchain'].replace('v24.24.0','v18.0.0')) for r in x]),
    ('wrong key retry',lambda x:row(x,repeat,'invocation')['args'].update(key=999)),
    ('wrong CLI reply after',lambda x:row(x,reply,'invocation')['args'].update(after=999)),
    ('wrong CLI reply parent',lambda x:row(x,reply,'invocation')['args'].update(parent=999)),
    ('wrong CLI reply digest',lambda x:row(x,reply,'invocation')['args'].update(replyRequestSha256='0'*64)),
    ('lost reply receipt',lambda x:row(x,'readback-'+reply,'durableReadback')['observation']['receipts'].pop()),
    ('wrong delegated actor',lambda x:row(x,'op1','invocation')['caller'].update(actor=11)),
    ('wrong grant owner',lambda x:row(x,'readback-op1','durableReadback')['observation']['authority'].update(grantOwnerMatches=False)),
    ('expired credential',lambda x:row(x,'readback-op1','durableReadback')['observation']['authority'].update(credentialUntil=1)),
    ('wrong restart barrier',lambda x:row(x,'restart','barrier')['observation'].update(firstExit=1)),
    ('missing final readback',lambda x:x.pop()),
   ]:mutate(rows,label,fn,case,counts)
  cases=[(db,sc,f'f14.{db}.cli.{sc}') for db in ('sqlite','postgres') for sc in ('message-roundtrip','restart-readback')];fixtures={(db,sc):fixture(db,sc) for db,sc,_ in cases};w={}
  for db,sc,c in cases:w[(db,sc)]=run(c,fixtures[(db,sc)],True,'authored '+c);count.append('authored '+c)
  for sc in ('message-roundtrip','restart-readback'):
   assert w[('sqlite',sc)].read_bytes()==w[('postgres',sc)].read_bytes()
  assert w[('sqlite','message-roundtrip')].read_bytes()!=w[('sqlite','restart-readback')].read_bytes()
  for db,sc,c in cases:run(c,fixtures[(db,sc)],True,'exact supplied witness',w[(db,sc)]);count.append('exact '+c)
  for db,sc,c in cases:
   for b,s,_ in cases:
    if (b,s)!=(db,sc):run(c,fixtures[(b,s)],False,'wrong case');count.append('case substitution')
  controls(fixtures[('sqlite','message-roundtrip')],cases[0][2],count)
  if a.actual_root:
   real={(db,sc):[json.loads(line) for line in (a.actual_root/f'cli-current2-{db}-{sc}'/'cli.jsonl').read_bytes().splitlines()] for db,sc,_ in cases}
   for db,sc,c in cases:run(c,real[(db,sc)],True,'actual');actual.append('actual '+c)
   for db,sc,c in cases:
    for b,s,_ in cases:
     if (b,s)!=(db,sc):run(c,real[(b,s)],False,'actual wrong case');actual.append('actual substitution')
   controls(real[('sqlite','message-roundtrip')],cases[0][2],actual)
  print(json.dumps({'authored':len(count),'actualPrivate':len(actual),'scope':'authored symbolic controls and optional independent private actual diagnostics; never same-S evidence'}))
if __name__=='__main__':main()
