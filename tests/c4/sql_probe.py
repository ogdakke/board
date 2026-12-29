#!/usr/bin/env python3
"""C4 SQL semantics only: host SQLite and real PostgreSQL, NOT Board or Blood drivers.
Postgres option MUST point to disposable test DB/role. Creates/drops only a UUID schema.
"""
import argparse
import concurrent.futures
import json
import pathlib
import sqlite3
import tempfile
import threading
import time
import uuid

FIX = json.loads(pathlib.Path(__file__).with_name("fixtures.json").read_text())
DDL = """
CREATE TABLE workspaces(id TEXT PRIMARY KEY);
CREATE TABLE heads(workspace TEXT PRIMARY KEY REFERENCES workspaces(id), last_seq BIGINT NOT NULL DEFAULT 0,
    floor BIGINT NOT NULL DEFAULT 0, last_wall_ms BIGINT NOT NULL DEFAULT 0, CHECK(last_seq >= floor AND floor >= 0));
CREATE TABLE channels(workspace TEXT REFERENCES workspaces(id), id TEXT, PRIMARY KEY(workspace,id));
CREATE TABLE docs(doc_no INTEGER PRIMARY KEY, workspace TEXT NOT NULL, channel TEXT NOT NULL,
    id TEXT NOT NULL, terms TEXT NOT NULL, updated_ms BIGINT NOT NULL,
    UNIQUE(workspace,id), FOREIGN KEY(workspace,channel) REFERENCES channels(workspace,id));
CREATE TABLE tasks(workspace TEXT REFERENCES workspaces(id), id TEXT, state TEXT NOT NULL,
    epoch BIGINT NOT NULL DEFAULT 0, actor TEXT, token_digest TEXT, until_ms BIGINT,
    PRIMARY KEY(workspace,id), FOREIGN KEY(workspace,id) REFERENCES docs(workspace,id));
CREATE TABLE events(workspace TEXT REFERENCES heads(workspace), seq BIGINT, kind TEXT NOT NULL, task TEXT NOT NULL,
    PRIMARY KEY(workspace,seq));
CREATE TABLE migration_history(id TEXT PRIMARY KEY, checksum TEXT NOT NULL);
"""
def terms(s):
    # Portable exact token encoding in this fixture; production C2 defines normalization.
    return " ".join("t" + t.casefold().encode("utf-8").hex() for t in s.split())

class Engine:
    def __init__(self, path, dsn=None):
        self.path, self.dsn, self.pg = path, dsn, bool(dsn)
        self.schema = "c4_" + uuid.uuid4().hex
        if self.pg:
            import psycopg
            self.driver = psycopg
            with self.driver.connect(dsn, autocommit=True) as db:
                db.execute("CREATE SCHEMA " + self.schema)

    def connect(self):
        if self.pg:
            db = self.driver.connect(self.dsn, autocommit=True)
            db.execute("SET search_path TO " + self.schema)
            db.execute("SET lock_timeout='3s'")
            db.execute("SET statement_timeout='5s'")
        else:
            db = sqlite3.connect(self.path, isolation_level=None, timeout=3)
            assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
        return db

    def execute(self, db, sql, args=()):
        return db.execute(sql.replace("?", "%s") if self.pg else sql, args)

    def begin(self, db, write=True):
        self.execute(db, "BEGIN" if self.pg and write else
                     "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" if self.pg else
                     "BEGIN IMMEDIATE" if write else "BEGIN")

    def lock(self, db, workspace):
        suffix = " FOR UPDATE" if self.pg else ""
        return self.execute(db, "SELECT last_seq FROM heads WHERE workspace=?" + suffix, (workspace,)).fetchone()[0]

    def append(self, db, workspace, kind, task):
        seq = self.execute(db, "UPDATE heads SET last_seq=last_seq+1 WHERE workspace=? RETURNING last_seq", (workspace,)).fetchone()[0]
        self.execute(db, "INSERT INTO events VALUES(?,?,?,?)", (workspace, seq, kind, task))
        return seq

    def claim(self, who, now, digest, expected=None):
        db = self.connect()
        try:
            self.begin(db)
            self.lock(db, "alpha")
            current = self.execute(db, "SELECT state,epoch,actor,token_digest,until_ms FROM tasks WHERE workspace=? AND id=?",
                                   ("alpha","task")).fetchone()
            state, epoch, actor, old_digest, until = current
            if state == "ready" or (state == "claimed" and until <= now):
                if expected is not None:
                    assert epoch == expected
                result = self.execute(db, "UPDATE tasks SET state='claimed',epoch=epoch+1,actor=?,token_digest=?,until_ms=? WHERE workspace=? AND id=? AND epoch=? AND state=?",
                                      (who,digest,now+1000,"alpha","task",epoch,state))
                assert result.rowcount == 1
                self.append(db,"alpha","claim","task")
                self.execute(db,"COMMIT")
                return True
            self.execute(db,"ROLLBACK")
            return False
        finally:
            db.close()

    def setup(self):
        db = self.connect()
        try:
            self.begin(db)
            for sql in DDL.split(";"):
                if sql.strip(): self.execute(db,sql)
            if self.pg:
                self.execute(db,"CREATE INDEX docs_search ON docs USING GIN(to_tsvector('simple'::regconfig, terms))")
            else:
                self.execute(db,"CREATE VIRTUAL TABLE docs_search USING fts5(terms)")
            for workspace, ch in [("alpha","public"),("alpha","private"),("beta","public")]:
                self.execute(db,"INSERT INTO workspaces VALUES(?) ON CONFLICT DO NOTHING",(workspace,))
                self.execute(db,"INSERT INTO heads(workspace) VALUES(?) ON CONFLICT DO NOTHING",(workspace,))
                self.execute(db,"INSERT INTO channels VALUES(?,?)",(workspace,ch))
            for row in FIX["docs"]:
                self.execute(db,"INSERT INTO docs VALUES(?,?,?,?,?,?)",(row["no"],row["workspace"],row["channel"],row["id"],terms(row["text"]),row["updated"]))
                if not self.pg:
                    self.execute(db,"INSERT INTO docs_search(rowid,terms) VALUES(?,?)",(row["no"],terms(row["text"])))
            self.execute(db,"INSERT INTO tasks(workspace,id,state) VALUES('alpha','task','ready')")
            self.execute(db,"INSERT INTO migration_history VALUES('0001',?)",("a"*64,))
            self.execute(db,"COMMIT")
        finally: db.close()

    def test(self):
        self.setup()
        a=self.connect(); b=self.connect()
        passed=[]
        def mark(x): passed.append(x)
        try:
            assert self.execute(a,"SELECT checksum FROM migration_history WHERE id='0001'").fetchone()[0]=="a"*64
            self.begin(a); self.execute(a,"CREATE TABLE interrupted_probe(x INT)"); self.execute(a,"INSERT INTO migration_history VALUES('0002',?)",("b"*64,)); self.execute(a,"ROLLBACK")
            assert self.execute(b,"SELECT count(*) FROM migration_history").fetchone()[0]==1
            query="SELECT count(*) FROM information_schema.tables WHERE table_schema=? AND table_name='interrupted_probe'" if self.pg else "SELECT count(*) FROM sqlite_master WHERE name='interrupted_probe'"
            assert self.execute(b,query,(self.schema,) if self.pg else ()).fetchone()[0]==0
            mark("transactional migration rolls back schema+marker")
            self.begin(a); self.lock(a,"alpha")
            self.execute(a,"UPDATE tasks SET state='blocked' WHERE workspace='alpha' AND id='task'")
            assert self.append(a,"alpha","block","task")==1
            assert self.execute(b,"SELECT state FROM tasks WHERE workspace='alpha' AND id='task'").fetchone()[0]=="ready"
            self.execute(a,"ROLLBACK")
            assert self.execute(b,"SELECT last_seq FROM heads WHERE workspace='alpha'").fetchone()[0]==0
            assert self.execute(b,"SELECT count(*) FROM events").fetchone()[0]==0
            mark("uncommitted data invisible; rollback consumes no event position")
            self.begin(b,write=False)
            assert self.execute(b,"SELECT last_seq FROM heads WHERE workspace='alpha'").fetchone()[0]==0
            self.begin(a); self.lock(a,"alpha")
            assert self.append(a,"alpha","created","task")==1
            self.execute(a,"COMMIT")
            assert self.execute(b,"SELECT last_seq FROM heads WHERE workspace='alpha'").fetchone()[0]==0
            assert self.execute(b,"SELECT count(*) FROM events").fetchone()[0]==0
            self.execute(b,"COMMIT")
            assert self.execute(b,"SELECT last_seq FROM heads WHERE workspace='alpha'").fetchone()[0]==1
            mark("read snapshot holds replay head+rows through concurrent commit")
            # deterministic contention: two contenders begin at same barrier, one winner.
            barrier=threading.Barrier(2)
            def race(who):
                barrier.wait(timeout=5)
                return who,self.claim(who,10_000,"test-digest-"+who)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(race,["worker-a","worker-b"]))
            winners=[who for who,won in results if won]
            assert len(winners)==1,results
            old=winners[0]
            assert self.execute(a,"SELECT count(*) FROM events WHERE kind='claim'").fetchone()[0]==1
            mark("2 real connections race, exactly one claim/event")
            assert not self.claim("worker-c",10999,"test-digest-c")
            assert self.claim("worker-c",11000,"test-digest-c",expected=1)
            self.begin(a); self.lock(a,"alpha")
            stale=self.execute(a,"UPDATE tasks SET state='completed' WHERE workspace=? AND id=? AND state='claimed' AND epoch=? AND actor=? AND token_digest=? AND until_ms>?",
                               ("alpha","task",1,old,"test-digest-"+old,11001))
            assert stale.rowcount==0
            fresh=self.execute(a,"UPDATE tasks SET state='completed' WHERE workspace=? AND id=? AND state='claimed' AND epoch=? AND actor=? AND token_digest=? AND until_ms>?",
                               ("alpha","task",2,"worker-c","test-digest-c",11001))
            assert fresh.rowcount==1
            assert self.append(a,"alpha","completed","task")==4
            self.execute(a,"COMMIT")
            assert self.execute(b,"SELECT seq FROM events WHERE workspace='alpha' ORDER BY seq").fetchall()==[(1,),(2,),(3,),(4,)]
            mark("expiry at boundary; stale epoch/digest rejected; committed event order contiguous")
            self.begin(a); self.lock(a,"alpha")
            self.execute(a,"DELETE FROM events WHERE workspace='alpha' AND seq<=2")
            self.execute(a,"UPDATE heads SET floor=2 WHERE workspace='alpha'")
            self.execute(a,"COMMIT")
            assert self.execute(b,"SELECT last_seq,floor FROM heads WHERE workspace='alpha'").fetchone()==(4,2)
            assert self.execute(b,"SELECT seq FROM events ORDER BY seq").fetchall()==[(3,),(4,)]
            mark("retention deletes prefix without resetting head")
            try:
                self.begin(a); self.lock(a,"beta")
                self.execute(a,"INSERT INTO docs VALUES(99,'beta','private','bad','term',0)")
                raise AssertionError("cross-tenant FK accepted")
            except (sqlite3.IntegrityError, self.driver.errors.ForeignKeyViolation if self.pg else sqlite3.IntegrityError):
                self.execute(a,"ROLLBACK")
            mark("composite FK denies inaccessible channel in other workspace")
            if self.pg:
                sql="SELECT id FROM docs WHERE workspace=? AND channel=? AND to_tsvector('simple'::regconfig,terms) @@ plainto_tsquery('simple'::regconfig, ?) ORDER BY updated_ms DESC,id DESC LIMIT 1"
                self.execute(a,"SET enable_seqscan=off")
                # Tiny fixtures may favor the scoped unique index. Prove the GIN index
                # is usable separately, then test the fully authorization-filtered query.
                explain=" ".join(x[0] for x in self.execute(a,"EXPLAIN SELECT id FROM docs WHERE to_tsvector('simple'::regconfig,terms) @@ plainto_tsquery('simple'::regconfig, ?)",(terms("Terve maailma"),)).fetchall())
                assert "docs_search" in explain,explain
            else:
                sql="SELECT d.id FROM docs_search JOIN docs d ON d.doc_no=docs_search.rowid WHERE d.workspace=? AND d.channel=? AND docs_search MATCH ? ORDER BY d.updated_ms DESC,d.id DESC LIMIT 1"
                explain=str(self.execute(a,"EXPLAIN QUERY PLAN "+sql,("alpha","public",terms("Terve maailma"))).fetchall())
                assert "VIRTUAL TABLE INDEX" in explain,explain
            assert self.execute(a,sql,("alpha","public",terms("Terve maailma"))).fetchall()==[("task",)]
            assert self.execute(a,sql,("alpha","public",terms("Terve OR"))).fetchall()==[]
            assert self.execute(a,sql,("alpha","public",terms("ääkkönen"))).fetchall()==[("task",)]
            mark("indexed literal-term AND search + authorization before LIMIT + Unicode")
        finally:
            a.close(); b.close()
        db=self.connect()
        try:
            assert self.execute(db,"SELECT state,epoch FROM tasks WHERE workspace='alpha' AND id='task'").fetchone()==("completed",2)
            assert self.execute(db,"SELECT last_seq,floor FROM heads WHERE workspace='alpha'").fetchone()==(4,2)
            mark("connection close/reopen persistence")
            version=self.execute(db,"SHOW server_version" if self.pg else "SELECT sqlite_version()").fetchone()[0]
            print(json.dumps({"engine":"postgres" if self.pg else "sqlite","version":version,"passed":passed,"count":len(passed),"search_plan":explain}))
        finally: db.close()
    def cleanup(self):
        if self.pg:
            with self.driver.connect(self.dsn,autocommit=True) as db:
                db.execute("DROP SCHEMA " + self.schema + " CASCADE")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--postgres-test-dsn",help="Disposable local test server only; must not be live")
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="c4-probe-") as tmp:
        for dsn in [None]+([args.postgres_test_dsn] if args.postgres_test_dsn else []):
            engine=Engine(str(pathlib.Path(tmp)/"probe.db"),dsn)
            try: engine.test()
            finally: engine.cleanup()
