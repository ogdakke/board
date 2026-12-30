"""V7 registry persistence and storage bounds through both native migration runners."""
def after_v7(db, integrity_error):
    assert db.execute("SELECT count(*) FROM schema_versions").fetchone()==(0,)
    db.execute("INSERT INTO workspaces VALUES('w7','schema-board','Schema fixture',1)")
    for ws in ('w5','w7'):
        db.execute(f"""INSERT INTO schema_versions VALUES('{ws}','example',1,NULL,'{{"type":"object"}}','agent5',10)""")
    db.execute("""INSERT INTO schema_versions VALUES('w5','example',2,'v2','{"type":"object"}','agent5',11)""")
    for bad in (
        "VALUES('w5','example',1,NULL,'{}','agent5',10)",
        "VALUES('w5','bad',0,NULL,'{}','agent5',10)",
        "VALUES('w5','bad',100000,NULL,'{}','agent5',10)",
        "VALUES('missing','bad',1,NULL,'{}','agent5',10)",
        "VALUES('w5','bad',1,NULL,'{}','missing',10)",
        "VALUES('w5','bad',1,NULL,'{}','agent5',-1)",
        "VALUES('w5','bad',1,'"+'d'*2001+"','{}','agent5',10)",
        "VALUES('w5','bad',1,NULL,'"+'x'*32769+"','agent5',10)",
    ):
        try:db.execute("INSERT INTO schema_versions "+bad)
        except integrity_error:pass
        else:raise AssertionError("V7 storage constraint failed")
    persisted_v7(db)


def persisted_v7(db):
    rows=db.execute("SELECT workspace_id,name,version,description,definition_json,by_actor_id,created_ms FROM schema_versions ORDER BY workspace_id,name,version").fetchall()
    assert rows==[('w5','example',1,None,'{"type":"object"}','agent5',10),('w5','example',2,'v2','{"type":"object"}','agent5',11),('w7','example',1,None,'{"type":"object"}','agent5',10)]
