"""Synthetic V10 explicit hierarchy: no actor inference or historical blind edit."""
def after_v10(db,Constraint,pg):
    if not pg: db.execute('PRAGMA foreign_keys=ON')
    yes,no=('TRUE','FALSE') if pg else ('1','0')
    assert db.execute('SELECT count(*) FROM actor_profiles').fetchone()==(0,)
    assert db.execute('SELECT count(*) FROM workspace_profiles').fetchone()==(0,)
    assert db.execute(f'SELECT count(*) FROM messages WHERE blind={yes}').fetchone()==(0,)
    def refused(sql):
        try: db.execute(sql)
        except Constraint:return
        raise AssertionError('invalid V10 profile accepted')
    # Opaque historical actor may look like a profile but is still root.
    for id in ('legacy+cli','agent5+bot','agent5+bot/one','agent5+bot/two'):
        db.execute(f"INSERT INTO actors(actor_id,kind,handle,display_name,active) VALUES('{id}','agent','{id}','fixture',{yes})")
    db.execute("INSERT INTO actor_profiles VALUES('agent5+bot','agent5','bot',NULL)")
    refused("INSERT INTO actor_profiles VALUES('agent5+bot/one','agent5','bot/one',NULL)")
    refused("INSERT INTO actor_profiles VALUES('agent5+bot/one','agent5','bot/one','missing')")
    refused("INSERT INTO actor_profiles VALUES('agent5+bot/one','agent5','bot/One','bot')")
    db.execute("INSERT INTO actor_profiles VALUES('agent5+bot/one','agent5','bot/one','bot')")
    refused("INSERT INTO actor_profiles VALUES('agent5+bot/two','agent5','bot/one','bot')")
    refused("INSERT INTO actor_profiles VALUES('agent5+bot/two','legacy+cli','bot/two','bot')")
    db.execute("INSERT INTO actor_profiles VALUES('agent5+bot/two','agent5','bot/two','bot')")
    refused("INSERT INTO actor_profiles VALUES('legacy+cli','legacy+cli','cli',NULL)")
    refused("INSERT INTO workspace_profiles VALUES('w5','legacy+cli','legacy','Legacy',NULL)")
    refused("INSERT INTO workspace_profiles VALUES('other-workspace','agent5+bot/one','one','One',NULL)")
    db.execute("INSERT INTO workspace_profiles VALUES('w5','agent5+bot/one','bot/one','ONE','https://fixture.invalid/a')")
    db.execute("INSERT INTO workspaces VALUES('profile-other','profile-other','Other',0)")
    db.execute("INSERT INTO workspace_profiles VALUES('profile-other','agent5+bot/one','bot/one','One',NULL)")
    db.execute("UPDATE workspace_profiles SET display_name='Changed' WHERE workspace_id='w5' AND profile_actor_id='agent5+bot/one'")
    assert db.execute("SELECT workspace_id,display_name,avatar FROM workspace_profiles ORDER BY workspace_id").fetchall()==[("profile-other","One",None),("w5","Changed","https://fixture.invalid/a")]
    assert db.execute("SELECT avatar FROM actors WHERE actor_id='agent5+bot/one'").fetchone()==(None,)
    assert db.execute("SELECT count(*) FROM actor_profiles WHERE principal_actor_id='agent5' AND profile_path LIKE 'bot/%'").fetchone()==(2,)
    assert db.execute("SELECT count(*) FROM actor_profiles WHERE profile_actor_id='legacy+cli'").fetchone()==(0,)
    assert db.execute(f'SELECT count(*) FROM messages WHERE blind={yes}').fetchone()==(0,)
