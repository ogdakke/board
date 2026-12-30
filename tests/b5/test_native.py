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
        return self.req(self.base+'/threads?'+urlencode({'text':text,**query},doseq=True))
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
        p=self.search(limit=1);self.assertEqual(p['threads'][0]['message']['id'],rev['id']);self.assertIsInstance(p['older'],str);self.assertEqual(set(p),{'threads','older','cursor'})
        cursor=p['older']
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND actor_id=?",(self.ws,self.owner))
        p=self.search(limit=1,before=cursor);self.assertEqual(len(p['threads']),1);cursor=p['older']
        q=self.search(limit=1,before=cursor);self.assertEqual(len(q['threads']),1);self.assertIsNone(q['older'])
        self.assertEqual([p['threads'][0]['message']['id'],q['threads'][0]['message']['id']],[older['id'],root['id']])
        edge=next(t for t in p['threads']+q['threads'] if t['message']['id']==root['id']);self.assertEqual(edge['replies'],2);self.assertEqual(edge['last']['id'],last['id'])
        self.assertEqual(self.search(channel='bulk-0502')['threads'][0]['message']['id'],root['id'])
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'needle','channel':'secret'}))['status'],404)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'other','before':cursor}))['status'],400)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'needle','before':'tampered'}))['status'],400)
        self.assertEqual(self.search(label='missing')['threads'],[])
        self.assertEqual(self.search('needle OR impossible')['threads'],[])
        # Revoke all channel permissions without changing actor identity.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=?",(self.ws,));self.assertEqual(self.search()['threads'],[])
        self.assertIsNone(self.search()['older'])
    def test_literal_filters_same_message_and_subtree(self):
        for path in ('project/api','project/ui','projectish'):
            self.req(self.base+'/channels',{'path':path})
        actor=self.req('/api/session')['actor']['id']
        self.sql("UPDATE actors SET handle='tester' WHERE actor_id=?",(actor,))
        post=self.base+'/messages'
        first=self.req(post,{'channel':'project/api','text':'Crème Brûlée 100%_MATCH @[unknown/sub] @UnknownTyped `@notprose`','labels':{'kind':'issue'}})['message']
        second=self.req(post,{'re':first['id'],'text':'more match','labels':{'status':'done'}})['message']
        other=self.req(post,{'channel':'project/ui','text':'100%_MATCH','labels':{'kind':'issue','status':'done'}})['message']
        excluded=self.req(post,{'channel':'projectish','text':'100%_MATCH','labels':{'kind':'issue','status':'done'}})['message']
        ids=lambda result:[t['message']['id'] for t in result['threads']]
        self.assertEqual(ids(self.search('RÈME BRÛ')), [first['id']])
        self.assertEqual(set(ids(self.search('%_match',channel='project/'))),{first['id'],other['id']})
        self.assertEqual(ids(self.search('%_match',channel='project/api')), [first['id']])
        self.assertEqual(ids(self.search('100XXMATCH')), [])
        self.assertEqual(ids(self.search('100%_match',channel='project/',label=['kind=issue','status=done'])),[other['id']])
        self.assertEqual(ids(self.search('more match',channel='project/',label=['kind=issue','status=done'])),[first['id']])
        self.assertEqual(ids(self.search('CREME')),[])
        self.assertEqual(ids(self.search('100%_match',channel='project/',by='TESTER',mentions='unknown/')),[first['id']])
        self.assertEqual(ids(self.search('100%_match',mentions='unknowntyped')),[first['id']])
        self.sql("UPDATE actors SET handle='unknowntyped' WHERE actor_id=?",(actor,))
        self.assertEqual(ids(self.search('100%_match',mentions=actor)),[first['id']])
        self.sql("UPDATE actors SET handle='tester' WHERE actor_id=?",(actor,))
        self.assertEqual(ids(self.search('100%_match',mentions='notprose')),[])
        self.assertEqual(ids(self.search('more match',re=second['id'],by='me',**{'from':'board'})),[first['id']])
        self.assertEqual(ids(self.search('more match',re=second['id'],**{'from':'other'})),[])
        self.assertEqual(ids(self.search('more match',re=first['id'])),[first['id']])
        rows=self.sql("SELECT term,exact FROM search_mentions WHERE workspace_id=? AND message_id=? ORDER BY term",(self.ws,first['id']))
        self.assertEqual(rows,[('unknown/sub',True),('unknowntyped',False)])
        self.assertEqual(self.sql("SELECT count(*) FROM mentions WHERE workspace_id=? AND message_id=?",(self.ws,first['id']))[0][0],0)
        # Newest matching activity is on the other thread even when the
        # first has a newer unrelated reply. Assert exact timestamps.
        self.sql("UPDATE messages SET created_ms=10 WHERE workspace_id=? AND message_id=?",(self.ws,first['id']))
        self.sql("UPDATE messages SET created_ms=30 WHERE workspace_id=? AND message_id=?",(self.ws,other['id']))
        self.sql("UPDATE messages SET created_ms=50 WHERE workspace_id=? AND message_id=?",(self.ws,second['id']))
        page=self.search('100%_match',channel='project/',limit=1)
        self.assertEqual(ids(page),[other['id']])
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'100%_match','channel':'project/','before':page['older'],'by':'me'}))['status'],400)
        tail=self.search('100%_match',channel='project/',before=page['older'],limit=1)
        self.assertEqual(ids(tail),[first['id']]);self.assertIsNone(tail['older'])
        self.assertEqual(tail['threads'][0]['last']['id'],second['id'])
        self.assertEqual(set(ids(self.req(self.base+'/threads?channel=project%2F'))),{first['id'],other['id']})
        # Exact channel denial and subtree future-only filter reveal no hidden match.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='project/ui'",(self.ws,))
        self.assertEqual(ids(self.search('100%_match',channel='project/')),[first['id']])
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':'match','channel':'project/ui'}))['status'],404)
        self.req(post+'/'+first['id']+'/edit',{'text':'Changed literal ÉCHO @newtyped','revision':first['revision']})
        self.assertEqual(ids(self.search('100%_match',channel='project/')),[])
        self.assertEqual(ids(self.search('ÉCHO',mentions='newtyped')),[first['id']])
        self.assertEqual(ids(self.search('ÉCHO',mentions='unknown/')),[])
        self.assertEqual(self.sql("SELECT term FROM search_mentions WHERE message_id=?",(first['id'],)),[('newtyped',)])
        self.req(post+'/'+first['id']+'/delete',{})
        self.assertEqual(self.sql("SELECT term FROM search_mentions WHERE message_id=?",(first['id'],)),[])
        self.assertEqual(ids(self.search('ÉCHO')),[])
    def test_active_after_exact_and_subtree_with_cursor(self):
        for path in ('work/main','work/sub/api','work/sub/hidden'):
            self.req(self.base+'/channels',{'path':path})
        post=self.base+'/messages'
        def make(channel,text):
            return self.req(post,{'channel':channel,'text':text})['message']['id']
        word='forward-proof'
        older=make('work/sub/api',word+' older')
        anchor=make('work/main','anchor only')
        a=make('work/main',word+' A')
        b=make('work/sub/api',word+' B')
        r=self.req(post,{'re':a,'text':'unrelated activity'})['message']['id']
        hidden=make('work/sub/hidden',word+' hidden')
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='work/sub/hidden'",(self.ws,))
        # Sequence ordering stands even when wall-clock timestamps tie.
        for mid in (anchor,a,b,r,hidden):self.sql("UPDATE messages SET created_ms=50 WHERE message_id=?",(mid,))
        ids=lambda result:[t['message']['id'] for t in result['threads']]
        page=self.search(word,after=anchor)
        self.assertEqual(ids(page),[b,a]);self.assertEqual(set(page),{'threads','cursor'})
        first=self.search(word,after=anchor,limit=1)
        self.assertEqual(ids(first),[b])
        tail=self.search(word,after=first['cursor'],limit=1)
        self.assertEqual(ids(tail),[a])
        empty=self.search(word,after=tail['cursor'])
        self.assertEqual(ids(empty),[])
        sub=self.search(word,after=anchor,channel='work/sub/')
        self.assertEqual(ids(sub),[b]);self.assertNotIn(older,ids(sub));self.assertNotIn(hidden,ids(sub))
        self.assertEqual(ids(self.search(word,channel='work/main',after=anchor)),[a])
        self.assertEqual(ids(self.search(word+'missing',after=anchor)),[])
        self.req(post,{'re':a,'text':'new unrelated again'})
        self.req(post,{'re':b,'text':'new unrelated again'})
        more=self.search(word,channel='work/sub/',after=sub['cursor'])
        self.assertEqual(ids(more),[b])
        self.assertEqual(ids(self.search(word,channel='work/sub/',after=more['cursor'])),[])
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':word,'after':sub['cursor'],'channel':'work/main'}))['status'],400)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':word,'after':'tampered','channel':'work/sub/'}))['status'],404)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':word,'after':anchor,'before':'wrong'}))['status'],400)
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':word,'after':hidden,'channel':'work/sub/'}))['status'],404)
        # A normal backward page supplies a synchronized activity cursor
        # even when there were no matches. Read newly created work after it.
        old=self.search('brand-new-active')
        fresh=make('work/main','brand-new-active')
        self.assertEqual(ids(self.search('brand-new-active',after=old['cursor'])),[fresh])
        # Synthetic retention-floor fixture: a stale cursor may not silently
        # skip a gap. This is a query check, not event-stream execution.
        head=self.sql("SELECT last_seq FROM stream_heads WHERE workspace_id=?",(self.ws,))[0][0]
        self.sql("DELETE FROM events WHERE workspace_id=? AND seq<=?",(self.ws,head))
        self.sql("UPDATE stream_heads SET retention_floor=? WHERE workspace_id=?",(head,self.ws))
        self.assertEqual(self.raw(self.base+'/threads?'+urlencode({'text':word,'after':first['cursor']}))['status'],400)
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
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([cls('test_b5_501_authorized_ties_hidden_revoked_and_no_count'),cls('test_literal_filters_same_message_and_subtree'),cls('test_active_after_exact_and_subtree_with_cursor')])).wasSuccessful())
