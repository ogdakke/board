#!/usr/bin/env python3
"""Full joined root service over real loopback TCP. Disposable SQLite or PostgreSQL/local data,
actual OAuth AS and signed A2 fixture helper (Google transport only synthetic).
No seeded tokens or grants; no secrets/opaque IDs in report. Dev diagnostic.
"""
import argparse,contextlib,base64,hashlib,json,os,pathlib,secrets,shutil,sqlite3,subprocess,sys,tempfile,time,concurrent.futures,traceback
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs,urlencode,urlsplit
P=pathlib.Path
META={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
READ_TOOLS={'board_guide','board_workspace_get','board_channels_list','board_channel_messages','board_search','board_thread_get','board_attachment_get','board_attachment_download_url','board_typing_list','board_schemas_list','board_schema_get','board_identity_get'}
REDIRECT='http://127.0.0.1:38080/callback'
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
 p=argparse.ArgumentParser();p.add_argument('--revision',required=True);p.add_argument('--sha256',required=True);p.add_argument('--build-kind',choices=['dev','optimized'],required=True);p.add_argument('--backend',choices=['sqlite','postgres'],default='sqlite');p.add_argument('--pg-native',type=P);p.add_argument('--repo',type=P,required=True);p.add_argument('--binary',type=P,required=True);p.add_argument('--venv',type=P,required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--scratch',type=P,required=True);p.add_argument('--web-root',type=P);a=p.parse_args()
 a.repo=a.repo.resolve();a.binary=a.binary.resolve();a.venv=a.venv.resolve();a.out=a.out.resolve();a.scratch=a.scratch.resolve()
 os.umask(0o077)
 require(subprocess.check_output(['git','-C',a.repo,'rev-parse','HEAD'],text=True).strip()==a.revision,'source revision mismatch')
 require(not subprocess.check_output(['git','-C',a.repo,'status','--porcelain'],text=True).strip(),'source tree not pristine')
 require(sha(a.binary)==a.sha256,'binary mismatch')
 sys.path.insert(0,str(a.repo/'tests/perf'));import bench
 report={'productSha':a.revision,'binarySha256':a.sha256,'evidenceClass':'local-candidate-diagnostic-not-shared-ci-gate','buildKind':a.build_kind,'harnessSha256':sha(P(__file__).resolve()),'service':'actual joined root serve TCP listener','database':a.backend,'storage':'local','googleFixture':'established signed A2 fixture; only upstream transport synthetic','captureVersion':'f0-root-mcp-oauth-v2-refresh','sourceFiles':{f:sha(a.repo/f) for f in ['tests/coordinator/providers.py','tests/perf/bench.py','tests/a2/helper_fixture.py','src/auth/mcp/helper.py','src/auth/mcp/authorization.py','src/auth/google/helper.py','src/runtime/server.blood']},'observations':[],'status':'inconclusive'}
 def save():a.out.write_text(json.dumps(report,indent=2)+ '\n')
 def observe(name,ok,**k):
  row={'sequence':len(report['observations'])+1,'name':name,'passed':bool(ok),**k};report['observations'].append(row);save()
  require(ok,name + (f" (HTTP {k['status']})" if 'status' in k and isinstance(k['status'],int) else ''))
 try:
  if a.backend=='postgres':
   require(a.pg_native is not None,'PG native fixture path required')
   sys.path.insert(0,str(a.repo/'tests/coordinator'));import providers as root_providers
   database=root_providers.database(a.pg_native.resolve(),True)
   import psycopg
  else:database=contextlib.nullcontext({'BOARD_DB_DRIVER':'sqlite'})
  with database as db_env, tempfile.TemporaryDirectory(dir=a.scratch,prefix='mcp-full-root-') as tmp:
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
   if a.web_root is not None:
    web=a.web_root.resolve();require((web/'index.html').is_file() and (web/'landing.html').is_file(),'explicit built static root required')
    env['BOARD_WEB_ROOT']=str(web)
   bench.operator(binary,'migrate',root,env,60);proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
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
   def fixture_write_many(statements):
    # Test-only mutations of the isolated synthetic database. One transaction
    # per synthetic state change, on either database; no live DSN.
    if a.backend=='sqlite':
     with sqlite3.connect(db,timeout=5) as conn:
      conn.execute('PRAGMA foreign_keys=ON')
      for sql,params in statements:conn.execute(sql,params)
    else:
     with psycopg.connect(db_env['BOARD_DB_URL'],channel_binding='require') as conn:
      for sql,params in statements:conn.execute(sql.replace('?','%s'),params)
   def fixture_write(sql,params=()):fixture_write_many([(sql,params)])
   if a.backend=='postgres':
    observe('actual PG TLS session + pinned SCRAM fixture',fetch('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()')==[(True,)] and not db.exists(),database='postgres',channelBinding='required',fallback=False)
   observe('no seeded grant or bearer before DCR',fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch("SELECT count(*) FROM credentials WHERE kind='board-access'")==[(0,)])
   with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
    base,login_ms=browser.login(proof,60);ws=base.rsplit('/',1)[1];session=browser.json_call('/api/session');owner=fetch('SELECT user_id FROM users')[0][0]
    observe('actual signed fixture owner login',session.get('state')=='signedIn',elapsedMs=round(login_ms,2))
    # Actual public TCP boundary before any private domain mutation. The
    # upstream Google transport is synthetic but signatures and app policy real.
    def raw_request(method,path,body=None,headers=None):
     return bench.request(port,path,method,body,headers or {},30)
    management='/api/grants/manage/'+ws
    CLIENT=bench.dcr_register(browser,'Fixture MCP client',REDIRECT,['board:read','message:write'])
    foreign_client=bench.dcr_register(browser,'Foreign synthetic registered client',REDIRECT,['board:read'])
    observe('DCR issues no grant or persisted client before consent',fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch('SELECT count(*) FROM mcp_oauth_clients')==[(0,)])
    actor='unregistered-opaque'
    m=browser.json_call(management);observe('owner management never enumerates pending clients',m=={'workspaceId':ws,'clients':[],'grants':[],'moreClients':False,'moreGrants':False})
    st,raw,_=browser.call(management+'/'+actor);observe('retired actor lookup does not enumerate clients',st==404 and actor.encode() not in raw)
    for path in (management,):
     st,raw,_=raw_request('GET',path);observe('anonymous management denied',st==401 and actor.encode() not in raw and owner.encode() not in raw,status=st)
    st,_,_=browser.call(management+'/!');observe('removed locator route unavailable',st==404,status=st)
    st,_,_=browser.call(management+'?unexpected=1');observe('management rejects query',st==400,status=st)
    observe('management reads create no grants or access credentials',fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch("SELECT count(*) FROM credentials WHERE kind='board-access'")==[(0,)])
    def fresh_login(payload,code,wanted):
     other=bench.Browser(port);first=other.json_call('/api/session')
     require(first.get('state')=='signedOut' and 'workspaces' not in first,'anonymous session leaked workspaces')
     other.csrf=first['csrf']
     status,raw,_=other.call('/auth/google/start','POST',payload)
     if status!=200:
      observe('login start denied without session',not wanted and status in (400,401,403,404,409),status=status)
      return other
     u=urlsplit(json.loads(raw)['authorizationUrl']);require(u.scheme=='https' and u.hostname=='accounts.google.com','unexpected Google origin')
     state=parse_qs(u.query)['state'][0]
     status,_,headers=other.call('/auth/google/callback?'+urlencode({'state':state,'code':code}))
     loc={k.lower():v for k,v in headers}.get('location')
     after=other.json_call('/api/session')
     observe('signed Google callback enrollment policy',status==303 and loc==('/board/workspaces' if wanted else '/board/sign-in?login=failed') and after.get('state')==('signedIn' if wanted else 'signedOut'),status=status,expectedSignedIn=wanted)
     if wanted:other.csrf=after['csrf']
     else:require('workspaces' not in after,'denied login leaked workspaces')
     return other
    for code in ('intruder','other-owner-email'):
     fresh_login({'enrollment':'existing'},code,False)
    fresh_login({'enrollment':'bootstrap','token':proof},'intruder',False)
    observe('uninvited/same-email/bootstrap replay created no identity/session/workspace',fetch('SELECT count(*) FROM users')==[(1,)] and fetch('SELECT count(*) FROM external_identities')==[(1,)] and fetch('SELECT count(*) FROM browser_sessions')==[(1,)] and fetch('SELECT count(*) FROM workspaces')==[(1,)])
    # Every current browser domain route family must fail closed without a cookie.
    mutation_counts=lambda: {t:fetch('SELECT count(*) FROM '+t)[0][0] for t in ('messages','delegations','invitations','attachments','channels','tasks','events')}
    initial_counts=mutation_counts()
    for suffix in ('/channels','/messages','/messages/nonexistent','/posts/nonexistent','/threads','/actors','/tasks','/inbox','/attachments/nonexistent'):
     st,raw,_=raw_request('GET',base+suffix)
     observe('anonymous domain GET denied '+suffix,st in (401,403,404) and ws.encode() not in raw and owner.encode() not in raw,status=st)
    for suffix in ('/channels','/channels/rename','/messages','/messages/nonexistent/edit','/messages/nonexistent/delete','/messages/nonexistent/reactions','/tasks','/tasks/claim','/tasks/nonexistent/claim','/tasks/nonexistent/renew','/tasks/nonexistent/release','/tasks/nonexistent/complete','/tasks/nonexistent/fail','/tasks/nonexistent/block','/tasks/nonexistent/unblock','/tasks/nonexistent/reopen','/tasks/nonexistent/assign','/tasks/nonexistent/needs','/tasks/nonexistent/cancel'):
     st,raw,_=raw_request('POST',base+suffix,b'{}',{'Content-Type':'application/json','Origin':browser.origin})
     observe('anonymous domain POST denied '+suffix,st in (400,401,403,404,405) and ws.encode() not in raw and owner.encode() not in raw,status=st)
    for path in ('/api/invitations/issue','/api/invitations/revoke','/api/grants/create','/api/grants/revoke'):
     st,_,_=raw_request('POST',path,json.dumps({'workspaceId':ws}).encode(),{'Content-Type':'application/json','Origin':browser.origin})
     observe('anonymous admin mutation denied '+path,st in (400,401,403),status=st)
    st,_,_=raw_request('POST',base+'/attachments',b'no-access',{'Content-Type':'application/octet-stream','Origin':browser.origin,'X-Board-Channel':'missing','X-Board-Filename':'test.bin'})
    observe('anonymous attachment bytes denied',st in (400,401,403,404),status=st)
    for path in ('/auth/logout','/auth/google/link','/oauth/authorize'):
     st,_,_=raw_request('POST',path,b'' if path!='/oauth/authorize' else b'decision=approve',{'Origin':browser.origin,'Content-Type':'application/x-www-form-urlencoded'})
     observe('anonymous session or OAuth consent mutation denied '+path,st in (400,401,403),status=st)
    # Syntactically valid protected bodies also fail on missing authority,
    # not merely on validation of malformed JSON or missing CSRF above. A
    # signed-out browser has an actual preauth CSRF, never a session cookie.
    anonymous=bench.Browser(port);anon_session=anonymous.json_call('/api/session')
    require(anon_session.get('state')=='signedOut' and 'workspaces' not in anon_session and not any(k.endswith('-session') for k in anonymous.cookies),'fixture must be signed out')
    anonymous.csrf=anon_session['csrf']
    for path,payload in (
      ('/api/invitations/issue',{'workspaceId':ws,'role':'member','email':'uninvited@example.invalid'}),
      ('/api/invitations/revoke',{'workspaceId':ws,'invitationId':'unknown'}),
      ('/api/grants/create',{'workspaceId':ws,'actorId':actor,'scopes':['board:read'],'ttlMs':600000}),
      ('/api/grants/revoke',{'workspaceId':ws,'grantId':'unknown'}),
      (base+'/channels',{'path':'anonymous-channel'}),
      (base+'/messages',{'channel':'anonymous-channel','text':'unauthorized'}),
      (base+'/tasks',{'channel':'anonymous-channel','text':'unauthorized'})):
     st,_,_=raw_request('POST',path,json.dumps(payload).encode(),{'Content-Type':'application/json','Origin':browser.origin})
     observe('valid body without CSRF denied '+path,st in (400,401,403),status=st)
     st,_,_=anonymous.call(path,'POST',payload)
     observe('valid body and signed-out CSRF do not authorize mutation '+path,st in (401,403),status=st)
    observe('anonymous mutations created no domain records or events',mutation_counts()==initial_counts and initial_counts['invitations']==0 and initial_counts['delegations']==0 and initial_counts['messages']==0 and initial_counts['attachments']==0)
    st,_,hh=raw_request('GET','/auth/google/callback?state=x&state=y&code=invalid')
    observe('malformed callback only clean failure redirect',st==303 and {k.lower():v for k,v in hh}.get('location')=='/board/sign-in?login=failed',status=st)
    for path in ('/health/live','/health/ready'):
     st,raw,_=raw_request('GET',path)
     observe('public health without private identity '+path,st==200 and owner.encode() not in raw and ws.encode() not in raw,status=st)
    for path in ('/oauth/register','/oauth/introspect','/oauth/token','/oauth/revoke','/api/mcp/client/register','/auth/google/callback/extra','/workspaces/%2F..%2Fapi/session'):
     st,raw,_=raw_request('GET',path)
     observe('unregistered path or method denied '+path,st in (400,401,403,404,405) and owner.encode() not in raw,status=st)
    st,raw,_=raw_request('GET','/api/session',headers={'Host':'evil.invalid'})
    observe('wrong Host rejected',st in (400,403,404,421) and owner.encode() not in raw,status=st)
    st,_,_=raw_request('POST','/oauth/token',b'grant_type=refresh_token',{'Content-Type':'application/x-www-form-urlencoded','Origin':'https://evil.invalid'})
    observe('cross-origin OAuth token rejected',st==403,status=st)
    for method in ('GET','DELETE'):
     st,raw,_=raw_request(method,'/mcp')
     observe('unsupported MCP method denied '+method,st in (400,401,403,405) and owner.encode() not in raw,status=st)
    st,raw,hh=raw_request('OPTIONS','/mcp',headers={'Origin':'https://evil.invalid','Access-Control-Request-Method':'POST'})
    observe('untrusted MCP preflight not granted',dict((k.lower(),v) for k,v in hh).get('access-control-allow-origin')!='https://evil.invalid' and owner.encode() not in raw,status=st)
    if a.web_root is not None:
     for path in ('/','/board','/board/','/board/sign-in','/board/workspaces','/board/activity','/board/channel','/board/thread','/board/tasks','/board/task','/board/inbox','/board/search','/board/settings'):
      st,raw,h=raw_request('GET',path);headers={k.lower():v for k,v in h}
      observe('public static shell without private identity '+path,st==200 and ws.encode() not in raw and owner.encode() not in raw and 'no-store' in headers.get('cache-control',''),status=st)
     for path in ('/board/board-logo.svg','/board/board-logo.png','/board/brand.css'):
      st,raw,_=raw_request('GET',path)
      observe('public static asset lacks private identity '+path,st==200 and owner.encode() not in raw and ws.encode() not in raw,status=st)
     for path in ('/board/assets/../index.html','/board/assets/%2e%2e%2findex.html','/board/assets/nonexistent.js','/.env'):
      st,raw,_=raw_request('GET',path)
      observe('static traversal/unknown file denied '+path,st in (400,403,404,405) and owner.encode() not in raw,status=st)
    invitation=browser.json_call('/api/invitations/issue','POST',{'workspaceId':ws,'role':'member','email':'member@example.invalid'})
    fresh_login({'enrollment':'invite','workspaceId':ws,'token':invitation['token']},'intruder',False)
    member=fresh_login({'enrollment':'invite','workspaceId':ws,'token':invitation['token']},'member',True)
    st,raw,_=member.call(management);observe('member cannot enumerate owner clients',st==403 and actor.encode() not in raw,status=st)
    st,raw,_=member.call(management);observe('member management list denied',st==403 and owner.encode() not in raw,status=st)
    # Isolated fixture establishes a second workspace and a second active owner;
    # its actual registered agent grant is made through native signed browser API.
    foreign_ws='fixture-unrelated';foreign_channel='fixture-foreign-channel'
    member_id=fetch('SELECT user_id FROM users WHERE user_id<>?',(owner,))[0][0]
    # Workspace creation is not exposed as a second-tenant browser API. This
    # synthetic insertion must mirror native create_workspace() including its
    # v6 seed_board_grants() ordinary default, in the same fixture transaction.
    # It does NOT insert any OAuth client, delegation or access credential.
    fixture_write_many([
     ("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES(?,?, 'Unrelated synthetic workspace',1)",(foreign_ws,foreign_ws)),
     ("INSERT INTO stream_heads(workspace_id,last_seq) VALUES(?,0)",(foreign_ws,)),
     ("INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES(?,?,'secret-synthetic-channel',1,'workspace')",(foreign_ws,foreign_channel)),
     ("INSERT INTO memberships(workspace_id,user_id,membership_id,role,active) VALUES(?,?,'fixture-foreign-membership','owner',TRUE)",(foreign_ws,member_id)),
     ("INSERT INTO board_grants(workspace_id,grant_id) VALUES(?,'default')",(foreign_ws,)),
     ("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES(?,'default','all-users','')",(foreign_ws,)),
     ("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES(?,'default','all-apps','')",(foreign_ws,)),
     ("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES(?,'default','*',63,64)",(foreign_ws,)),
    ])
    def default_governance(workspace):
     return (fetch('SELECT grant_id,updated_by_actor_id,updated_ms FROM board_grants WHERE workspace_id=? ORDER BY grant_id',(workspace,)),
             fetch('SELECT grant_id,kind,principal_key FROM board_grant_principals WHERE workspace_id=? ORDER BY grant_id,kind,principal_key',(workspace,)),
             fetch('SELECT grant_id,pattern,permissions,written FROM board_grant_can WHERE workspace_id=? ORDER BY grant_id,pattern',(workspace,)))
    expected=([('default',None,None)],[('default','all-apps',''),('default','all-users','')],[('default','*',63,64)])
    observe('synthetic unrelated workspace has exact native-created default governance without seeded OAuth authority',default_governance(foreign_ws)==default_governance(ws)==expected and fetch('SELECT count(*) FROM mcp_oauth_clients')==[(0,)] and fetch('SELECT count(*) FROM delegations')==[(0,)] and fetch("SELECT count(*) FROM credentials WHERE kind='board-access'")==[(0,)])
    bench.dcr_enroll(member,foreign_client,REDIRECT,['board:read'])
    foreign_actor,foreign_grant=bench.dcr_actor_grant(member,foreign_ws,foreign_client)
    foreign_view=member.json_call('/api/grants/manage/'+foreign_ws);observe('foreign owner sees only own registered client and restricted grant metadata',len(foreign_view['clients'])==1 and foreign_view['clients'][0]['actorId']==foreign_actor and len(foreign_view['grants'])==1 and foreign_view['grants'][0]['grantId']==foreign_grant and foreign_view['grants'][0]['can']=={'secret-synthetic-channel':['read']} and foreign_view['grants'][0]['hiddenRules']==0 and foreign_view['grants'][0]['state']=='active' and foreign_channel not in json.dumps(foreign_view) and member_id not in json.dumps(foreign_view))
    st,raw,_=browser.call(management+'/'+foreign_actor);observe('foreign actor lookup unavailable',st==404 and foreign_actor.encode() not in raw)
    st,raw,_=browser.call('/api/grants/manage/'+foreign_ws+'/'+foreign_actor);observe('owner cross-workspace management denied',st in (403,404) and foreign_actor.encode() not in raw and foreign_grant.encode() not in raw,status=st)
    fresh_login({'enrollment':'invite','workspaceId':ws,'token':invitation['token']},'member',False)
    observe('invite exact recipient one-use',fetch('SELECT count(*) FROM users')==[(2,)] and fetch('SELECT count(*) FROM invitations WHERE accepted_ms IS NOT NULL')==[(1,)])
    revoked=browser.json_call('/api/invitations/issue','POST',{'workspaceId':ws,'role':'member','email':'intruder@example.invalid'})
    st,_,_=browser.call('/api/invitations/revoke','POST',{'workspaceId':ws,'invitationId':revoked['invitationId']})
    observe('owner invite revoke',st==204,status=st)
    fresh_login({'enrollment':'invite','workspaceId':ws,'token':revoked['token']},'intruder',False)
    observe('revoked invite no new identity',fetch('SELECT count(*) FROM users')==[(2,)] and fetch('SELECT count(*) FROM invitations WHERE revoked_ms IS NOT NULL')==[(1,)])
    old_cookie=member.headers()
    st,_,_=member.call('/auth/logout','POST')
    observe('signed member session logout',st==204,status=st)
    st,_,_=raw_request('GET',base+'/channels',headers=old_cookie)
    observe('old revoked cookie denied by current app',st==401,status=st)
    member=fresh_login({'enrollment':'existing'},'member',True)
    stale_cookie=member.headers()
    member_id=fetch('SELECT user_id FROM users WHERE user_id<>?',(owner,))[0][0]
    # Simulate current account deactivation in disposable fixture state;
    # every native auth check must see it even with stale session/cookie.
    fixture_write('UPDATE users SET active=FALSE WHERE user_id=?',(member_id,))
    st,_,_=raw_request('GET',base+'/channels',headers=stale_cookie)
    observe('inactive user stale cookie denied',st==401,status=st)
    fresh_login({'enrollment':'existing'},'member',False)
    st,_,_=raw_request('GET','/api/grants/manage/'+foreign_ws,headers=stale_cookie);observe('inactive owner stale cookie management denied',st==401,status=st)
    st,raw,_=browser.call('/workspaces/fixture-unrelated/channels')
    observe('signed owner cannot read unrelated tenant',st==404 and b'secret-synthetic-channel' not in raw,status=st)
    meta=browser.json_call('/.well-known/oauth-authorization-server');rm=browser.json_call('/.well-known/oauth-protected-resource/mcp')
    observe('OAuth resource metadata',meta.get('issuer')==browser.origin and rm.get('resource')==resource and meta.get('code_challenge_methods_supported')==['S256'] and meta.get('grant_types_supported')==['authorization_code','refresh_token'])
    ch=browser.json_call(base+'/channels','POST',{'path':'integration'});observe('actual owner channel create',ch['channel']['path']=='integration')
    bench.dcr_enroll(browser,CLIENT,REDIRECT,['board:read','message:write'])
    actor,grant=bench.dcr_actor_grant(browser,ws,CLIENT)
    observe('actual DCR owner consent creates client and grant',fetch('SELECT count(*) FROM mcp_oauth_clients WHERE client_id=? AND actor_id=? AND active',(CLIENT,actor))==[(1,)])
    m=browser.json_call(management);observe('owner durable management lists only own bound client and grant',len(m['clients'])==1 and m['clients'][0]['actorId']==actor and len(m['grants'])==1 and m['grants'][0]['grantId']==grant and m['grants'][0]['can']=={'integration':['read','post']} and m['grants'][0]['hiddenRules']==0 and m['grants'][0]['state']=='active' and foreign_actor not in json.dumps(m) and foreign_grant not in json.dumps(m) and owner not in json.dumps(m))
    def request(method,target,body=None,headers=None):return bench.request(port,target,method,body,headers or {},30)
    def form(path,data,auth=False):
     headers={'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'}
     if auth:headers.update(browser.headers());headers['Origin']=browser.origin
     return request('POST',path,urlencode(data).encode(),headers)
    refresh_by_access={}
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
     s,b,h=form('/oauth/token',f);v=json.loads(b);token=v.get('access_token');rt=v.get('refresh_token');hdr={k.lower():v for k,v in h}
     observe(tag+' PKCE token and rotating refresh issued',s==200 and isinstance(token,str) and token.startswith('board_at_') and isinstance(rt,str) and rt.startswith('board_rt_') and 'no-store' in hdr.get('cache-control','') and 'set-cookie' not in hdr,status=s)
     refresh_by_access[token]=rt
     observe(tag+' durable digest only',fetch("SELECT count(*) FROM credentials WHERE kind='board-access' AND digest_or_issuer_ref=?",(hashlib.sha256(b'board-mcp:access\0'+token.encode()).hexdigest(),))==[(1,)] and fetch("SELECT count(*) FROM mcp_oauth_refresh_tokens WHERE digest=?",(hashlib.sha256(b'board-mcp:refresh\0'+rt.encode()).hexdigest(),))==[(1,)])
     if replay:
      s,b,_=form('/oauth/token',f);observe(tag+' code replay rejected',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
     return token
    def renew_form(token,**changes):
     data={'grant_type':'refresh_token','client_id':CLIENT,'refresh_token':token,'resource':resource};data.update(changes)
     return form('/oauth/token',data)
    def renew(token,tag):
     old=refresh_by_access[token]
     s,b,h=renew_form(old,redirect_uri=REDIRECT);v=json.loads(b);new=v.get('access_token');rt=v.get('refresh_token');hdr={k.lower():v for k,v in h}
     observe(tag+' real HTTP refresh rotation with unrecognized redirect_uri',s==200 and isinstance(new,str) and new!=token and isinstance(rt,str) and rt!=old and 0<v.get('expires_in',0)<=3600 and 'no-store' in hdr.get('cache-control','') and 'location' not in hdr,status=s)
     refresh_by_access[new]=rt
     return new
    counter=0
    def rpc(token,method,**params):
     nonlocal counter
     counter+=1;body={'jsonrpc':'2.0','id':counter,'method':method,'params':{'_meta':META,**params}}
     headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':VERSION,'Mcp-Method':method}
     if token is not None:headers['Authorization']='Bearer '+token
     if method=='tools/call':headers['Mcp-Name']=params['name']
     status,raw,h=request('POST','/mcp',json.dumps(body,separators=(',',':')).encode(),headers)
     try:out=json.loads(raw)
     except Exception:out={}
     return status,out,{k.lower():v for k,v in h},counter
    def result(token,method,**params):
     s,out,h,i=rpc(token,method,**params);r=out.get('result',{})
     observe('MCP '+method+' '+params.get('name',''),s==200 and out.get('id')==i and isinstance(r,dict) and 'result' in out,status=s,errorCode=out.get('error',{}).get('code'),resultType=r.get('resultType'),isError=r.get('isError'))
     return r
    def tool(token,name,args):return result(token,'tools/call',name='board_'+name,arguments=args)
    s,_,h,_=rpc(None,'server/discover');observe('MCP no bearer challenge',s==401 and 'bearer' in h.get('www-authenticate','').lower(),status=s)
    sacrificed=issue(['board:read'],'sacrificial replay control',replay=True)
    s,out,_,_=rpc(sacrificed,'server/discover');observe('MCP replayed-code bearer revoked',s==401 and 'result' not in out,status=s)
    rt=refresh_by_access[sacrificed]
    s,b,_=renew_form(rt);observe('code-replay refresh family denied',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
    read=issue(['board:read'],'read-only')
    initial_full=issue(['board:read','message:write'],'write')
    rt=refresh_by_access[initial_full]
    s,out,_,_=rpc(rt,'tools/list');observe('refresh handle not a MCP bearer',s==401 and 'result' not in out,status=s)
    s,b,_=renew_form(rt,resource='https://wrong.invalid/mcp');observe('refresh wrong resource denied',s==400 and json.loads(b).get('error')=='invalid_request',status=s)
    s,b,_=renew_form(rt,scope='task:work');observe('refresh scope widening denied',s==400 and json.loads(b).get('error')=='invalid_scope',status=s)
    full=renew(initial_full,'write')
    rotating=issue(['board:read'],'concurrent refresh control')
    old=refresh_by_access[rotating]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
     results=list(pool.map(lambda _:renew_form(old),range(2)))
    observe('actual concurrent HTTP refresh one winner',sorted(r[0] for r in results)==[200,400])
    winner=json.loads(next(r[1] for r in results if r[0]==200))
    s,out,_,_=rpc(winner['access_token'],'tools/list');observe('refresh reuse revoked winning bearer',s==401 and 'result' not in out,status=s)
    s,b,_=renew_form(winner['refresh_token']);observe('refresh reuse revoked new generation',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
    d=result(read,'server/discover');observe('MCP exact scoped discovery',d.get('capabilities')=={'tools':{}} and d.get('supportedVersions')==[VERSION,'2025-11-25'] and d.get('ttlMs')==0 and d.get('cacheScope')=='private',advertised=sorted(d.get('capabilities',{})))
    t=result(read,'tools/list');names={x['name'] for x in t['tools']};observe('MCP read tool catalog',names==READ_TOOLS and t.get('cacheScope')=='private' and t.get('ttlMs')==0,tools=sorted(names))
    r=tool(read,'post',{'channel':'integration','text':'unauthorized test'});observe('MCP read token mutation denied',r.get('isError') is True and 'structuredContent' not in r and r.get('content',[{}])[0].get('text')=='forbidden',domainError=safe_domain(r.get('content',[{}])[0].get('text')))
    t=result(full,'tools/list');names={x['name'] for x in t['tools']};observe('MCP write tool catalog',READ_TOOLS<=names and 'board_post' in names,tools=sorted(names))
    args={'channel':'integration','text':'actual native MCP synthetic post','idempotencyKey':'f0-mcp-post'}
    r=tool(full,'post',args);data=r.get('structuredContent',{});mid=data.get('message_id');observe('MCP delegated message post',r.get('isError') is False and bool(mid) and data.get('replayed') is False)
    r=tool(full,'post',args);observe('MCP keyed retry no new effect',r.get('isError') is False and r.get('structuredContent')=={'message_id':mid,'replayed':True})
    r=tool(full,'post',dict(args,text='changed text same place'));observe('MCP same-key same-place replay ignores changed text',r.get('isError') is False and r.get('structuredContent')=={'message_id':mid,'replayed':True})
    r=tool(full,'reply',{'parent':mid,'text':'different place','idempotencyKey':'f0-mcp-post'});observe('MCP same-key other-place conflict denied',r.get('isError') is True and r.get('content',[{}])[0].get('text')=='duplicate_id',domainError=safe_domain(r.get('content',[{}])[0].get('text')))
    cred=fetch("SELECT credential_id FROM credentials WHERE kind='board-access' AND digest_or_issuer_ref=?",(hashlib.sha256(b'board-mcp:access\0'+full.encode()).hexdigest(),))[0][0]
    rows=fetch('SELECT message_id,actor_id,credential_id,grant_id,on_behalf_of_user_id FROM messages WHERE message_id=?',(mid,))
    events=fetch("SELECT count(*) FROM events WHERE kind='message.created'")
    observe('independent database delegated attribution and one effect',rows==[(mid,actor,cred,grant,owner)] and events==[(1,)],messages=len(rows),messageCreatedEvents=events[0][0],correctActorGrantCredentialOwner=rows==[(mid,actor,cred,grant,owner)])
    got=browser.json_call(base+'/messages/'+mid);observe('independent owner HTTP readback after MCP post',got['message']['id']==mid and got['message']['text']==args['text'])
    s,b,_=form('/oauth/revoke',{'client_id':CLIENT,'token':refresh_by_access[full],'token_type_hint':'refresh_token'});observe('actual OAuth refresh family revoke',s==200,status=s)
    s,out,_,_=rpc(full,'tools/list');observe('MCP revoked rotated bearer denied',s==401 and 'result' not in out,status=s)
    s,out,_,_=rpc(initial_full,'tools/list');observe('MCP revoked initial bearer denied',s==401 and 'result' not in out,status=s)
    s,b,_=renew_form(refresh_by_access[full]);observe('explicitly revoked refresh denied',s==400 and json.loads(b).get('error')=='invalid_grant',status=s)
    s,_,_=browser.call('/api/grants/revoke','POST',{'workspaceId':ws,'grantId':grant});observe('actual owner grant revoke',s==204,status=s)
    m=browser.json_call(management);observe('owner management durable revoked grant persists after reload',len(m['grants'])==1 and m['grants'][0]['grantId']==grant and m['grants'][0]['state']=='revoked' and m['grants'][0]['scopes']==['board:read','message:write'])
    s,out,_,_=rpc(read,'tools/list');observe('MCP grant-revoked bearer denied',s==401 and 'result' not in out,status=s)
    observe('no additional mutation after revocation',fetch("SELECT count(*) FROM events WHERE kind='message.created'")==[(1,)] and fetch('SELECT count(*) FROM messages')==[(1,)])
   observe('native graceful shutdown',proc.returncode==0,exit=proc.returncode)
   require(sha(binary)==a.sha256,'binary changed')
   if a.backend=='postgres':observe('no SQLite fallback at shutdown',not db.exists())
  report['status']='pass';save();print('Actual candidate MCP OAuth TCP diagnostic PASS',len(report['observations']),'checks')
 except Failure as e:
  report['status']='fail';report['failure']=str(e);save();print('Actual MCP diagnostic FAILED:',str(e));return 1
 except Exception as e:
  # Localize failures without logging exception arguments, source lines or locals.
  location=traceback.extract_tb(e.__traceback__)[-1];where=f'{P(location.filename).name}:{location.lineno}'
  report['status']='inconclusive';report['failureType']=type(e).__name__;report['failureAt']=where;save();print('Actual MCP diagnostic INCONCLUSIVE:',type(e).__name__,where);return 2
 return 0
if __name__=='__main__':raise SystemExit(main())
