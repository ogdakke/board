"""Inject only the workspace wall sample in the copied, disposable fixture.

The real native transaction, max(previous, sample), clock floor persistence,
auth, lease CAS, events, and commit path stay unchanged. No production source,
configuration, migration, or caller-controlled clock accepts this table.
"""
import pathlib
import sys

p = pathlib.Path(sys.argv[1])
s = p.read_text()
needle = 'let now=sampled_clock(id,previous_clock(id,ws)?)?'
assert s.count(needle) == 2, "unexpected production read/write clock shape"
s = s.replace(needle, 'let now=fixture_workspace_clock(id,previous_clock(id,ws)?)?')
at = s.index('@inline\npub fn read')
s = s[:at] + '''// TEST FIXTURE ONLY: isolated workspace wall sample, never global auth.
priv fn fixture_workspace_clock(id:u64,previous:i64) -> i64 needs {sql.Db} fails {sql.Error} {
    let now=match try scalar<i64>(id,sql"SELECT sample_ms FROM fixture_workspace_clock WHERE singleton=1") {
        .Ok(v)=>v,
        .Err(sql.Error.NotFound)=>sampled_clock(id,previous)?,
        .Err(e)=>fail e,
    }
    if now<0 {fail sql.Error.Internal}
    if previous>now {previous} else {now}
}

''' + s[at:]
p.write_text(s)

# The real lease CAS samples again. Override only its input sample, allowing
# a deterministic start-of-write versus immediate-before-CAS clock crossing.
cas=p.with_name("tasks.blood")
t=cas.read_text()
needle="let now=sampled_clock(scope.transaction_id,previous_clock(scope.transaction_id,ws)?)?"
assert t.count(needle)==1, "unexpected production lease CAS clock shape"
t=t.replace(needle,"let now=fixture_cas_clock(scope.transaction_id,previous_clock(scope.transaction_id,ws)?)?")
at=t.index("priv fn cas_clock")
t=t[:at]+"""// TEST FIXTURE ONLY: isolated lease CAS wall sample.
priv fn fixture_cas_clock(id:u64,previous:i64) -> i64 needs {sql.Db} fails {sql.Error} {
    let now=match try scalar<i64>(id,sql"SELECT cas_ms FROM fixture_workspace_clock WHERE singleton=1") {
        .Ok(v)=>v,
        .Err(sql.Error.NotFound)=>sampled_clock(id,previous)?,
        .Err(e)=>fail e,
    }
    if now<0 {fail sql.Error.Internal}
    if previous>now {previous} else {now}
}

"""+t[at:]
cas.write_text(t)
