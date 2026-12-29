"""Actual M4 named tool fixture on native TLS PostgreSQL, no SQLite fallback."""
import importlib.util,os,sys,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[2]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
argv=sys.argv.copy()
base=module("m4_sqlite_tests",Path(__file__).with_name("test_native.py"))
sys.argv=argv.copy()
pg=module("a5_pg_fixture",root/"tests/a5/durable/pg_native.py")
class PgTools(base.NativeTools):
    connect=pg.PgOAuth.connect
    call=pg.PgOAuth.call
    sql=pg.PgOAuth.sql
    def setUp(self):
        pg.PgOAuth.setUp(self)
        self.wire=[]
if __name__=="__main__":
    with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgTools.cfg=cfg;PgTools.data=Path(data)
        tests=unittest.TestSuite(PgTools(n) for n in ("test_scoped_discovery_post_thread_provenance","test_actual_delegated_task_claim_proof_and_revoke"))
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
