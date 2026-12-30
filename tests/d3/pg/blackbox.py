"""Actual native Blood→libpq→disposable PostgreSQL 18, no live database."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time
import secrets

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"tests/d2"))
from fixture import cluster
sys.path.insert(0,str(ROOT/"tests/d3"))
from provider_fixture import before_v4, after_v4
from can_fixture import before_v5, after_v5
from board_grant_fixture import before_v6, after_v6
from schema_fixture import after_v7, persisted_v7
from search_fixture import before_v8,repaired_v7,after_v8
from watch_schedule_fixture import after_v9
from profile_fixture import after_v10

def digest(domain, values):
    h=hashlib.sha256(domain.encode()+b"\0")
    for value in values:
        b=value.encode()
        h.update(struct.pack(">Q",len(b)))
        h.update(b)
    return h.hexdigest()

def suite(binary, cfg):
    # Every database is disposable, created by this fixture. Actual service
    # credentials belong to a non-superuser database owner. They only pass via stdin.
    password=secrets.token_urlsafe(36)
    role="d3fixtureowner"
    def connect(database, admin=False):
        return psycopg.connect(host=cfg["host"],hostaddr=cfg["hostaddr"],port=cfg["port"],
            dbname=database,user=cfg["user"] if admin else role,
            password=cfg["password"] if admin else password,
            sslmode="verify-full",sslrootcert=cfg["ca"],options="-c search_path=public",
            autocommit=True)
    with connect(cfg["database"],True) as c:
        c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))

    def create_db(name):
        with connect(cfg["database"],True) as c:
            c.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name),sql.Identifier(role)))
            c.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))

    def payload(name, action):
        return json.dumps(dict(cfg,database=name,user=role,password=password,action=action))

    def invoke(name, action, expected=None):
        p=subprocess.run([binary],input=payload(name,action),capture_output=True,text=True,timeout=30)
        assert password not in p.stdout+p.stderr and cfg["password"] not in p.stdout+p.stderr
        if expected is not None:
            assert p.returncode==0 and p.stdout.strip()==expected, (action,p.returncode,p.stdout,p.stderr)
        else:
            assert p.returncode!=0, (action,p.stdout,p.stderr)
        return p

    def start(name, action):
        p=subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,bufsize=1)
        p.stdin.write(payload(name,action));p.stdin.close();p.stdin=None
        return p

    def line(p):
        readable,_,_=select.select([p.stdout],[],[],25)
        assert readable, "native process timed out"
        return p.stdout.readline().strip()

    def cleanup(p):
        if p.poll() is None: p.kill()
        out,err=p.communicate(timeout=10)
        assert password not in out+err and cfg["password"] not in out+err
        return out,err

    def wait_unlocked(name):
        for _ in range(30):
            with connect(name) as c:
                count=c.execute("SELECT count(*) FROM pg_locks WHERE database=(SELECT oid FROM pg_database WHERE datname=current_database()) AND locktype='advisory' AND classid=1112490322::oid AND objid=1::oid AND objsubid=2").fetchone()[0]
            if count==0:return
            time.sleep(.1)
        raise AssertionError("advisory lock not released on connection termination")

    def history(name):
        with connect(name) as c:
            return c.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version").fetchall()

    v1="1fe243b5c04f090c5a6a6841080f22ef5e2dc4c539aac0d00d21a8d4f67bd43d"
    v2="0f531d9fdb16421a597eed6ca9ab8fc17e95a6afa6cd08a0760ba3a396498d61"
    # Two real simultaneous clean-start candidates on a fresh database.
    # Exactly one schema installation; other candidate either checks current
    # version or cleanly reports lock contention.
    race="d3race";create_db(race)
    peers=[start(race,"auto"),start(race,"auto")]
    results=[]
    try:
        for peer in peers:
            out,err=peer.communicate(timeout=25)
            assert password not in out+err and cfg["password"] not in out+err
            results.append((peer.returncode,out.strip()))
        assert [out for code,out in results if code==0].count("ok 1 1")==1,results
        assert all(code!=0 or out in ("ok 1 1","ok 1 0") for code,out in results),results
    finally:
        for peer in peers:
            if peer.poll() is None:cleanup(peer)
    assert history(race)==[(1,"postgres",v1)]
    invoke(race,"check","ok 1 0")
    wait_unlocked(race)

    name="d3main"
    create_db(name)
    invoke(name,"check")
    with connect(name) as c:
        assert c.execute("SELECT to_regclass('public.schema_migrations') IS NULL").fetchone()[0]
    invoke(name,"auto","ok 1 1")
    assert history(name)==[(1,"postgres",v1)]
    invoke(name,"check","ok 1 0")
    with connect(name) as c:
        c.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('w','w','test',1)")
    # A live shared guard allows a second same-version startup but forbids
    # an exclusive upgrade. Check lock presence on the server, not just output.
    first=start(name,"hold")
    try:
        assert line(first)=="ok 1 0"
        assert first.poll() is None
        invoke(name,"auto","ok 1 0")
        invoke(name,"upgrade")
        with connect(name) as c:
            assert c.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) AND classid=1112490322::oid AND objid=1::oid AND mode='ShareLock' AND granted").fetchone()[0]==1
    finally:cleanup(first)
    wait_unlocked(name)

    first=start(name,"pause")
    try:
        assert line(first)=="paused"
        assert first.poll() is None
        # The exclusive upgrade blocks all serving/check sessions, even when
        # the schema is still at the committed old version.
        invoke(name,"auto")
        invoke(name,"check")
        invoke(name,"upgrade")
        assert history(name)==[(1,"postgres",v1)]
        with connect(name) as c:
            assert c.execute("SELECT to_regclass('public.d3_upgrade_fixture') IS NULL").fetchone()[0]
    finally:cleanup(first)
    wait_unlocked(name)
    invoke(name,"check","ok 1 0")
    with connect(name) as c:
        assert c.execute("SELECT to_regclass('public.d3_upgrade_fixture') IS NULL").fetchone()[0]
        assert c.execute("SELECT display_name FROM workspaces WHERE workspace_id='w'").fetchone()==("test",)
    invoke(name,"upgrade","ok 2 1")
    invoke(name,"upgrade","ok 2 0")
    invoke(name,"auto")
    assert history(name)==[(1,"postgres",v1),(2,"postgres",v2)]
    with connect(name) as c:
        assert c.execute("SELECT label FROM d3_upgrade_fixture").fetchone()==("upgrade",)
        assert c.execute("SELECT display_name FROM workspaces WHERE workspace_id='w'").fetchone()==("test",)

    # Actual shipped v1→OAuth v2→refresh v3, separately from synthetic fixture.
    real="a5production";create_db(real)
    invoke(real,"auto","ok 1 1")
    with connect(real) as c:
        c.execute("INSERT INTO workspaces VALUES('w','w','preserved',1)")
    invoke(real,"v2-check")
    first=start(real,"hold")
    try:
        assert line(first)=="ok 1 0"
        invoke(real,"v2")
    finally:cleanup(first)
    wait_unlocked(real)
    first=start(real,"v2-pause")
    try:
        assert line(first)=="paused"
        invoke(real,"v2-check")
        assert history(real)==[(1,"postgres",v1)]
        with connect(real) as c:
            assert c.execute("SELECT to_regclass('public.mcp_oauth_clients') IS NULL").fetchone()[0]
    finally:cleanup(first)
    wait_unlocked(real)
    invoke(real,"check","ok 1 0")
    invoke(real,"v2","ok 2 1")
    invoke(real,"v2-check","ok 2 0")
    old_history=[(1,"postgres",v1),(2,"postgres","98987fa46ec1e1f8f040750402b2e59fa41289c8728fe49c590a3c0768299457")]
    assert history(real)==old_history
    invoke(real,"production-check")
    first=start(real,"v2-hold")
    try:
        assert line(first)=="ok 2 0"
        invoke(real,"production")
    finally: cleanup(first)
    wait_unlocked(real)
    first=start(real,"production-pause")
    try:
        assert line(first)=="paused"
        invoke(real,"production-check")
        assert history(real)==old_history
        with connect(real) as c:
            assert c.execute("SELECT to_regclass('public.mcp_oauth_refresh_families') IS NULL").fetchone()[0]
    finally:cleanup(first)
    wait_unlocked(real)
    invoke(real,"v2-check","ok 2 0")
    invoke(real,"v3","ok 3 1")
    invoke(real,"v3-check","ok 3 0")
    invoke(real,"v3","ok 3 0")
    invoke(real,"v2-check") # old v2-only binary cannot serve newer schema
    assert history(real)==old_history+[(3,"postgres","289fe41526b20b8a8af292f9b04c904c17e0ba672e2948eaf484681d499bd720")]
    with connect(real) as c:
        assert c.execute("SELECT display_name FROM workspaces WHERE workspace_id='w'").fetchone()==("preserved",)
        assert c.execute("SELECT count(*) FROM mcp_oauth_refresh_families").fetchone()==(0,)
        before_v4(c, psycopg.IntegrityError)
    invoke(real,"v4-check")
    invoke(real,"v4","ok 4 1")
    invoke(real,"v4-check","ok 4 0")
    invoke(real,"v4","ok 4 0")
    invoke(real,"v3-check")
    assert history(real)[-1]==(4,"postgres","70d548b3f5e397f6ea92fd84f16383a453905d1c0dc025d3d72cd09ff88706a0")
    with connect(real) as c:
        after_v4(c, psycopg.IntegrityError)
        before_v5(c)
        c.execute("INSERT INTO delegation_channels VALUES('w5','open','old')")
    invoke(real,"v5")
    invoke(real,"v4-check","ok 4 0")
    with connect(real) as c:
        assert c.execute("SELECT to_regclass('public.grant_can_rules')").fetchone()==(None,)
        c.execute("DELETE FROM delegation_channels WHERE workspace_id='w5' AND grant_id='open'")
    invoke(real,"v5-check")
    invoke(real,"v5","ok 5 1")
    invoke(real,"v4-check")
    invoke(real,"v5-check","ok 5 0")
    assert history(real)[-1]==(5,"postgres","ecac76acf1bc3204259f034b62747250cea00932a50709f498ee3e9f07f0e2fb")
    with connect(real) as c:
        after_v5(c)
        before_v6(c)
    invoke(real,"v6")
    invoke(real,"v5-check","ok 5 0")
    with connect(real) as c:
        assert c.execute("SELECT to_regclass('public.board_grants')").fetchone()==(None,)
        c.execute("UPDATE stream_heads SET auth_epoch=9 WHERE workspace_id='w5'")
    invoke(real,"v6-check")
    invoke(real,"v6","ok 6 1")
    invoke(real,"v5-check")
    invoke(real,"v6-check","ok 6 0")
    assert history(real)[-1]==(6,"postgres","297485c25aa3931a90f5e5f4a08390770e012ffd1f92aa7367386003b6113dd9")
    with connect(real) as c:
        after_v6(c)
    invoke(real,"v7-check")
    invoke(real,"v7","ok 7 1")
    invoke(real,"v6-check")
    invoke(real,"v7-check","ok 7 0")
    assert history(real)[-1]==(7,"postgres","2886477e6de9c5e25e8621b47c876069b87b8f3e67553348c3eb26d670be0ce5")
    with connect(real) as c:
        after_v7(c,psycopg.IntegrityError)
        before_v8(c,True)
    before=history(real)
    invoke(real,"v8")
    assert history(real)==before
    invoke(real,"v7-check","ok 7 0")
    with connect(real) as c:repaired_v7(c,True)
    invoke(real,"v8-check")
    invoke(real,"v8","ok 8 1")
    invoke(real,"v7-check")
    invoke(real,"v8-check","ok 8 0")
    assert history(real)[-1]==(8,"postgres","448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208")
    with connect(real) as c:after_v8(c,True)
    before=history(real)
    invoke(real,"v8","ok 8 0")
    assert history(real)==before
    with connect(real) as c:
        persisted_v7(c)
        after_v8(c,True)
        assert c.execute("SELECT COUNT(*) FROM board_grants WHERE workspace_id='w5'").fetchone()==(0,)
    before=history(real)
    invoke(real,"v9-check")
    invoke(real,"v9","ok 9 1")
    assert history(real)==before+[(9,"postgres","b4155451a644aa6161b557cd711a1aa671d10fb88e00ec5b8cde656605e50561")]
    invoke(real,"v8-check")
    invoke(real,"v9-check","ok 9 0")
    with connect(real) as c:
        after_v8(c,True)
        for table in ("watch_registrations","watch_specs","watch_matches","scheduled_posts","scheduled_messages"):
            assert c.execute("SELECT COUNT(*) FROM "+table).fetchone()==(0,)
        after_v9(c,psycopg.IntegrityError,True)
    before=history(real)
    invoke(real,"production-check")
    invoke(real,"production","ok 10 1")
    assert history(real)==before+[(10,"postgres","52afef1a15e9acfac19c4c003d020bc1a89f3576d9bd0058c5b63b7183f50ebd")]
    invoke(real,"v9-check")
    invoke(real,"production-check","ok 10 0")
    with connect(real) as c:
        after_v10(c,psycopg.IntegrityError,True)
        c.execute("DROP TABLE workspace_profiles")
    invoke(real,"production-check");invoke(real,"production")
    print("D3 real PostgreSQL v2→v3→v4→v5→v6→v7→v8→v9→v10 upgrade, atomic seed rollback, old binary rejection, durable seed removal, exact catalog tamper rejection PASS")

    fresh="d3fresh6";create_db(fresh)
    invoke(fresh,"production-check")
    invoke(fresh,"production","ok 10 10")
    invoke(fresh,"production-check","ok 10 0")
    with connect(fresh) as c:
        assert c.execute("SELECT COUNT(*) FROM board_grants").fetchone()==(0,)

    # Independent reference, a fresh actual PG DB installed using the frozen
    # SQL rather than native runner. Check both script and catalog separately.
    oracle="d3oracle";create_db(oracle)
    runner=(ROOT/"src/db/migrate/postgres/runner.blood").read_text()
    schema=(ROOT/"src/db/postgres/schema.blood").read_text()
    catalog=(ROOT/"src/db/migrate/postgres/catalog.blood").read_text()
    statements=[json.loads(re.search(r'PG_HISTORY:str=("(?:(?:\\.)|[^"\\])*")',runner)[1])]
    statements.extend(json.loads(x) for x in re.findall(r'^        ("(?:(?:\\.)|[^"\\])*")',schema,re.M))
    query=json.loads(re.search(r'PG_CATALOG_SQL: str = ("(?:(?:\\.)|[^"\\])*")',catalog)[1])
    assert digest("board-migration/postgres/v1",statements)==v1
    with connect(oracle) as c:
        with c.transaction():
            for st in statements:c.execute(st)
            rr=c.execute(query).fetchall()
            assert digest("board-postgres18-catalog/v1",[x for r in rr for x in r])=="5019fbe0a5409c3616e218b9cc78afdf6f7c837ed3949b71f79383e9185a2314"
            actual_v2=[json.loads(x) for x in re.findall(r'^            ("(?:CREATE TABLE mcp|CREATE INDEX mcp)[^\n]+"),$',runner.split("version: 3,",1)[0],re.M)]
            assert len(actual_v2)==6
            assert digest("board-migration/postgres/v1",actual_v2)=="98987fa46ec1e1f8f040750402b2e59fa41289c8728fe49c590a3c0768299457"
            for st in actual_v2:c.execute(st)
            rr=c.execute(query).fetchall()
            assert digest("board-postgres18-catalog/v1",[x for r in rr for x in r])=="2e30a19aa6d32dbcf8e448c1607087a6726f853203f14869549a42ac92162998"
            actual_v3=[json.loads(x) for x in re.findall(r'^            ("CREATE TABLE mcp_oauth_refresh_[^\n]+"),$',runner.split("version: 3,",1)[1],re.M)]
            assert len(actual_v3)==3
            assert digest("board-migration/postgres/v1",actual_v3)=="289fe41526b20b8a8af292f9b04c904c17e0ba672e2948eaf484681d499bd720"
            for st in actual_v3:c.execute(st)
            rr=c.execute(query).fetchall()
            assert digest("board-postgres18-catalog/v1",[x for r in rr for x in r])=="54c6b3a0b372eee7bc849c8f55066d4cbbc77c2dfe482e4ec43e2cfbe72ae751"


    for name,stmt,admin in [
        ("d3checksum","UPDATE schema_migrations SET checksum=repeat('0',64)",False),
        ("d3missing","DELETE FROM schema_migrations",False),
        ("d3newer","INSERT INTO schema_migrations VALUES(3,'postgres',repeat('a',64),0)",False),
        ("d3ddl","CREATE TABLE unexpected(id BIGINT)",False),
        ("d3index","DROP INDEX messages_channel_timeline",False),
        ("d3constraint","ALTER TABLE stream_heads DROP CONSTRAINT stream_heads_workspace_id_fkey",False),
        ("d3trigger","ALTER TABLE stream_heads DISABLE TRIGGER ALL",True),
        ("d3schema","CREATE SCHEMA other",False),
        ("d3acl","GRANT CREATE ON SCHEMA public TO PUBLIC",False),
        ("d3tableacl","GRANT SELECT ON workspaces TO PUBLIC",False),
        ("d3columnacl","GRANT SELECT(display_name) ON workspaces TO PUBLIC",False),
        ("d3databaseacl","GRANT CONNECT ON DATABASE d3databaseacl TO PUBLIC",False),
    ]:
        create_db(name)
        invoke(name,"auto","ok 1 1")
        with connect(name,admin) as c:c.execute(stmt)
        invoke(name,"check");invoke(name,"auto")
    name="d3unversioned";create_db(name)
    with connect(name) as c:
        c.execute("CREATE TABLE user_data(x TEXT)")
        c.execute("INSERT INTO user_data VALUES('preserve')")
    invoke(name,"auto")
    with connect(name) as c:assert c.execute("SELECT x FROM user_data").fetchone()==("preserve",)
    # No inherited global privileges for the runtime login either.
    name="d3roleacls";create_db(name);invoke(name,"auto","ok 1 1")
    with connect(cfg["database"],True) as c:
        c.execute(sql.SQL("GRANT pg_read_all_data TO {}").format(sql.Identifier(role)))
    try:
        invoke(name,"check")
    finally:
        with connect(cfg["database"],True) as c:
            c.execute(sql.SQL("REVOKE pg_read_all_data FROM {}").format(sql.Identifier(role)))
    invoke(name,"check","ok 1 0")
    print("D3 real PostgreSQL native install/reopen, shared/exclusive guard, process death rollback, upgrade/data preservation, exact catalog/constraint and history rejection passed")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--pg-native",required=True)
    p.add_argument("--binary",required=True)
    args=p.parse_args()
    with cluster(args.pg_native) as (cfg,_):
        suite(Path(args.binary).resolve(),cfg)
