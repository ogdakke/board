"""Synthetic V4 grants exercised by both native migration runners."""
def before_v5(db):
    db.execute("INSERT INTO workspaces VALUES('w5','grant-board','Grant fixture',1)")
    db.execute("INSERT INTO memberships VALUES('w5','oidc-a','m5','owner',TRUE)")
    db.execute("INSERT INTO actors VALUES('agent5','agent',NULL,'agent5','A',NULL,TRUE)")
    db.execute("INSERT INTO channels VALUES('w5','old','dev',1,'workspace'),('w5','other','dev/test',1,'workspace')")
    for grant, restricted in [('open',False), ('exact',True), ('empty',True)]:
        db.execute(f"""INSERT INTO delegations VALUES('w5','{grant}','agent5','oidc-a',NULL,'["message:write"]',{restricted},99999,NULL)""")
    db.execute("INSERT INTO delegation_channels VALUES('w5','exact','old')")


def after_v5(db):
    assert db.execute("SELECT DISTINCT scopes_json FROM delegations WHERE workspace_id='w5'").fetchall()==[('["message:write"]',)]
    def masks(grant):
        return dict(db.execute(f"SELECT channel_id,permissions FROM grant_can_channels WHERE workspace_id='w5' AND grant_id='{grant}'").fetchall())
    assert masks('open')=={'old':63,'other':63} and masks('empty')=={} and masks('exact')=={'old':63}
    db.execute("UPDATE channels SET path='renamed' WHERE workspace_id='w5' AND channel_id='old'")
    assert masks('exact')=={'old':63}
    db.execute("DELETE FROM channels WHERE workspace_id='w5' AND channel_id='old'")
    db.execute("INSERT INTO channels VALUES('w5','new','dev',1,'workspace')")
    assert masks('exact')=={} and masks('open')=={'new':63,'other':63}
    def rule(pattern,permissions,level):
        db.execute(f"INSERT INTO grant_can_rules VALUES('w5','empty','path','{pattern}',NULL,{permissions},{level})")
    rule('*',63,1)
    assert masks('empty')=={} # everyone only does not admit a caller
    rule('*',2,3);rule('dev/',0,1);rule('dev/test/',1,2);rule('dev/test/',2,2)
    assert masks('empty')=={'new':0,'other':3} # deepest subtree includes stem; ties unite
    rule('dev/test',0,1)
    assert masks('empty')=={'new':0,'other':0} # exact everyone beats less-specific named and group
