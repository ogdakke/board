#!/usr/bin/env python3
"""Actual native `plasma client` over real TCP, signed disposable owner OAuth, both databases, restart. No production data. Diagnostic, not formal proof."""
import argparse,contextlib,base64,hashlib,json,os,pathlib,secrets,shutil,sqlite3,subprocess,sys,tempfile,time
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs,urlencode,urlsplit
P=pathlib.Path
META={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
READ_TOOLS={'board_guide','board_workspace_get','board_channels_list','board_channel_messages','board_search','board_thread_get','board_attachment_get','board_attachment_download_url','board_typing_list','board_schemas_list','board_schema_get','board_identity_get'}
import socket
VERSION='2026-07-28'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class Page(HTMLParser):
 def __init__(self):super().__init__();self.inputs={};self.options=[];self.mask=0
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='input' and 'name' in a:self.inputs[a['name']]=a.get('value','')
  if tag=='option':self.options.append(a.get('value'))
  if tag=='input' and 'data-bit' in a and 'checked' in a:self.mask|=int(a['data-bit'])

class Failure(Exception):pass

def safe_domain(value):
 return value if isinstance(value,str) and value in {"forbidden","duplicate_id","not_found","invalid_request","unavailable","conflict","unsupported_feature"} else "unexpected_redacted"

def require(ok,label):
 if not ok:raise Failure(label)

def main():
 with socket.socket() as listener:
  listener.bind(('127.0.0.1',0))
  REDIRECT=f'http://127.0.0.1:{listener.getsockname()[1]}/callback'
 p=argparse.ArgumentParser();p.add_argument('--revision',required=True);p.add_argument('--sha256',required=True);p.add_argument('--build-kind',choices=['dev','optimized'],required=True);p.add_argument('--backend',choices=['sqlite','postgres'],default='sqlite');p.add_argument('--pg-native',type=P);p.add_argument('--weed',type=P,help='SeaweedFS binary: store files on S3 instead of local disk');p.add_argument('--sdk-root',type=P);p.add_argument('--repo',type=P,required=True);p.add_argument('--binary',type=P,required=True);p.add_argument('--venv',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--scratch',type=P,required=True);a=p.parse_args()
 a.sdk_root=a.sdk_root.resolve() if a.sdk_root else None;a.repo=a.repo.resolve();a.binary=a.binary.resolve();a.venv=a.venv.resolve();a.out=a.out.resolve();a.scratch=a.scratch.resolve()
 os.umask(0o077)
 require(subprocess.check_output(['git','-C',a.repo,'rev-parse','HEAD'],text=True).strip()==a.revision,'source revision mismatch')
 require(not subprocess.check_output(['git','-C',a.repo,'status','--porcelain'],text=True).strip(),'source tree not pristine')
 require(sha(a.binary)==a.sha256,'binary mismatch')
 sys.path.insert(0,str(a.repo/'tests/perf'));import bench
 report={'productSha':a.revision,'binarySha256':a.sha256,'evidenceClass':'local-candidate-diagnostic-not-shared-ci-gate','buildKind':a.build_kind,'harnessSha256':sha(P(__file__).resolve()),'service':'actual joined root serve TCP listener','database':a.backend,'storage':'s3' if a.weed else 'local','googleFixture':'established signed A2 fixture; only upstream transport synthetic','captureVersion':'u4-native-network-cli-v1','sourceFiles':{f:sha(a.repo/f) for f in ['tests/coordinator/providers.py','tests/perf/bench.py','tests/a2/helper_fixture.py','src/auth/mcp/helper.py','src/auth/mcp/authorization.py','src/auth/google/helper.py','src/runtime/server.blood']},'observations':[],'status':'inconclusive'}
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
  storage=contextlib.nullcontext({'BOARD_STORAGE_DRIVER':'local'})
  if a.weed:
   sys.path.insert(0,str(a.repo/'tests/coordinator'));import providers as fixtures
   storage=fixtures.storage(a.weed.resolve(),True)
  with database as db_env, storage as blob_env, tempfile.TemporaryDirectory(dir=a.scratch,prefix='u4-full-root-') as tmp:
   root=P(tmp);providers=root/'providers';providers.mkdir();binary=root/'plasma';shutil.copyfile(a.binary,binary);binary.chmod(0o700);require(sha(binary)==a.sha256,'copy binary mismatch')
   report['fixtureProvider']=bench.create_fixture_provider(SimpleNamespace(fixture_repo=a.repo,fixture_venv=a.venv,revision=a.revision),providers)
   mcp=providers/'mcp';mcp.mkdir();shutil.copytree(a.venv,mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if P(path)==a.venv and 'lib64' in names else [])
   for name in ('helper.py','authorization.py'):shutil.copyfile(a.repo/'src/auth/mcp'/name,mcp/name)
   if a.weed:
    s3=providers/'s3';s3.mkdir();shutil.copytree(mcp/'venv',s3/'venv');shutil.copyfile(a.repo/'src/storage/s3/helper.py',s3/'helper.py')
   port=bench.free_port();browser=bench.Browser(port);resource=browser.origin+'/mcp'
   env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
        'BOARD_DATA_DIR':str(root/'data'),'BOARD_MODE':'single',**db_env,**blob_env,
        'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,'BOARD_AUTH_PROVIDER_ROOT':str(providers),
        'BOARD_UPLOAD_MAX_BYTES':'26214400', # explicit lower operator limit
        'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
        'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
        'BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
   bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
   scopes=['board:read','message:write','task:read','task:work','task:manage','actor:read','interaction:write','inbox:read','inbox:write','events:read','attachment:write']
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
   observe('no seeded grant or bearer before DCR',fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch("SELECT count(*) FROM credentials WHERE kind='board-access'")==[(0,)])
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    base,login_ms=browser.login(proof,60);ws=base.rsplit('/',1)[1];session=browser.json_call('/api/session');owner=fetch('SELECT user_id FROM users')[0][0]
    observe('actual signed fixture owner login',session.get('state')=='signedIn',elapsedMs=round(login_ms,2))
    meta=browser.json_call('/.well-known/oauth-authorization-server');rm=browser.json_call('/.well-known/oauth-protected-resource/mcp')
    observe('OAuth resource metadata',meta.get('issuer')==browser.origin and rm.get('resource')==resource and meta.get('code_challenge_methods_supported')==['S256'])
    ch=browser.json_call(base+'/channels','POST',{'path':'integration'});observe('actual owner channel create',ch['channel']['path']=='integration')
    CLIENT=bench.dcr_register(browser,'Fixture MCP client',REDIRECT,scopes)
    PLANNER=bench.dcr_register(browser,'Fixture planner',REDIRECT,scopes)
    observe('actual registration creates no client or grant yet',fetch('SELECT count(*) FROM mcp_oauth_clients')==[(0,)] and fetch('SELECT count(*) FROM delegations')==[(0,)])
    bench.dcr_enroll(browser,CLIENT,REDIRECT,scopes)
    actor,grant=bench.dcr_actor_grant(browser,ws,CLIENT)
    bench.dcr_enroll(browser,PLANNER,REDIRECT,scopes)
    planner,planner_grant=bench.dcr_actor_grant(browser,ws,PLANNER)
    grant_input={'scopes':scopes}
    def request(method,target,body=None,headers=None):return bench.request(port,target,method,body,headers or {},30)
    def form(path,data,auth=False):
     headers={'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'}
     if auth:headers.update(browser.headers());headers['Origin']=browser.origin
     return request('POST',path,urlencode(data).encode(),headers)
    # Tickets sealed here with the server's own key, so expiry, swapped
    # credentials and a key mix-up can be tested without a clock override.
    def seal(ticket,master,derived=True):
     from cryptography.hazmat.primitives.ciphers.aead import AESGCM
     key=hashlib.sha256(b'plasma file transfer v1\n'+master.encode()).digest() if derived else base64.urlsafe_b64decode(master+'=')
     nonce=os.urandom(12);return base64.urlsafe_b64encode(b'\x01'+nonce+AESGCM(key).encrypt(nonce,json.dumps(ticket).encode(),b'board/events/cursor/v1\0')).decode().rstrip('=')
    def transfers():
     body=os.urandom(3*1024*1024+1);master=env['BOARD_AUTH_CURSOR_KEY'];now=int(time.time()*1000)
     def credential(token):return fetch('SELECT credential_id FROM credentials WHERE digest_or_issuer_ref=?',(hashlib.sha256(b'board-mcp:access\0'+token.encode()).hexdigest(),))[0][0]
     agent=credential(json.loads(oauth_file.read_text())['token'])
     def ticket(**over):return {'upload':True,'credential':agent,'workspace':ws,'id':secrets.token_urlsafe(32),'channel':'integration','name':'direct.bin','media':'application/octet-stream','size':len(body),'sha256':hashlib.sha256(body).hexdigest(),'expires_ms':now+600000,**over}
     def put(t,data=body,derived=True,**extra):return request('PUT','/mcp/files',data,{'X-Board-Transfer':t if isinstance(t,str) else seal(t,master,derived),**extra})
     def get(t,**extra):return request('GET','/mcp/files',None,{'X-Board-Transfer':seal(t,master),**extra})
     wrong=[]
     def refused(label,result,want,code=None):
      got=json.loads(result[1])['error']['code'] if result[0]!=200 else 'accepted'
      if result[0]!=want or (code and got!=code):wrong.append(f'{label}: {result[0]} {got}')
     rows=lambda:fetch('SELECT count(*) FROM attachments');start=rows();good=ticket()
     refused('no ticket',request('PUT','/mcp/files',b'x',{}),401);refused('garbage ticket',put('A'*200,b'x'),401)
     sealed=seal(good,master);refused('tampered ticket',put(sealed[:-4]+('AAAA' if sealed[-4:]!='AAAA' else 'BBBB'),b'x'),401)
     refused('ticket sealed with the cursor key',put(good,b'x',derived=False),401)
     refused('expired ticket',put(ticket(expires_ms=now-1)),401,'transfer_expired');refused('another length',put(good,b'x'),400,'size_mismatch')
     refused('other bytes of the same length',put(good,body[:-1]+bytes([body[-1]^1])),400);refused('unknown workspace',put(ticket(workspace=secrets.token_urlsafe(32))),404)
     refused('unknown credential',put(ticket(credential=secrets.token_urlsafe(32))),401);refused('credential without the upload scope',put(ticket(credential=credential(read_token))),401)
     refused('hidden channel',put(ticket(channel='no-such-channel')),404);refused('unsafe name',put(ticket(name='../x')),400);refused('size above the server limit',put(ticket(size=26214401),b'x'),400)
     refused('mixed bearer',put(good,Authorization='Bearer '+read_token),403);refused('foreign origin',put(good,Origin='https://evil.example'),403);refused('upload ticket used to read',get(good),401)
     observe('invalid transfers refused',not wrong,unexpected=list(wrong));observe('refused transfers store nothing',rows()==start)
     s,b,_=put(good);made=json.loads(b);observe('raw transfer upload',s==200 and made=={'id':good['id'],'name':'direct.bin','type':'application/octet-stream','size':len(body)},status=s)
     s,b,_=put(good);observe('repeated transfer answers the same single file',s==200 and json.loads(b)==made and fetch('SELECT count(*) FROM attachments WHERE attachment_id=?',(good['id'],))==[(1,)],status=s)
     down=dict(good,upload=False);s,b,h=get(down);observe('raw transfer download',s==200 and b==body and any(k.lower()=='content-disposition' and v.startswith('attachment') for k,v in h),status=s)
     s,b,_=get(down,Range='bytes=1048570-1048600');observe('resumable range across the old limit',s==206 and b==body[1048570:1048601],status=s)
     refused('download ticket used to write',put(down,b'x'),401);refused('staged file of another agent',get(dict(down,credential=credential(read_token))),404);observe('valid file, wrong ticket refused',not wrong,unexpected=list(wrong))
     fresh=ticket();return lambda:(get(down)[0],put(fresh)[0],rows())
    def issue(scopes,tag,replay=False,client=CLIENT):
     verifier=secrets.token_urlsafe(48);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
     q={'response_type':'code','client_id':client,'redirect_uri':REDIRECT,'scope':' '.join(scopes),'state':secrets.token_urlsafe(24),'resource':resource,'code_challenge':challenge,'code_challenge_method':'S256'}
     path='/oauth/authorize?'+urlencode(q)
     s,_,_=request('GET',path);observe(tag+' consent unauthenticated denial',s==401,status=s)
     s,raw,h=browser.call(path);pg=Page();pg.feed(raw.decode());hdr={k.lower():v for k,v in h}
     observe(tag+' actual consent GET',s==200 and bool(pg.inputs.get('review')) and '0' in pg.options and 'no-store' in hdr.get('cache-control',''),status=s)
     s,_,h=form('/oauth/authorize',{'review':pg.inputs['review'],'query':urlencode(q),'choice':'0','decision':'approve','csrf':browser.csrf},True)
     hdr={k.lower():v for k,v in h};loc=urlsplit(hdr.get('location',''));qback=parse_qs(loc.query)
     observe(tag+' actual consent POST',s==303 and loc.hostname=='127.0.0.1' and loc.path=='/callback' and qback.get('state')==[q['state']] and qback.get('iss')==[browser.origin] and 'code' in qback,status=s)
     code=qback['code'][0];f={'grant_type':'authorization_code','client_id':client,'redirect_uri':REDIRECT,'code':code,'code_verifier':verifier,'resource':resource}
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
     argv=[str(binary),'client',*args,'--local-development','--server',browser.origin,'--credential-file',str(cf),'--json']
     minimal={'PATH':env['PATH'],'HOME':str(root),'LD_LIBRARY_PATH':env['LD_LIBRARY_PATH']}
     require(not any(t in ' '.join(argv) or t in str(minimal) for t in private),'raw credential in CLI argv or env')
     op=subprocess.run(argv,cwd=root,env=minimal,capture_output=True,timeout=60)
     require(not any(t.encode() in op.stdout or t.encode() in op.stderr for t in private),'raw credential/proof in CLI output')
     if op.returncode!=expect:
      try:code=json.loads(op.stdout)['error']['code']
      except Exception:code='unreadable'
      raise Failure('CLI exit mismatch '+' '.join(args[:2])+': '+str(op.returncode)+' '+str(code)[:40])
     try:out=json.loads(op.stdout)
     except Exception:raise Failure('CLI output not one JSON value')
     require(isinstance(out,dict) and (not op.stderr if expect==0 else isinstance(out.get('error'),dict)),'CLI output/diagnostic shape')
     if error is not None:require(out['error'].get('code')==error,'CLI error mismatch '+args[0])
     return out
    # Use the launcher and the actual local callback listener. Only the user's
    # browser clicks and the upstream Google transport are fixtures.
    import selectors
    oauth_file=protected/'oauth.json'
    login_args=[str(binary),'client','login','--local-development','--server',browser.origin,'--credential-file',str(oauth_file),'--scope','board:read message:write task:read task:work task:manage actor:read interaction:write inbox:read inbox:write events:read attachment:write']
    with subprocess.Popen(login_args,cwd=root,env={'PATH':env['PATH'],'HOME':str(root),'LD_LIBRARY_PATH':env['LD_LIBRARY_PATH']},stdout=subprocess.PIPE,stderr=subprocess.PIPE) as login:
     try:
      with selectors.DefaultSelector() as selector:
       selector.register(login.stderr,selectors.EVENT_READ)
       require(selector.select(15),'login did not request consent')
      require(b'authorization URL' in login.stderr.readline(),'missing login prompt')
      link=urlsplit(login.stderr.readline().strip().decode())
      require(link.path=='/oauth/authorize' and link.netloc==urlsplit(browser.origin).netloc,'unexpected authorization URL')
      params=parse_qs(link.query);dynamic_id=params['client_id'][0];callback=urlsplit(params['redirect_uri'][0])
      require('client_secret' not in params and dynamic_id!=CLIENT and callback.hostname=='127.0.0.1','invalid public client')
      s,raw,h=browser.call(link.path+'?'+link.query);pg=Page();pg.feed(raw.decode())
      require(s==200 and 'review' in pg.inputs,'login consent form unavailable')
      observe('no client row before public client consent',fetch('SELECT COUNT(*) FROM mcp_oauth_clients WHERE client_id=?',(dynamic_id,))==[(0,)])
      s,_,h=form('/oauth/authorize',{'review':pg.inputs['review'],'query':link.query,'choice':'0','decision':'approve','csrf':browser.csrf,'confirm':'yes','channels':f'x:{pg.mask}'},True)
      loc=urlsplit(dict((k.lower(),v) for k,v in h).get('location',''))
      require(s==303 and loc.netloc==callback.netloc,f'invalid approval redirect ({s})')
      stat,_,_=bench.request(loc.port,loc.path+'?'+loc.query,'GET',None,{},10)
      out,err=login.communicate(timeout=20)
      observe('native PKCE login with exact loopback callback',stat==200 and login.returncode==0 and json.loads(out)['loggedIn'] and not err)
     finally:
      if login.poll() is None:login.kill()
    actor=fetch('SELECT actor_id FROM mcp_oauth_clients WHERE client_id=?',(dynamic_id,))[0][0]
    # Any standard MCP app: only the server URL, no client ID, no secret.
    if a.sdk_root:
     sdk_env={'PATH':env['PATH'],'HOME':str(root)}
     with subprocess.Popen([shutil.which('node') or 'node',str(a.repo/'tests/coordinator/sdk_login.mjs'),str(a.sdk_root),resource,'board:read message:write'],cwd=root,env=sdk_env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as sdk:
      try:
       with selectors.DefaultSelector() as selector:
        selector.register(sdk.stdout,selectors.EVENT_READ);require(selector.select(20),'SDK did not request consent')
       link=urlsplit(sdk.stdout.readline().strip().decode())
       if not link.query:raise Failure('SDK authorization failed: '+sdk.stderr.read(400).decode('utf-8','replace'))
       # A desktop app may listen on another port at its next login (RFC 8252).
       s,raw,_=browser.call(link.path+'?'+link.query);pg=Page();pg.feed(raw.decode());require(s==200 and 'review' in pg.inputs,'SDK consent form unavailable')
       observe('consent warns about a self-registered app',b'unverified app' in raw and b'http://localhost:53682' in raw)
       s,_,h=form('/oauth/authorize',{'review':pg.inputs['review'],'query':link.query,'choice':'0','decision':'approve','csrf':browser.csrf,'confirm':'yes','channels':f'x:{pg.mask}'},True)
       loc=dict((k.lower(),v) for k,v in h).get('location','');require(s==303 and loc.startswith('http://localhost:53682/callback?'),f'invalid SDK approval redirect ({s})')
       out,err=sdk.communicate((loc+'\n').encode(),timeout=45)
       if sdk.returncode:raise Failure(err.decode('utf-8','replace')[:400])
       observe('official SDK connects from URL only and refreshes',set(json.loads(out)['tools'])==READ_TOOLS|{'board_post','board_reply','board_message_edit','board_message_delete','board_typing'})
      finally:
       if sdk.poll() is None:sdk.kill()
    auth=json.loads(oauth_file.read_text());private.extend([auth['token'],auth['refresh'],auth['family']])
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
    observe('delegated message search',[x['id'] for x in cli(read_file,'search','--query','fixture','--channel','integration')['messages']]==[rid])
    observe('wait after root',cli(read_file,'wait',mid,'--after',mid,'--timeout','3')['reply']['id']==rid)
    task=browser.json_call(base+'/tasks','POST',{'channel':'integration','text':'CLI fixture task'})['task'];tid=task['id']
    task0=cli(task_file,'task','show',tid)['task'];observe('native CLI task read safe projection',task0['id']==tid and task0['claim'] is None and 'token' not in task0)
    claimargs=('task','claim',tid,'--proof-file',str(proof_file),'--lease-seconds','900')
    observe('ready listing',tid in [x['id'] for x in cli(oauth_file,'task','list','--state','ready')['tasks']])
    claim_result=cli(oauth_file,'task','claim-ready','--channel','integration','--proof-file',str(proof_file));task1=claim_result['task'];data=json.loads(proof_file.read_text());claimed=data['token'];private.append(claimed)
    observe('native CLI protected task proof never ordinary output',task1['state']=='claimed' and data['epoch']==task1['epoch'] and data['state']=='confirmed' and proof_file.stat().st_mode&0o777==0o600 and set(claim_result)=={'task'} and claimed.encode() not in json.dumps(claim_result).encode())
    observe('empty queue',cli(oauth_file,'task','claim-ready','--proof-file',str(protected/'empty'))=={'task':None} and not (protected/'empty').exists())
    observe('refresh rotates without losing claim',cli(oauth_file,'refresh')['refreshed'] and json.loads(oauth_file.read_text())['token']!=auth['token'])
    renew=('task','renew',tid,'--proof-file',str(proof_file),'--lease-seconds','900');task2=cli(oauth_file,*renew)['task'];observe('native CLI exact proof renewal',task2['epoch']==task1['epoch'] and task2['claim']['until_ms']>=task1['claim']['until_ms'])
    cli(read_file,*renew,expect=77,error='forbidden');observe('wrong credential cannot reuse protected proof',True)
    task3=cli(oauth_file,'task','release',tid,'--proof-file',str(proof_file))['task'];observe('native CLI release removes proof only after commit',task3['state']=='ready' and not proof_file.exists())
    directory=cli(oauth_file,'actor','list','--channel','integration')
    observe('channel actor directory',actor in [x['id'] for x in directory['actors']])
    checkpoint=cli(oauth_file,'events','--start','checkpoint')['cursor']
    observe('tail timeout without events',cli(oauth_file,'tail','--cursor',checkpoint,'--timeout','1')['timedOut'])
    create=('task','create','--channel','integration','--id','step-two','--text','follow up','--needs',json.dumps([tid]))
    child=cli(oauth_file,*create)['task']
    observe('create dependent task with replay',child['state']=='waiting' and cli(oauth_file,*create)['replayed'])
    observe('assign own task to another actor',cli(oauth_file,'task','assign',child['id'],'--assigned',planner)['task']['assigned']==planner)
    batch=cli(oauth_file,'tail','--cursor',checkpoint,'--timeout','2')
    observe('resume after checkpoint',not batch['timedOut'] and 'task.assigned' in [x['kind'] for x in batch['events']])
    plan_token=issue(grant_input['scopes'],'planner',client=PLANNER);private.append(plan_token);plan_file=credential(plan_token,'planner.credential')
    item=next((i for i in cli(plan_file,'inbox','list')['items'] if i['root']==child['id']),None)
    observe('assignment reaches the recipient inbox',item is not None and item['unread_task']=='assigned')
    observe('mark assigned notification read',cli(plan_file,'inbox','read',item['id'],'--version',str(item['version']))['item']['unread_task'] is None)
    # The rest of the inbox, from a person's own posts in a followed channel.
    person=lambda text:browser.json_call(base+'/messages','POST',{'channel':'integration','text':text})['message']['id']
    boxed=lambda *o:[i['root'] for i in cli(plan_file,'inbox','list',*o)['items']]
    unseen=person('before following');observe('follow a channel once',[cli(plan_file,'follow','--channel','integration')['changed'] for _ in range(2)]==[True,False] and unseen not in boxed())
    news=person('after following');observe('followed channel reaches the inbox',news in boxed('--state','unread') and 'integration' in [f['channel'] for f in cli(plan_file,'follows')['follows'] if f['kind']=='channel'])
    observe('mark read and unread',cli(plan_file,'inbox','mark',news,'--state','read')['item']['unread_count']==0 and cli(plan_file,'inbox','mark',news,'--state','unread')['item']['unread_count']==1)
    later=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(time.time()+3600));cli(plan_file,'inbox','snooze',news,'--until',later);hidden=news not in boxed() and news in boxed('--state','snoozed')
    observe('snooze and return',hidden and cli(plan_file,'inbox','unsnooze',news)['item']['snoozed_until_ms'] is None and news in boxed())
    observe('remove and add back',cli(plan_file,'inbox','remove',news)['changed'] and news not in boxed() and cli(plan_file,'inbox','add',news)['item']['root']==news)
    roots=lambda page:[i['root'] for i in page['items']]
    page=cli(plan_file,'inbox')
    observe('native CLI inbox page shape',list(page)==['items','cursor','older','unread'] and isinstance(page['cursor'],str) and page['older'] is None and page['unread']>=1)
    def tagged(text,labels):
     root=person(text);cli(plan_file,'label',root,'--set',json.dumps(labels));return root
    bug_only=tagged('bug only',{'kind':'bug'})
    bug_ui=tagged('bug ui',{'kind':'bug','area':'ui'})
    ui_only=tagged('ui only',{'area':'ui'})
    matched=cli(plan_file,'inbox','--label','kind=bug','--label','area=ui')
    observe('native CLI inbox repeated labels AND',roots(matched)==[bug_ui])
    cli(plan_file,'inbox','mark',bug_only,'--state','read')
    snooze_until=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(time.time()+3600))
    cli(plan_file,'inbox','snooze',ui_only,'--until',snooze_until)
    unread_page=cli(plan_file,'inbox','--unread');read_page=cli(plan_file,'inbox','--read');snoozed_page=cli(plan_file,'inbox','--snoozed')
    observe('native CLI inbox independent flags',bug_ui in roots(unread_page) and bug_only in roots(read_page) and ui_only in roots(snoozed_page) and ui_only not in roots(unread_page) and bug_only not in roots(unread_page))
    first=cli(plan_file,'inbox','--limit','1');second=cli(plan_file,'inbox','--limit','1','--before',first['older'])
    observe('native CLI inbox older page',len(first['items'])==1 and first['older'] is not None and len(second['items'])==1 and roots(second)!=roots(first))
    legacy=cli(plan_file,'inbox','list','--limit','1');legacy2=cli(plan_file,'inbox','list','--limit','1','--cursor',legacy['nextCursor'])
    observe('native CLI legacy inbox list cursor pages',legacy['nextCursor'] is not None and len(legacy2['items'])==1 and roots(legacy2)!=roots(legacy))
    observe('unfollow stops news',cli(plan_file,'unfollow','--channel','integration')['changed'] and person('after leaving') not in boxed())
    observe('label by value and filter',cli(plan_file,'label',news,'--set','{"status":"new"}','--if','{"status":null}')['changed'] and [m['id'] for m in cli(read_file,'channel','messages','--channel','integration','--label','status=new|old')['messages']]==[news] and browser.json_call(base+'/messages/'+news,'GET')['message']['labels']=={'status':'new'})
    cli(plan_file,'label',news,'--set','{"status":"x"}','--if','{"status":"old"}',expect=1,error='label_conflict');cli(plan_file,'label',news,'--set','{"board.task":"x"}',expect=64,error='reserved_label')
    planfile=protected/'plan.json';planfile.write_text(json.dumps([{'text':'ship','needs':[{'key':'b'}],'labels':{'plan':'one'}},{'key':'b','text':'build','labels':{'plan':'one'}}]));many=('task','create-many','--channel','integration','--file-tasks',str(planfile),'--id','u4-plan')
    made=cli(plan_file,*many);ids=[t['id'] for t in made['tasks']];observe('batch tasks in order with replay',[t['state'] for t in made['tasks']]==['waiting','ready'] and cli(plan_file,*many)=={'tasks':made['tasks'],'replayed':True} and cli(plan_file,'task','show',ids[0])['task']['needs']==[ids[1]])
    plan_proof=protected/'plan-proof';got=cli(plan_file,'task','claim-ready','--label','plan=one','--proof-file',str(plan_proof));private.append(json.loads(plan_proof.read_text())['token']);cli(plan_file,'task','complete',ids[1],'--proof-file',str(plan_proof))
    observe('claim by label, finishing readies the next',got['task']['id']==ids[1] and cli(plan_file,'task','show',ids[0])['task']['state']=='ready')
    observe('guide served whole',cli(read_file,'guide')['guide']==(a.repo/'skills/plasma/SKILL.md').read_text())
    note=cli(oauth_file,'post','--channel','integration','--text','drfat','--id','u4-note')['message_id']
    observe('edit own message',cli(oauth_file,'edit',note,'--revision','1','--text','draft')['revision']==2 and cli(read_file,'thread','show',note)['root']['text']=='draft')
    cli(oauth_file,'edit',note,'--revision','1','--text','stale',expect=1,error='revision_conflict');cli(oauth_file,'edit',mid,'--revision','1','--text','not mine',expect=77,error='forbidden')
    observe('react idempotently',cli(oauth_file,'react',mid,'--emoji','eyes')['changed'] and not cli(oauth_file,'react',mid,'--emoji','eyes')['changed'] and cli(read_file,'thread','show',mid)['root']['reactions']==[{'emoji':'eyes','actor_id':actor}])
    observe('unreact',cli(oauth_file,'unreact',mid,'--emoji','eyes')['changed'])
    observe('delete own message',cli(oauth_file,'delete',note,'--revision','2')['changed'] and cli(read_file,'thread','show',note)['root']['deleted'])
    spare=cli(oauth_file,'task','create','--channel','integration','--id','spare','--text','spare')['task']['id']
    observe('cancel own task',cli(oauth_file,'task','cancel',spare,'--reason','not needed')['task']['state']=='canceled');cli(oauth_file,'task','reopen',spare,expect=1,error='task_finished')
    reuse=transfers()
    evidence=root/'evidence.bin';evidence.write_bytes(os.urandom(5*1024*1024+7));raw=evidence.read_bytes()
    up=cli(oauth_file,'file','upload',str(evidence),'--channel','integration','--type','application/pdf')['attachment'];att=up['id']
    observe('upload own evidence',(up['name'],up['type'],up['size'])==('evidence.bin','application/pdf',len(raw)) and fetch('SELECT status FROM attachments WHERE attachment_id=?',(att,))==[('staged',)])
    cli(read_file,'file','upload',str(evidence),'--channel','integration',expect=77,error='forbidden');cli(oauth_file,'file','upload',str(evidence),'--channel','no-such-channel',expect=66,error='not_found')
    big=root/'big.bin';big.write_bytes(bytes(26214401));before=fetch('SELECT count(*) FROM attachments');cli(oauth_file,'file','upload',str(big),'--channel','integration',expect=64,error='too_large');observe('oversize file leaves no record',fetch('SELECT count(*) FROM attachments')==before)
    edge=root/'edge.bin';edge.write_bytes(os.urandom(26214400));full=cli(oauth_file,'file','upload',str(edge),'--channel','integration')['attachment'];cli(oauth_file,'file','get',full['id'],'--output',str(root/'edge.out'));observe('file at the exact configured 25 MiB limit round trip',(root/'edge.out').read_bytes()==edge.read_bytes())
    cli(write_file,'post','--channel','integration','--text','not my file','--id','u4-steal','--attach',json.dumps([att]),expect=66,error='not_found');cli(write_file,'file','get',att,'--output',str(root/'staged.bin'),expect=66,error='not_found')
    proofargs=('reply','--root',mid,'--parent',mid,'--text','evidence attached','--id','u4-evidence','--attach',json.dumps([att]));linked=cli(oauth_file,*proofargs)
    observe('link evidence and replay',not linked['replayed'] and cli(oauth_file,*proofargs)=={'message_id':linked['message_id'],'replayed':True})
    cli(oauth_file,'post','--channel','integration','--text','again','--id','u4-reuse','--attach',json.dumps([att]),expect=66,error='not_found')
    observe('failed links post nothing',fetch("SELECT count(*) FROM messages WHERE text IN ('not my file','again')")==[(0,)])
    observe('evidence listed on the reply',[m['attachments'] for m in cli(read_file,'thread','show',mid)['replies'] if m['id']==linked['message_id']]==[[up]])
    saved=root/'saved.bin';got=cli(read_file,'file','get',att,'--output',str(saved));observe('download verified whole',saved.read_bytes()==raw and got['sha256']==hashlib.sha256(raw).hexdigest() and saved.stat().st_mode&0o777==0o600)
    cli(read_file,'file','get',att,'--output',str(saved),expect=64,error='output_exists')
    cli(oauth_file,'delete',linked['message_id'],'--revision','1');gone=root/'gone.bin';cli(read_file,'file','get',att,'--output',str(gone),expect=66,error='not_found');observe('deleted evidence unreadable',not gone.exists())
    observe('unassign own task' ,cli(oauth_file,'task','unassign',child['id'])['task']['assigned'] is None)
    observe('remove dependency',cli(oauth_file,'task','needs',child['id'],'--needs','[]')['task']['state']=='ready')
    # MCP/CLI inbox alignment: default 50, max 500, root labels ANDed inside
    # the 500-item look window, and older keeps paging when a narrowed page is
    # empty (Board routes.ts:810-835; cli/main.ts:2548-2568; cli-inbox.test.ts:187,195,259).
    observe('follow inbox window channel',cli(plan_file,'follow','--channel','integration')['changed'])
    window_bug=browser.json_call(base+'/messages','POST',{'channel':'integration','text':'the one','labels':{'window':'needle'}})['message']['id']
    time.sleep(.02)
    for n in range(501):browser.json_call(base+'/messages','POST',{'channel':'integration','text':f'one of many, {n}'})
    narrowed=cli(plan_file,'inbox','--label','window=needle')
    observe('native CLI narrowed empty page keeps older',narrowed['items']==[] and narrowed['older'] is not None)
    found=cli(plan_file,'inbox','--label','window=needle','--before',narrowed['older'])
    observe('native CLI page before finds labeled oldest outside window',roots(found)==[window_bug] and found['older'] is None)
    default=cli(plan_file,'inbox');largest=cli(plan_file,'inbox','--limit','500')
    observe('native CLI inbox default 50 and max 500 window',len(default['items'])==50 and default['older'] is not None and len(largest['items'])==500 and largest['older'] is not None)
    bad=cli(plan_file,'inbox','--limit','501',expect=64,error='usage')
    observe('native CLI inbox limit above 500 refused',bad['error']['code']=='usage')
    stored=fetch('SELECT count(*) FROM attachments')
    observe('logout revokes and clears file',cli(oauth_file,'logout')['loggedOut'] and not oauth_file.exists())
    observe('revoked agent: unexpired download and upload tickets die, nothing stored',reuse()==(401,401,stored))
    task4=cli(task_file,*claimargs)['task'];private.append(json.loads(proof_file.read_text())['token']);observe('native CLI new claim epoch increments',task4['epoch']>task1['epoch'])
    task5=cli(task_file,'task','complete',tid,'--proof-file',str(proof_file),'--result','verified') ['task'];observe('native CLI exact proof complete and cleanup',task5['state']=='completed' and task5['result']=='verified' and not proof_file.exists())
    th=cli(read_file,'thread','show',mid) # reactions above changed its version; compare the state right before the restart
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
