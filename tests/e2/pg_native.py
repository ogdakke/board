"""Identical native event replay tests against disposable PG18.7 TLS/SCRAM."""
import os,sys,unittest
from pathlib import Path
argv=sys.argv.copy()
import test_native as base
sys.argv=argv.copy()
pg=base.module("e2_pg_fixture",base.root/"tests/a5/durable/pg_native.py")
class PgEvents(base.NativeEvents):
    connect=pg.PgOAuth.connect
    call=pg.PgOAuth.call
    sql=pg.PgOAuth.sql
    def setUp(self):
        pg.PgOAuth.setUp(self)
        self.wire=[]
if __name__=="__main__":
    with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgEvents.cfg=cfg;PgEvents.data=Path(data)
        tests=unittest.TestSuite(PgEvents(n) for n in base.NAMES)
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
