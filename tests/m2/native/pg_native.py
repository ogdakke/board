"""Identical real TCP MCP worker tests on disposable PG18.7 TLS/SCRAM."""
import os,sys,unittest
from pathlib import Path
argv=sys.argv.copy()
# The A2 fixture consumes its command line when imported; restore for PG.
import test_native as base
sys.argv=argv.copy()
pg=base.module("m2_pg_fixture",base.root/"tests/a5/durable/pg_native.py")
class PgMcp(base.NativeMcp):
    connect=pg.PgOAuth.connect
    call=pg.PgOAuth.call
    sql=pg.PgOAuth.sql
    def setUp(self):
        pg.PgOAuth.setUp(self)
        self.wire=[]
if __name__=="__main__":
    with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg,data):
        PgMcp.cfg=cfg;PgMcp.data=Path(data)
        tests=unittest.TestSuite(PgMcp(n) for n in base.NAMES)
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
