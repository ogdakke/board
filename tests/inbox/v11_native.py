"""Private native V11 fixture. Pre-authored synthetic source rows, no producer/worker."""
from pathlib import Path
import json,sys,sqlite3,subprocess,tempfile
from v11_catalog import plan,cluster,psycopg,digest,ROOT
from v11_migration import seed_legacy

def prepare(db,driver):
    for batch in plan(driver)[:10]:
        for q in batch: db.execute(q)
    seed_legacy(db,driver=='postgres')
    yes,no=('TRUE','FALSE') if driver=='postgres' else ('1','0')
    db.execute(f"INSERT INTO users(user_id,active,display_name) VALUES('owner-u',{yes},'Fixture')")
    db.execute(f"INSERT INTO actors(actor_id,kind,user_id,handle,display_name,active) VALUES('owner-a','human','owner-u','owner','Fixture',{yes})")
    db.execute(f"INSERT INTO memberships(workspace_id,user_id,membership_id,role,active) VALUES('inbox-w','owner-u','om','owner',{yes})")
    db.execute("INSERT INTO delegations(workspace_id,grant_id,actor_id,owner_user_id,service_actor_id,scopes_json,expires_ms,revoked_ms) VALUES('inbox-w','grant-r','reader','owner-u',NULL,'[\"inbox:read\",\"inbox:write\"]',9223372036854775807,NULL)")
    db.execute("INSERT INTO grant_can_rules(workspace_id,grant_id,basis,pattern,anchor_id,permissions,level) VALUES('inbox-w','grant-r','path','*',NULL,63,3)")
    db.execute("INSERT INTO board_grants(workspace_id,grant_id) VALUES('inbox-w','default')")
    db.execute("INSERT INTO board_grant_principals VALUES('inbox-w','default','all-users','')")
    db.execute("INSERT INTO board_grant_principals VALUES('inbox-w','default','all-apps','')")
    db.execute("INSERT INTO board_grant_can VALUES('inbox-w','default','*',63,64)")
    db.execute("INSERT INTO actor_profiles VALUES('reader+bot','reader','bot',NULL)")
    db.execute("INSERT INTO workspace_profiles(workspace_id,profile_actor_id,handle,display_name,avatar) VALUES('inbox-w','reader+bot','bot','Bot',NULL)")
    for ch,path,visibility in [('sibling','ci-other','workspace'),('secret','ci/secret','restricted')]:
        db.execute(f"INSERT INTO channels(workspace_id,channel_id,path,visibility,created_ms) VALUES('inbox-w','{ch}','{path}','{visibility}',1)")
    for id,root,ch,clock in [('live','NULL','c',9),('live-a',"'live'",'c',10),('live-quiet',"'live'",'c',11),('live-b',"'live'",'c',12),('other-live','NULL','sibling',13),('secret-live','NULL','secret',14),('self-live','NULL','c',15)]:
        actor='reader' if id=='self-live' else 'writer'
        if actor=='reader':
            db.execute("INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,digest_or_issuer_ref) VALUES('reader-c','reader','local-cli','fixture','[]',999999,'fixture-reader')")
        cred='reader-c' if actor=='reader' else 'writer-c'
        db.execute(f"INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,actor_id,credential_id,text,created_ms) VALUES('inbox-w','{id}','{ch}',COALESCE({root},'{id}'),{root},'{actor}','{cred}','fixture',{clock})")
    # Source positions are fixture data, deliberately not emitted by actual
    # source capture, event append, replay, runtime, or a scheduler.
    db.execute("INSERT INTO mentions(workspace_id,message_id,actor_id) VALUES('inbox-w','live-b','reader+bot')")
    db.execute("INSERT INTO mentions(workspace_id,message_id,actor_id) VALUES('inbox-w','self-live','reader+bot')")

def run(binary,args):
    p=subprocess.run([binary],input=json.dumps(args),capture_output=True,text=True,timeout=60)
    if args.get('password'): assert args['password'] not in p.stdout+p.stderr
    assert p.returncode==0,(p.returncode,p.stdout,p.stderr)
    assert 'native V11 private storage controls passed' in p.stdout,p
    print(args['engine'],p.stdout.strip(),flush=True)

def verify(db,driver):
    import re
    if driver=='sqlite':
        rows=db.execute("SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_' ORDER BY type COLLATE BINARY,name COLLATE BINARY,tbl_name COLLATE BINARY").fetchall()
        catalog=digest('board-sqlite-catalog/v1',[x for r in rows for x in r])
        assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
    else:
        raw=(ROOT/'src/db/migrate/postgres/catalog.blood').read_text()
        query=json.loads(re.search(r'priv const PG_CATALOG_SQL: str = ("[^\n]+")',raw).group(1))
        rows=db.execute(query).fetchall()
        catalog=digest('board-postgres18-catalog/v1',[x for r in rows for x in r])
    print(driver,'native V11 schema catalog',catalog,len(rows),flush=True)
    assert db.execute("SELECT COUNT(*) FROM inbox_arrival_receipts WHERE workspace_id='inbox-w' AND actor_id='reader'").fetchone()==(4,)
    assert db.execute("SELECT COUNT(*) FROM inbox_arrival_receipts WHERE workspace_id='inbox-w' AND actor_id='reader+bot'").fetchone()==(1,)
    assert db.execute("SELECT legacy_unread_count,legacy_task FROM inbox_ledger_items WHERE workspace_id='inbox-w' AND actor_id='reader' AND item_id='root'").fetchone()==(0,None)
    assert db.execute("SELECT unread_count,unread_task FROM inbox WHERE workspace_id='inbox-w' AND actor_id='reader' AND item_id='pruned'").fetchone()==(1,None)
    assert db.execute("SELECT path FROM inbox_path_follows WHERE workspace_id='inbox-w' AND actor_id='reader+bot'").fetchall()==[('ci/future/',)]
    assert db.execute("SELECT COUNT(*) FROM inbox_ledger_items WHERE workspace_id='inbox-other'").fetchone()==(0,)

binary,pg_native=sys.argv[1:3]
with tempfile.TemporaryDirectory(prefix='board-v11-native-') as tmp:
    path=str(Path(tmp)/'board.sqlite')
    with sqlite3.connect(path,isolation_level=None) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        prepare(db,'sqlite')
    run(binary,dict(engine='sqlite',path=path))
    with sqlite3.connect(path,isolation_level=None) as db: verify(db,'sqlite')
with cluster(pg_native) as (cfg,_):
    with psycopg.connect(host=cfg['host'],hostaddr=cfg['hostaddr'],port=cfg['port'],dbname=cfg['database'],user=cfg['user'],password=cfg['password'],sslmode='verify-full',sslrootcert=cfg['ca'],channel_binding='require',autocommit=True) as db:
        prepare(db,'postgres')
        run(binary,dict(cfg,engine='postgres'))
        verify(db,'postgres')
