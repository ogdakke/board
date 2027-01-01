#!/usr/bin/env python3
"""Actual root TCP listener B5 acceptance on SQLite/local and PG/local.
Disposable signed provider, no real OAuth, DB or storage credentials.
"""
import argparse,contextlib,json,os,pathlib,secrets,sqlite3,sys,tempfile,time
from types import SimpleNamespace
from urllib.parse import quote,urlencode
root_repo=pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0,str(root_repo/'tests/perf'));import bench
sys.path.insert(0,str(root_repo/'tests/d2'));from fixture import cluster
import psycopg
from psycopg import sql

def pg_conn(c):
    return psycopg.connect(host=c['host'],hostaddr=c['hostaddr'],port=c['port'],dbname=c['database'],user=c['user'],password=c['password'],sslmode='verify-full',sslrootcert=c['ca'],channel_binding='require',autocommit=True,connect_timeout=3)
@contextlib.contextmanager
def database(pg_path,postgres):
    if not postgres:
        yield {'BOARD_DB_DRIVER':'sqlite'},None
        return
    with cluster(pg_path) as (admin,datadir):
        runtime=dict(admin,user='b5_runtime',database='b5_fixture',password=secrets.token_urlsafe(36))
        for attempt in range(30):
            try:connection=pg_conn(admin);break
            except psycopg.OperationalError as e:
                if 'the database system is starting up' not in str(e) or attempt==29:raise
                time.sleep(.1)
        with connection as db:
            assert pathlib.Path(db.execute('SHOW data_directory').fetchone()[0]).resolve()==datadir.resolve()
            db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(runtime['user']),sql.Literal(runtime['password'])))
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(runtime['database']),sql.Identifier(runtime['user'])))
            db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(runtime['database'])))
        dsn='postgresql://'+quote(runtime['user'],safe='')+':'+quote(runtime['password'],safe='')+'@'+runtime['host']+':'+str(runtime['port'])+'/'+runtime['database']+'?'+urlencode({'hostaddr':runtime['hostaddr'],'sslmode':'verify-full','sslrootcert':runtime['ca']})
        yield {'BOARD_DB_DRIVER':'postgres','BOARD_DB_URL':dsn},runtime

def execute(root,pg,statement,params=(),many=False):
    if pg:
        with pg_conn(pg) as db:
            if many:
                with db.cursor() as c:c.executemany(statement.replace('?','%s'),params)
            else:
                r=db.execute(statement.replace('?','%s'),params);return r.fetchall() if r.description else []
    else:
        path=root/'data'/'board.sqlite3'
        assert path.is_file(),'expected exact disposable native SQLite DB'
        with sqlite3.connect(path,timeout=10) as db:
            db.execute('PRAGMA foreign_keys=ON')
            if many:db.executemany(statement,params)
            else:return db.execute(statement,params).fetchall()

def exercise(browser,base,root,pg):
    session=browser.json_call('/api/session');ws=session['workspaces'][0]['id'];actor=session['actor']['id']
    assert 'searchThreads' in session['workspaces'][0]['operations']
    execute(root,pg,'INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES(?,?,?,?,?)',[(ws,f'b5-{i:04}',f'bulk-{i:04}',0,'workspace') for i in range(503)],True)
    for path in ('revocable','secret'):browser.json_call(base+'/channels','POST',{'path':path})
    def post(path,text,key):
        return browser.json_call(base+'/messages','POST',{'channel':path,'text':text,'id':key})['message']
    edge=post('bulk-0502','Needle visible edge','b5-edge')
    reply=browser.json_call(base+'/messages','POST',{'re':edge['id'],'text':'needle reply','id':'b5-reply'})['message']
    last=browser.json_call(base+'/messages','POST',{'re':edge['id'],'text':'last activity','id':'b5-last'})['message']
    older=post('bulk-0000','needle old','b5-old')
    rev=post('revocable','needle revocable','b5-rev')
    hidden=post('secret','needle hidden snippet','b5-hidden')
    execute(root,pg,"UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path IN ('secret','revocable')",(ws,))
    execute(root,pg,"INSERT INTO channel_access(workspace_id,channel_id,actor_id) SELECT workspace_id,channel_id,? FROM channels WHERE workspace_id=? AND path='revocable'",(actor,ws))
    execute(root,pg,'UPDATE messages SET created_ms=1000 WHERE workspace_id=? AND message_id=?',(ws,hidden['id']))
    execute(root,pg,'UPDATE messages SET created_ms=200 WHERE workspace_id=? AND message_id=?',(ws,rev['id']))
    execute(root,pg,'UPDATE messages SET created_ms=100 WHERE workspace_id=? AND message_id IN (?,?)',(ws,last['id'],older['id']))
    execute(root,pg,'UPDATE messages SET created_ms=50 WHERE workspace_id=? AND message_id IN (?,?)',(ws,edge['id'],reply['id']))
    def search(text='needle',**q):
        result=browser.json_call(base+'/threads?'+urlencode({'text':text,**q},doseq=True));assert set(result)==({'threads','cursor'} if 'after' in q else {'threads','older','cursor'});return result
    initial=search(limit=1);assert initial['threads'][0]['message']['id']==rev['id'] and initial['older']
    execute(root,pg,'DELETE FROM channel_access WHERE workspace_id=? AND actor_id=?',(ws,actor))
    p=search(limit=1,before=initial['older']);q=search(limit=1,before=p['older']);assert q['older'] is None
    ids={p['threads'][0]['message']['id'],q['threads'][0]['message']['id']};assert ids=={edge['id'],older['id']};assert p['threads'][0]['message']['id']==older['id']
    result=next(t for t in p['threads']+q['threads'] if t['message']['id']==edge['id']);assert result['last']['id']==last['id'] and result['replies']==2
    assert search(channel='bulk-0502')['threads'][0]['message']['id']==edge['id']
    def status(path,expected):
        code,raw,headers=browser.call(path);assert code==expected,(code,expected)
        assert any(k.lower()=='cache-control' and 'no-store' in v for k,v in headers)
        assert b'hidden snippet' not in raw
        return json.loads(raw)
    status(base+'/threads?'+urlencode({'text':'needle','channel':'secret'}),404)
    status(base+'/threads?'+urlencode({'text':'different','before':initial['older']}),400)
    assert search(label='missing')['threads']==[]
    # Actual root listener uses native Unicode literal and per-message filters.
    for path in ('project/api','project/ui','projectish'):browser.json_call(base+'/channels','POST',{'path':path})
    p1=browser.json_call(base+'/messages','POST',{'channel':'project/api','text':f'Crème Brûlée 100%_MATCH @[unresolved/sub] @[{actor}/unknown] @UnknownTyped `@notprose`','labels':{'kind':'issue'}})['message']
    p2=browser.json_call(base+'/messages','POST',{'re':p1['id'],'text':'more match','labels':{'status':'done'}})['message']
    p3=browser.json_call(base+'/messages','POST',{'channel':'project/ui','text':'100%_MATCH','labels':{'kind':'issue','status':'done'}})['message']
    post('projectish','100%_MATCH','outside-subtree')
    mids=lambda result:[t['message']['id'] for t in result['threads']]
    assert mids(search('RÈME BRÛ'))==[p1['id']]
    assert set(mids(search('%_match',channel='project/',by='me')))=={p1['id'],p3['id']}
    assert mids(search('%_match',channel='project/',label=['kind=issue','status=done']))==[p3['id']]
    assert mids(search('more match',channel='project/',label=['kind=issue','status=done'],re=p2['id']))==[p1['id']]
    assert mids(search('%_match',mentions='unresolved/',**{'from':'board'}))==[p1['id']]
    assert mids(search('%_match',mentions='unknowntyped'))==[p1['id']]
    # V8 session exposes the actor ID, not its stored handle. Seed an explicit
    # distinct synthetic alias as in the native B5 fixture, then prove that
    # search resolves that alias to the actual caller's opaque actor ID.
    execute(root,pg,"UPDATE actors SET handle=? WHERE actor_id=?",('b5-fixture-owner',actor))
    [(handle,)]=execute(root,pg,"SELECT handle FROM actors WHERE actor_id=?",(actor,))
    assert handle=='b5-fixture-owner' and handle!=actor
    assert mids(search('%_match',mentions=handle+'/'))==[p1['id']]
    assert mids(search('%_match',mentions=handle))==[]
    assert mids(search('%_match',mentions='notprose'))==[]
    assert mids(search('100XXMATCH'))==[]
    assert mids(search('CREME'))==[]
    browser.json_call(base+'/messages/'+p1['id']+'/edit','POST',{'text':'ÉCHO @newtyped','revision':p1['revision']})
    assert mids(search('ÉCHO',mentions='newtyped'))==[p1['id']]
    assert mids(search('ÉCHO',mentions='unresolved/'))==[]
    browser.json_call(base+'/messages/'+p1['id']+'/delete','POST',{})
    assert mids(search('ÉCHO'))==[]
    # True forward activity can be a newer unrelated reply to an old
    # matching thread, and the anchor need not live in the selected subtree.
    old=post('project/api','active-proof older','old-active')
    anchor=post('projectish','active anchor','anchor-active')
    a=post('projectish','active-proof A','a-active')
    b=post('project/api','active-proof B','b-active')
    browser.json_call(base+'/messages','POST',{'re':a['id'],'text':'unrelated later reply'})
    assert mids(search('active-proof',after=anchor['id']))==[b['id'],a['id']]
    first=search('active-proof',after=anchor['id'],limit=1)
    assert mids(first)==[b['id']]
    tail=search('active-proof',after=first['cursor'],limit=1)
    assert mids(tail)==[a['id']]
    assert mids(search('active-proof',after=tail['cursor']))==[]
    sub=search('active-proof',channel='project/',after=anchor['id'])
    assert mids(sub)==[b['id']]
    browser.json_call(base+'/messages','POST',{'re':a['id'],'text':'more unrelated outside'})
    browser.json_call(base+'/messages','POST',{'re':b['id'],'text':'more unrelated inside'})
    delta=search('active-proof',channel='project/',after=sub['cursor'])
    assert mids(delta)==[b['id']]
    assert mids(search('active-proof',channel='project/',after=delta['cursor']))==[]
    status(base+'/threads?'+urlencode({'text':'active-proof','channel':'projectish','after':sub['cursor']}),400)
    assert bench.request(browser.port,base+'/threads?text=needle',timeout=30)[0]==401
    foreign=secrets.token_urlsafe(32)
    execute(root,pg,'INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES(?,?,?,0)',(foreign,'other-tenant','Other tenant'))
    execute(root,pg,'INSERT INTO stream_heads(workspace_id) VALUES(?)',(foreign,))
    # Exist/nonexist inaccessible workspace must give identical redacted body.
    assert status('/workspaces/'+foreign+'/threads?text=needle',404)==status('/workspaces/'+secrets.token_urlsafe(32)+'/threads?text=needle',404)
    # Existing task and attachment projections must remain real inside search.
    header={**browser.headers(True),'Content-Type':'application/octet-stream','X-Board-Channel':'bulk-0502','X-Board-Filename':'probe.bin'}
    code,raw,_=bench.request(browser.port,base+'/attachments','POST',b'private attachment proof',header,30);assert code==201
    attachment=json.loads(raw)['attachment']
    linked=browser.json_call(base+'/messages','POST',{'channel':'bulk-0502','text':'attachmentsearch','attachments':[attachment['id']]})['message']
    assert search('attachmentsearch')['threads'][0]['message']['attachments']==[attachment]
    task=browser.json_call(base+'/tasks','POST',{'channel':'bulk-0502','text':'tasksearch'})['task']
    found=search('tasksearch')['threads'][0]['message'];assert found['id']==task['id'] and found['task']['state']==task['task']['state']
    execute(root,pg,"UPDATE channels SET visibility='restricted' WHERE workspace_id=?",(ws,))
    assert search()['threads']==[] and search()['older'] is None
    execute(root,pg,"UPDATE channels SET visibility='workspace' WHERE workspace_id=? AND path='bulk-0502'",(ws,))
    return edge['id']

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--binary',type=pathlib.Path,required=True);parser.add_argument('--revision',required=True)
    parser.add_argument('--auth-venv',type=pathlib.Path,required=True);parser.add_argument('--pg-native',type=pathlib.Path,required=True);parser.add_argument('--scratch',type=pathlib.Path,required=True)
    a=parser.parse_args();os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix='b5-provider-') as pack:
        provider=pathlib.Path(pack)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=root_repo,fixture_venv=a.auth_venv.resolve(),revision=a.revision),provider)
        for postgres in (False,True):
            with tempfile.TemporaryDirectory(dir=a.scratch,prefix='b5-data-') as data,database(a.pg_native,postgres) as (db_env,pg):
                root=pathlib.Path(data);port=bench.free_port();browser=bench.Browser(port)
                env={'PATH':os.environ.get('PATH','/usr/bin:/bin'),'HOME':str(root),'LD_LIBRARY_PATH':os.environ.get('LD_LIBRARY_PATH',''),
                     'BOARD_DATA_DIR':str(root/'data'),'BOARD_BIND':'127.0.0.1','BOARD_PORT':str(port),'BOARD_PUBLIC_URL':browser.origin,
                     'BOARD_AUTH_PROVIDER_ROOT':str(provider),'BOARD_MCP_ENABLED':'false','BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
                     'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
                     'BOARD_STORAGE_DRIVER':'local','BOARD_MODE':'single','BOARD_MIGRATIONS':'auto','BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8',**db_env}
                bench.operator(a.binary.resolve(),'migrate',root,env,60);proof=bench.operator(a.binary.resolve(),'bootstrap-owner',root,env,60).decode().strip()
                with bench.process([a.binary.resolve(),'serve'],root,env,port,60,grace=25) as (proc,*_):
                    base,_=browser.login(proof,60);edge=exercise(browser,base,root,pg)
                assert proc.returncode==0
                env['BOARD_MIGRATIONS']='check'
                with bench.process([a.binary.resolve(),'serve'],root,env,port,60,grace=25) as (proc,*_):
                    result=browser.json_call(base+'/threads?text=needle');assert result['threads'][0]['message']['id']==edge and result['older'] is None
                assert proc.returncode==0
                if postgres:assert not (root/'data'/'board.sqlite3').exists(),'unexpected SQLite fallback'
                print(('PG18 TLS/SCRAM' if postgres else 'SQLite')+' actual listener B5 signed 503-channel search, capability, hidden/revoked/foreign, cursor, attachment+task projection and restart PASS',flush=True)
if __name__=='__main__':main()
