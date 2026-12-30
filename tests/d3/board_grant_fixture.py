"""Synthetic V5 board governance migration fixtures for both shipped engines."""
def before_v6(db):
    db.execute("INSERT INTO stream_heads(workspace_id,auth_epoch) VALUES('w5',9223372036854775807)")

def after_v6(db):
    boards=db.execute("SELECT workspace_id FROM workspaces ORDER BY workspace_id").fetchall()
    assert db.execute("SELECT workspace_id,grant_id,updated_by_actor_id,updated_ms FROM board_grants ORDER BY workspace_id").fetchall()==[(ws,'default',None,None) for (ws,) in boards]
    assert db.execute("SELECT workspace_id,kind,principal_key FROM board_grant_principals ORDER BY workspace_id,kind").fetchall()==[(ws,kind,'') for (ws,) in boards for kind in ('all-apps','all-users')]
    assert db.execute("SELECT workspace_id,pattern,permissions,written FROM board_grant_can ORDER BY workspace_id").fetchall()==[(ws,'*',63,64) for (ws,) in boards]
    assert db.execute("SELECT auth_epoch FROM stream_heads WHERE workspace_id='w5'").fetchone()==(10,)
    assert db.execute("SELECT DISTINCT scopes_json FROM delegations WHERE workspace_id='w5'").fetchall()==[('["message:write"]',)]
    # Removal of the initial ordinary grant is durable and never silently
    # recreated by reopen/auto migration. Other board rows must be unaffected.
    db.execute("DELETE FROM board_grants WHERE workspace_id='w5' AND grant_id='default'")
    assert db.execute("SELECT COUNT(*) FROM board_grant_can WHERE workspace_id='w5'").fetchone()==(0,)
    assert db.execute("SELECT COUNT(*) FROM board_grant_principals WHERE workspace_id='w5'").fetchone()==(0,)
