"""Real native signed browser attachment routes, disposable local/SeaweedFS and SQLite/PG.
Recovery fixture reconstructed after workspace loss; no production credentials.
"""
import base64, hashlib, http.client, importlib.util, json, os, secrets, sqlite3, subprocess, sys, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlencode,urlsplit,quote
ROOT=Path(__file__).resolve().parents[2]
BIN=os.environ['S3_NATIVE']; AUTH_PY=os.environ['S3_AUTH_PYTHON']; AUTH_HELPER=os.environ['S3_AUTH_HELPER']; S2_PY=os.environ['S3_S2_PYTHON']; S2_HELPER=str(ROOT/'src/storage/s3/helper.py'); WEED=os.environ['S3_WEED']
sys.argv=[sys.argv[0],BIN,AUTH_HELPER,AUTH_PY]
spec=importlib.util.spec_from_file_location('s3_h1',ROOT/'tests/h1/test_native.py'); h1=importlib.util.module_from_spec(spec);spec.loader.exec_module(h1)
CONFIG=h1.CONFIG;ORIGIN=h1.ORIGIN
sys.path.insert(0,str(ROOT/'tests/c5'));from test_s3_probe import LocalServer,BUCKET,REGION
class Lifecycle(h1.H1):
    server=None;pg=None
    def setUp(self):
        self.remote=None;self.prefix='s3/'+secrets.token_hex(8)
        if self.server:self.remote=dict(endpoint=self.server.endpoint,region=REGION,bucket=BUCKET,addressing='path',prefix=self.prefix,access_key_id=self.server.service[0],secret_access_key=self.server.service[1],session_token=None,local_development=True,max_bytes=67108864,chunk_bytes=65536)
        super().setUp()
        self.blob=self.db.parent/'objects';self.owner=self.req('/api/session')['actor']['id'];self.owner_cookie=self.cookies.copy();self.owner_csrf=self.csrf
        self.assertEqual(self.call('storage_ready')['status'],200)
        if self.server:self.addCleanup(self.clean_remote)
        for path in ['general','other','secret']:self.req(self.base+'/channels',{'path':path})
    def clean_remote(self):
        c=self.server.client()
        for key, in self.sql('SELECT object_key FROM attachments'):c.delete_object(Bucket=BUCKET,Key=self.prefix+'/'+key)
    def call(self,action='http',**kw):
        cfg=dict(config=CONFIG,cursor_key=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip('='),action=action,pg=self.pg,remote=self.remote,s3_python=S2_PY,s3_helper=S2_HELPER,**kw)
        p=subprocess.run([BIN,str(self.db),AUTH_PY,AUTH_HELPER,str(self.db.parent/'objects')],input=json.dumps(cfg),capture_output=True,text=True,timeout=100)
        self.assertEqual(p.returncode,0,'native process exit '+str(p.returncode)+' '+p.stderr[:350])
        secret=[CONFIG['clientSecret'],CONFIG['sessionKey']]
        if self.pg:secret.append(self.pg['password'])
        if self.remote:secret.extend([self.remote['access_key_id'],self.remote['secret_access_key']])
        for s in secret:self.assertNotIn(s,p.stdout+p.stderr)
        return json.loads(p.stdout)
    def endpoint(self,id=None):return self.base+'/attachments'+('/'+quote(id,safe='') if id else '')
    def upload(self,data,channel='general',name='näyte.svg',type='image/svg+xml'):
        cookie='; '.join(k+'='+v for k,v in self.cookies.items())
        headers=f'Origin: {ORIGIN}\r\nCookie: {cookie}\r\nX-Board-CSRF: {self.csrf}\r\nContent-Type: {type}\r\nX-Board-Channel: {quote(channel,safe="")}\r\nX-Board-Filename: {quote(name,safe="")}\r\n'
        r=self.call(method='POST',target=self.endpoint(),headers=headers,body_b64=base64.b64encode(data).decode())
        self.assertEqual(r['status'],201,r['body'][:250]);a=json.loads(r['body'])['attachment'];self.assertEqual(set(a),{'id','name','type','size'});self.assertEqual(a['size'],len(data));return a
    def wire_header(self,headers,name):
        values=[line.split(':',1)[1].strip() for line in headers.splitlines() if ':' in line and line.split(':',1)[0].lower()==name.lower()]
        self.assertEqual(len(values),1,('expected exactly one wire header',name))
        return values[0]
    def download(self,id,range_=None):
        r=self.raw(self.endpoint(id),extra=f'Range: {range_}\r\n' if range_ else '')
        self.assertEqual(r['status'],206 if range_ else 200,r['body'][:250])
        media=self.sql("SELECT media_type FROM attachments WHERE attachment_id=?",(id,))[0][0]
        inline=media in ('image/png','image/jpeg','image/gif','image/webp','image/avif','video/mp4','video/webm','text/plain')
        self.assertTrue(self.wire_header(r['headers'],'Content-Disposition').startswith('inline; filename*=UTF-8\'\'' if inline else 'attachment; filename*=UTF-8\'\''))
        self.assertEqual(self.wire_header(r['headers'],'Content-Type'),media)
        data=base64.b64decode(r['binary'])
        self.assertEqual(self.wire_header(r['headers'],'Content-Length'),str(len(data)))
        return data,r['headers']
    def member(self):
        invitation=self.raw('/api/invitations/issue',{'workspaceId':self.ws,'email':'member@example.invalid','role':'member'});self.assertEqual(invitation['status'],201)
        self.cookies={};self.csrf=self.req('/api/session',auth=False)['csrf']
        start=self.req('/auth/google/start',{'enrollment':'invite','workspaceId':self.ws,'token':json.loads(invitation['body'])['token']})
        state=parse_qs(urlsplit(start['authorizationUrl']).query)['state'][0]
        self.assertEqual(self.raw('/auth/google/callback?'+urlencode({'state':state,'code':'member'}),origin=None)['status'],303)
        session=self.req('/api/session');self.csrf=session['csrf'];return session['actor']['id']
    def owner_session(self):self.cookies=self.owner_cookie.copy();self.csrf=self.owner_csrf
    def test_s3_binary_link_ranges_tombstone(self):
        data=bytes(reversed(range(256)))*257;a=self.upload(data)
        whole,h=self.download(a['id']);self.assertEqual(whole,data);self.assertEqual(self.wire_header(h,'Accept-Ranges'),'bytes')
        for range_,start,end in [('bytes=0-1',0,1),('bytes=5-',5,len(data)-1),('bytes=-3',len(data)-3,len(data)-1)]:
            part,h=self.download(a['id'],range_)
            self.assertEqual(part,data[start:end+1]);self.assertEqual(self.wire_header(h,'Content-Range'),f'bytes {start}-{end}/{len(data)}');self.assertEqual(self.wire_header(h,'Content-Length'),str(end-start+1))
        past=self.raw(self.endpoint(a['id']),extra=f'Range: bytes={len(data)}-\r\n')
        self.assertEqual(past['status'],416);self.assertEqual(json.loads(past['body'])['error']['code'],'range_not_satisfiable')
        self.assertEqual(self.wire_header(past['headers'],'Content-Range'),f'bytes */{len(data)}')
        self.assertEqual(self.sql('SELECT status,checksum FROM attachments WHERE attachment_id=?',(a['id'],)),[('staged',hashlib.sha256(data).hexdigest())])
        post={'channel':'general','text':'','attachments':[a['id']],'id':'linked'}
        m=self.req(self.base+'/messages',post)['message'];self.assertEqual(m['attachments'],[a]);self.assertEqual(self.req(self.base+'/messages',post)['message']['id'],m['id'])
        self.assertEqual(self.sql('SELECT status,message_id FROM attachments WHERE attachment_id=?',(a['id'],)),[('attached',m['id'])])
        self.req(self.base+'/messages/'+m['id']+'/delete',{'revision':m['revision']});self.assertEqual(self.raw(self.endpoint(a['id']))['status'],404)
        self.assertEqual(self.sql('SELECT status,message_id FROM attachments WHERE attachment_id=?',(a['id'],)),[('orphan',None)])
    def test_s3_task_root_carries_attachment(self):
        data=b'conformance: task file';a=self.upload(data,name='task.txt',type='text/plain')
        payload={'channel':'general','text':'task with file','attachments':[a['id']],'id':'task-with-file'}
        t=self.req(self.base+'/tasks',payload)['task']
        self.assertEqual(t['attachments'],[a]);self.assertEqual(t['task']['state'],'ready')
        self.assertEqual(self.req(self.base+'/tasks',payload)['task']['id'],t['id'])
        thread=self.req(self.base+'/messages/'+t['id'])['message']
        self.assertEqual(thread['attachments'],[a]);self.assertEqual(self.download(a['id'])[0],data)
        self.assertEqual(self.sql("SELECT status,message_id FROM attachments WHERE attachment_id=?",(a['id'],)),[('attached',t['id'])])
        other=self.upload(b'other',channel='other')
        self.assertEqual(self.raw(self.base+'/tasks',dict(payload,id='wrong-channel',attachments=[other['id']]))['status'],404)
        self.assertEqual(self.sql("SELECT status,message_id FROM attachments WHERE attachment_id=?",(other['id'],)),[('staged',None)])
        self.assertEqual(self.raw(self.base+'/tasks',dict(payload,attachments=[]))['status'],409)
    def test_s3_hidden_owner_and_rollback(self):
        a=self.upload(b'private');self.member();self.assertEqual(self.raw(self.endpoint(a['id']))['status'],404);self.owner_session()
        self.assertEqual(self.raw(self.base+'/messages',{'channel':'other','text':'rollback','attachments':[a['id']]} )['status'],404)
        self.assertEqual(self.sql('SELECT count(*) FROM messages WHERE text=?',('rollback',)),[(0,)])
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='general'",(self.ws,));self.assertEqual(self.raw(self.endpoint(a['id']))['status'],404)
        self.assertEqual(self.raw('/workspaces/foreign/attachments/'+a['id'])['status'],404)
    def test_s3_pending_reconcile(self):
        a=self.upload(b'recover');self.sql("UPDATE attachments SET status='pending',size=NULL,checksum=NULL WHERE attachment_id=?",(a['id'],))
        self.assertEqual(self.raw(self.endpoint(a['id']))['status'],404)
        r=self.raw('/fixture/reconcile/'+self.ws+'/'+a['id'],literal='')
        self.assertEqual(r['status'],200,r['body']);self.assertEqual(self.download(a['id'])[0],b'recover')
        b=self.upload(b'unknown intent');self.sql("UPDATE attachments SET status='pending',size=NULL,checksum=NULL,expected_checksum=NULL WHERE attachment_id=?",(b['id'],))
        self.assertEqual(self.raw('/fixture/reconcile/'+self.ws+'/'+b['id'],literal='')['status'],503)
        self.assertEqual(self.raw(self.endpoint(b['id']))['status'],404)
    def test_s3_limits_headers_empty(self):
        cookie="; ".join(k+"="+v for k,v in self.cookies.items())
        base=f"Origin: {ORIGIN}\r\nCookie: {cookie}\r\nX-Board-CSRF: {self.csrf}\r\nContent-Type: application/octet-stream\r\n"
        good="X-Board-Channel: general\r\nX-Board-Filename: file\r\n"
        def raw(headers,data=b"x"):
            return self.call(method="POST",target=self.endpoint(),headers=headers,body_b64=base64.b64encode(data).decode())
        for h in [base+"X-Board-Filename: file\r\n",base+good+"X-Board-Channel: other\r\n",base+good+"Content-Encoding: gzip\r\n"]:
            self.assertEqual(raw(h)["status"],400)
        for bad_name in [".conformance","shot%E2%80%8B.png","two%E2%80%A8lines.png","invoice%E2%80%AEfdp.exe","config%2F.envrc"]:
            dot=raw(base+"X-Board-Channel: general\r\nX-Board-Filename: "+bad_name+"\r\n")
            self.assertEqual(dot["status"],400,bad_name)
            self.assertEqual(json.loads(dot["body"])["error"]["code"],"invalid_attachment")
        self.assertEqual(raw(base+good+"Authorization: Bearer synthetic\r\n")["status"],403)
        self.assertEqual(raw(base+good,b"x"*8388609)["status"],413)
        self.assertEqual(self.sql("SELECT count(*) FROM attachments"),[(0,)])
        for encoded,stored in [("screens%2Fafter%20fix.png","after fix.png"),("..%2Fbad","bad"),("evil%0D%0Aheader","evilheader"),("","file")]:
            r=raw(base+"X-Board-Channel: general\r\nX-Board-Filename: "+encoded+"\r\n")
            self.assertEqual(r["status"],201,(encoded,r["body"][:200]));self.assertEqual(json.loads(r["body"])["attachment"]["name"],stored)
        big=bytes(range(255,-1,-1))*20481;a=self.upload(big,name="big.bin",type="application/octet-stream");self.assertEqual(self.download(a["id"])[0],big)
        self.assertEqual(self.download(a["id"],"bytes=1048570-1048600")[0],big[1048570:1048601])
        small=self.upload(b"0123456789",name="range.txt",type="text/plain");self.assertEqual(self.download(small["id"])[0],b"0123456789")
        for range_ in ["bytes=0-1,4-5","lines=0-1","bytes=17-2","bytes="]:
            whole=self.raw(self.endpoint(small["id"]),extra=f"Range: {range_}\r\n");self.assertEqual(whole["status"],200,range_);self.assertEqual(base64.b64decode(whole["binary"]),b"0123456789")
        upper=self.raw(self.endpoint(small["id"]),extra="Range: BYTES=0-1\r\n");self.assertEqual(upper["status"],206);self.assertEqual(base64.b64decode(upper["binary"]),b"01")
        a=self.upload(b"image/png",name="x.png",type="image/png")
        self.assertEqual(a["type"],"image/png")
        empty=raw(base+"X-Board-Channel: general\r\nX-Board-Filename: empty.bin\r\n",b"")
        self.assertEqual(empty["status"],400);self.assertEqual(json.loads(empty["body"])["error"]["code"],"invalid_request")
    def test_s3_real_second_tenant(self):
        member=self.member()
        uid=self.sql("SELECT user_id FROM actors WHERE actor_id=?",(member,))[0][0]
        second=secrets.token_urlsafe(32);channel=secrets.token_urlsafe(32)
        # Workspace creation now owns the V6 default Board grant. Creating
        # bare SQL rows bypassed that production transaction and correctly
        # denied the genuine second tenant's upload. Seed through it instead.
        self.assertEqual(self.call('seed_second_tenant',tenant=dict(workspace=second,owner=uid,membership=secrets.token_urlsafe(32),channel=channel))['status'],200)
        self.assertEqual(self.sql("SELECT grant_id FROM board_grants WHERE workspace_id=?",(second,)),[('default',)])
        self.assertEqual(self.sql("SELECT kind,principal_key FROM board_grant_principals WHERE workspace_id=? ORDER BY kind",(second,)),[('all-apps',''),('all-users','')])
        self.assertEqual(self.sql("SELECT pattern,permissions,written FROM board_grant_can WHERE workspace_id=?",(second,)),[('*',63,64)])
        self.assertEqual(self.sql("SELECT user_id,role FROM memberships WHERE workspace_id=? AND active=TRUE",(second,)),[(uid,'owner')])
        first=self.base;self.base="/workspaces/"+second
        a=self.upload(b"private tenant two")
        self.assertEqual(self.download(a["id"])[0],b"private tenant two")
        self.assertEqual(self.raw(first+"/attachments/"+a["id"])["status"],404)
        self.owner_session();self.assertEqual(self.raw(self.endpoint(a["id"]))["status"],404)
        self.base=first;self.assertEqual(self.raw(self.endpoint(a["id"]))["status"],404)
        self.assertEqual(self.sql("SELECT workspace_id,owner_actor_id,status FROM attachments WHERE attachment_id=?",(a["id"],)),[(second,member,"staged")])
class Local(Lifecycle):
    def test_s3_corruption(self):
        a=self.upload(b'integrity');key=self.sql('SELECT object_key FROM attachments WHERE attachment_id=?',(a['id'],))[0][0]
        with (self.blob/key).open('r+b') as f:f.seek(-1,2);f.write(b'x')
        r=self.raw(self.endpoint(a['id']));self.assertEqual(r['status'],503);self.assertIsNone(r['binary'])
class Remote(Lifecycle):
    @classmethod
    def setUpClass(cls):cls.server=LocalServer(WEED)
    @classmethod
    def tearDownClass(cls):cls.server.close()
    def test_s3_remote_link_race(self):
        a=self.upload(b'race')
        def attempt(i):return self.raw(self.base+'/messages',{'channel':'general','text':f'race {i}','attachments':[a['id']],'id':f'race-{i}'})
        with ThreadPoolExecutor(2) as pool:r=list(pool.map(attempt,[0,1]))
        self.assertEqual(sorted(x['status'] for x in r),[200,404]);self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE text IN ('race 0','race 1')"),[(1,)])
    def test_s3_remote_definitive_failure(self):
        old=self.remote.copy();self.remote["secret_access_key"]="wrong"
        # Do not use upload() because it asserts success. Real signed helper
        # key-allocation is local; actual provider PUT must fail closed.
        headers=f"X-Board-Channel: general\r\nX-Board-Filename: file\r\n"
        cookie="; ".join(k+"="+v for k,v in self.cookies.items())
        headers+=f"Origin: {ORIGIN}\r\nCookie: {cookie}\r\nX-Board-CSRF: {self.csrf}\r\nContent-Type: application/octet-stream\r\n"
        try:r=self.call(method="POST",target=self.endpoint(),headers=headers,body_b64=base64.b64encode(b"bad credentials").decode())
        finally:self.remote=old
        self.assertEqual(r["status"],403,r["body"])
        self.assertEqual(self.sql("SELECT status FROM attachments"),[("deleted",)])
    def test_s3_remote_lost_response(self):
        target=int(self.server.endpoint.rsplit(':',1)[1]);forwarded=[]
        class Proxy(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*_):pass
            def handle_s3(self):
                c=http.client.HTTPConnection('127.0.0.1',target,timeout=30)
                try:
                    body=self.rfile.read(int(self.headers.get('Content-Length','0')));c.request(self.command,self.path,body=body if body else None,headers=dict(self.headers));r=c.getresponse();data=r.read()
                    if self.command=='PUT':forwarded.append((self.path,r.status));self.close_connection=True;return
                    self.send_response(r.status)
                    for n,v in r.getheaders():
                        if n.lower() not in ('connection','transfer-encoding','server','date'):self.send_header(n,v)
                    self.send_header('Connection','close');self.end_headers()
                    if self.command!='HEAD':self.wfile.write(data)
                finally:c.close();self.close_connection=True
            do_PUT=handle_s3;do_HEAD=handle_s3;do_GET=handle_s3;do_DELETE=handle_s3
        srv=ThreadingHTTPServer(('127.0.0.1',0),Proxy);t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        old=self.remote.copy();self.remote['endpoint']=f'http://127.0.0.1:{srv.server_port}'
        try:a=self.upload(b'one commit only')
        finally:self.remote=old;srv.shutdown();srv.server_close();t.join()
        key=self.sql('SELECT object_key FROM attachments WHERE attachment_id=?',(a['id'],))[0][0]
        self.assertEqual(forwarded,[(f'/{BUCKET}/{self.prefix}/{key}',200)]);self.assertEqual(self.download(a['id'])[0],b'one commit only')
    def test_s3_policy_revocation_after_remote_commit(self):
        target=int(self.server.endpoint.rsplit(":",1)[1]);case=self
        class Proxy(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def log_message(self,*_):pass
            def handle_s3(self):
                c=http.client.HTTPConnection("127.0.0.1",target,timeout=30)
                try:
                    body=self.rfile.read(int(self.headers.get("Content-Length","0")));c.request(self.command,self.path,body=body if body else None,headers=dict(self.headers));r=c.getresponse();data=r.read()
                    if self.command=="PUT" and r.status==200:
                        case.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='general'",(case.ws,))
                    self.send_response(r.status)
                    for n,v in r.getheaders():
                        if n.lower() not in ("connection","transfer-encoding","server","date"):self.send_header(n,v)
                    self.send_header("Connection","close");self.end_headers()
                    if self.command!="HEAD":self.wfile.write(data)
                finally:c.close();self.close_connection=True
            do_PUT=handle_s3;do_HEAD=handle_s3;do_GET=handle_s3;do_DELETE=handle_s3
        srv=ThreadingHTTPServer(("127.0.0.1",0),Proxy);t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        old=self.remote.copy();self.remote["endpoint"]=f"http://127.0.0.1:{srv.server_port}"
        cookie="; ".join(k+"="+v for k,v in self.cookies.items())
        headers=f"Origin: {ORIGIN}\r\nCookie: {cookie}\r\nX-Board-CSRF: {self.csrf}\r\nContent-Type: text/plain\r\nX-Board-Channel: general\r\nX-Board-Filename: draft\r\n"
        try:r=self.call(method="POST",target=self.endpoint(),headers=headers,body_b64=base64.b64encode(b"revoked after write").decode())
        finally:self.remote=old;srv.shutdown();srv.server_close();t.join()
        self.assertEqual(r["status"],404,r["body"])
        rows=self.sql("SELECT attachment_id,status,object_key FROM attachments")
        self.assertEqual(len(rows),1);self.assertEqual(rows[0][1],"orphan");self.assertEqual(self.raw(self.endpoint(rows[0][0]))["status"],404)
        self.assertEqual(self.server.client().head_object(Bucket=BUCKET,Key=self.prefix+"/"+rows[0][2])["ContentLength"],len(b"revoked after write"))
class Postgres:
    def setUp(self):
        import psycopg
        from psycopg import sql
        sys.path.insert(0,str(ROOT/'tests/d2'));from fixture import cluster
        mgr=cluster(os.environ['S3_PG_NATIVE']);admin,self.datadir=mgr.__enter__();self.addCleanup(mgr.__exit__,None,None,None)
        self.pg=dict(admin,user='s3_runtime',database='s3_fixture',password=secrets.token_urlsafe(36))
        # D2 fixture exposes TCP socket slightly before the startup process
        # accepts authentication. Retry only that explicit startup error; no
        # retry for credential/TLS/any product operation or unknown commit.
        for attempt in range(30):
            try:connection=self.pg_conn(admin);break
            except psycopg.OperationalError as e:
                if "the database system is starting up" not in str(e) or attempt==29:raise
                time.sleep(.1)
        with connection as db:
            self.assertEqual(Path(db.execute('SHOW data_directory').fetchone()[0]).resolve(),self.datadir.resolve())
            db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(self.pg['user']),sql.Literal(self.pg['password'])))
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(self.pg['database']),sql.Identifier(self.pg['user'])))
            db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(self.pg['database'])))
        super().setUp();self.assertEqual(self.sql('SELECT version FROM schema_migrations ORDER BY version'),[(1,),(2,),(3,),(4,),(5,),(6,),(7,),(8,),(9,),(10,),(11,)])
    def pg_conn(self,c):
        import psycopg
        return psycopg.connect(host=c['host'],hostaddr=c['hostaddr'],port=c['port'],dbname=c['database'],user=c['user'],password=c['password'],sslmode='verify-full',sslrootcert=c['ca'],channel_binding='require',autocommit=True,connect_timeout=3)
    def sql(self,s,params=()):
        with self.pg_conn(self.pg) as db:r=db.execute(s.replace('?','%s'),params);return r.fetchall() if r.description else []
class PgLocal(Postgres,Local):pass
class PgRemote(Postgres,Remote):pass
if __name__=='__main__':
    classes=(PgLocal,PgRemote) if os.environ.get('S3_PG_NATIVE') else (Local,Remote)
    suite=unittest.TestSuite(c(n) for c in classes for n in dir(c) if n.startswith('test_s3_'))
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
