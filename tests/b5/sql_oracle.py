"""Exercise the exact B5 relational query and V6 governance SQL on SQLite/PG.
This is a SQL oracle, not the native Blood/HTTP test. No production data.
"""
import json,re,sqlite3,unittest,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def statements(p,fn='initial_schema'):
    body=p.read_text().split(f'pub fn {fn}()',1)[1]
    return [json.loads(x) for x in re.findall(r'^        (".*")[,]?$',body,re.M)]

def one_fragment(body,start):
    matches=re.findall(r'sql"('+start+r'[^"]*)"',body)
    assert len(matches)==1, start
    return matches[0]

def interpolate(q,token,fragment,count):
    assert q.count(token)==count, token
    return q.replace(token,fragment)

def human_governance_query():
    # Expand exactly the native human authorization query fragments, including
    # both rank comparisons. Test-only bind parameters resolve the user branch
    # of board_channels_for, not an approximation or an unrestricted fallback.
    source=(ROOT/'src/db/sqlite/board_grants.blood').read_text()
    rules,tail=source.split('priv fn board_matching_rules(',1)[1].split('priv fn board_channels_for(',1)
    channels,human=tail.split('priv fn board_human_read_channels(',1)
    assert 'board_channels_for(scope,"user",user_id,1i64)' in human.split('priv fn board_grant_channels(',1)[0]
    assert 'let group=if kind=="user" {"all-users"}' in channels
    assert 'let admission=if kind=="user" {sql"1=1"}' in channels
    matching=one_fragment(rules,'SELECT r.workspace_id,')
    q=one_fragment(channels,'SELECT c.channel_id FROM channels c JOIN ')
    q=interpolate(q,'${board_matching_rules(scope,kind,key,group)}',matching,2)
    return interpolate(q,'${admission}','1=1',1)

def query(pg=False,channel=False):
    src=(ROOT/'src/db/sqlite/search.blood').read_text()
    body=src.split('pub fn search_human_threads(',1)[1]
    queries=re.findall(r'select<ThreadSummaryRow>\(scope,sql"(WITH matched.*?)"\)\?',body)
    assert len(queries)==2
    q=queries[0 if pg else 1]
    q=interpolate(q,'${board_human_read_channels(scope,user_id)}',human_governance_query(),1)
    assert '${' not in q, 'unexpanded native SQL fragment'
    if pg:q=re.sub(r'\$([a-zA-Z_]+)',r'%(\1)s',q)
    return q

def binds(after=(2**63-1,''),limit=50,channel=''):
    return dict(user_id='u',actor_id='a',ws='w',channel_id=channel,literal_terms=TOKEN,before_older=after[0],before_equal=after[0],before_id=after[1],all_channels=int(not channel),limit=limit,kind='user',group='all-users',key='u',required=1)

def install_v6(db,backend):
    # Apply the real immutable V6 board-governance tables and backfill after
    # the fixture workspaces exist. Earlier grant migrations do not participate
    # in this signed-human SQL projection.
    for st in statements(ROOT/f'src/db/{backend}/board_grant_schema.blood','board_grants_migration'):
        db.execute(st)

def exercise_governance(test):
    db=test.db
    db.execute("INSERT INTO board_grants(workspace_id,grant_id) VALUES('w','named')")
    db.execute("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES('w','named','user','u')")
    db.execute("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES('w','named','channel501',0,0)")
    # This otherwise admitted private-ACL member is denied by a named exact
    # rule. The higher-ranking hidden match must not consume the first page.
    test.assertEqual(test.page(limit=1),[('root500',3,'last500',130)])
    test.assertEqual(test.page(channel='channel501'),[])
    db.execute("UPDATE board_grant_can SET permissions=1,written=1 WHERE workspace_id='w' AND grant_id='named'")
    test.assertEqual(test.page(limit=1),[('root501',0,'root501',999)])
    # No implicit wildcard bypass after the default group admission is removed.
    db.execute("DELETE FROM board_grant_principals WHERE workspace_id='w' AND grant_id='default' AND kind='all-users'")
    test.assertEqual(test.page(),[('root501',0,'root501',999)])
    test.assertEqual(test.page(channel='channel500'),[])
TOKEN='t'+b'needle'.hex()
class SqliteOracle(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        for s in statements(ROOT/'src/db/sqlite/schema.blood'):self.db.execute(s)
        d=self.db
        d.executemany('INSERT INTO workspaces VALUES(?,?,?,0)',[('w','w','W'),('other','other','Other')])
        install_v6(d,'sqlite')
        d.execute("INSERT INTO users VALUES('u',1,'U')");d.execute("INSERT INTO actors VALUES('a','human','u','a','A',NULL,1)")
        d.execute("INSERT INTO memberships VALUES('w','u','mem','owner',1)")
        d.execute("INSERT INTO credentials VALUES('cred','a','browser-session','https://fixture.invalid','[]',999999,NULL,'digest',NULL,NULL)")
        for i in range(503):
            c=f'channel{i:03}'
            d.execute('INSERT INTO channels VALUES(?,?,?,0,?)',('w',c,c,'restricted' if i>=501 else 'workspace'))
            self.add('w',c,f'root{i:03}',None,100 if i<501 else 999)
        d.execute("INSERT INTO channel_access VALUES('w','channel501','a')")
        d.execute("INSERT INTO channels VALUES('other','channel500','foreign',0,'workspace')")
        self.add('other','channel500','foreign',None,9999)
        self.add('w','channel500','reply500','root500',110)
        self.add('w','channel500','reply500b','root500',120)
        self.add('w','channel500','last500','root500',130,token='t'+b'other'.hex())
    def add(self,ws,c,id,root,ms,token=TOKEN):
        d=self.db
        d.execute('INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,actor_id,credential_id,text,created_ms) VALUES(?,?,?,?,?,?,?,?,?)',(ws,id,c,root or id,root,'a','cred','fixture text',ms))
        n=d.execute('INSERT INTO search_documents(workspace_id,channel_id,message_id,terms,updated_ms) VALUES(?,?,?,?,?)',(ws,c,id,token,ms)).lastrowid
        d.execute('INSERT INTO search_fts(rowid,terms) VALUES(?,?)',(n,token))
    def page(self,after=(2**63-1,''),limit=50,channel=''):
        return self.db.execute(query(channel=bool(channel)),binds(after,limit,channel)).fetchall()
    def test_all_501_and_hidden_tenant_and_cursor(self):
        all_rows=[];after=(2**63-1,'')
        while True:
            p=self.page(after)
            if not p:break
            all_rows.extend(p);after=(p[-1][3],p[-1][2])
        self.assertEqual(len(all_rows),502)
        self.assertEqual(len({x[0] for x in all_rows}),502)
        self.assertEqual(all_rows[:2],[('root501',0,'root501',999),('root500',3,'last500',130)])
        self.assertNotIn('foreign',{x[0] for x in all_rows});self.assertNotIn('root502',{x[0] for x in all_rows})
        self.assertEqual(self.page(channel='channel500'),[('root500',3,'last500',130)])
        self.assertEqual(self.page(channel='channel502'),[])
        self.db.execute("DELETE FROM channel_access WHERE workspace_id='w' AND channel_id='channel501'")
        self.assertEqual(self.page(limit=1),[('root500',3,'last500',130)])
        self.db.execute("UPDATE memberships SET active=0 WHERE workspace_id='w'")
        self.assertEqual(self.page(),[])
    def test_v6_governance_before_limit(self):
        exercise_governance(self)
    def test_index_used_and_deleted_match(self):
        plan=self.db.execute('EXPLAIN QUERY PLAN '+query(),binds()).fetchall()
        self.assertTrue(any('VIRTUAL TABLE INDEX' in str(x) and 'M' in str(x) for x in plan),plan)
        self.db.execute("UPDATE messages SET deleted=1,text='' WHERE workspace_id='w' AND message_id='root501'")
        # Even deliberately stale corrupt fixture index cannot show tombstone.
        self.assertEqual(self.page(limit=1),[('root500',3,'last500',130)])
class PgOracle(unittest.TestCase):
    def setUp(self):
        import psycopg
        src=Path(os.environ["B5_PG_SOURCE"])
        sys.path.insert(0,str(src/"tests/d2"));from fixture import cluster
        mgr=cluster(os.environ["B5_PG_NATIVE"]);c,data=mgr.__enter__();self.addCleanup(mgr.__exit__,None,None,None)
        self.db=psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",autocommit=True);self.addCleanup(self.db.close)
        self.assertEqual(Path(self.db.execute("SHOW data_directory").fetchone()[0]).resolve(),data.resolve())
        for st in statements(src/"src/db/postgres/schema.blood"):self.db.execute(st)
        d=self.db
        d.execute("INSERT INTO workspaces VALUES('w','w','W',0),('other','other','Other',0)")
        install_v6(d,"postgres")
        d.execute("INSERT INTO users VALUES('u',TRUE,'U')");d.execute("INSERT INTO actors VALUES('a','human','u','a','A',NULL,TRUE)")
        d.execute("INSERT INTO memberships VALUES('w','u','mem','owner',TRUE)")
        d.execute("INSERT INTO credentials VALUES('cred','a','browser-session','https://fixture.invalid','[]',999999,NULL,'digest',NULL,NULL)")
        for i in range(503):
            c=f"channel{i:03}"
            d.execute("INSERT INTO channels VALUES(%s,%s,%s,0,%s)",("w",c,c,"restricted" if i>=501 else "workspace"))
            self.add("w",c,f"root{i:03}",None,100 if i<501 else 999)
        d.execute("INSERT INTO channel_access VALUES('w','channel501','a')")
        d.execute("INSERT INTO channels VALUES('other','channel500','foreign',0,'workspace')")
        self.add("other","channel500","foreign",None,9999)
        self.add("w","channel500","reply500","root500",110);self.add("w","channel500","reply500b","root500",120)
        self.add("w","channel500","last500","root500",130,token="t"+b"other".hex())
    def add(self,ws,c,id,root,ms,token=TOKEN):
        self.db.execute("INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,actor_id,credential_id,text,created_ms) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",(ws,id,c,root or id,root,"a","cred","fixture text",ms))
        self.db.execute("INSERT INTO search_documents(workspace_id,channel_id,message_id,terms,updated_ms) VALUES(%s,%s,%s,%s,%s)",(ws,c,id,token,ms))
    def page(self,after=(2**63-1,""),limit=50,channel=""):
        return self.db.execute(query(pg=True,channel=bool(channel)),binds(after,limit,channel)).fetchall()
    def test_pg_502_visible_ranked_and_revocation(self):
        out=[];after=(2**63-1,"")
        while True:
            p=self.page(after)
            if not p:break
            out.extend(p);after=(p[-1][3],p[-1][2])
        self.assertEqual(len(out),502);self.assertEqual(len({x[0] for x in out}),502)
        self.assertEqual(out[:2],[("root501",0,"root501",999),("root500",3,"last500",130)])
        self.assertNotIn("foreign",{x[0] for x in out});self.assertNotIn("root502",{x[0] for x in out})
        self.assertEqual(self.page(channel="channel500"),[("root500",3,"last500",130)])
        self.assertEqual(self.page(channel="channel502"),[])
        self.db.execute("DELETE FROM channel_access WHERE workspace_id='w' AND channel_id='channel501'")
        self.assertEqual(self.page(limit=1),[("root500",3,"last500",130)])
        self.db.execute("UPDATE memberships SET active=FALSE WHERE workspace_id='w'");self.assertEqual(self.page(),[])
    def test_pg_v6_governance_before_limit(self):
        exercise_governance(self)
    def test_pg_gin_and_deleted_match(self):
        # Small fixture planner may choose a scoped index; independently prove
        # the same literal predicate can use the actual GIN index.
        self.db.execute("SET enable_seqscan=off")
        plan=self.db.execute("EXPLAIN SELECT message_id FROM search_documents WHERE search_vector @@ plainto_tsquery('simple'::regconfig,%s)",(TOKEN,)).fetchall()
        self.assertTrue(any("Bitmap Index Scan" in x[0] for x in plan),plan)
        self.db.execute("UPDATE messages SET deleted=TRUE,text='' WHERE workspace_id='w' AND message_id='root501'")
        self.assertEqual(self.page(limit=1),[("root500",3,"last500",130)])
if __name__=="__main__":
    classes=(PgOracle,) if os.environ.get("B5_PG_NATIVE") else (SqliteOracle,)
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in classes)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
