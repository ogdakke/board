"""Run the queue native tests on disposable native TLS PostgreSQL 18.7."""
import importlib.util, os, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

argv = sys.argv.copy()
base = module("queue_sqlite_tests", Path(__file__).with_name("test_native.py"))
sys.argv = argv.copy()
pg = module("queue_pg_fixture", ROOT / "tests/a5/durable/pg_native.py")

class PgQueue(base.QueueBase):
    connect = pg.PgOAuth.connect
    call = pg.PgOAuth.call
    sql = pg.PgOAuth.sql
    def setUp(self):
        pg.PgOAuth.setUp(self)
        self.wire = []

if __name__ == "__main__":
    with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg, data):
        PgQueue.cfg = cfg; PgQueue.data = Path(data)
        tests = unittest.TestSuite(PgQueue(n) for n in base.OWN_TESTS)
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
