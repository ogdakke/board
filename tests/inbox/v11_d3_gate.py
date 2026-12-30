"""Actual signed-catalog D3 V10→candidate V11 fixture; production manifest deliberately remains V10."""
import json,sqlite3,sys,subprocess,secrets,tempfile
from pathlib import Path
from v11_catalog import plan,cluster,psycopg,digest,ROOT
from v11_migration import seed_legacy,verify_migrated

def invoke(binary,args,expected=None,payload=None):
    child=subprocess.run([binary,*args],input=payload,capture_output=True,text=True,timeout=60)
    if payload is not None:
        password=json.loads(payload)['password']
        assert password not in child.stdout+child.stderr
    if expected is None:
        assert child.returncode!=0,(args,child.stdout,child.stderr)
    else:
        assert child.returncode==0 and child.stdout.strip()==expected,(args,child.returncode,child.stdout,child.stderr)

def checks(binary,driver,run,db):
    old_rows=seed_legacy(db,driver=='postgres')
    before=db.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version").fetchall()
    assert len(before)==10
    run('production-check','ok 10 0')
    run('v11-check')
    run('v11','ok 11 1')
    checksum=digest('board-migration/'+driver+'/v1',plan(driver)[10])
    assert db.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version").fetchall()==before+[(11,driver,checksum)]
    verify_migrated(db,old_rows)
    run('v11-check','ok 11 0')
    run('v11','ok 11 0')
    # No accidental active runtime migration: V10 checked gate rejects the
    # candidate database until reviewed service cutover explicitly selects it.
    run('production-check');run('production')
    print(driver,'native D3 exact V10→candidate V11 migration, preserved legacy, exact digest, V10 runtime rejects candidate PASS',flush=True)

binary,driver=sys.argv[1:3]
if driver=='sqlite':
    with tempfile.TemporaryDirectory(prefix='board-v11-d3-') as tmp:
        path=Path(tmp)/'board.sqlite'
        def run(action,expected=None): invoke(binary,[action,str(path)],expected)
        run('production','ok 10 10')
        with sqlite3.connect(path,isolation_level=None) as db:
            db.execute('PRAGMA foreign_keys=ON')
            checks(binary,driver,run,db)
            assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
else:
    from psycopg import sql
    with cluster(sys.argv[3]) as (cfg,_):
        def conn(database,user,password):
            return psycopg.connect(host=cfg['host'],hostaddr=cfg['hostaddr'],port=cfg['port'],dbname=database,user=user,password=password,sslmode='verify-full',sslrootcert=cfg['ca'],channel_binding='require',options='-c search_path=public',autocommit=True)
        role='v11fixtureowner';pw=secrets.token_urlsafe(36);database='v11fixture'
        with conn(cfg['database'],cfg['user'],cfg['password']) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(pw)))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database),sql.Identifier(role)))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
        def run(action,expected=None): invoke(binary,[],expected,json.dumps(dict(cfg,database=database,user=role,password=pw,action=action)))
        run('production','ok 10 10')
        with conn(database,role,pw) as db:
            checks(binary,driver,run,db)
