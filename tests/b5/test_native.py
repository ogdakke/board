"""Actual signed native H1 text-search regression on SQLite or PostgreSQL.
Uses current tests/d2-runtime native fixture (three argv paths + pg input).
A trusted disposable SQL fixture seeds >501 channels to avoid hundreds of
browser enrollments; test messages are then created/edited/deleted via H1.
"""
import base64,importlib.util,json,os,secrets,sqlite3,subprocess,sys,time,unittest
from pathlib import Path
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parents[2]
BIN=os.environ['B5_NATIVE']; HELP=os.environ['B5_AUTH_HELPER']; PY=os.environ['B5_AUTH_PYTHON']
sys.argv=[sys.argv[0],BIN,HELP,PY]
spec=importlib.util.spec_from_file_location('b5_h1',ROOT/'tests/h1/test_native.py');h1=importlib.util.module_from_spec(spec);spec.loader.exec_module(h1)
class Search(h1.H1):
    pg=None
    def call(self,action='http',**kw):
        cfg=dict(config=h1.CONFIG,cursor_key=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip('='),action=action,pg=self.pg,**kw)
        p=subprocess.run([BIN,str(self.db),PY,HELP],input=json.dumps(cfg),capture_output=True,text=True,timeout=100)
        self.assertEqual(p.returncode,0,'native process failed '+str(p.returncode));self.assertNotIn(h1.CONFIG['clientSecret'],p.stdout+p.stderr);self.assertNotIn(h1.CONFIG['sessionKey'],p.stdout+p.stderr)
        if self.pg:self.assertNotIn(self.pg['password'],p.stdout+p.stderr)
        return json.loads(p.stdout)
    def search(self,text='needle',**query):
        return self.req(self.base+'/threads?'+urlencode({'text':text,**query}))
    def seed_channels(self):
        # Actual schema setup; all further messages, match projection and reads
        # are production native H1 actions. The last channel sorts after 500.
        rows=[(self.ws,f'c{i:04}',f'bulk-{i:04}',0,'workspace') for i in range(503)]
        self.many('INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES(?,?,?,?,?)',rows)
        self.owner=self.req('/api/session')['actor']['id']
        self.req(self.base+'/channels',{'path':'secret'})
        self.req(self.base+'/channels',{'path':'revocable'})
    def many(self,s,rows):
        with sqlite3.connect(self.db) as db:db.executemany(s,rows)
    def test_b5_501_authorized_ties_hidden_revoked_and_no_count(self):
        self.seed_channels()
        root=self.req(self.base+'/messages',{'channel':'bulk-0502','text':'NEEDLE visible edge'})['message']
        reply=self.req(self.base+'/messages',{'re':root['id'],'text':'needle matching reply'})['message']
        last=self.req(self.base+'/messages',{'re':root['id'],'text':'last nonmatching reply'})['message']
        older=self.req(self.base+'/messages',{'channel':'bulk-0000','text':'needle old'})['message']
        rev=self.req(self.base+'/messages',{'channel':'revocable','text':'needle revocable'})['message']
        secret=self.req(self.base+'/messages',{'channel':'secret','text':'needle hidden secret'})['message']
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path IN ('secret','revocable')",(self.ws,))
        self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) SELECT workspace_id,channel_id,? FROM channels WHERE workspace_id=? AND path='revocable'",(self.owner,self.ws))
        # Make inaccessible matches newest. Use identical visible sort timestamps
        # to prove stable ID tie-break, not text-match update order.
        self.sql("UPDATE messages SET created_ms=1000 WHERE workspace_id=? AND message_id=?",(self.ws,secret['id']))
        self.sql("UPDATE messages SET created_ms=100 WHERE workspace_id=? AND message_id IN (?,?)",(self.ws,last['id'],older['id']))
        self.sql("UPDATE messages SET created_ms=200 WHERE workspace_id=? AND message_id=?",(self.ws,rev['id']))
        self.sql("UPDATE messages SET created_ms=50 WHERE workspace_id=? AND message_id IN (?,?)",(self.ws,root['id'],reply['id']))
        p=self.search(limit=1);self.assertEqual(p['threads'][0]['message']['id'],rev['id']);self.assertIsInstance(p['older'],str);self.assertEqual(set(p),{'threads','older'})
        cursor=p['older']
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND actor_id=?",(self.ws,self.owner))
        p=self.search(limit=1,before=cursor);self.assertEqual(len(p['threads']),1);cursor=p['older']
        q=self.search(limit=1,before=cursor);self.assertEqual(len(q['threads']),1);self.assertIsNone(q['older'])
        self.assertEqual({p['threads'][0]['message']['id'],q['threads'][0]['message']['id']},{root['id'],older['id']})
        edge=next(t for t in p['threads']+q['threads'] if t['message']['id']==root['id']);self.assertEqual(edge['replies'],2);self.assertEqual(edge['last']['id'],last['id'])
        self.assertEqual(self.search(channel='bulk-0502')['threads'][0]['message']['id'],root['id'])
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'needle','channel':'secret'}))['status'],404)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'other','before':cursor}))['status'],400)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'needle','before':'tampered'}))['status'],400)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'needle','label':'unsupported'}))['status'],501)
        self.assertEqual(self.search('needle OR impossible')['threads'],[])
        # Revoke all channel permissions without changing actor identity.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=?",(self.ws,));self.assertEqual(self.search()['threads'],[])
        self.assertIsNone(self.search()['older'])
class PgSearch(Search):
    def setUp(self):
        import psycopg
        sys.path.insert(0,str(ROOT/'tests/d2'));from fixture import cluster
        mgr=cluster(os.environ['B5_PG_NATIVE']);self.pg,self.datadir=mgr.__enter__();self.addCleanup(mgr.__exit__,None,None,None)
        # TCP port may bind before actual PostgreSQL authentication is ready.
        # Retry only explicit fixture startup error; no product action retry.
        for attempt in range(30):
            try:
                with self.conn() as db:self.assertEqual(Path(db.execute("SHOW data_directory").fetchone()[0]).resolve(),self.datadir.resolve())
                break
            except psycopg.OperationalError as e:
                if "the database system is starting up" not in str(e) or attempt==29:raise
                time.sleep(.1)
        super().setUp()
    def conn(self):
        import psycopg
        c=self.pg
        return psycopg.connect(host=c['host'],hostaddr=c['hostaddr'],port=c['port'],dbname=c['database'],user=c['user'],password=c['password'],sslmode='verify-full',sslrootcert=c['ca'],channel_binding='require',autocommit=True,connect_timeout=3)
    def sql(self,s,params=()):
        with self.conn() as db:
            self.assertEqual(Path(db.execute('SHOW data_directory').fetchone()[0]).resolve(),self.datadir.resolve())
            r=db.execute(s.replace('?','%s'),params);return r.fetchall() if r.description else []
    def many(self,s,rows):
        with self.conn() as db,db.cursor() as c:c.executemany(s.replace('?','%s'),rows)
if __name__=='__main__':
    cls=PgSearch if os.environ.get('B5_PG_NATIVE') else Search
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([cls('test_b5_501_authorized_ties_hidden_revoked_and_no_count')])).wasSuccessful())
