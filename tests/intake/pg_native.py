"""Run the Intake native tests on disposable native TLS PostgreSQL 18.7."""
import importlib.util, json, os, secrets, subprocess, sys, tempfile, unittest
from pathlib import Path
import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tests/d2"))
from fixture import cluster

argv=sys.argv.copy()
spec=importlib.util.spec_from_file_location("intake_sqlite_tests",Path(__file__).with_name("test_native.py"))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
sys.argv=argv.copy()

class PgIntake(base.Intake):
    cfg=None;data=None
    def connect(self,admin=False,dbname=None):
        c=self.cfg if admin else self.pg
        return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=dbname or c["database"],user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",autocommit=True,connect_timeout=3)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"unused.sqlite"
        role="intake_"+secrets.token_hex(5);name="intake_"+secrets.token_hex(5)
        password=secrets.token_urlsafe(36)
        self.pg=dict(self.cfg,user=role,database=name,password=password)
        with self.connect(admin=True) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name),sql.Identifier(role)))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
        def cleanup():
            with self.connect(admin=True) as db:
                db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
                db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        self.addCleanup(cleanup)
        super().setUp()
    def call(self,action="http",**kwargs):
        payload=json.dumps({"config":base.CONFIG,"cursor_key":base.base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("="),"action":action,"pg":self.pg,**kwargs})
        binary=getattr(self,"binary",base.BIN)
        p=subprocess.run([binary,str(self.db),base.PYTHON,base.HELPER],input=payload,capture_output=True,text=True,timeout=70)
        for secret in (self.pg["password"],self.cfg["password"],base.CONFIG["clientSecret"],base.CONFIG["sessionKey"]):
            self.assertNotIn(secret,p.stdout+p.stderr)
        self.assertEqual(p.returncode,0,"native PG process failed (no credential output shown)")
        self.assertFalse(self.db.exists(),"PG request must never fall back to SQLite")
        return json.loads(p.stdout)
    def sql(self,statement,params=()):
        with self.connect() as db:
            r=db.execute(statement.replace("?","%s"),params)
            return r.fetchall() if r.description else []
    def bulk_execute(self, statements):
        with self.connect() as db:
            for statement, params in statements:
                db.execute(statement.replace("?","%s"), params)

if __name__=="__main__":
    with cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgIntake.cfg=cfg;PgIntake.data=Path(data)
        tests=unittest.TestSuite(PgIntake(n) for n in unittest.defaultTestLoader.getTestCaseNames(base.Intake))
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
