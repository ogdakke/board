#!/usr/bin/env python3
"""Disposable PostgreSQL 18.7 TLS/SCRAM fixture with independent privileged read-only transaction.
No external DSN accepted; credentials generated privately, never emitted as evidence.
The existing D2 fixture controls TLS-only pg_hba and loopback listener.
"""
import contextlib, secrets, sys
from urllib.parse import quote, urlencode

@contextlib.contextmanager
def fixture(repo, native):
    import psycopg
    from psycopg import sql
    sys.path.insert(0,str(repo/'tests/d2'))
    from fixture import cluster
    with cluster(native) as (admin,_):
        def connect(c):
            return psycopg.connect(host=c['host'],hostaddr=c['hostaddr'],port=c['port'],dbname=c['database'],user=c['user'],password=c['password'],sslmode='verify-full',sslrootcert=c['ca'],channel_binding='require',autocommit=True,connect_timeout=5)
        rt=dict(admin,user='f14_runtime',database='f14_fixture',password=secrets.token_urlsafe(36))
        ro=dict(admin,database=rt['database'])
        with connect(admin) as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(rt['user']),sql.Literal(rt['password'])))
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(rt['database']),sql.Identifier(rt['user'])))
            db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(rt['database'])))
            assert db.execute("SELECT count(*) FROM pg_authid WHERE rolname='f14_runtime' AND rolpassword LIKE 'SCRAM-SHA-256$%' AND NOT rolsuper").fetchone()==(1,)
        # C4 rejects non-owner DB/table ACLs; use an independent privileged
        # fixture admin in explicitly read-only snapshots, not an ACL grant.
        dsn='postgresql://'+quote(rt['user'],safe='')+':'+quote(rt['password'],safe='')+'@'+rt['host']+':'+str(rt['port'])+'/'+rt['database']+'?'+urlencode({'hostaddr':rt['hostaddr'],'sslmode':'verify-full','sslrootcert':rt['ca']})
        @contextlib.contextmanager
        def reader():
            with connect(ro) as db:
                db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
                try:
                    tls,readonly,isolation,version,privileged,role=db.execute("SELECT s.ssl,current_setting('transaction_read_only'),current_setting('transaction_isolation'),current_setting('server_version_num')::int,(SELECT rolsuper FROM pg_roles WHERE rolname=current_user),current_user FROM pg_stat_ssl s WHERE s.pid=pg_backend_pid()").fetchone()
                    assert (tls,readonly,isolation,version,privileged,role)==(True,'on','repeatable read',180007,True,admin['user']), 'PG independent readback boundary failed'
                    class Read:
                        provenance={'serverVersion':version,'tls':tls,'channelBinding':'require','readOnly':readonly=='on','isolation':isolation,'independentPrivilegedObserver':privileged,'runtimeScramVerified':True}
                        def execute(self, query, params=()):
                            assert query.lstrip().upper().startswith('SELECT ')
                            return db.execute(query.replace('?','%s'),params)
                    yield Read()
                finally:db.execute('ROLLBACK')
        yield {'BOARD_DB_DRIVER':'postgres','BOARD_DB_URL':dsn},reader,(rt['password'],admin['password'])
