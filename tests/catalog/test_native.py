#!/usr/bin/env python3
"""Actual native listener Catalog parity: attachment names/media/ranges/headers,
schema validation/errors/blocks, literal/filtered search and profile ancestry.
Disposable loopback fixture on SQLite/local and optionally PostgreSQL/local.
"""
import argparse, base64, contextlib, hashlib, json, os, pathlib, secrets, shutil, socket, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlencode, urlparse
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'perf'))
import bench

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--binary',required=True,type=Path)
    ap.add_argument('--repo',required=True,type=Path)
    ap.add_argument('--revision',required=True)
    ap.add_argument('--venv',required=True,type=Path)
    ap.add_argument('--scratch',required=True,type=Path)
    ap.add_argument('--pg-native',type=Path)
    a=ap.parse_args(); repo=a.repo.resolve(); binary=a.binary.resolve(); os.umask(0o077)
    assert subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()==a.revision
    assert not subprocess.check_output(['git','-C',str(repo),'status','--porcelain'],text=True).strip()
    vectors=json.loads((Path(__file__).with_name('vectors.json')).read_text())
    a.scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix='catalog-provider-') as pdir, tempfile.TemporaryDirectory(dir=a.scratch,prefix='catalog-data-') as ddir:
        providers=Path(pdir)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.venv.resolve(),revision=a.revision),providers)
        mcp=providers/'mcp'; mcp.mkdir()
        shutil.copytree(a.venv.resolve(),mcp/'venv',symlinks=False,ignore=lambda path,names:['lib64'] if Path(path)==a.venv.resolve() and 'lib64' in names else [])
        for name in ('helper.py','authorization.py'): shutil.copyfile(repo/'src/auth/mcp'/name,mcp/name)
        for postgres in ([False,True] if a.pg_native else [False]):
            with database(a.pg_native,postgres) as (db_env,pg):
                root=Path(ddir)/('pg' if postgres else 'sqlite'); root.mkdir(); port=bench.free_port(); browser=bench.Browser(port)
                env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
                     'BOARD_DATA_DIR':str(root/'data'),'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,
                     'BOARD_AUTH_PROVIDER_ROOT':str(providers),'BOARD_MCP_ENABLED':'true',
                     'BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com','BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),
                     'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
                     'BOARD_STORAGE_DRIVER':'local','BOARD_MODE':'single','BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'6',**db_env}
                bench.operator(binary,'migrate',root,env,60); proof=bench.operator(binary,'bootstrap-owner',root,env,60).decode().strip()
                with bench.process([binary,'serve'],root,env,port,60,grace=25) as (proc,*_):
                    base,_=browser.login(proof,60); ws=base.rsplit('/',1)[1]
                    check_attachments(browser,port,base,vectors,root,pg,ws)
                    check_schemas(browser,base)
                    check_search(browser,base,root,pg,ws)
                    check_profile_search(browser,base,root,pg,ws)
                    check_legacy_mentions(browser,base,root,pg,ws)
                    check_legacy_transfer(browser,port,base,root,pg,ws,env)
                assert proc.returncode==0,'server did not stop cleanly'
                print(('PostgreSQL18.7' if postgres else 'SQLite')+' actual listener Catalog parity PASS',flush=True)
    print(json.dumps({'productSha':a.revision,'vectors':{k:len(v) for k,v in vectors.items()},'sqlite':'pass','postgres':'pass' if a.pg_native else 'not-run'}))

@contextlib.contextmanager
def database(pg_path,postgres):
    if not postgres:
        yield {'BOARD_DB_DRIVER':'sqlite'},None; return
    import psycopg
    from psycopg import sql
    sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'d2')); from fixture import cluster
    with cluster(pg_path) as (admin,datadir):
        runtime=dict(admin,user='catalog_runtime',database='catalog_fixture',password=secrets.token_urlsafe(36))
        import psycopg as p
        for attempt in range(30):
            try:
                conn=p.connect(host=admin['host'],hostaddr=admin['hostaddr'],port=admin['port'],dbname=admin['database'],user=admin['user'],password=admin['password'],sslmode='verify-full',sslrootcert=admin['ca'],channel_binding='require',autocommit=True,connect_timeout=3); break
            except p.OperationalError as e:
                if 'the database system is starting up' not in str(e) or attempt==29: raise
                time.sleep(.1)
        with conn as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(runtime['user']),sql.Literal(runtime['password'])))
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(runtime['database']),sql.Identifier(runtime['user'])))
            db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(runtime['database'])))
        dsn='postgresql://'+quote(runtime['user'],safe='')+':'+quote(runtime['password'],safe='')+'@'+runtime['host']+':'+str(runtime['port'])+'/'+runtime['database']+'?'+urlencode({'hostaddr':runtime['hostaddr'],'sslmode':'verify-full','sslrootcert':runtime['ca']})
        yield {'BOARD_DB_DRIVER':'postgres','BOARD_DB_URL':dsn},runtime

def sql_query(root,pg,statement,params=()):
    if pg:
        import psycopg
        with psycopg.connect(host=pg['host'],hostaddr=pg['hostaddr'],port=pg['port'],dbname=pg['database'],user=pg['user'],password=pg['password'],sslmode='verify-full',sslrootcert=pg['ca'],channel_binding='require',autocommit=True,connect_timeout=3) as db:
            cur=db.execute(statement.replace('?','%s'),params); return cur.fetchall() if cur.description else []
    with sqlite3.connect(root/'data'/'board.sqlite3',timeout=10) as db:
        db.execute('PRAGMA foreign_keys=ON')
        cur=db.execute(statement,params); rows=cur.fetchall() if cur.description else []; db.commit(); return rows

def raw(port,route,method='GET',body=None,headers=None,timeout=30):
    st,data,heads=bench.request(port,route,method,body,headers or {},timeout)
    return st,data,{k.lower():v for k,v in heads}

def upload_headers(browser,channel='integration',name='file.bin',ctype='application/octet-stream'):
    return {**browser.headers(False),'Origin':browser.origin,'X-Board-CSRF':browser.csrf or '',
            'Content-Type':ctype,'X-Board-Channel':quote(channel,safe=''),'X-Board-Filename':quote(name,safe='')}

def check_attachments(browser,port,base,vectors,root,pg,ws):
    browser.json_call(base+'/channels','POST',{'path':'integration'})
    route=base+'/attachments'
    for case in vectors['names']:
        h=upload_headers(browser,'integration',case['input'],'application/octet-stream')
        st,body,_=raw(port,route,'POST',b'payload',h)
        if case['problem']:
            assert st==400,(case['input'],st,body[:200])
            err=json.loads(body)['error']
            assert err['code']=='invalid_attachment' and err['message']==case['problem'],(case['input'],err)
        else:
            assert st==201,(case['input'],st,body[:200])
            made=json.loads(body)['attachment']
            assert made['name']==case['name'],(case['input'],made)
            assert len(made['id'])==22 and made['id'][0]!='-',made
    for case in vectors['media']:
        h=upload_headers(browser,'integration','media.bin',case['input'])
        st,body,_=raw(port,route,'POST',b'payload',h)
        assert st==201,(case['input'],st,body[:200])
        assert json.loads(body)['attachment']['type']==case['type'],(case['input'],json.loads(body))
    # Headers: safe media inline, stored content type, exact filename encoding.
    st,body,_=raw(port,route,'POST',b'pngdata',upload_headers(browser,'integration','screens/after fix.png','Video/MP4; codecs=avc1'))
    assert st==201,body
    video=json.loads(body)['attachment']; assert (video['name'],video['type'])==('after fix.png','video/mp4'),video
    st,data,heads=raw(port,route+'/'+video['id'],headers=browser.headers(False))
    assert st==200 and data==b'pngdata' and heads['content-type']=='video/mp4',(st,heads)
    assert heads['content-disposition']=="inline; filename*=UTF-8''after%20fix.png",heads
    assert 'sandbox' in heads['content-security-policy'] and heads['x-content-type-options']=='nosniff'
    st,body,_=raw(port,route,'POST',b'<svg/>',upload_headers(browser,'integration','x.svg','image/svg+xml'))
    svg=json.loads(body)['attachment']; st,data,heads=raw(port,route+'/'+svg['id'],headers=browser.headers(False))
    assert heads['content-type']=='image/svg+xml' and heads['content-disposition'].startswith('attachment; filename*=UTF-8\'\''),heads
    rfc_name="report (final)'s*data.txt"
    st,body,_=raw(port,route,'POST',b'rfc',upload_headers(browser,'integration',rfc_name,'application/octet-stream'))
    assert st==201,body; rfc=json.loads(body)['attachment']; assert rfc['name']==rfc_name,rfc
    st,data,heads=raw(port,route+'/'+rfc['id'],headers=browser.headers(False))
    assert data==b'rfc' and heads['content-disposition']=="attachment; filename*=UTF-8''report%20%28final%29%27s%2Adata.txt",heads
    encoded=heads['content-disposition'].split("filename*=UTF-8''",1)[1]
    assert unquote(encoded)==rfc_name,(encoded,unquote(encoded))
    # Legacy stored dotfile metadata still reads, but download name falls back.
    st,body,_=raw(port,route,'POST',b'legacy',upload_headers(browser,'integration','legacy.bin','application/octet-stream'))
    legacy=json.loads(body)['attachment']
    sql_query(root,pg,'UPDATE attachments SET name=? WHERE workspace_id=? AND attachment_id=?',('.legacy-hidden',ws,legacy['id']))
    st,data,heads=raw(port,route+'/'+legacy['id'],headers=browser.headers(False))
    assert data==b'legacy' and heads['content-disposition']=="attachment; filename*=UTF-8''download",heads
    # Empty upload is refused at request validation like writeUpload.
    st,body,_=raw(port,route,'POST',b'',upload_headers(browser,'integration','empty.bin','application/octet-stream'))
    assert st==400 and json.loads(body)['error']['code']=='invalid_request',(st,body)
    # Range vectors (size 10); unsupported/malformed headers mean the whole file.
    st,body,_=raw(port,route,'POST',b'0123456789',upload_headers(browser,'integration','range.bin','application/octet-stream'))
    assert st==201,body; att=json.loads(body)['attachment']
    for case in [r for r in vectors['ranges'] if r['size']==10]:
        st,data,heads=raw(port,route+'/'+att['id'],headers={'Range':case['header'],**browser.headers(False)})
        kind=case['value']['kind']
        if kind=='full':
            assert st==200 and data==b'0123456789',(case,st,data)
        elif kind=='range':
            lo,hi=case['value']['start'],case['value']['end']
            assert st==206 and data==b'0123456789'[lo:hi+1],(case,st,data)
            assert heads['content-range']==f'bytes {lo}-{hi}/10' and heads['content-length']==str(hi-lo+1),(case,heads)
        else:
            assert st==416 and json.loads(data)['error']['code']=='range_not_satisfiable',(case,st,data)
            assert heads['content-range']=='bytes */10' and heads['accept-ranges']=='bytes',(case,heads)

def expect(browser,route,method,body,want):
    st,raw_body,_=browser.call(route,method,body)
    want=want if isinstance(want,(tuple,list,set)) else (want,)
    assert st in want,(route,st,raw_body[:300])
    return json.loads(raw_body) if raw_body else None

def check_schemas(browser,base):
    path=base+'/schemas'; definition={'type':'object','required':['id'],'properties':{'id':{'type':'string'}}}
    for inp in [
        {'name':'Bad','version':1,'schema':{'type':'object'}},
        {'name':'ok','version':0,'schema':{'type':'object'}},
        {'name':'ok','version':1,'description':'','schema':{'type':'object'}},
        {'name':'ok','version':1,'description':'😀'*1001,'schema':{'type':'object'}},
        {'name':'ok','version':1,'schema':[]},
        {'name':'ok','version':1,'schema':{'type':'object'},'view':{'root':'card'}},
    ]:
        err=expect(browser,path,'POST',inp,400); assert err['error']['code']=='invalid_request',(inp,err)
    for bad in [
        {'type':'string'},{'type':'object','properties':{'id':{'type':'string','pattern':'x'}}},
        {'type':'object','properties':{'id':{'$ref':'#'}}},{'type':'object','properties':{'ids':{'type':'array','uniqueItems':True}}},
    ]:
        err=expect(browser,path,'POST',{'name':'bad','version':1,'schema':bad},400); assert err['error']['code']=='invalid_schema',(bad,err)
    err=expect(browser,path,'POST',{'name':'git-commit','version':2,'schema':{'type':'object'}},409); assert err['error']['code']=='reserved_schema'
    made=expect(browser,path,'POST',{'name':'catalog-schema','version':1,'description':'A catalog event','schema':definition},200)
    assert made['created'] is True and made['schema']['id']=='catalog-schema@1'
    again=expect(browser,path,'POST',{'name':'catalog-schema','version':1,'description':'A catalog event','schema':{'properties':{'id':{'type':'string'}},'required':['id'],'type':'object'}},200)
    assert again['created'] is False and again['schema']==made['schema']
    changed=expect(browser,path,'POST',{'name':'catalog-schema','version':1,'description':'A catalog event','schema':{'type':'object'}},409); assert changed['error']['code']=='schema_immutable' and 'another definition' in changed['error']['message'],changed
    redescribed=expect(browser,path,'POST',{'name':'catalog-schema','version':1,'description':'Different','schema':definition},409); assert redescribed['error']['code']=='schema_immutable' and 'another description' in redescribed['error']['message'],redescribed
    desc=expect(browser,path,'POST',{'name':'catalog-desc','version':1,'description':'😀'*1000,'schema':{'type':'object'}},200); assert desc['created']
    listed=expect(browser,path,'GET',None,200); assert [s['id'] for s in listed['schemas']][:3]==['git-commit@1','vercel-deployment@1','catalog-desc@1'],listed['schemas']
    got=expect(browser,path+'/catalog-schema@1','GET',None,200); assert got['schema']==made['schema']
    missing=expect(browser,path+'/missing@1','GET',None,404); assert missing['error']['code']=='schema_not_found' and missing['error']['message']=='schema not found: missing@1',missing
    badid=expect(browser,path+'/Bad','GET',None,400); assert badid['error']['code']=='invalid_schema_id' and badid['error']['message']=="Bad doesn't name a schema: one is name@version, like sandbox@1",badid
    # Blocks are checked atomically on post; valid projections survive readback.
    good='```json#catalog-schema@1\n{"id":"evt-1"}\n```'
    posted=expect(browser,base+'/messages','POST',{'channel':'integration','text':'evidence\n\n'+good,'id':'catalog-block-ok'},(200,201))
    assert posted['message']['blocks']==[{'schema':'catalog-schema','version':1,'data':{'id':'evt-1'}}],posted
    before=expect(browser,base+'/messages?channel=integration','GET',None,200)['messages']
    bad='```json#catalog-schema@1\n{"id":1}\n```'
    err=expect(browser,base+'/messages','POST',{'channel':'integration','text':bad,'id':'catalog-block-bad'},400); assert err['error']['code']=='invalid_block' and err['error']['message']=="the catalog-schema@1 block doesn't match its schema: id must be a string",err
    err=expect(browser,base+'/messages','POST',{'channel':'integration','text':'```json#missing@1\n{}\n```','id':'catalog-block-missing'},400); assert err['error']['code']=='schema_not_found' and err['error']['message']=="the missing@1 block names a schema this board doesn't have",err
    after=expect(browser,base+'/messages?channel=integration','GET',None,200)['messages']
    assert len(after)==len(before),'invalid block wrote a message'
    # Nested/showing fences and quotes are prose, not blocks.
    shown='````markdown\n```json#catalog-schema@1\n{"id":1}\n```\n````\n> ```json#missing@1\n> {}\n> ```'
    posted=expect(browser,base+'/messages','POST',{'channel':'integration','text':shown,'id':'catalog-block-shown'},(200,201)); assert posted['message']['blocks']==[]

def check_search(browser,base,root,pg,ws):
    browser.json_call(base+'/channels','POST',{'path':'search'})
    def post(body): return browser.json_call(base+'/messages','POST',body)['message']
    r1=post({'channel':'search','text':'Catalog Needle alpha','labels':{'kind':'issue','status':'open'},'id':'cat-s1'})
    rep=post({'re':r1['id'],'text':'follow up Needle beta','labels':{'status':'done'},'id':'cat-s1r'})
    r2=post({'channel':'search','text':'Needle gamma','labels':{'kind':'issue','status':'open'},'id':'cat-s2'})
    post({'channel':'search','text':'unrelated','id':'cat-s3'})
    def search(**q):
        query={'channel':'search',**q}
        return browser.json_call(base+'/threads?'+urlencode(query,doseq=True))['threads']
    ids=lambda rows:{t['message']['id'] for t in rows}
    assert ids(search(text='needle'))=={r1['id'],r2['id']}
    assert ids(search(text='NEEDLE',label=['kind=issue','status=done']))=={r1['id']}
    assert ids(search(text='needle',label='kind=issue'))=={r1['id'],r2['id']}
    assert ids(search(text='needle',label='missing'))==set()
    assert ids(search(text='needle',**{'from':'board'}))=={r1['id'],r2['id']}
    assert ids(search(text='needle',**{'from':'slack'}))==set()
    assert ids(search(text='needle',re=rep['id']))=={r1['id']}
    assert ids(search(text='needle',re=r2['id']))=={r2['id']}
    # by=me exact; by=me/ is not a special me selector.
    owner=search(text='needle',by='me'); assert {t['message']['id'] for t in owner}=={r1['id'],r2['id']}
    assert search(text='needle',by='me/')==[]
    # Mentions: typed handle, exact atom, slash subtree, and same-message text.
    m=post({'channel':'search','text':'CatalogNeedly @UnknownTyped hi','id':'cat-m1'})
    m2=post({'channel':'search','text':'CatalogNeedly @[unresolved/agent] hi','id':'cat-m2'})
    def mids(**q):
        return {t['message']['id'] for t in browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'CatalogNeedly',**q},doseq=True))['threads']}
    assert mids(mentions='unknowntyped')=={m['id']}
    assert mids(mentions='unresolved')==set()
    assert mids(mentions='unresolved/')=={m2['id']}
    assert mids(mentions='unresolved/agent')=={m2['id']}
    assert mids(mentions='unresolved/',text='CatalogNeedly')=={m2['id']}
    assert mids(mentions='doesnotexist')==set()
    # Pinned Board mentions: a closed exact atom may hold an email, and an
    # unclosed @[ stays prose so a handle inside it still counts.
    mail=post({'channel':'search','text':'CatalogMail @[Grace@acme.com] hi','id':'cat-mail'})
    opened=post({'channel':'search','text':'CatalogOpen @[(@OpenTarget hi','id':'cat-open'})
    assert ids(search(text='CatalogMail',mentions='grace@acme.com'))=={mail['id']}
    assert ids(search(text='CatalogOpen',mentions='opentarget'))=={opened['id']}
    # Cursor binding: older cursor cannot be reused with a different filter.
    page=browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'needle','limit':1}))
    assert len(page['threads'])==1 and page['older']
    st,body,_=browser.call(base+'/threads?'+urlencode({'channel':'search','text':'different','before':page['older']}))
    assert st==400 and json.loads(body)['error']['code']=='invalid_cursor'
    rows=browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'needle','limit':1,'before':page['older']}))
    assert len(rows['threads'])==1 and rows['older'] is None
    # Forward activity after an anchor, oldest first, with a resumable cursor.
    f1=post({'channel':'search','text':'ActiveWord one','id':'cat-f1'})
    post({'channel':'search','text':'ActiveWord two','id':'cat-f2'})
    reply=post({'re':f1['id'],'text':'unrelated later','id':'cat-f1r'})
    first=browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'ActiveWord','after':f1['id']}))
    assert {t['message']['id'] for t in first['threads']}=={f1['id'],search(text='ActiveWord two')[0]['message']['id']},first
    # owner mention exact atom with + profile prefix from a known actor.
    session=browser.json_call('/api/session'); actor=session['actor']['id']
    m3=post({'channel':'search','text':'ProfileNeedle @['+actor+'+ghost] hi','id':'cat-m3'})
    def pids(**q): return {t['message']['id'] for t in browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'ProfileNeedle',**q},doseq=True))['threads']}
    assert pids(mentions=actor+'/')=={m3['id']},(actor,pids(mentions=actor+'/'))
    assert pids(mentions=actor)==set() or m3['id'] not in pids(mentions=actor)
    # Duplicate handle: fresh threads stay unresolved with candidates; a reply
    # picks the one who wrote in that thread (pinned mentions-written.test.ts:52-64).
    dup_handle='catalogduphandle'
    dup_users=[actor+'-dup-user-1',actor+'-dup-user-2']
    dup_actors=[actor+'-dup-actor-1',actor+'-dup-actor-2']
    for i in range(2):
        sql_query(root,pg,'INSERT INTO users(user_id,active,display_name) VALUES(?,?,?)',(dup_users[i],True,f'Dup User {i+1}'))
        sql_query(root,pg,'INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)',(dup_actors[i],'human',dup_users[i],dup_handle,f'Dup Actor {i+1}','',True))
        sql_query(root,pg,'INSERT INTO memberships(workspace_id,user_id,membership_id,role,active) VALUES(?,?,?,?,?)',(ws,dup_users[i],actor+f'-dup-membership-{i+1}','member',True))
    fresh=browser.json_call(base+'/messages','POST',{'channel':'search','text':'DupMention @'+dup_handle+'?','id':'cat-dup-fresh'})
    assert fresh['message']['text']=='DupMention @'+dup_handle+'?',fresh
    assert len(fresh['mentions'])==1 and fresh['mentions'][0]['actor'] is None,fresh
    assert {c['id'] for c in fresh['mentions'][0]['candidates']}==set(dup_actors),fresh
    dup_root=post({'channel':'search','text':'DupThread root','id':'cat-dup-root'})
    sql_query(root,pg,'UPDATE messages SET actor_id=? WHERE workspace_id=? AND message_id=?',(dup_actors[1],ws,dup_root['id']))
    dup_reply=browser.json_call(base+'/messages','POST',{'re':dup_root['id'],'text':'DupReply @'+dup_handle+'?','id':'cat-dup-reply'})
    assert dup_reply['message']['text']=='DupReply @['+dup_actors[1]+']?',dup_reply
    assert dup_reply['mentions']==[{'written':'@'+dup_handle,'actor':{'id':dup_actors[1],'handle':dup_handle,'name':'Dup Actor 2'},'candidates':[]}],dup_reply

def check_profile_search(browser,base,root,pg,ws):
    session=browser.json_call('/api/session'); owner=session['actor']['id']
    rows=sql_query(root,pg,'SELECT handle FROM actors WHERE actor_id=?',(owner,))
    handle=rows[0][0]
    above=owner+'+catalog'; under=owner+'+catalog/child'; sibling=owner+'+catalog2'
    for aid,h in [(above,handle+'/catalog'),(under,handle+'/catalog/child'),(sibling,handle+'/catalog2')]:
        sql_query(root,pg,'INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)',(aid,'agent',None,h,'catalog','',True))
        sql_query(root,pg,'INSERT INTO workspace_profiles(workspace_id,actor_id,principal_id) VALUES(?,?,?)',(ws,aid,owner))
    def post(body): return browser.json_call(base+'/messages','POST',body)['message']
    p1=post({'channel':'search','text':'ArchiveToken above','id':'cat-p1'})
    p2=post({'channel':'search','text':'ArchiveToken under','id':'cat-p2'})
    p3=post({'channel':'search','text':'ArchiveToken sibling','id':'cat-p3'})
    for aid,mid in [(above,p1['id']),(under,p2['id']),(sibling,p3['id'])]:
        sql_query(root,pg,'UPDATE messages SET actor_id=? WHERE workspace_id=? AND message_id=?',(aid,ws,mid))
    def ids(**q):
        return {t['message']['id'] for t in browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'ArchiveToken',**q},doseq=True))['threads']}
    assert ids(by=above)=={p1['id']},ids(by=above)
    assert ids(by=above+'/')=={p1['id'],p2['id']},ids(by=above+'/')
    assert ids(by=handle+'/catalog')=={p1['id']}
    assert ids(by=handle+'/catalog/')=={p1['id'],p2['id']}
    assert ids(by=owner)==set() # no principal-authored ArchiveToken
    assert ids(by=owner+'/')=={p1['id'],p2['id'],p3['id']}
    assert ids(by=handle+'/')=={p1['id'],p2['id'],p3['id']}
    # Mention query by handle resolves the met profile's exact actor atom.
    pm=post({'channel':'search','text':'MentionProfile @['+above+']','id':'cat-pm'})
    def mids(**q): return {t['message']['id'] for t in browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':'MentionProfile',**q},doseq=True))['threads']}
    assert mids(mentions=handle+'/catalog')=={pm['id']},mids(mentions=handle+'/catalog')
    assert mids(mentions=handle+'/')=={pm['id']},mids(mentions=handle+'/')
    assert mids(mentions=handle+'/catalog/child')==set()


def check_legacy_mentions(browser,base,root,pg,ws):
    session=browser.json_call('/api/session'); owner=session['actor']['id']
    owner_handle=sql_query(root,pg,'SELECT handle FROM actors WHERE actor_id=?',(owner,))[0][0]
    legacy_id=owner+'+MixedCaseLegacy'; legacy_handle='LegacyCaseHandle'
    hidden_id='HiddenMixedCaseID'; hidden_handle='hiddenhandle'
    sql_query(root,pg,'INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)',(legacy_id,'agent',None,legacy_handle,'Legacy','',True))
    sql_query(root,pg,'INSERT INTO workspace_profiles(workspace_id,actor_id,principal_id) VALUES(?,?,?)',(ws,legacy_id,owner))
    sql_query(root,pg,'INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)',(hidden_id,'agent',None,hidden_handle,'Hidden','',True))
    def post(body): return browser.json_call(base+'/messages','POST',body)['message']
    m_me=post({'channel':'search','text':'LegacyMe @['+owner+']','id':'cat-legacy-me'})
    m_legacy=post({'channel':'search','text':'LegacyOther @['+legacy_id+'] @['+legacy_id+'/SubCase] @[MixedTyped]','id':'cat-legacy-other'})
    m_hidden=post({'channel':'search','text':'LegacyHidden @['+hidden_id+']','id':'cat-legacy-hidden'})
    def set_legacy(mid,exact_terms,typed_terms=()):
        sql_query(root,pg,'DELETE FROM search_mentions WHERE workspace_id=? AND message_id=?',(ws,mid))
        for term in exact_terms:
            sql_query(root,pg,'INSERT INTO search_mentions(workspace_id,message_id,term,exact) VALUES(?,?,?,?)',(ws,mid,term,True))
        for term in typed_terms:
            sql_query(root,pg,'INSERT INTO search_mentions(workspace_id,message_id,term,exact) VALUES(?,?,?,?)',(ws,mid,term,False))
    # Schema-10 prior projection stored exact @[id] verbatim (mixed-case IDs).
    set_legacy(m_me['id'],[owner])
    set_legacy(m_legacy['id'],[legacy_id,legacy_id+'/SubCase','MixedTyped'],['mixedtyped'])
    set_legacy(m_hidden['id'],[hidden_id])
    def ids(text,**q):
        return {t['message']['id'] for t in browser.json_call(base+'/threads?'+urlencode({'channel':'search','text':text,**q},doseq=True))['threads']}
    assert ids('LegacyMe',mentions='me')=={m_me['id']},ids('LegacyMe',mentions='me')
    assert ids('LegacyMe',mentions=owner_handle)=={m_me['id']},ids('LegacyMe',mentions=owner_handle)
    assert ids('LegacyOther',mentions=legacy_handle)=={m_legacy['id']},ids('LegacyOther',mentions=legacy_handle)
    assert ids('LegacyOther',mentions=legacy_handle+'/')=={m_legacy['id']},ids('LegacyOther',mentions=legacy_handle+'/')
    assert ids('LegacyOther',mentions=legacy_id)=={m_legacy['id']}
    assert ids('LegacyOther',mentions='mixedtyped')=={m_legacy['id']}
    # Hidden actor handle must not resolve to its ID alias; exact typed ID still
    # matches text the caller could already read.
    assert ids('LegacyHidden',mentions=hidden_handle)==set(),ids('LegacyHidden',mentions=hidden_handle)
    assert ids('LegacyHidden',mentions=hidden_handle+'/')==set()
    assert ids('LegacyHidden',mentions=hidden_id)=={m_hidden['id']}

def check_legacy_transfer(browser,port,base,root,pg,ws,env):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); rport=sock.getsockname()[1]
    redirect=f'http://127.0.0.1:{rport}/callback'
    scopes=['board:read','message:write','attachment:write']
    client=bench.dcr_register(browser,'Catalog legacy transfer',redirect,scopes)
    _,verifier,code=bench.dcr_enroll(browser,client,redirect,scopes)
    form=urlencode({'grant_type':'authorization_code','client_id':client,'redirect_uri':redirect,'code':code,'code_verifier':verifier,'resource':browser.origin+'/mcp'}).encode()
    st,body,_=raw(port,'/oauth/token','POST',form,{'Content-Type':'application/x-www-form-urlencoded'},timeout=30)
    assert st==200,(st,body[:300]); token=json.loads(body)['access_token']
    digest=hashlib.sha256(b'board-mcp:access\0'+token.encode()).hexdigest()
    cred=sql_query(root,pg,'SELECT credential_id FROM credentials WHERE digest_or_issuer_ref=?',(digest,))[0][0]
    master=env['BOARD_AUTH_CURSOR_KEY']; now=int(time.time()*1000)
    def seal(ticket):
        key=hashlib.sha256(b'plasma file transfer v1\n'+master.encode()).digest()
        nonce=os.urandom(12)
        return base64.urlsafe_b64encode(b'\x01'+nonce+AESGCM(key).encrypt(nonce,json.dumps(ticket).encode(),b'board/events/cursor/v1\0')).decode().rstrip('=')
    def ticket(tid,name,media,size,sha):
        return {'upload':True,'credential':cred,'workspace':ws,'id':tid,'channel':'integration','name':name,'media':media,'size':size,'sha256':sha,'expires_ms':now+600000}
    def put(t,data):
        return raw(port,'/mcp/files','PUT',data,{'X-Board-Transfer':seal(t),'Content-Type':'application/octet-stream'},timeout=30)
    def seed(data):
        tid=secrets.token_urlsafe(16)
        st,body,_=put(ticket(tid,'seed.bin','application/octet-stream',len(data),hashlib.sha256(data).hexdigest()),data)
        assert st==200,(st,body[:300]); return tid
    old_name='legacy\u202e.txt'; old_media='IMAGE/PNG'
    bad_id=secrets.token_urlsafe(20)
    st,body,_=put(ticket(bad_id,'../x','application/octet-stream',4,hashlib.sha256(b'bad!').hexdigest()),b'bad!')
    assert st==400 and json.loads(body)['error']['code']=='invalid_attachment',(st,body)
    assert sql_query(root,pg,'SELECT count(*) FROM attachments WHERE attachment_id=?',(bad_id,))[0][0]==0
    # Prior mint accepted raw spacing and mixed-case media before normalization;
    # an unredeemed signed ticket stays valid and is stored normalized.
    spaced_id=secrets.token_urlsafe(16)
    old_data=b'legacy valid ticket proof'
    st,body,_=put(ticket(spaced_id,'  legacy spaced.txt  ','IMAGE/PNG',len(old_data),hashlib.sha256(old_data).hexdigest()),old_data)
    assert st==200,(st,body[:300]); normalized=json.loads(body)
    assert normalized=={'id':spaced_id,'name':'legacy spaced.txt','type':'image/png','size':len(old_data)},normalized
    assert sql_query(root,pg,'SELECT name,media_type FROM attachments WHERE workspace_id=? AND attachment_id=?',(ws,spaced_id))==[('legacy spaced.txt','image/png')]
    data=b'legacy staged transfer proof'; seed_id=seed(data)
    legacy_id='-LegacyId-'+secrets.token_urlsafe(20)
    sql_query(root,pg,'UPDATE attachments SET attachment_id=?,name=?,media_type=? WHERE workspace_id=? AND attachment_id=?',(legacy_id,old_name,old_media,ws,seed_id))
    st,body,_=put(ticket(legacy_id,old_name,old_media,len(data),hashlib.sha256(data).hexdigest()),data)
    assert st==200,(st,body[:300]); retried=json.loads(body)
    assert retried=={'id':legacy_id,'name':old_name,'type':old_media,'size':len(data)},retried
    data2=b'legacy pending transfer proof'; seed_id2=seed(data2)
    legacy_id2='-LegacyPending-'+secrets.token_urlsafe(20)
    sql_query(root,pg,"UPDATE attachments SET attachment_id=?,name=?,media_type=?,status='pending',size=NULL,checksum=NULL WHERE workspace_id=? AND attachment_id=?",(legacy_id2,old_name,old_media,ws,seed_id2))
    st,body,_=put(ticket(legacy_id2,old_name,old_media,len(data2),hashlib.sha256(data2).hexdigest()),data2)
    assert st==200,(st,body[:300]); pending=json.loads(body)
    assert pending=={'id':legacy_id2,'name':old_name,'type':old_media,'size':len(data2)},pending

if __name__=='__main__': main()
