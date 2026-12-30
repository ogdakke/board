"""Fingerprint all prior manifests on disposable stores, exercise only proposed SQL V11."""
from pathlib import Path
import sys,json,re,sqlite3
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/a5/refresh'))
from migration_fingerprints import digest,ddl,old,V3,pg_v3,cluster,psycopg
from v11_migration import seed_legacy,verify_migrated

def plan(driver):
    src=(ROOT/('src/db/migrate/migrate.blood' if driver=='sqlite' else 'src/db/migrate/postgres/runner.blood')).read_text()
    a,b=old(driver)
    v4=src.split('version: 4,',1)[1].split('statements:[',1)[1].split('],',1)[0]
    v4=[json.loads(line.strip().rstrip(',')) for line in v4.splitlines() if line.strip().startswith('"')]
    d=ROOT/'src/db'/driver
    projection=(ROOT/'src/db/searchnorm/projection.blood').read_text().split('if postgres {',1)[1].split('} else {')
    v8=[json.loads(line.strip().rstrip(',')) for line in projection[1 if driver=='sqlite' else 0].splitlines() if line.strip().startswith('"')]
    return [a,b,V3 if driver=='sqlite' else pg_v3(),v4,ddl(d/'grant_schema.blood'),ddl(d/'board_grant_schema.blood'),ddl(d/'schema_registry_schema.blood'),v8,ddl(d/'watch_schedule_schema.blood'),ddl(d/'profile_schema.blood'),ddl(d/'inbox_schema.blood')]

def check(db,driver,query):
    expected=(ROOT/('src/db/migrate/migrate.blood' if driver=='sqlite' else 'src/db/migrate/postgres/runner.blood')).read_text()
    for i,stmts in enumerate(plan(driver),1):
        if i==11: old_rows=seed_legacy(db,driver=='postgres')
        for q in stmts: db.execute(q)
        script=digest('board-migration/'+driver+'/v1',stmts)
        rows=db.execute(query).fetchall()
        cat=digest('board-'+('sqlite' if driver=='sqlite' else 'postgres18')+'-catalog/v1',[x for r in rows for x in r])
        if i<=10:
            assert script in expected,(driver,i,'script',script)
            assert cat in expected,(driver,i,'catalog',cat)
        else:
            verify_migrated(db,old_rows)
        print(driver,i,script,cat,len(rows),flush=True)

if __name__=='__main__':
    with sqlite3.connect(':memory:',isolation_level=None) as db:
        db.execute('PRAGMA foreign_keys=ON')
        check(db,'sqlite',"SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_' ORDER BY type COLLATE BINARY,name COLLATE BINARY,tbl_name COLLATE BINARY")
    raw=(ROOT/'src/db/migrate/postgres/catalog.blood').read_text()
    query=json.loads(re.search(r'priv const PG_CATALOG_SQL: str = ("[^\n]+")',raw).group(1))
    with cluster(sys.argv[1]) as (cfg,_):
        with psycopg.connect(host=cfg['host'],hostaddr=cfg['hostaddr'],port=cfg['port'],dbname=cfg['database'],user=cfg['user'],password=cfg['password'],sslmode='verify-full',sslrootcert=cfg['ca'],channel_binding='require',autocommit=True) as db:
            check(db,'postgres',query)
