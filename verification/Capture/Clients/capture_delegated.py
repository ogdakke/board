"""Current selected DCR delegated readback boundary (no credential material)."""

def selected_grant(db, workspace, grant, agent, owner, channel_id, channel, scopes, permissions, decode):
    rows = db.execute(
        'SELECT grant_id,actor_id,owner_user_id,service_actor_id,scopes_json,expires_ms,revoked_ms FROM delegations WHERE workspace_id=?',
        (workspace,),
    ).fetchall()
    assert len(rows) == 1, 'unexpected selected grant count'
    gid, aid, uid, service, stored_scopes, expiry, revoked = rows[0]
    assert (gid, aid, uid, service, revoked) == (grant, agent, owner, None, None)
    assert sorted(decode(stored_scopes)) == sorted(scopes)
    # DCR exact-path consent is persisted as a path-basis rule, not the
    # removed legacy delegation_channels table / restricted_channels flag.
    rules = db.execute(
        'SELECT basis,pattern,anchor_id,permissions,level FROM grant_can_rules WHERE workspace_id=? AND grant_id=?',
        (workspace, grant),
    ).fetchall()
    assert rules == [('path', channel, None, permissions, 3)], 'unexpected selected consent rule'
    effective = db.execute(
        'SELECT channel_id,permissions FROM grant_can_channels WHERE workspace_id=? AND grant_id=?',
        (workspace, grant),
    ).fetchall()
    assert effective == [(channel_id, permissions)], 'unexpected selected consent channel projection'
    # This fixture never changes board governance. Independently ensure the
    # initial board policy still has its ordinary all-users/all-apps default.
    principals = db.execute(
        'SELECT grant_id,kind,principal_key FROM board_grant_principals WHERE workspace_id=? ORDER BY grant_id,kind,principal_key',
        (workspace,),
    ).fetchall()
    assert principals == [('default','all-apps',''),('default','all-users','')]
    can = db.execute(
        'SELECT grant_id,pattern,permissions,written FROM board_grant_can WHERE workspace_id=?',
        (workspace,),
    ).fetchall()
    assert can == [('default','*',63,64)], 'unexpected selected board policy'
    return expiry

BASE_MESSAGE_FIELDS = {
    'id','channel','thread_id','root_id','reply_to_id','actor_id','on_behalf_of',
    'text','deleted','created_ms','revision','version',
}
EMPTY_LIST_FIELDS = ('reactions','attachments','labels','blocks')

def selected_public_message(message, actor, owner, sym):
    expected = BASE_MESSAGE_FIELDS | set(EMPTY_LIST_FIELDS) | {'reactions_more'}
    assert type(message) is dict and set(message) == expected
    assert message['actor_id'] == actor
    assert message['reactions_more'] is False
    assert all(type(message[k]) is list and message[k] == [] for k in EMPTY_LIST_FIELDS), 'unexpected selected message decorations'
    return {
        'id':sym('message',message['id']), 'channel':message['channel'],
        'thread':sym('thread',message['thread_id']),
        'root':sym('message',message['root_id']), 'replyTo':sym('message',message['reply_to_id']),
        'actor':22, 'text':message['text'], 'revision':message['revision'],
        'version':message['version'], 'deleted':message['deleted'],
        'createdMs':message['created_ms'], 'onBehalfMatchesOwner':message['on_behalf_of']==owner,
        'decorations':{k:message[k] for k in (*EMPTY_LIST_FIELDS,'reactions_more')},
    }
