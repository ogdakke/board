#!/usr/bin/env python3
"""Actual native U4 CLI post/reply/read/retry over real TCP, signed disposable owner/agent OAuth.
No external endpoints, raw bearer/credential IDs/output or synthetic release data.
Native CLI subprocess outputs only; no direct SDK relabel or raw credentials.
"""
from __future__ import annotations
import argparse,base64,contextlib,hashlib,importlib.util,json,os,pathlib,re,secrets,shlex,shutil,sqlite3,subprocess,sys,tempfile,uuid
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import urlsplit,parse_qs,urlencode
from capture import sha,strict,exact,artifact,TRACE_CONTRACTS
P=pathlib.Path;sys.dont_write_bytecode=True
CLIENT='f14-message-fixture';REDIRECT='http://127.0.0.1:38080/callback';SCOPES=['board:read','message:write'];CHANNEL='f14-mcp';ROOT_TEXT='F14 MCP root';REPLY_TEXT='F14 MCP reply';CONFLICT='F14 MCP conflicting root'
class Page(HTMLParser):
 def __init__(self):super().__init__();self.inputs={};self.options=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='input' and 'name' in a:self.inputs[a['name']]=a.get('value','')
  if tag=='option':self.options.append(a.get('value'))
from mcp_message_capture import Recorder
class CliRecorder(Recorder):
 def __init__(self,*args,binary,root,helper,env):
  super().__init__(*args);self.binary=binary;self.root=root;self.helper=helper;self.env=env;self.credential=root/'writer.credential';self.credential.write_text('plasma-access-v1\n'+self.origin+'\n'+self.token+'\n');self.credential.chmod(0o600)
  self.helper_pin=sha(helper/'client.mjs');self.node_version=subprocess.check_output([helper/'bin/node','--version'],text=True,timeout=10).strip()
 def native(self,args):
  argv=[str(self.binary),'client',*args,'--client-root',str(self.helper),'--local-development','--server',self.origin,'--credential-file',str(self.credential),'--json']
  assert self.token not in ' '.join(argv) and self.token not in str(self.env)
  r=subprocess.run(argv,cwd=self.root,env=self.env,capture_output=True,timeout=60)
  assert self.token.encode() not in r.stdout and self.token.encode() not in r.stderr
  assert r.returncode in (0,1) and (r.returncode!=0 or not r.stderr),'actual native CLI unexpected exit; no raw output'
  return r.returncode,strict(r.stdout)
 def call(self,name,args):
  self.count+=1;oid='op'+str(self.count);before=self.readback();caller={'principal':1,'actor':22,'authEpoch':before['authEpoch']};symargs={}
  for k,v in args.items():
   if k in ('id','root','parent','after'):symargs[k]=self.sym('message',v)
   elif k=='key':symargs['key']=self.sym('key',v)
   else:symargs[k]=v
  if name=='cli.reply':
   digest=hashlib.sha256(json.dumps(['post.create','reply',args['parent'],args['after'],args['text']],ensure_ascii=False,separators=(',',':')).encode()).hexdigest();symargs['replyRequestSha256']=digest
  base={'opId':oid,'operation':name,'decisionTime':None,'caller':caller};self.rows.append({**base,'kind':'invocation','args':symargs,'observation':{},'knowledge':None,'happensAfter':list(self.done)})
  if name=='cli.post':argv=['post','--channel',args['channel'],'--text',args['text'],'--id',args['key']]
  elif name=='cli.reply':argv=['reply','--root',args['root'],'--parent',args['parent'],'--after',args['after'],'--text',args['text'],'--id',args['key']]
  else:assert name=='cli.thread.show';argv=['thread','show',args['id']]
  code,raw=self.native(argv)
  if code:
   assert set(raw)=={'error'} and raw['error']['code']=='duplicate_id';view={'error':'duplicate_id'};knowledge='denial'
  elif name in ('cli.post','cli.reply'):
   assert set(raw)=={'message_id','replayed'} and type(raw['replayed']) is bool;view={'messageId':self.sym('message',raw['message_id']),'replayed':raw['replayed']};knowledge='success'
  else:
   assert set(raw)=={'root','replies','nextCursor'} and raw['nextCursor'] is None;view={'root':self.public(raw['root']),'replies':[self.public(m) for m in raw['replies']],'nextCursor':None};knowledge='success'
  self.rows.append({**base,'kind':'response','args':{},'observation':{'scope':'actual native CLI process stdout','exit':code,**view},'knowledge':knowledge,'happensAfter':[]});self.done.append(oid);snap=self.readback()
  if name=='cli.reply':
   rr=[r for r in snap['receipts'] if r['key']==symargs['key']];assert len(rr)==1 and rr[0]['digest']==digest and rr[0]['result']==view['messageId'],'actual keyed CLI reply SQL digest mismatch'
  self.snap('readback-'+oid,snap,[oid]);return code,raw

def main():
 p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--revision',required=True);p.add_argument('--fixture-venv',type=P,required=True);p.add_argument('--client-root',type=P,required=True);p.add_argument('--node-sha256');p.add_argument('--build-trust',type=P);p.add_argument('--scenario',choices=('message-roundtrip','restart-readback'),required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--backend',choices=('sqlite','postgres'),required=True);p.add_argument('--pg-native',type=P);p.add_argument('--binary',type=P);p.add_argument('--binary-sha256');p.add_argument('--build-dir',type=P);a=p.parse_args();repo=a.checkout.resolve();helper=a.client_root.resolve();out=a.out.resolve();scratch=a.scratch.resolve()
 assert not out.is_relative_to(repo) and not scratch.is_relative_to(repo) and not out.exists();os.umask(0o077);out.mkdir(parents=True);scratch.mkdir(parents=True,exist_ok=True)
 assert re.fullmatch('[a-f0-9]{40}',a.revision) and subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision and not subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip()
 # Exact native same-run private/public producer, or explicitly diagnostic.
 release=a.build_dir is not None
 if release:
  assert not a.binary and not a.binary_sha256
  from release_build import load
  rc=load(repo,a.revision,a.build_dir,a.build_trust)
  meta,binary=rc.product('native-release','native-release');binary_sha=meta['sha256'];contracts=rc.ctx['contracts'];runtime_related=rc.bind_native_runtime(binary,scratch)
 else:
  assert not a.build_trust and a.binary and a.binary_sha256
  binary=a.binary.resolve();binary_sha=a.binary_sha256;exact(binary,binary_sha);contracts={k:sha(repo/v) for k,v in TRACE_CONTRACTS.items()}
 from cli_bundle import inspect,marker
 bundle=inspect(repo,helper,release,a.node_sha256);helper_pin=bundle['helper'];lock_pin=bundle['lock'];node_version=bundle['nodeVersion']
 if a.backend=='postgres':
  assert a.pg_native;from postgres_readback import fixture;database=fixture(repo,a.pg_native.resolve())
 else:assert not a.pg_native;database=contextlib.nullcontext(({'BOARD_DB_DRIVER':'sqlite'},None,()))
 sys.path.insert(0,str(repo/'tests/perf'));import bench
 verify_sha=a.revision if release else subprocess.check_output(['git','-C',str(P(__file__).parent),'rev-parse','HEAD'],text=True).strip()
 runid=f'f14-{a.backend}-cli-{a.scenario}-{uuid.uuid4().hex}'
 tc='Blood 0.0.26 immutable native artifact; actual native U4 CLI; official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP HTTP; signed A2/OAuth PKCE disposable owner-agent grant; '+('PostgreSQL 18.7 TLS/SCRAM' if a.backend=='postgres' else 'SQLite')+'/local; cli '+a.scenario+' v2 per-operation independent DB readback; helper SHA256='+helper_pin+'; CLI lock SHA256='+lock_pin+'; Node '+node_version
 if release:tc+=marker(bundle)+rc.runtime_marker()
 header={'version':1,'runId':runid,'layer':'clientCapture','backend':a.backend,'productSha':a.revision,'binarySha256':binary_sha,'verificationSha':verify_sha,'contractSha256':[[k,contracts[k]] for k in TRACE_CONTRACTS],'toolchain':tc}
 with database as (db_env,reader,secrets_db), tempfile.TemporaryDirectory(dir=scratch,prefix='mcp-data-') as td,tempfile.TemporaryDirectory(dir=scratch,prefix='mcp-provider-') as pd:
  root=P(td);provider=P(pd);bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.fixture_venv.resolve(),revision=a.revision),provider);mcp=provider/'mcp';mcp.mkdir();shutil.copytree(a.fixture_venv.resolve(),mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.fixture_venv.resolve() and 'lib64' in names else [])
  for f in ('helper.py','authorization.py'):shutil.copyfile(repo/'src/auth/mcp'/f,mcp/f)
  port=bench.free_port();browser=bench.Browser(port);origin=browser.origin;resource=origin+'/mcp';env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),'HOME':str(root),'BOARD_DATA_DIR':str(root/'data'),**db_env,'BOARD_MODE':'single','BOARD_STORAGE_DRIVER':'local','BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':origin,'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
  bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
  provision=subprocess.run([binary,'mcp-client-provision'],cwd=root,env=env,input=json.dumps({'clientId':CLIENT,'displayName':'F14 disposable message client','redirectUris':[REDIRECT],'scopes':SCOPES}).encode(),capture_output=True,timeout=60);assert provision.returncode==0;agent=strict(provision.stdout)['actorId'];dbfile=root/'data/board.sqlite3';assert dbfile.is_file() if not reader else not dbfile.exists()
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   base,_=browser.login(proof,60);session=browser.json_call('/api/session');assert session['state']=='signedIn';ws=session['workspaces'][0]['id'];assert base.endswith('/'+ws)
   # Actual authenticated owner session and operator provision; not seeded grants.
   with (reader() if reader else sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as db:owner=db.execute('SELECT user_id FROM users').fetchone()[0]
   status,raw,_=browser.call('/api/grants/create','POST',{'workspaceId':ws,'actorId':agent,'scopes':SCOPES,'ttlMs':3600000});assert status==201;grant=strict(raw)['grantId']
   ch=browser.json_call(base+'/channels','POST',{'path':CHANNEL})['channel'];assert ch['path']==CHANNEL
   verifier=secrets.token_urlsafe(48);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=');q={'response_type':'code','client_id':CLIENT,'redirect_uri':REDIRECT,'scope':' '.join(SCOPES),'state':secrets.token_urlsafe(24),'resource':resource,'code_challenge':challenge,'code_challenge_method':'S256'}
   def form(path,data,auth=False):
    h={'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'}
    if auth:h.update(browser.headers());h['Origin']=origin
    return bench.request(port,path,'POST',urlencode(data).encode(),h,30)
   status,raw,_=browser.call('/oauth/authorize?'+urlencode(q));pg=Page();pg.feed(raw.decode());assert status==200 and pg.inputs.get('review') and '0' in pg.options
   status,_,headers=form('/oauth/authorize',{'review':pg.inputs['review'],'query':urlencode(q),'choice':'0','decision':'approve','csrf':browser.csrf},True);loc=urlsplit(dict((k.lower(),v) for k,v in headers)['location']);back=parse_qs(loc.query);assert status==303 and loc.hostname=='127.0.0.1' and loc.path=='/callback' and back['state']==[q['state']] and back['iss']==[origin];auth_code=back['code'][0]
   f={'grant_type':'authorization_code','client_id':CLIENT,'redirect_uri':REDIRECT,'code':auth_code,'code_verifier':verifier,'resource':resource};status,raw,_=form('/oauth/token',dict(f,code_verifier=secrets.token_urlsafe(48)));assert status==400 and strict(raw)['error']=='invalid_grant';status,raw,_=form('/oauth/token',f);assert status==200;token=strict(raw)['access_token']
   br=CliRecorder(dbfile,reader,ws,agent,owner,grant,token,origin,None,None,ch['id'],binary=binary,root=root,helper=helper,env={k:env[k] for k in ('PATH','HOME','LD_LIBRARY_PATH')});code,st=br.native(['status']);assert code==0 and st['workspace']['id']==ws and {'board_post','board_reply','board_thread_get'}<=set(st['tools']);initial=br.readback();assert initial['messages']==initial['eventLog']==initial['receipts']==[]
   br.rows.append({'kind':'barrier','opId':'oauth','operation':'oauth.bootstrap','args':{},'observation':{'scope':'actual native provision + signed fixture owner consent/PKCE','operatorProvisioned':True,'ownerAuthenticated':True,'grantCreated':True,'consentApproved':True,'wrongPkceRejected':True,'tokenIssued':True,'nativeCliAuthenticatedStatus':True},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':[]});br.done.append('oauth');br.snap('snapshot-initial',initial,br.done)
   key=secrets.token_urlsafe(24);replykey=secrets.token_urlsafe(24);args={'channel':CHANNEL,'text':ROOT_TEXT,'key':key}
   code,first=br.call('cli.post',args);assert code==0 and not first['replayed'];mid=first['message_id']
   def retry():
    code,r=br.call('cli.post',args);assert code==0 and r=={'message_id':mid,'replayed':True}
    code,r=br.call('cli.post',dict(args,text=CONFLICT));assert code==1 and r['error']['code']=='duplicate_id'
   if a.scenario=='message-roundtrip':retry()
   code,r=br.call('cli.reply',{'root':mid,'parent':mid,'after':mid,'text':REPLY_TEXT,'key':replykey});assert code==0 and not r['replayed'];br.call('cli.thread.show',{'id':mid});before=br.readback();br.snap('snapshot-before-restart',before,br.done)
  assert proc.returncode==0;br.rows.append({'kind':'barrier','opId':'restart','operation':'server.restart','args':{},'observation':{'scope':'clean SIGTERM shutdown then new listener same DB','firstExit':0},'caller':None,'knowledge':None,'decisionTime':None,'happensAfter':list(br.done)});br.done.append('restart');env['BOARD_MIGRATIONS']='check'
  with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
   if a.scenario=='restart-readback':retry()
   br.call('cli.thread.show',{'id':mid});after=br.readback();assert all(before[k]==after[k] for k in ('messages','eventLog','receipts','searchProjection','head','floor','authEpoch','channels','migrations'));br.snap('snapshot-after-restart',after,br.done)
  assert proc.returncode==0 and (not reader or not dbfile.exists()) and len(br.rows)==23
  raw=''.join(json.dumps({**r,'header':header,'sequence':i},separators=(',',':'),sort_keys=True)+'\n' for i,r in enumerate(br.rows,1));assert all(x not in raw for x in (proof,token,auth_code,verifier,grant,agent,owner,ws,br.cred,key,replykey,env['BOARD_GOOGLE_CLIENT_SECRET'],env['BOARD_AUTH_SESSION_KEY'],env['BOARD_AUTH_CURSOR_KEY'],*secrets_db,*br.maps['message'],*br.maps['thread'],*br.maps['event']))
  assert inspect(repo,helper,release,a.node_sha256)==bundle,'CLI bundle changed during capture'
  trace=out/'cli.jsonl';trace.write_text(raw);exact(binary,binary_sha)
  if release:
   scenario=a.scenario;case_id=f'f14.{a.backend}.cli.{scenario}';rule=strict((repo/'verification/fresh/policy.json').read_bytes())['requiredCaptures'][case_id]
   case={'id':case_id,'scenario':scenario,'adapter':rule['adapter'],'adapterVersion':rule['adapterVersion'],'backend':a.backend,'storage':'local','client':'cli','layer':'clientCapture','artifact':'native-release','artifactSha256':binary_sha,'relatedArtifacts':runtime_related,'traceRunId':runid,'traceToolchain':tc,'trace':trace.name,'traceSha256':sha(trace),'recordCount':len(br.rows),'evidenceClass':'release-artifact','status':'captured','command':shlex.join([sys.executable,*sys.argv])}
   manifest=rc.finish([case]);(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  else:
   (out/'diagnostic.json').write_text(json.dumps({'evidenceClass':'local-diagnostic-not-release','productSha':a.revision,'verificationSha':verify_sha,'nativeBinarySha256':binary_sha,'traceSha256':sha(trace),'records':len(br.rows),'backend':a.backend,'scope':'actual native U4 CLI delegated keyed post/retry/conflict/keyed direct reply/read/restart; no edit tool'},indent=2)+'\n')
 print(f'Actual native CLI {a.scenario} {a.backend}: {len(br.rows)} raw records; '+('release-format capture' if release else 'local diagnostic'))
if __name__=='__main__':main()
