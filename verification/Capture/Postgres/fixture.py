"""Generate disposable PG-native B4 probe from exact product fixture.
Only harness dispatch and workspace/CAS wall input sampling changes.
"""
from pathlib import Path
import sys
d=Path(sys.argv[1])
p=d/"src/main.blood";s=p.read_text()
needle="@derive(std.Json)\npriv struct Input {"
assert s.count(needle)==1
s=s.replace(needle,'''@derive(std.Json)
priv struct PgInput {
    host:str,hostaddr:str,port:u32,database:str,user:str,password:str,ca:str,
    statement_ms:u32,lock_ms:u32,transaction_ms:u32,
}
@derive(std.Json)
priv struct Input {
    pg:PgInput,
    hold_after_commit:Option<bool>,''')
a=s.index("priv fn schema()");b=s.index("\npriv fn run(",a)
s=s[:a]+'''priv fn schema() needs {sql.Db} fails {sql.Error} {
    if !plasma.db.postgres.try_migration_lock(true)? {fail sql.Error.Busy}
    defer {let _=(try plasma.db.postgres.release_migration_lock(true)).ok()}
    let id=sql.Db.begin(.Immediate)?
    let closed=false
    defer {if !closed {let _=(try sql.Db.rollback(id)).ok()}}
    for st in plasma.db.postgres.initial_schema() {
        let _=sql.Db.run(sql.TxScope.In(id),.Exec,st,[],0u64)?
    }
    let _=sql.Db.run(sql.TxScope.In(id),.Exec,"CREATE TABLE fixture_workspace_clock(singleton BIGINT PRIMARY KEY CHECK(singleton=1), sample_ms BIGINT NOT NULL, cas_ms BIGINT NOT NULL)",[],0u64)?
    sql.Db.commit(id)?
    closed=true
}
'''+s[b:]
s=s.replace("provide {std.sys.Host,plasma.auth.trust.Native}","provide {std.sys.Host,plasma.auth.trust.Native,plasma.db.postgres.Native}")
needle='''        let out:Output=provide {sql.sqlite.Open(args[0],busy_ms:5000u64)} {
            plasma.db.sqlite.configure()?'''
assert s.count(needle)==1
s=s.replace(needle,'''        let hold=input.hold_after_commit==.Some(true)
        let pg=input.pg.clone()
        let cfg=plasma.db.postgres.Config {host:pg.host.clone(),hostaddr:pg.hostaddr.clone(),port:pg.port,database:pg.database.clone(),user:pg.user.clone(),password:pg.password.clone(),tls_ca_file:pg.ca.clone(),connect_ms:3000u32,statement_ms:pg.statement_ms,lock_ms:pg.lock_ms,transaction_ms:pg.transaction_ms}
        let out:Output=provide {plasma.db.postgres.Open(cfg)} {''')
# Preserve distinctions in the existing B4 probe; SQL errors mapped explicitly
# for a retryable serialization test. Not the public H1 HTTP status mapping.
s=s.replace('sql.Error.NotFound => error_output("NOT_FOUND"),','sql.Error.NotFound => error_output("NOT_FOUND"),\n                sql.Error.Busy => error_output("BUSY"),')
s=s.replace('        std.sys.Stdio.write_out(std.json.encode(out))?', '''        if hold && out.error==.None {
            std.sys.Stdio.eprintln("COMMITTED_BEFORE_RESPONSE")
            std.sys.Clock.sleep(std.time.Duration {ns:20000000000})
        }
        std.sys.Stdio.write_out(std.json.encode(out))?''')
p.write_text(s)
p=d/"src/db/sqlite/transaction.blood";s=p.read_text()
needle="let now=sampled_clock(id,previous_clock(id,ws)?)?"
assert s.count(needle)==2
s=s.replace(needle,"let now=fixture_workspace_clock(id,previous_clock(id,ws)?)?")
at=s.index("@inline\npub fn read")
s=s[:at]+'''// Test fixture only. Absent singleton falls back to actual PostgreSQL clock.
priv fn fixture_workspace_clock(id:u64,previous:i64) -> i64 needs {sql.Db} fails {sql.Error} {
    let now=match try scalar<i64>(id,sql"SELECT sample_ms FROM fixture_workspace_clock WHERE singleton=1") {
        .Ok(v)=>v,
        .Err(sql.Error.NotFound)=>sampled_clock(id,previous)?,
        .Err(e)=>fail e,
    }
    if now<0 {fail sql.Error.Internal}
    if previous>now {previous} else {now}
}

'''+s[at:];p.write_text(s)
p=d/"src/db/sqlite/tasks.blood";s=p.read_text()
needle="let now=sampled_clock(scope.transaction_id,previous_clock(scope.transaction_id,ws)?)?"
assert s.count(needle)==1
s=s.replace(needle,"let now=fixture_cas_clock(scope.transaction_id,previous_clock(scope.transaction_id,ws)?)?")
at=s.index("priv fn cas_clock")
s=s[:at]+'''// Test fixture only. Absent singleton falls back to actual PostgreSQL clock.
priv fn fixture_cas_clock(id:u64,previous:i64) -> i64 needs {sql.Db} fails {sql.Error} {
    let now=match try scalar<i64>(id,sql"SELECT cas_ms FROM fixture_workspace_clock WHERE singleton=1") {
        .Ok(v)=>v,
        .Err(sql.Error.NotFound)=>sampled_clock(id,previous)?,
        .Err(e)=>fail e,
    }
    if now<0 {fail sql.Error.Internal}
    if previous>now {previous} else {now}
}

'''+s[at:];p.write_text(s)
