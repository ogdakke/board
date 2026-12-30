"""Private V11 candidate migration controls. No event runtime, no worker, no live DB."""
def seed_legacy(db, pg):
    yes,no=('TRUE','FALSE') if pg else ('1','0')
    db.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('inbox-w','inbox-w','Inbox fixture',0)")
    db.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('inbox-other','inbox-other','Other fixture',0)")
    for ws in ('inbox-w','inbox-other'):
        db.execute(f"INSERT INTO stream_heads(workspace_id,last_seq,retention_floor,last_wall_ms) VALUES('{ws}',8,1,100)")
        db.execute(f"INSERT INTO channels(workspace_id,channel_id,path,visibility,created_ms) VALUES('{ws}','c','ci','workspace',1)")
    for name in ('reader','reader+bot','writer'):
        db.execute(f"INSERT INTO actors(actor_id,kind,handle,display_name,active) VALUES('{name}','agent','{name}','fixture',{yes})")
    db.execute("INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,digest_or_issuer_ref) VALUES('writer-c','writer','local-cli','fixture','[]',999999,'fixture-writer')")
    for ws in ('inbox-w','inbox-other'):
        for name,root,clock in [('root','NULL',2),('quiet',"'root'",3),('a',"'root'",4),('b',"'root'",5),('single','NULL',6),('pruned','NULL',7),('other','NULL',8)]:
            db.execute(f"INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,actor_id,credential_id,text,created_ms) VALUES('{ws}','{name}','c',COALESCE({root},'{name}'),{root},'writer','writer-c','fixture',{clock})")
        # Only exact retained message.created records can establish positions.
        for seq,name in [(2,'root'),(3,'quiet'),(4,'a'),(5,'b'),(6,'single')]:
            db.execute(f"INSERT INTO events(workspace_id,seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref) VALUES('{ws}',{seq},'{ws}:{seq}','message.created','c','writer',{seq},'message','{name}','{{}}','c')")
        db.execute(f"INSERT INTO events(workspace_id,seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref) VALUES('{ws}',7,'{ws}:7','message.updated','c','writer',7,'message','pruned','{{}}','c')")
        db.execute(f"INSERT INTO events(workspace_id,seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref) VALUES('{ws}',8,'{ws}:8','message.created','c','reader',8,'message','other','{{}}','c')")
    # Multi-edge aggregate includes 'a' and one unknown edge. Quiet reply
    # exists and has exact position but must not be reconstructed as arrival.
    for who,item,root,first,count,task,snoozed in [
        ('reader','root','root',"'a'",2,"'assigned'",50),
        ('reader','single','single',"'single'",1,'NULL',None),
        ('reader','pruned','pruned',"'pruned'",1,'NULL',None),
        ('reader+bot','root','root','NULL',0,'NULL',None),
    ]:
        until=snoozed if snoozed is not None else 'NULL'
        db.execute(f"INSERT INTO inbox(workspace_id,actor_id,item_id,root_id,reasons_json,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version) VALUES('inbox-w','{who}','{item}','{root}','[\"thread\"]',{first},{count},{task},{until},20,3)")
    db.execute(f"INSERT INTO follows VALUES('inbox-w','reader','channel','c',1,{no})")
    db.execute(f"INSERT INTO follows VALUES('inbox-w','reader','subtree','c',2,{no})")
    db.execute(f"INSERT INTO follows VALUES('inbox-w','reader','subtree','missing',2,{no})")
    db.execute(f"INSERT INTO follows VALUES('inbox-w','reader','thread','root',3,{no})")
    db.execute(f"INSERT INTO follows VALUES('inbox-w','reader+bot','thread','root',4,{yes})")
    return db.execute("SELECT actor_id,item_id,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version FROM inbox WHERE workspace_id='inbox-w' ORDER BY actor_id,item_id").fetchall()

def verify_migrated(db, old_inbox):
    assert db.execute("SELECT actor_id,item_id,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version FROM inbox WHERE workspace_id='inbox-w' ORDER BY actor_id,item_id").fetchall()==old_inbox
    assert db.execute("SELECT position,message_id FROM inbox_source_positions WHERE workspace_id='inbox-w' ORDER BY position").fetchall()==[(2,'root'),(3,'quiet'),(4,'a'),(5,'b'),(6,'single')]
    assert db.execute("SELECT through_position FROM inbox_source_floors WHERE workspace_id='inbox-w'").fetchall()==[(8,)]
    assert db.execute("SELECT actor_id,item_id,position,message_id FROM inbox_unread_edges ORDER BY actor_id,item_id").fetchall()==[('reader','single',6,'single')]
    assert db.execute("SELECT item_id,legacy_unread_count,legacy_unread_from,legacy_task FROM inbox_ledger_items WHERE workspace_id='inbox-w' AND actor_id='reader' ORDER BY item_id").fetchall()==[('pruned',1,'pruned',None),('root',2,'a','assigned'),('single',0,None,None)]
    assert db.execute("SELECT path,followed_ms,follow_index FROM inbox_path_follows ORDER BY path").fetchall()==[('ci',1,0),('ci/',2,0)]
    assert db.execute("SELECT actor_id,root_id,left_thread,provenance FROM inbox_thread_follows ORDER BY actor_id,root_id").fetchall()==[('reader','root',False,'historical'),('reader+bot','root',True,None)]
    assert db.execute("SELECT COUNT(*) FROM follows").fetchone()==(5,)
    assert db.execute("SELECT COUNT(*) FROM inbox_reader_changes").fetchone()==(0,)
    assert db.execute("SELECT COUNT(*) FROM inbox_arrival_receipts").fetchone()==(0,)
    # Real migration source / arrival edge identity FK, exact root and recipient.
    for invalid in (
        "INSERT INTO inbox_unread_edges(workspace_id,actor_id,item_id,root_id,position,message_id) VALUES('inbox-w','reader','root','single',6,'single')",
        "INSERT INTO inbox_unread_edges(workspace_id,actor_id,item_id,root_id,position,message_id) VALUES('inbox-other','reader','root','root',4,'a')",
        "INSERT INTO inbox_unread_edges(workspace_id,actor_id,item_id,root_id,position,message_id) VALUES('inbox-w','reader','root','root',3,'a')",
        "INSERT INTO inbox_unread_edges(workspace_id,actor_id,item_id,root_id,position,message_id) VALUES('inbox-w','reader+bot','root','root',4,'b')",
        "INSERT INTO inbox_thread_follows(workspace_id,actor_id,root_id,left_thread,provenance,followed_ms) VALUES('inbox-w','writer','root',TRUE,'asked',1)",
    ):
        try: db.execute(invalid)
        except Exception as e:
            # SQLite IntegrityError or PG SQLSTATE 23xxx, never a syntax
            # or unavailable table error misreported as a security control.
            import sqlite3
            if not isinstance(e,sqlite3.IntegrityError) and not str(getattr(e,'sqlstate','')).startswith('23'): raise
        else: raise AssertionError('unsafe relation accepted')
