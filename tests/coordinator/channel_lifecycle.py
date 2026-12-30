#!/usr/bin/env python3
"""One-shot channel lifecycle checks on actual SQLite and PG signed browsers."""
import json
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
    a=post('dev/a','channel lifecycle root')
    reply=owner.json_call(messages,'POST',{'re':a['id'],'text':'channel lifecycle reply'})['message']
    refused('dev/a','dev/a','invalid_request',400)
    refused('dev/a','ops','channel_exists',409)
    refused('missing','other','channel_not_found',404)
    moved=rename('dev/a','moved/a');assert moved['id']==made['dev/a']['id'] and moved['path']=='moved/a'
    view=owner.json_call(messages+'/'+a['id']);assert view['message']['channel']=='moved/a' and view['message']['version']==a['version']
    assert [(r['id'],r['channel'],r['version']) for r in view['replies']]==[(reply['id'],'moved/a',reply['version'])]
    late=owner.json_call(messages,'POST',{'re':a['id'],'text':'after move'})['message'];assert late['channel']=='moved/a'
    fresh=create('dev/a');assert fresh['id']!=moved['id'] and not owner.json_call(messages+'?channel=dev%2Fa')['messages']
    # Prevent presence or absence of either path acting as an oracle for
    # actors without manage rights there; verify all refused writes unchanged.
    grant([{'kind':'everyone'}],{'locked/':[]})
    state=lambda:execute(root,pg,'SELECT channel_id,path FROM channels WHERE workspace_id=? ORDER BY path',(ws,))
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
    return {'literalChannelPrefix':'pass','prefixPaginationAndBounds':'pass','renameStableIdentity':'pass','renameAuthorizationNoOracle':'pass','renameGrantConflictAtomic':'pass'}

if __name__=='__main__':main(suite)
