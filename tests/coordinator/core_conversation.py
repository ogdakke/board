#!/usr/bin/env python3
"""One-shot native core conversation probe: actual signed browser and DCR on both DBs.
No external service, real user credentials, event replay or restart harness.
"""
import argparse, concurrent.futures, json, os, secrets, shutil, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode, quote
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/'tests/perf'));import bench
sys.path.insert(0,str(repo/'tests/b5'));from live import database, execute


def suite(browser,base,root,pg):
    messages=base+'/messages';ws=base.rsplit('/',1)[1]
    for path in ('alpha','hidden','other'):
        browser.json_call(base+'/channels','POST',{'path':path})
    def post(**fields):return browser.json_call(messages,'POST',fields)['message']
    def read(id,**q):return browser.json_call(messages+'/'+id+('?' + urlencode(q) if q else ''))
    def update(id,operation,body):return browser.json_call(messages+'/'+id+'/'+operation,'POST',body)['message']
    def error_route(path,want,code,method='GET',body=None):
        status,raw,_=browser.call(path,method,body)
        assert status==want,(path.split('?')[0],status,want)
        data=json.loads(raw);assert data['error']['code']==code,(code,data['error']['code'])
        return data
    def reply(parent,**fields):return post(re=parent,**fields)
    def threads(*labels,**q):return browser.json_call(base+'/threads?'+urlencode([('channel','alpha'),*[('label',label) for label in labels],*q.items()]))
    def ids(page):return [r['message']['id'] for r in page['threads']]
    main=post(channel='alpha',text='root',id='root-once',labels={'state':'ready','group':'probe'})
    rid=main['id'];assert post(channel='alpha',text='root',id='root-once',labels={'state':'ready','group':'probe'})['id']==rid
    assert browser.json_call(base+'/posts/root-once')['message']['id']==rid
    error_route(base+'/posts/never',404,'post_not_found')
    changed=post(channel='alpha',text='different',id='root-once');assert changed['id']==rid and changed['text']=='root'
    first=reply(rid,text='first',after=rid,id='reply-once',labels={'kind':'tracked'})
    nested=reply(first['id'],text='nested',after=first['id'],id='nested-once')
    assert nested['re']==rid and nested['replyTo']==first['id']
    assert reply(rid,text='first',after=rid,id='reply-once',labels={'kind':'tracked'})['id']==first['id']
    assert [r['id'] for r in read(nested['id'],after=rid,limit=1)['replies']]==[first['id']]
    assert [r['id'] for r in read(rid,after=first['id'])['replies']]==[nested['id']]
    assert [r['id'] for r in read(rid,limit=1)['replies']]==[nested['id']]
    old_page=read(rid,after=rid,limit=1);assert old_page['cursor']
    assert [r['id'] for r in read(rid,after=old_page['cursor'])['replies']]==[nested['id']]
    foreign=post(channel='other',text='foreign thread');hidden=post(channel='hidden',text='hidden synthetic content')
    execute(root,pg,"UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='hidden'",(ws,))
    missing=secrets.token_urlsafe(32)
    wrong=[error_route(messages+'/'+rid+'?'+urlencode({'after':a}),400,'invalid_request') for a in (foreign['id'],hidden['id'])]
    assert wrong[0]==wrong[1]
    error_route(messages+'/'+rid+'?'+urlencode({'after':missing}),404,'message_not_found')
    error_route(messages+'/'+foreign['id']+'?'+urlencode({'after':old_page['cursor']}),400,'invalid_cursor')
    gone=update(nested['id'],'delete',{'revision':nested['revision']});assert gone['deleted'] and gone['text']==''
    error_route(messages,409,'newer_message','POST',{'re':rid,'after':first['id'],'text':'stale'})
    def race(n):return browser.call(messages,'POST',{'re':rid,'after':nested['id'],'text':f'concurrent-{n}','id':f'race-{n}'})
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:raced=list(pool.map(race,range(3)))
    assert sorted(x[0] for x in raced)==[200,409,409]
    winner=json.loads(next(x[1] for x in raced if x[0]==200))['message']
    assert all(json.loads(raw)['error']['code']=='newer_message' for status,raw,_ in raced if status==409)
    assert [r['id'] for r in read(rid,after=nested['id'])['replies']]==[winner['id']]
    assert len(read(rid)['replies'])==3 and read(rid)['replies'][1]['deleted']
    # Filter each individual matching message over own or root labels: one
    # root carries group, one reply kind; another thread splits kind/flag
    # over two replies, which must NOT satisfy the two-label filter.
    decoy=post(channel='alpha',text='split filters',labels={'group':'probe'})
    reply(decoy['id'],text='left',labels={'state':'ready'})
    reply(decoy['id'],text='right',labels={'kind':'tracked'})
    assert ids(threads('state=ready|blocked','kind=tracked','group=probe'))==[rid]
    detail=threads('kind=tracked','state=ready|blocked')['threads'][0]
    assert detail['message']['id']==rid and detail['last']['id']==winner['id'] and detail['replies']==2
    second=post(channel='alpha',text='second match',labels={'group':'probe','state':'ready','kind':'tracked'})
    page=threads('group=probe','state=ready','kind=tracked',limit=1);assert page['older'] and ids(page)==[second['id']]
    assert ids(threads('group=probe','state=ready','kind=tracked',limit=1,before=page['older']))==[rid]
    error_route(base+'/threads?'+urlencode([('channel','alpha'),('label','group=probe'),('label','state=ready'),('label','kind=changed'),('before',page['older'])]),400,'invalid_cursor')
    error_route(base+'/threads?channel=alpha&channel=other',400,'invalid_request')
    # Atomic label compare-and-set, independent revision. A label and
    # reaction bump version without altering the edit revision.
    before=read(second['id'])['message']
    def claim(n):return browser.call(messages+'/'+second['id']+'/labels','POST',{'set':{'owner':f'a{n}'},'if':{'owner':None}})
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:claims=list(pool.map(claim,range(3)))
    assert sorted(x[0] for x in claims)==[200,409,409]
    assert all(json.loads(raw)['error']['code']=='label_conflict' for status,raw,_ in claims if status==409)
    after=read(second['id'])['message'];assert after['revision']==before['revision'] and after['version']==before['version']+1
    error_route(messages+'/'+second['id']+'/labels',409,'label_conflict','POST',{'set':{'owner':'bad'},'if':{'owner':'absent'}})
    # Alias reactions are idempotent, update version alone, and removal
    # works with another alias. Text edit checks the independent revision.
    reaction=messages+'/'+second['id']+'/reactions'
    assert browser.json_call(reaction,'POST',{'emoji':'+1'})=={'ok':True}
    reacted=read(second['id'])['message']
    assert reacted['version']==after['version']+1 and reacted['revision']==after['revision']
    assert len(reacted['reactions']['thumbs_up'])==1
    assert browser.json_call(reaction,'POST',{'emoji':'thumbsup'})=={'ok':True}
    assert read(second['id'])['message']['version']==reacted['version']
    assert browser.json_call(reaction,'POST',{'emoji':'thumbsup','remove':True})=={'ok':True}
    unreacted=read(second['id'])['message']
    assert unreacted['version']==reacted['version']+1 and unreacted['revision']==after['revision'] and not unreacted['reactions']
    edited=update(second['id'],'edit',{'text':'edited match','revision':after['revision']})
    assert edited['revision']==after['revision']+1 and edited['version']==unreacted['version']+1
    assert edited['labels']==after['labels']
    error_route(messages+'/'+second['id']+'/edit',409,'revision_conflict','POST',{'text':'stale edit','revision':after['revision']})
    # Tombstone drops its own labels, and its thread no longer matches them.
    update(second['id'],'delete',{'revision':edited['revision']})
    assert read(second['id'])['message']['labels']=={}
    assert second['id'] not in ids(threads('kind=tracked','group=probe'))
    error_route(messages+'/'+second['id']+'/edit',400,'message_deleted','POST',{'text':'late edit','revision':edited['revision']+1})
    error_route(reaction,400,'message_deleted','POST',{'emoji':'eyes'})
    # Actual DCR (not pre-seeded bearer): read permission only in alpha.
    redirect='http://127.0.0.1:38080/callback';scopes=['board:read'];client=bench.dcr_register(browser,'core anchor fixture',redirect,scopes)
    _,verifier,code=bench.dcr_enroll(browser,client,redirect,scopes,channels='e0:1')
    token_fields={'grant_type':'authorization_code','client_id':client,'redirect_uri':redirect,'resource':browser.origin+'/mcp','code':code,'code_verifier':verifier}
    status,raw,_=bench.request(browser.port,'/oauth/token','POST',urlencode(token_fields).encode(),{'Content-Type':'application/x-www-form-urlencoded'},30)
    assert status==200,('DCR token',status);token=json.loads(raw)['access_token']
    def mcp(arguments):
        name='board_thread_get';meta={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2026-07-28','Mcp-Method':'tools/call','Mcp-Name':name}
        payload={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'_meta':meta,'name':name,'arguments':arguments}}
        status,raw,_=bench.request(browser.port,'/mcp','POST',json.dumps(payload).encode(),headers,30)
        assert status==200 and token.encode() not in raw and b'hidden synthetic content' not in raw
        return json.loads(raw)['result']
    def ok(arguments):
        r=mcp(arguments);assert not r['isError'],('MCP read',r['content'][0]['text'] if r['isError'] else '')
        return r['structuredContent']
    got=ok({'id':nested['id'],'after':rid,'limit':1});assert got['root']['id']==rid and [r['id'] for r in got['replies']]==[first['id']] and got['nextCursor']
    next_page=ok({'id':nested['id'],'cursor':got['nextCursor'],'limit':1});assert [r['id'] for r in next_page['replies']]==[nested['id']] and next_page['replies'][0]['deleted']
    assert [r['id'] for r in ok({'id':rid,'after':nested['id']})['replies']]==[winner['id']]
    for a in (foreign['id'],hidden['id'],missing):
        r=mcp({'id':rid,'after':a});assert r['isError'] and r['content'][0]['text']=='invalid_after'
    r=mcp({'id':rid,'after':first['id'],'cursor':got['nextCursor']});assert r['isError'] and r['content'][0]['text']=='invalid_request'
    return {'postIdempotency':'pass','replyAfterRace':'pass','threadAnchors':'pass','repeatedLabels':'pass','labelReactionRevisionTombstone':'pass','dcrMcpAnchors':'pass'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--binary',type=Path,required=True);p.add_argument('--revision',required=True);p.add_argument('--auth-venv',type=Path,required=True);p.add_argument('--pg-native',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True);a=p.parse_args()
    assert subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()==a.revision
    assert not subprocess.check_output(['git','-C',repo,'status','--porcelain'],text=True).strip()
    os.umask(0o077);a.scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix='core-provider-') as pack:
        provider=Path(pack)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.auth_venv.resolve(),revision=a.revision),provider)
        mcp=provider/'mcp';mcp.mkdir();shutil.copytree(provider/'google/venv',mcp/'venv')
        for f in ('helper.py','authorization.py'):shutil.copyfile(repo/'src/auth/mcp'/f,mcp/f)
        for postgres in (False,True):
            with tempfile.TemporaryDirectory(dir=a.scratch,prefix='core-data-') as data,database(a.pg_native,postgres) as (db_env,pg):
                root=Path(data);port=bench.free_port();browser=bench.Browser(port)
                env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
                     'BOARD_DATA_DIR':str(root/'data'),'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,
                     'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_MCP_ENABLED':'true','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
                     'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
                     'BOARD_STORAGE_DRIVER':'local','BOARD_MODE':'single','BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8',**db_env}
                bench.operator(a.binary.resolve(),'migrate',root,env,60);proof=bench.operator(a.binary.resolve(),'bootstrap-owner',root,env,60).decode().strip()
                with bench.process([a.binary.resolve(),'serve'],root,env,port,60,grace=25) as (proc,*_):
                    base,_=browser.login(proof,60);result=suite(browser,base,root,pg)
                assert proc.returncode==0
                if postgres:assert not (root/'data'/'board.sqlite3').exists(),'unexpected SQLite fallback'
                print(json.dumps({'productSha':a.revision,'database':'PG18 TLS/SCRAM' if postgres else 'SQLite',**result}),flush=True)
if __name__=='__main__':main()
