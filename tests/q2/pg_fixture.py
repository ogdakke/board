#!/usr/bin/env python3
"""Real PostgreSQL transaction oracle, test-only. Never the Board D2 adapter."""
import json
import os
from pathlib import Path
import re
import sys
import psycopg
from psycopg.conninfo import conninfo_to_dict

CLOCKS = {"start":1700000000000,"expiry":1700000030000,"postexpiry":1700000031000}
A, B = "a"*64, "b"*64

DDL = """
CREATE TABLE stream_heads(workspace_id text primary key,last_seq bigint not null check(last_seq>=0),retention_floor bigint not null check(retention_floor>=0),last_wall_ms bigint not null, check(last_seq>=retention_floor));
CREATE TABLE messages(workspace_id text not null,message_id text not null,text text not null,revision bigint not null,primary key(workspace_id,message_id),foreign key(workspace_id) references stream_heads);
CREATE TABLE tasks(workspace_id text not null,root_message_id text not null,state text not null,epoch bigint not null,claim_actor_id text,claim_token_digest text,claim_until_ms bigint,result text,primary key(workspace_id,root_message_id),foreign key(workspace_id,root_message_id) references messages);
CREATE TABLE events(workspace_id text not null,seq bigint not null,event_id text unique not null,kind text not null,actor_id text not null,data_json text not null,primary key(workspace_id,seq),foreign key(workspace_id) references stream_heads);
"""

def fixture_dsn():
    root=Path(os.environ["Q2_PG_FIXTURE_DIR"]).resolve()
    # Only the dedicated, local server launched by run_pg.py; never a supplied production DSN.
    dsn=os.environ["Q2_PG_DSN"]
    marker=json.loads((root/"fixture.json").read_text())
    params=conninfo_to_dict(dsn)
    if params != marker["conninfo"] or params.get("host")!="127.0.0.1" or params.get("user")!="q2fixture" or params.get("dbname")!="postgres" or params.get("sslmode")!="disable":
        raise RuntimeError("Not a launcher-owned disposable fixture")
    # Prove connection's cluster before mutation via data_directory, an exact path.
    return dsn, root/"data"

def append(db,eid,kind,actor):
    pos=db.execute("UPDATE stream_heads SET last_seq=last_seq+1 WHERE workspace_id='alpha' RETURNING last_seq").fetchone()[0]
    db.execute("INSERT INTO events VALUES ('alpha',%s,%s,%s,%s,'{}')",(pos,eid,kind,actor))

def begin(db,now):
    db.execute("BEGIN")
    clock=db.execute("SELECT last_wall_ms FROM stream_heads WHERE workspace_id='alpha' FOR UPDATE").fetchone()[0]
    now=max(now,clock)
    db.execute("UPDATE stream_heads SET last_wall_ms=%s WHERE workspace_id='alpha'",(now,))
    return now

def choose(db,schema,op,clock):
    if op=="setup":
        db.execute("BEGIN")
        db.execute("CREATE SCHEMA "+schema)
        db.execute("SET LOCAL search_path TO "+schema)
        db.execute(DDL)
        db.execute("INSERT INTO stream_heads VALUES('alpha',0,0,%s)",(clock,))
        db.execute("INSERT INTO messages VALUES('alpha','task','original',1)")
        db.execute("INSERT INTO tasks VALUES('alpha','task','ready',0,NULL,NULL,NULL,NULL)")
        append(db,"created","task.created","a")
        db.execute("COMMIT")
        return
    db.execute("SET search_path TO "+schema)
    if op=="cleanup":
        db.execute("DROP SCHEMA "+schema+" CASCADE")
        return
    if op=="inspect":
        db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        state,ep=db.execute("SELECT state,epoch FROM tasks WHERE workspace_id='alpha' AND root_message_id='task'").fetchone()
        text=db.execute("SELECT text FROM messages WHERE workspace_id='alpha' AND message_id='task'").fetchone()[0]
        seq=db.execute("SELECT last_seq FROM stream_heads WHERE workspace_id='alpha'").fetchone()[0]
        print(f"STATE {state} {ep} {text} {seq}",file=sys.stderr,flush=True)
        db.execute("COMMIT")
        return
    now=begin(db,clock)
    if op in ("claim-a","claim-b","reclaim-b"):
        actor,digest=("a",A) if op=="claim-a" else ("b",B)
        won=db.execute("""
           UPDATE tasks SET state='claimed',epoch=epoch+1,claim_actor_id=%s,claim_token_digest=%s,claim_until_ms=%s
           WHERE workspace_id='alpha' AND root_message_id='task' AND (state='ready' OR (state='claimed' AND claim_until_ms<=%s))
        """,(actor,digest,now+30000,now)).rowcount==1
        if won: append(db,op,"task.claimed",actor)
        print("WON" if won else "LOST",file=sys.stderr,flush=True)
    elif op in ("finish-a","finish-b"):
        actor,digest,epoch,until=("a",A,1,1700000030000) if op=="finish-a" else ("b",B,2,1700000060000)
        won=db.execute("""
           UPDATE tasks SET state='completed',claim_actor_id=NULL,claim_token_digest=NULL,claim_until_ms=NULL,result='done'
           WHERE workspace_id='alpha' AND root_message_id='task' AND state='claimed' AND claim_actor_id=%s AND claim_token_digest=%s AND epoch=%s AND claim_until_ms=%s AND claim_until_ms>%s
        """,(actor,digest,epoch,until,now)).rowcount==1
        if won: append(db,"finished","task.completed",actor)
        print("WON" if won else "LOST",file=sys.stderr,flush=True)
    elif op=="hold":
        db.execute("UPDATE messages SET revision=revision+1,text='uncommitted' WHERE workspace_id='alpha' AND message_id='task'")
        append(db,"pending","message.updated","a")
        print("HELD",file=sys.stderr,flush=True)
        sys.stdin.buffer.read(1)
    elif op=="update":
        db.execute("UPDATE messages SET revision=revision+1,text='committed' WHERE workspace_id='alpha' AND message_id='task'")
        append(db,"update","message.updated","b")
    else:
        raise ValueError(op)
    db.execute("COMMIT")

if __name__=="__main__":
    op,path,clock=sys.argv[1:]
    schema=Path(path).name
    if not re.fullmatch("q2_[0-9a-f]{32}",schema):
        raise SystemExit("Synthetic Q2 namespace required")
    print("START",file=sys.stderr,flush=True)
    dsn, expected=fixture_dsn()
    with psycopg.connect(dsn,autocommit=True) as db:
        if Path(db.execute("SHOW data_directory").fetchone()[0]).resolve()!=expected.resolve():
            raise SystemExit("Not the disposable Q2 cluster")
        db.execute("SET lock_timeout='5s'")
        db.execute("SET statement_timeout='8s'")
        choose(db,schema,op,CLOCKS[clock])
