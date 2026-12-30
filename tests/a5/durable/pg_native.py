"""Re-run the same native A5 integration suite on disposable PG18.7 TLS/SCRAM.
D3 guard verifies actual shipped v3 for every independent request. No user DSN,
no seeded bearer. Credentials supplied via the fixture process stdin only.
"""
import importlib.util,json,os,secrets,subprocess,sys,tempfile,unittest
from pathlib import Path
import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"tests/d2"))
from fixture import cluster
spec=importlib.util.spec_from_file_location("a5_sqlite_tests",Path(__file__).with_name("test_native.py"))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
fixture=base.fixture

class PgOAuth(base.DurableOAuth):
    cfg=None
    data=None
    def connect(self,admin=False,dbname=None):
        c=self.cfg if admin else self.pg
        return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=dbname or c["database"],user=c["user"],password=c["password"],
            sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",options="-c search_path=public",autocommit=True,connect_timeout=3)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"unused.sqlite"
        role="a5owner_"+secrets.token_hex(5)
        name="a5db_"+secrets.token_hex(5)
        password=secrets.token_urlsafe(36)
        self.pg=dict(self.cfg,user=role,database=name,password=password)
        with self.connect(admin=True) as db:
            self.assertEqual(Path(db.execute("SHOW data_directory").fetchone()[0]).resolve(),self.data.resolve())
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name),sql.Identifier(role)))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
        def cleanup():
            with self.connect(admin=True) as db:
                db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
                db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        self.addCleanup(cleanup)
        self.assert_ok(self.call("init"))
        self.assertEqual(self.sql("SELECT version,driver FROM schema_migrations ORDER BY version"),[(1,"postgres"),(2,"postgres"),(3,"postgres"),(4,"postgres")])
        self.assertFalse(self.db.exists())
    def call(self,action,**kw):
        payload=json.dumps(dict(action=action,config=fixture.CONFIG,mcp_helper=base.HELPER,pg=self.pg,**kw))
        p=subprocess.run([fixture.BIN,str(self.db),fixture.PYTHON,fixture.HELPER],input=payload,text=True,capture_output=True,timeout=70)
        for secret in (self.pg["password"],self.cfg["password"],fixture.CONFIG["clientSecret"],fixture.CONFIG["sessionKey"]):
            self.assertNotIn(secret,p.stdout+p.stderr)
        self.assertEqual(p.returncode,0,"native PG process failed (no credential output shown)")
        self.assertFalse(self.db.exists(),"PG request must never fall back to SQLite")
        return json.loads(p.stdout)
    def sql(self,statement,params=()):
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT current_database(),current_user").fetchone(),(self.pg["database"],self.pg["user"]))
            if statement=="INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)":
                statement=statement[:-2]+"TRUE)"
            r=db.execute(statement.replace("?","%s"),params)
            return r.fetchall() if r.description else []
    def test_native_pg_verified_locks_and_credential_revoke(self):
        h,ws,g,ch=self.setup_grant()
        token,_,_=self.issue(h,ws,g)
        self.assertEqual(self.auth(token,ws,ch)["actor"],"agent-a")
        # Actual bearer persisted only digest and linked credential, never raw.
        self.assertNotIn(token,str(self.sql("SELECT * FROM credentials")))
        self.assertNotIn(token,str(self.sql("SELECT * FROM mcp_oauth_access")))
        # Require the same actual native PG workspace+identity barrier when an
        # operation uses the opaque proof; the fixture mcp_auth now exercises
        # write_authorized and in-transaction A4 permit, not a seeded bearer.
        self.assertTrue(self.sql("SELECT current_setting('server_version_num')::integer >= 180000")[0][0])
        self.assertEqual(self.auth(token,ws,ch,operation="channel.read")["actor"],"agent-a")
        cid=self.auth(token,ws,ch)["credential"]
        self.assertTrue(self.assert_ok(self.admin("revoke_credential",h,ws,grant=g,credential_id=cid))["changed"])
        self.assertIsNone(self.auth(token,ws,ch)["actor"])
        token,_,_=self.issue(h,ws,g)
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        self.assertIsNone(self.auth(token,ws,ch)["actor"])

if __name__=="__main__":
    with cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgOAuth.cfg=cfg;PgOAuth.data=Path(data)
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(PgOAuth)
        if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():raise SystemExit(1)
