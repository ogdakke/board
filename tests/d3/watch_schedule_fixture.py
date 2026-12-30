"""V9 schema-level constraints on actual disposable SQLite/PostgreSQL DBs.
These create only synthetic rows, never invoke a producer or schedule send.
"""
def after_v9(db, Constraint, postgres):
    if not postgres:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("PRAGMA foreign_keys").fetchone()==(1,)
    def refused(sql):
        try:
            db.execute(sql)
        except Constraint:
            return
        raise AssertionError("invalid v9 storage row was accepted")
    f="FALSE" if postgres else "0"
    assert db.execute("SELECT COUNT(*) FROM channels WHERE workspace_id='w5' AND channel_id IN ('other','new')").fetchone()==(2,)
    db.execute("INSERT INTO credentials VALUES('v9-c','agent5','board-access','fixture','[\"message:write\"]',99999,NULL,'v9-ref','w5','exact')")
    db.execute("INSERT INTO watch_registrations VALUES('w5','agent5','exact',NULL,'[\"board:read\"]','"+'a'*64+"',0,1)")
    db.execute("INSERT INTO watch_specs VALUES('w5','agent5','Lane','dev/test','{}')")
    m="""INSERT INTO watch_matches(workspace_id,registrant_actor_id,watcher_id,thread_id,message_id,seq,match_id,event_id,channel_id,event_view_json) VALUES('w5','agent5','Lane','search-v8-000','search-v8-000',1,'match1','event1','other','{}')"""
    refused(m.replace("'other'","'new'"))
    db.execute(m)
    refused("UPDATE watch_matches SET lease_digest='"+'b'*64+"' WHERE match_id='match1'")
    refused("UPDATE watch_matches SET terminal_reason='acked' WHERE match_id='match1'")
    db.execute("UPDATE watch_matches SET terminal_reason='acked',event_view_json=NULL WHERE match_id='match1'")
    refused(m.replace("'match1'","'match2'"))
    values=f"""INSERT INTO scheduled_posts(workspace_id,schedule_id,channel_id,root_id,creator_actor_id,creator_credential_id,creator_user_id,creator_kind,grant_id,captured_scopes_json,blind,text,labels_json,frozen_mentions_json,no_sync,created_ms,first_ms,every_ms,next_ms) VALUES('w5','sched1','other','search-v8-000','agent5','v9-c','oidc-a','agent','exact','["message:write"]',{f},'x','[]','[]',{f},1,2,60000,2)"""
    refused(values.replace("'exact'","NULL"))
    refused(values.replace("'other'","'new'"))
    db.execute(values)
    refused("UPDATE scheduled_posts SET frozen_mentions_json='' WHERE schedule_id='sched1'")
    refused("UPDATE scheduled_posts SET until_ms=3,times=1 WHERE schedule_id='sched1'")
    refused("UPDATE scheduled_posts SET sent=1 WHERE schedule_id='sched1'")
    refused("UPDATE scheduled_posts SET canceled_reason='canceled' WHERE schedule_id='sched1'")
    db.execute("INSERT INTO scheduled_messages VALUES('w5','sched1','other',0,'search-v8-001')")
    refused("INSERT INTO scheduled_messages VALUES('w5','sched1','other',0,'search-v8-002')")
    refused("INSERT INTO scheduled_messages VALUES('w5','sched1','other',1,'search-v8-001')")
    assert db.execute("SELECT COUNT(*) FROM scheduled_messages").fetchone()==(1,)
