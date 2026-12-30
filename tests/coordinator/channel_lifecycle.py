#!/usr/bin/env python3
"""One-shot channel lifecycle checks on actual SQLite and PG signed browsers."""
import concurrent.futures,json
from urllib.parse import parse_qs,urlsplit,urlencode
from core_conversation import main, bench, execute


def suite(owner,base,root,pg):
    ws=base.rsplit('/',1)[1];channels=base+'/channels';messages=base+'/messages';grants=base+'/grants'
    def create(path):return owner.json_call(channels,'POST',{'path':path})['channel']
    def post(path,text):return owner.json_call(messages,'POST',{'channel':path,'text':text})['message']
    def read(b,**query):return b.json_call(channels+('?' + urlencode(query) if query else ''))
    def paths(b=owner,**query):return [r['path'] for r in read(b,**query)['channels']]
    def error(b,path,status,code,method='GET',body=None):
        st,data,_=b.call(path,method,body);assert st==status,(path.split('?')[0],st,status)
        result=json.loads(data);assert result['error']['code']==code,(result['error']['code'],code);return result
    def rename(before,after,b=owner):return b.json_call(channels+'/rename','POST',{'from':before,'to':after})['channel']
    def refused(before,after,code='forbidden',status=403,b=owner):return error(b,channels+'/rename',status,code,'POST',{'from':before,'to':after})
    def grant(principals,can):return owner.json_call(grants,'POST',{'principals':principals,'can':can})
    made={path:create(path) for path in ('dev','dev/a','development','de_v','dev-hidden','ops','locked/existing','grant-source/note')}
    execute(root,pg,"UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='dev-hidden'",(ws,))
    assert paths(prefix='dev')==['dev','dev/a','development']
    assert paths(prefix='dev/')==['dev/a']
    assert paths(prefix='de_')==['de_v'] and paths(prefix='de%')==[]
    assert paths(prefix='DEV')==[] and paths(prefix='é')==[]
    page=read(owner,prefix='dev',limit=1);assert [r['path'] for r in page['channels']]==['dev'] and page['next']
    second=read(owner,prefix='dev',limit=1,after=page['next']);assert [r['path'] for r in second['channels']]==['dev/a'] and second['next']
    last=read(owner,prefix='dev',limit=1,after=second['next']);assert [r['path'] for r in last['channels']]==['development'] and last['next'] is None
    error(owner,channels+'?'+urlencode({'prefix':'dev/','after':page['next']}),400,'invalid_cursor')
    error(owner,channels+'?prefix=',400,'invalid_request')
    assert paths(prefix='a'*501)==[]
    error(owner,channels+'?prefix='+'a'*502,400,'invalid_request')
    error(owner,channels+'?prefix=%00',400,'invalid_request')
    # Path-authorized rename moves a channel identity and all its messages,
    # not children/sibling paths or message version. Destination collisions
    # and a self-rename fail; its old path is independently reusable.
    a=post('dev/a','channel lifecycle root 100% RAW_')
    reply=owner.json_call(messages,'POST',{'re':a['id'],'text':'channel lifecycle reply'})['message']
    refused('dev/a','dev/a','invalid_request',400)
    refused('dev/a','ops','channel_exists',409)
    refused('missing','other','channel_not_found',404)
    epoch=lambda:execute(root,pg,'SELECT auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,))[0][0]
    before_epoch=epoch()
    moved=rename('dev/a','moved/a');assert moved['id']==made['dev/a']['id'] and moved['path']=='moved/a'
    assert epoch()==before_epoch+1 # No grant rows change, but path auth can.
    view=owner.json_call(messages+'/'+a['id']);assert view['message']['channel']=='moved/a' and view['message']['version']==a['version']
    assert [(r['id'],r['channel'],r['version']) for r in view['replies']]==[(reply['id'],'moved/a',reply['version'])]
    late=owner.json_call(messages,'POST',{'re':a['id'],'text':'after move'})['message'];assert late['channel']=='moved/a'
    fresh=create('dev/a');assert fresh['id']!=moved['id'] and not owner.json_call(messages+'?channel=dev%2Fa')['messages']
    # The V8 literal-search projection still follows the stable channel on
    # rename. Old path reuse cannot expose the moved thread, even by text.
    def search(channel,text):return [r['message']['id'] for r in owner.json_call(base+'/threads?'+urlencode({'channel':channel,'text':text}))['threads']]
    assert search('moved/a','LIFECYCLE ROOT 100% raw_')==[a['id']]
    assert search('dev/a','LIFECYCLE ROOT 100% raw_')==[]
    assert search('moved/a','LIFECYCLE ROOT 100X rawA')==[]
    # Prevent presence or absence of either path acting as an oracle for
    # actors without manage rights there; verify all refused writes unchanged.
    grant([{'kind':'everyone'}],{'locked/':[]})
    state=lambda:(execute(root,pg,'SELECT channel_id,path FROM channels WHERE workspace_id=? ORDER BY path',(ws,)),epoch())
    before=state();bad=[refused(x,y) for x,y in [('ops','locked/existing'),('ops','locked/missing'),('locked/existing','newplace'),('locked/missing','newplace')]]
    assert all(r==bad[0] for r in bad) and state()==before
    # Two distinct rule bindings to two folders: moving a channel's inherited
    # source rules over another grant's named destination isn't permitted.
    # The protected resource remains unchanged and callers get channel_granted.
    inv=owner.json_call('/api/invitations/issue','POST',{'workspaceId':ws,'role':'member','email':'member@example.invalid'})
    member=bench.Browser(owner.port);session=member.json_call('/api/session');member.csrf=session['csrf']
    login=member.json_call('/auth/google/start','POST',{'enrollment':'invite','workspaceId':ws,'token':inv['token']})
    query=parse_qs(urlsplit(login['authorizationUrl']).query);status,_,_=member.call('/auth/google/callback?'+urlencode({'state':query['state'][0],'code':'member'}));assert status==303
    session=member.json_call('/api/session');assert session['state']=='signedIn';member.csrf=session['csrf']
    mid=execute(root,pg,'SELECT user_id FROM actors WHERE actor_id=?',(session['actor']['id'],))[0][0]
    grant([{'kind':'user','userId':mid}],{'grant-source/':['read']})
    grant([{'kind':'user','userId':mid}],{'grant-target/':['read']})
    before=state();conflict=refused('grant-source/note','grant-target','channel_granted',409);assert state()==before
    assert 'grant-' not in json.dumps(conflict) # redacted, no source/destination or grant details
    before_epoch=epoch()
    moved=rename('grant-source/note','carried-note');assert moved['id']==made['grant-source/note']['id']
    assert epoch()==before_epoch+1 # One actual carried grant, no second rename bump.
    assert paths(member,prefix='carried-note')==['carried-note']
    # Member with read + post may create, with exact 201/200 and stable ID.
    def explicit(b,path):
        st,data,_=b.call(channels,'POST',{'path':path});v=json.loads(data)
        assert st==(201 if v.get('created') is True else 200) and type(v.get('created')) is bool,('create status',st)
        return st,v
    made_status,made=explicit(member,'member-created');again_status,again=explicit(owner,'member-created')
    assert made_status==201 and again_status==200 and made['channel']['id']==again['channel']['id']
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        raced=list(pool.map(lambda _:explicit(owner,'explicit-race'),range(4)))
    assert sorted(x[0] for x in raced)==[200,200,200,201] and len({x[1]['channel']['id'] for x in raced})==1
    # A post and explicit creation contending for the same future path make
    # exactly one channel. No conversion of a failed post to empty channel.
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(explicit,owner,'create-post-race');other=pool.submit(post,'create-post-race','implicit contender')
        created=first.result()[1]['channel'];posted=other.result();assert posted['channel']=='create-post-race'
    assert explicit(owner,'create-post-race')[1]['channel']['id']==created['id']
    assert execute(root,pg,"SELECT count(*) FROM channels WHERE workspace_id=? AND path='create-post-race'",(ws,))==[(1,)]
    assert len(owner.json_call(messages+'?channel=create-post-race')['messages'])==1
    # An authorized first post makes the path. A retry of that exact key
    # after moving its channel must not recreate the old empty path.
    payload={'channel':'first-implicit','text':'first implicit','id':'first-path-key'}
    first=owner.json_call(messages,'POST',payload)['message'];assert first['channel']=='first-implicit'
    assert explicit(owner,'first-implicit')[0]==200
    rename('first-implicit','moved-implicit')
    state=lambda:(execute(root,pg,'SELECT channel_id,path FROM channels WHERE workspace_id=? ORDER BY path',(ws,)),epoch())
    counts=lambda:(state(),execute(root,pg,'SELECT last_seq,auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,)),execute(root,pg,'SELECT count(*) FROM messages WHERE workspace_id=?',(ws,)),execute(root,pg,'SELECT count(*) FROM tasks WHERE workspace_id=?',(ws,)),execute(root,pg,'SELECT count(*) FROM idempotency WHERE workspace_id=?',(ws,)))
    before=counts();error(owner,messages,409,'duplicate_id','POST',payload);assert counts()==before
    # A subsequent fresh write to the freed path is a separate channel.
    fresh=post('first-implicit','new path, new id');assert fresh['id']!=first['id'];assert owner.json_call(messages+'/'+first['id'])['message']['channel']=='moved-implicit'
    # Invalid attachment, invalid text, and path-denied writes leave no
    # durable row, auth epoch, message, or event head behind.
    before=counts()
    error(owner,messages,404,'attachment_not_found','POST',{'channel':'rollback-attachment','text':'bad','attachments':['not-a-real-attachment']})
    error(owner,messages,400,'invalid_request','POST',{'channel':'rollback-text','text':''})
    error(owner,messages,404,'channel_not_found','POST',{'channel':'locked/future','text':'denied'})
    assert counts()==before
    # V7 schema checks remain inside the materializing write transaction.
    registered=owner.json_call(base+'/schemas','POST',{'name':'channel-fixture','version':1,'schema':{'type':'object','required':['run'],'properties':{'run':{'type':'integer'}},'additionalProperties':False}})
    assert registered['created'] and registered['schema']['id']=='channel-fixture@1'
    block=lambda data,ident='channel-fixture@1':f'```json#{ident}\n{json.dumps(data)}\n```'
    good=block({'run':1});bad=block({'run':'invalid'});unknown=block({},'absent@9')
    expected=[{'schema':'channel-fixture','version':1,'data':{'run':1}}]
    before=counts()
    error(owner,messages,400,'invalid_block','POST',{'channel':'schema-invalid-first','text':bad})
    error(owner,messages,400,'schema_not_found','POST',{'channel':'schema-absent-first','text':unknown})
    error(owner,base+'/tasks',400,'schema_not_found','POST',{'channel':'schema-task-absent','text':unknown})
    error(owner,base+'/tasks/batch',400,'invalid_block','POST',{'channel':'schema-batch-rollback','tasks':[{'text':good},{'text':bad}]})
    assert counts()==before
    first_block=post('schema-valid-first','structured first\n\n'+good)
    assert first_block['blocks']==expected and owner.json_call(messages+'/'+first_block['id'])['message']['blocks']==expected
    # The same tenant-denial response for a genuinely absent workspace and
    # a real workspace without this actor's membership. Neither is modified.
    execute(root,pg,"INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('foreign','foreign','Synthetic foreign',0)")
    execute(root,pg,"INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
    for suffix in ('channels','messages'):
        body={'path':'unwanted'} if suffix=='channels' else {'channel':'unwanted','text':'unauthorized'}
        a=error(owner,'/workspaces/foreign/'+suffix,404,'channel_not_found','POST',body)
        b=error(owner,'/workspaces/nonexistent/'+suffix,404,'channel_not_found','POST',body)
        assert a==b
    assert execute(root,pg,"SELECT count(*) FROM channels WHERE workspace_id='foreign'")==[(0,)]
    assert execute(root,pg,"SELECT last_seq,auth_epoch FROM stream_heads WHERE workspace_id='foreign'")==[(0,0)]
    # Read-only invited viewer can't explicit-create existing or absent
    # channels. Their role ceiling remains independently enforced.
    invite=owner.json_call('/api/invitations/issue','POST',{'workspaceId':ws,'role':'viewer','email':'intruder@example.invalid'})
    viewer=bench.Browser(owner.port);session=viewer.json_call('/api/session');viewer.csrf=session['csrf']
    login=viewer.json_call('/auth/google/start','POST',{'enrollment':'invite','workspaceId':ws,'token':invite['token']})
    viewer_state=parse_qs(urlsplit(login['authorizationUrl']).query)['state'][0]
    status,_,_=viewer.call('/auth/google/callback?'+urlencode({'state':viewer_state,'code':'intruder'}));assert status==303
    session=viewer.json_call('/api/session');assert session['state']=='signedIn';viewer.csrf=session['csrf']
    before=counts()
    assert error(viewer,channels,403,'forbidden','POST',{'path':'ops'})==error(viewer,channels,403,'forbidden','POST',{'path':'viewer-new'})
    error(viewer,messages,403,'forbidden','POST',{'channel':'viewer-new','text':'not a writer'})
    assert counts()==before
    # Root task and batch creation use the same materialization path; failure
    # of a later task in a batch rolls back the earlier root and new channel.
    tasks=base+'/tasks'
    # Selected F14 task history explicitly creates its channel first. The
    # additive materializer must consume the same authorized existing row,
    # never create another channel, change the auth epoch or add an event.
    status,existing=explicit(owner,'f14-task-existing');assert status==201
    channel_id=existing['channel']['id'];prior_head,prior_epoch=execute(root,pg,'SELECT last_seq,auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,))[0]
    selected=owner.json_call(tasks,'POST',{'channel':'f14-task-existing','text':'F14 task lifecycle'})['task']
    assert selected['channel']=='f14-task-existing' and selected['task']['state']=='ready'
    assert execute(root,pg,'SELECT last_seq,auth_epoch FROM stream_heads WHERE workspace_id=?',(ws,))==[(prior_head+2,prior_epoch)]
    assert execute(root,pg,'SELECT channel_id FROM channels WHERE workspace_id=? AND path=?',(ws,'f14-task-existing'))==[(channel_id,)]
    events=execute(root,pg,'SELECT kind,actor_id,subject_id,channel_id,data_json FROM events WHERE workspace_id=? AND seq>? ORDER BY seq',(ws,prior_head))
    assert [(k,subject,ch) for k,actor,subject,ch,_ in events]==[('message.created',selected['id'],channel_id),('task.created',selected['id'],channel_id)]
    assert all(actor==selected['by']['actor'] for _,actor,_,_,_ in events)
    assert json.loads(events[1][4])=={'state':'ready','version':1}
    task=owner.json_call(tasks,'POST',{'channel':'task-first','text':'first task'})['task'];assert task['channel']=='task-first'
    batch=owner.json_call(tasks+'/batch','POST',{'channel':'batch-first','tasks':[{'text':'one'},{'text':'two'}]})['tasks'];assert len(batch)==2 and all(t['channel']=='batch-first' for t in batch)
    before=counts();error(owner,tasks+'/batch',404,'attachment_not_found','POST',{'channel':'batch-rollback','tasks':[{'text':'one'},{'text':'two','attachments':['nonexistent']}]});assert counts()==before
    # The explicit read+post endpoint may never reveal path existence to a
    # post-only user. Until the separate blind-write projection, browser
    # post-only writes fail before commit, not afterwards with a false 404.
    create('blind/existing');grant([{'kind':'user','userId':mid}],{'blind/':['post']})
    before=counts()
    d1=error(member,channels,403,'forbidden','POST',{'path':'blind/existing'});d2=error(member,channels,403,'forbidden','POST',{'path':'blind/missing'});assert d1==d2
    for path in ('blind/existing','blind/missing'):
        error(member,messages,404,'channel_not_found','POST',{'channel':path,'text':'cannot yet project blind browser post'})
    assert counts()==before
    # Actual DCR post-only agent may post to a future path covered by a
    # selected subtree. It cannot read there or create outside the grant.
    # Consent subtree choices are anchored to actual channel paths, not
    # inferred folders; choose the root itself for its future descendants.
    create('agent');redirect='http://127.0.0.1:38080/callback';scopes=['message:write']
    client=bench.dcr_register(owner,'channel creation fixture',redirect,scopes)
    _,verifier,code=bench.dcr_enroll(owner,client,redirect,scopes,channels='x:0,s0:2')
    actor,gid=bench.dcr_actor_grant(owner,ws,client)
    assert set(execute(root,pg,'SELECT pattern,permissions FROM grant_can_rules WHERE workspace_id=? AND grant_id=?',(ws,gid)))=={('*',0),('agent/',2)}
    fields={'grant_type':'authorization_code','client_id':client,'redirect_uri':redirect,'resource':owner.origin+'/mcp','code':code,'code_verifier':verifier}
    status,raw,_=bench.request(owner.port,'/oauth/token','POST',urlencode(fields).encode(),{'Content-Type':'application/x-www-form-urlencoded'},30)
    assert status==200,('token',status);token=json.loads(raw)['access_token']
    def rpc(name,args):
        meta={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
        hdr={'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2026-07-28','Mcp-Method':'tools/call','Mcp-Name':name}
        p={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'_meta':meta,'name':name,'arguments':args}}
        st,raw,_=bench.request(owner.port,'/mcp','POST',json.dumps(p).encode(),hdr,30)
        assert token.encode() not in raw and st==200,('MCP',name,st)
        return json.loads(raw)['result']
    made=rpc('board_post',{'channel':'agent/future','text':'blind agent first','idempotencyKey':'future-agent'})
    assert not made['isError'] and set(made['structuredContent'])=={'message_id','replayed'}
    msg=made['structuredContent']['message_id'];m=owner.json_call(messages+'/'+msg)['message'];assert m['channel']=='agent/future' and m['by']['actor']==actor
    before=counts()
    denied=rpc('board_post',{'channel':'agent/schema-invalid','text':unknown})
    assert denied['isError'] and denied['content'][0]['text']=='schema_not_found'
    assert counts()==before
    for path in ('ops','outside/future'):
        denied=rpc('board_post',{'channel':path,'text':'denied'});assert denied['isError'] and denied['content'][0]['text']=='not_found'
    assert counts()==before
    # DCR selected a write-only subtree before this path existed. It must not
    # gain board:read through creating it; unrelated content never returned.
    denied=rpc('board_thread_get',{'id':msg});assert denied['isError']
    # The maximum concrete path length applies to implicit posts too.
    longest='x/'+'a'*2046;assert post(longest,'maximum path')['channel']==longest
    error(owner,messages,400,'invalid_request','POST',{'channel':longest+'a','text':'too long'})
    return {'literalChannelPrefix':'pass','prefixPaginationAndBounds':'pass','renameStableIdentity':'pass','renameAuthorizationNoOracle':'pass','renameGrantConflictAtomic':'pass','explicitReadPostCreateRace':'pass','implicitPostTaskAndReplay':'pass','failedCreationAtomicRollback':'pass','tenantAndViewerUpperCaps':'pass','dcrPostOnlyFuturePath':'pass','longestChannelPath':'pass','v8LiteralSearchAfterRename':'pass','v7SchemaMaterializationAtomicRollback':'pass','existingChannelTaskEventAndAuthorityIdentity':'pass'}

if __name__=='__main__':main(suite)
