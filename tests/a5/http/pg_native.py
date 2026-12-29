"""Same native HTTP OAuth suite against isolated actual PG18.7 TLS/SCRAM."""
import importlib.util,json,os,secrets,sys,tempfile,unittest
from pathlib import Path
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/"tests/d2"))
from fixture import cluster
spec=importlib.util.spec_from_file_location("a5_http_tests",Path(__file__).with_name("test_native.py"))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
class PgHttpOAuth(base.HttpOAuth):
    cfg=None;data=None
    def connect(self,admin=False):
        c=self.cfg if admin else self.pg
        return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],
            sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",options="-c search_path=public",autocommit=True,connect_timeout=3)
    def open_db(self):
        super().open_db()
        role="a5http_"+secrets.token_hex(5);name="a5httpdb_"+secrets.token_hex(5);password=secrets.token_urlsafe(36)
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
    def extra_config(self):return dict(pg=self.pg)
    def secrets(self):return [self.pg["password"],self.cfg["password"]]
    def call(self,*args,**kw):
        r=super().call(*args,**kw);self.assertFalse(self.db.exists(),"no SQLite fallback");return r
    def sql(self,s,params=()):
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT current_database(),current_user").fetchone(),(self.pg["database"],self.pg["user"]))
            if s=="INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)":s=s[:-2]+"TRUE)"
            r=db.execute(s.replace("?","%s"),params);return r.fetchall() if r.description else []
if __name__=="__main__":
    with cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgHttpOAuth.cfg=cfg;PgHttpOAuth.data=Path(data)
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(PgHttpOAuth)
        if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():raise SystemExit(1)
