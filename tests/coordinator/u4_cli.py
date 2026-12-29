#!/usr/bin/env python3
"""Actual native `board client` over real TCP, signed disposable owner OAuth, both databases, restart. No production data. Diagnostic, not formal proof."""
import argparse,contextlib,base64,hashlib,json,os,pathlib,secrets,shutil,sqlite3,subprocess,sys,tempfile,time
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs,urlencode,urlsplit
P=pathlib.Path
META={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
READ_TOOLS={'board_workspace_get','board_channels_list','board_channel_messages','board_thread_get'}
REDIRECT='http://127.0.0.1:38080/callback'
CLIENT='f0-local-fixture'
VERSION='2026-07-28'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class Page(HTMLParser):
 def __init__(self):super().__init__();self.inputs={};self.options=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='input' and 'name' in a:self.inputs[a['name']]=a.get('value','')
  if tag=='option':self.options.append(a.get('value'))

class Failure(Exception):pass

def safe_domain(value):
 return value if isinstance(value,str) and value in {"forbidden","duplicate_id","not_found","invalid_request","unavailable","conflict","unsupported_feature"} else "unexpected_redacted"

def require(ok,label):
 if not ok:raise Failure(label)

def main():
 p=argparse.ArgumentParser();p.add_argument('--revision',required=True);p.add_argument('--sha256',required=True);p.add_argument('--build-kind',choices=['dev','optimized'],required=True);p.add_argument('--backend',choices=['sqlite','postgres'],default='sqlite');p.add_argument('--pg-native',type=P);p.add_argument('--client-root',type=P,required=True);p.add_argument('--repo',type=P,required=True);p.add_argument('--binary',type=P,required=True);p.add_argument('--venv',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--scratch',type=P,required=True);a=p.parse_args()
 a.client_root=a.client_root.resolve();a.repo=a.repo.resolve();a.binary=a.binary.resolve();a.venv=a.venv.resolve();a.out=a.out.resolve();a.scratch=a.scratch.resolve()
 os.umask(0o077)
 require(subprocess.check_output(['git','-C',a.repo,'rev-parse','HEAD'],text=True).strip()==a.revision,'source revision mismatch')
 require(not subprocess.check_output(['git','-C',a.repo,'status','--porcelain'],text=True).strip(),'source tree not pristine')
 require(sha(a.binary)==a.sha256,'binary mismatch')
 sys.path.insert(0,str(a.repo/'tests/perf'));import bench
 report={'productSha':a.revision,'binarySha256':a.sha256,'evidenceClass':'local-candidate-diagnostic-not-shared-ci-gate','buildKind':a.build_kind,'harnessSha256':sha(P(__file__).resolve()),'service':'actual joined root serve TCP listener','database':a.backend,'storage':'local','googleFixture':'established signed A2 fixture; only upstream transport synthetic','captureVersion':'u4-native-network-cli-v1','sourceFiles':{f:sha(a.repo/f) for f in ['tests/coordinator/providers.py','tests/perf/bench.py','tests/a2/helper_fixture.py','src/auth/mcp/helper.py','src/auth/mcp/authorization.py','src/auth/google/helper.py','src/runtime/server.blood']},'observations':[],'status':'inconclusive'}
 def save():a.out.write_text(json.dumps(report,indent=2)+ '\n')
 def observe(name,ok,**k):
  row={'sequence':len(report['observations'])+1,'name':name,'passed':bool(ok),**k};report['observations'].append(row);save()
  require(ok,name)
 try:
  if a.backend=='postgres':
   require(a.pg_native is not None,'PG native fixture path required')
   sys.path.insert(0,str(a.repo/'tests/d2'));from fixture import cluster
   import psycopg
   from psycopg import sql
   from urllib.parse import quote
   @contextlib.contextmanager
   def private_pg():
    with cluster(a.pg_native.resolve()) as (admin,_):
     def connect(c):return psycopg.connect(host=c['host'],hostaddr=c['hostaddr'],port=c['port'],dbname=c['database'],user=c['user'],password=c['password'],sslmode='verify-full',sslrootcert=c['ca'],channel_binding='require',autocommit=True)
     runtime=dict(admin,user='u4_runtime',database='u4_fixture',password=secrets.token_urlsafe(36))
     with connect(admin) as db:
      db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(runtime['user']),sql.Literal(runtime['password'])))
      db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(runtime['database']),sql.Identifier(runtime['user'])))
      db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(runtime['database'])))
     dsn='postgresql://'+quote(runtime['user'],safe='')+':'+quote(runtime['password'],safe='')+'@'+runtime['host']+':'+str(runtime['port'])+'/'+runtime['database']+'?'+urlencode({'hostaddr':runtime['hostaddr'],'sslmode':'verify-full','sslrootcert':runtime['ca']})
     yield {'BOARD_DB_DRIVER':'postgres','BOARD_DB_URL':dsn}
   database=private_pg()
  else:database=contextlib.nullcontext({'BOARD_DB_DRIVER':'sqlite'})
  with database as db_env, tempfile.TemporaryDirectory(dir=a.scratch,prefix='u4-full-root-') as tmp:
   root=P(tmp);providers=root/'providers';providers.mkdir();binary=root/'plasma';shutil.copyfile(a.binary,binary);binary.chmod(0o700);require(sha(binary)==a.sha256,'copy binary mismatch')
   report['fixtureProvider']=bench.create_fixture_provider(SimpleNamespace(fixture_repo=a.repo,fixture_venv=a.venv,revision=a.revision),providers)
   mcp=providers/'mcp';mcp.mkdir();shutil.copytree(a.venv,mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.venv and 'lib64' in names else [])
   for name in ('helper.py','authorization.py'):shutil.copyfile(a.repo/'src/auth/mcp'/name,mcp/name)
   port=bench.free_port();browser=bench.Browser(port);resource=browser.origin+'/mcp'
   env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
        'BOARD_DATA_DIR':str(root/'data'),'BOARD_STORAGE_DRIVER':'local','BOARD_MODE':'single',**db_env,
        'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,'BOARD_AUTH_PROVIDER_ROOT':str(providers),
        'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
        'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
        'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
   bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
   payload={'clientId':CLIENT,'displayName':'Fixture MCP client','redirectUris':[REDIRECT],'scopes':['board:read','message:write','task:read','task:work']}
   op=subprocess.run([binary,'mcp-client-provision'],cwd=root,env=env,input=json.dumps(payload).encode(),capture_output=True,timeout=60)
   observe('actual operator provision',op.returncode==0,exit=op.returncode)
   actor=json.loads(op.stdout)['actorId'];require(isinstance(actor,str) and actor,'operator actor missing')
   db=root/'data/board.sqlite3'
   if a.backend=='sqlite':require(db.is_file(),'actual SQLite DB missing')
   else:require(not db.exists(),'unexpected SQLite fallback')
   def fetch(sql,params=()):
    if a.backend=='sqlite':
     with sqlite3.connect(f'{db.as_uri()}?mode=ro',uri=True) as conn:return conn.execute(sql,params).fetchall()
    else:
     with psycopg.connect(db_env['BOARD_DB_URL'],channel_binding='require',autocommit=True) as conn:
      conn.execute('SET default_transaction_read_only = on')
      return conn.execute(sql.replace('?','%s'),params).fetchall()
   if a.backend=='postgres':
    observe('actual PG TLS session + pinned SCRAM fixture',fetch('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()')==[(True,)] and not db.exists(),database='postgres',channelBinding='required',fallback=False)
   observe('no seeded grant or bearer after provision',fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch("SELECT count(*) FROM credentials WHERE kind='board-access'")==[(0,)])
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    base,login_ms=browser.login(proof,60);ws=base.rsplit('/',1)[1];session=browser.json_call('/api/session');owner=fetch('SELECT user_id FROM users')[0][0]
    observe('actual signed fixture owner login',session.get('state')=='signedIn',elapsedMs=round(login_ms,2))
    meta=browser.json_call('/.well-known/oauth-authorization-server');rm=browser.json_call('/.well-known/oauth-protected-resource/mcp')
    observe('OAuth resource metadata',meta.get('issuer')==browser.origin and rm.get('resource')==resource and meta.get('code_challenge_methods_supported')==['S256'])
    grant_input={'workspaceId':ws,'actorId':actor,'scopes':['board:read','message:write','task:read','task:work'],'ttlMs':3600000}
    before={'actorExistsAndActive':fetch("SELECT CASE WHEN kind='agent' AND user_id IS NULL AND active THEN 1 ELSE 0 END FROM actors WHERE actor_id=?",(actor,))==[(1,)],'clientRegistered':fetch('SELECT count(*) FROM mcp_oauth_clients WHERE client_id=? AND actor_id=? AND active',(CLIENT,actor))==[(1,)],'ownerMembership':fetch('SELECT role,active FROM memberships WHERE workspace_id=? AND user_id=?',(ws,owner))==[('owner',1)],'workspaceExists':fetch('SELECT count(*) FROM workspaces WHERE workspace_id=?',(ws,))==[(1,)],'workspaceApiIdMatches':session['workspaces'][0]['id']==ws}
    sc,raw,_=browser.call('/api/grants/create','POST',grant_input)
    try:det=json.loads(raw);safe_error=det.get('error',det.get('code'))
    except Exception:safe_error=None
    if safe_error not in ['not_found','forbidden','invalid_request','unavailable','conflict','invalid_input']:safe_error=None
    observe('actual owner grant create',sc==201,status=sc,preconditions=before,domainError=safe_error,grantRowsAfter=fetch('SELECT count(*) FROM delegations')[0][0])
    grant=json.loads(raw)['grantId'];require(isinstance(grant,str) and grant,'grant missing')
    ch=browser.json_call(base+'/channels','POST',{'path':'integration'});observe('actual owner channel create',ch['channel']['path']=='integration')
    def request(method,target,body=None,headers=None):return bench.request(port,target,method,body,headers or {},30)
    def form(path,data,auth=False):
     headers={'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'}
     if auth:headers.update(browser.headers());headers['Origin']=browser.origin
     return request('POST',path,urlencode(data).encode(),headers)
    def issue(scopes,tag,replay=False):
     verifier=secrets.token_urlsafe(48);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
     q={'response_type':'code','client_id':CLIENT,'redirect_uri':REDIRECT,'scope':' '.join(scopes),'state':secrets.token_urlsafe(24),'resource':resource,'code_challenge':challenge,'code_challenge_method':'S256'}
     path='/oauth/authorize?'+urlencode(q)
     s,_,_=request('GET',path);observe(tag+' consent unauthenticated denial',s==401,status=s)
     s,raw,h=browser.call(path);pg=Page();pg.feed(raw.decode());hdr={k.lower():v for k,v in h}
     observe(tag+' actual consent GET',s==200 and bool(pg.inputs.get('review')) and '0' in pg.options and 'no-store' in hdr.get('cache-control',''),status=s)
     s,_,h=form('/oauth/authorize',{'review':pg.inputs['review'],'query':urlencode(q),'choice':'0','decision':'approve','csrf':browser.csrf},True)
     hdr={k.lower():v for k,v in h};loc=urlsplit(hdr.get('location',''));qback=parse_qs(loc.query)
     observe(tag+' actual consent POST',s==303 and loc.hostname=='127.0.0.1' and loc.path=='/callback' and qback.get('state')==[q['state']] and qback.get('iss')==[browser.origin] and 'code' in qback,status=s)
     code=qback['code'][0];f={'grant_type':'authorization_code','client_id':CLIENT,'redirect_uri':REDIRECT,'code':code,'code_verifier':verifier,'resource':resource}
     s,b,_=form('/oauth/token',dict(f,code_verifier=secrets.token_urlsafe(48)));observe(tag+' wrong PKCE rejected',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
     s,b,h=form('/oauth/token',f);v=json.loads(b);token=v.get('access_token');hdr={k.lower():v for k,v in h}
     observe(tag+' PKCE token issued',s==200 and bool(token) and 'no-store' in hdr.get('cache-control','') and 'set-cookie' not in hdr,status=s)
     observe(tag+' durable digest only',fetch("SELECT count(*) FROM credentials WHERE kind='board-access' AND digest_or_issuer_ref=?",(hashlib.sha256(b'board-mcp:access\0'+token.encode()).hexdigest(),))==[(1,)])
     if replay:
      s,b,_=form('/oauth/token',f);observe(tag+' code replay rejected',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
     return token
    def credential(token,name):
     file=root/name;file.write_text('plasma-access-v1\n'+browser.origin+'\n'+token+'\n');file.chmod(0o600);return file
    read_token=issue(['board:read'],'read only');write_token=issue(['board:read','message:write'],'message write');task_token=issue(['board:read','task:read','task:work'],'task work')
    read_file=credential(read_token,'reader.credential');write_file=credential(write_token,'writer.credential');task_file=credential(task_token,'task.credential')
    protected=root/'proofs';protected.mkdir(mode=0o700);proof_file=protected/'lease.json'
    private=[read_token,write_token,task_token]
    def cli(cf,*args,expect=0,error=None):
     argv=[str(binary),'client',*args,'--client-root',str(a.client_root),'--local-development','--server',browser.origin,'--credential-file',str(cf),'--json']
     minimal={'PATH':env['PATH'],'HOME':str(root),'LD_LIBRARY_PATH':env['LD_LIBRARY_PATH']}
     require(not any(t in ' '.join(argv) or t in str(minimal) for t in private),'raw credential in CLI argv or env')
     op=subprocess.run(argv,cwd=root,env=minimal,capture_output=True,timeout=60)
     require(not any(t.encode() in op.stdout or t.encode() in op.stderr for t in private),'raw credential/proof in CLI output')
     require(op.returncode==expect,'CLI exit mismatch '+args[0]+': '+str(op.returncode))
     try:out=json.loads(op.stdout)
     except Exception:raise Failure('CLI output not one JSON value')
     require(isinstance(out,dict) and (not op.stderr if expect==0 else isinstance(out.get('error'),dict)),'CLI output/diagnostic shape')
     if error is not None:require(out['error'].get('code')==error,'CLI error mismatch '+args[0])
     return out
    st=cli(read_file,'status');observe('native CLI actual authenticated status',st.get('workspace',{}).get('id')==ws and set(st.get('tools',[]))==READ_TOOLS)
    w=cli(read_file,'workspace','list');observe('native CLI workspace list exact single grant',w['workspaces']==[st['workspace']])
    cli(read_file,'workspace','use','never-visible',expect=66,error='not_found');observe('native CLI wrong workspace denied',True)
    cl=cli(read_file,'channel','list');observe('native CLI visible channel list',any(x['path']=='integration' for x in cl['channels']))
    cli(read_file,'post','--channel','integration','--text','no write','--id','denied',expect=77,error='forbidden');observe('native CLI read credential write denial',True)
    postargs=('post','--channel','integration','--text','CLI fixture root','--id','u4-cli-root')
    m=cli(write_file,*postargs);mid=m['message_id'];observe('native CLI keyed post',bool(mid) and not m['replayed'])
    observe('native CLI same key replay exactly one effect',cli(write_file,*postargs)=={'message_id':mid,'replayed':True})
    cli(write_file,'post','--channel','integration','--text','different','--id','u4-cli-root',expect=1,error='duplicate_id');observe('native CLI idempotency conflict explicit',True)
    replyargs=('reply','--root',mid,'--parent',mid,'--text','CLI fixture reply','--id','u4-cli-reply')
    r=cli(write_file,*replyargs);rid=r['message_id'];observe('native CLI reply and exact replay',bool(rid) and not r['replayed'] and cli(write_file,*replyargs)=={'message_id':rid,'replayed':True})
    th=cli(read_file,'thread','show',mid);observe('native CLI authorized thread read',th['root']['id']==mid and th['replies'][0]['id']==rid)
    listed=cli(read_file,'thread','list','--channel','integration');observe('native CLI thread list only root projection',any(x['id']==mid for x in listed['threads']) and all(x['root_id'] is None for x in listed['threads']))
    task=browser.json_call(base+'/tasks','POST',{'channel':'integration','text':'CLI fixture task'})['task'];tid=task['id']
    task0=cli(task_file,'task','show',tid)['task'];observe('native CLI task read safe projection',task0['id']==tid and task0['claim'] is None and 'token' not in task0)
    claimargs=('task','claim',tid,'--proof-file',str(proof_file),'--lease-seconds','900')
    claim_result=cli(task_file,*claimargs);task1=claim_result['task'];data=json.loads(proof_file.read_text());claimed=data['token'];private.append(claimed)
    observe('native CLI protected task proof never ordinary output',task1['state']=='claimed' and data['epoch']==task1['epoch'] and data['state']=='confirmed' and proof_file.stat().st_mode&0o777==0o600 and set(claim_result)=={'task'} and claimed.encode() not in json.dumps(claim_result).encode())
    renew=('task','renew',tid,'--proof-file',str(proof_file),'--lease-seconds','900');task2=cli(task_file,*renew)['task'];observe('native CLI exact proof renewal',task2['epoch']==task1['epoch'] and task2['claim']['until_ms']>=task1['claim']['until_ms'])
    cli(read_file,*renew,expect=77,error='forbidden');observe('wrong credential cannot reuse protected proof',True)
    task3=cli(task_file,'task','release',tid,'--proof-file',str(proof_file))['task'];observe('native CLI release removes proof only after commit',task3['state']=='ready' and not proof_file.exists())
    task4=cli(task_file,*claimargs)['task'];private.append(json.loads(proof_file.read_text())['token']);observe('native CLI new claim epoch increments',task4['epoch']>task1['epoch'])
    task5=cli(task_file,'task','complete',tid,'--proof-file',str(proof_file),'--result','verified') ['task'];observe('native CLI exact proof complete and cleanup',task5['state']=='completed' and task5['result']=='verified' and not proof_file.exists())
    before=fetch("SELECT count(*) FROM messages");events=fetch("SELECT count(*) FROM events WHERE kind='message.created'")
   observe('first native listener clean shutdown',proc.returncode==0)
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    th2=cli(read_file,'thread','show',mid);observe('native CLI persisted thread after server restart',th2==th)
    observe('native CLI exact key replay after restart',cli(write_file,*postargs)=={'message_id':mid,'replayed':True} and fetch('SELECT count(*) FROM messages')==before and fetch("SELECT count(*) FROM events WHERE kind='message.created'")==events)
    task6=cli(task_file,'task','show',tid)['task'];observe('native CLI task terminal state after restart',task6==task5)
    s,b,_=form('/oauth/revoke',{'client_id':CLIENT,'token':write_token,'token_type_hint':'access_token'});observe('native OAuth credential revoke',s==200,status=s)
    cli(write_file,'status',expect=77,error='unauthorized');observe('native CLI revoked credential fails closed',True)
    observe('independent database no additional mutation after revoke',fetch('SELECT count(*) FROM messages')==before)
   observe('second native listener clean shutdown',proc.returncode==0)
   if a.backend=='postgres':observe('no SQLite fallback at shutdown',not db.exists())
  report['status']='pass';save();print('Actual native CLI TCP diagnostic PASS',len(report['observations']),'checks')
 except Failure as e:
  report['status']='fail';report['failure']=str(e);save();print('Actual native CLI diagnostic FAIL',str(e));return 1
 except Exception as e:
  report['status']='fail';report['failureType']=type(e).__name__;save();print('Actual native CLI diagnostic FAIL',type(e).__name__);return 1
 return 0
if __name__=='__main__':raise SystemExit(main())
