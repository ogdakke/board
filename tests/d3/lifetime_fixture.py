"""Synthetic pre-V10 finite grant and OAuth family preservation; no live data."""
def before_v10(db):
    # The V8 grant fixture already created agent5/oidc-a and the finite open grant.
    db.execute("INSERT INTO mcp_oauth_clients VALUES('legacy-client','agent5','Legacy','[]','[]',TRUE)")
    db.execute("INSERT INTO mcp_oauth_codes(digest,client_id,workspace_id,grant_id,actor_id,kind,on_behalf_of_user_id,redirect_uri,scopes_json,resource,code_challenge,issued_at,expires_at,consumed_ms) VALUES('"+"a"*64+"','legacy-client','w5','open','agent5','agent','oidc-a','https://fixture.invalid/cb','[]','https://fixture.invalid/mcp','"+"a"*43+"',10,20,11000)")
    db.execute("INSERT INTO mcp_oauth_refresh_families(code_digest,issuer,issued_at,expires_at,current_generation) VALUES('"+"a"*64+"','https://fixture.invalid',11,99,0)")
    db.execute("INSERT INTO mcp_oauth_refresh_tokens(digest,code_digest,generation,issued_at) VALUES('"+"b"*64+"','"+"a"*64+"',0,11)")

def after_v10(db, integrity_error):
    assert db.execute("SELECT expires_ms,persistent FROM delegations WHERE workspace_id='w5' AND grant_id='open'").fetchone()==(99999,False)
    assert db.execute("SELECT issued_at,expires_at,persistent,current_generation FROM mcp_oauth_refresh_families WHERE code_digest='"+"a"*64+"'").fetchone()==(11,99,False,0)
    assert db.execute("SELECT count(*) FROM mcp_oauth_refresh_tokens WHERE code_digest='"+"a"*64+"'").fetchone()==(1,)
    try:
        # A persistent flag cannot be accidentally attached to a legacy finite expiry.
        db.execute("UPDATE delegations SET persistent=TRUE WHERE workspace_id='w5' AND grant_id='open'")
    except integrity_error:pass
    else:raise AssertionError("grant lifetime constraint accepted incompatible legacy expiry")
    assert db.execute("SELECT expires_ms,persistent FROM delegations WHERE workspace_id='w5' AND grant_id='open'").fetchone()==(99999,False)
