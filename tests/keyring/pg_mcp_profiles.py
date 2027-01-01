"""Profile MCP profile tests against isolated real PostgreSQL 18.7 TLS."""
import importlib.util,json,os,secrets,sys,tempfile,unittest
from pathlib import Path
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tests/d2"))
from fixture import cluster
spec=importlib.util.spec_from_file_location("keyring_mcp_profiles",Path(__file__).with_name("test_mcp_profiles.py"))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
m4=base.m4;a5=base.a5;fixture=a5.fixture
class PgProfileMcp(base.ProfileMcp):
    cfg=None;data=None
    def connect(self,admin=False):
        c=self.cfg if admin else self.pg
        return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],
            sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",options="-c search_path=public",autocommit=True,connect_timeout=3)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"unused.sqlite"
        self.wire=[]
        role="keyringmcp_"+secrets.token_hex(5);name="keyringmcpdb_"+secrets.token_hex(5);password=secrets.token_urlsafe(36)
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
        r=self.call("init")
        self.assertIsNone(r["error"],r["error"])
        self.assertFalse(self.db.exists())
    def call(self,action,**kw):
        payload=json.dumps(dict(action=action,config=fixture.CONFIG,mcp_helper=a5.HELPER,pg=self.pg,**kw))
        import subprocess
        p=subprocess.run([fixture.BIN,str(self.db),fixture.PYTHON,fixture.HELPER],input=payload,text=True,capture_output=True,timeout=70)
        for secret in (self.pg["password"],self.cfg["password"],fixture.CONFIG["clientSecret"],fixture.CONFIG["sessionKey"]):
            self.assertNotIn(secret,p.stdout+p.stderr)
        self.assertEqual(p.returncode,0,"native PG process failed (no credential output shown)")
        self.assertFalse(self.db.exists(),"PG request must never fall back to SQLite")
        return json.loads(p.stdout)
    def sql(self,s,params=()):
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT current_database(),current_user").fetchone(),(self.pg["database"],self.pg["user"]))
            r=db.execute(s.replace("?","%s"),params);return r.fetchall() if r.description else []
if __name__=="__main__":
    with cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgProfileMcp.cfg=cfg;PgProfileMcp.data=Path(data)
        names=[n for n in base.ProfileMcp.__dict__ if n.startswith("test_")]
        suite=unittest.TestSuite(PgProfileMcp(n) for n in sorted(names))
        if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():raise SystemExit(1)
