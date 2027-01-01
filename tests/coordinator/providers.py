#!/usr/bin/env python3
"""Actual root listener startup, signed fixture, tasks and persistence on all four providers.
All credentials disposable and loopback; never actual AWS/Google.
"""
import argparse,base64,contextlib,hashlib,json,os,pathlib,secrets,shutil,sqlite3,subprocess,sys,tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs,quote,urlencode,urlsplit
repo=pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0,str(repo/"tests/perf"));import bench
sys.path.insert(0,str(repo/"tests/d2"));from fixture import cluster
sys.path.insert(0,str(repo/"tests/c5"));from test_s3_probe import LocalServer,BUCKET,REGION
import psycopg
from psycopg import sql

@contextlib.contextmanager
def database(pg_path,postgres):
    if not postgres:
        yield {"BOARD_DB_DRIVER":"sqlite"}
        return
    with cluster(pg_path) as (admin,_):
        def pg_conn(c):
            return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",autocommit=True)
        runtime=dict(admin,user="plasma_runtime",database="plasma_fixture",password=secrets.token_urlsafe(36))
        with pg_conn(admin) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]),sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]),sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn="postgresql://"+quote(runtime["user"],safe="")+":"+quote(runtime["password"],safe="")+"@"+runtime["host"]+":"+str(runtime["port"])+"/"+runtime["database"]+"?"+urlencode({"hostaddr":runtime["hostaddr"],"sslmode":"verify-full","sslrootcert":runtime["ca"]})
        yield {"BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":dsn}

@contextlib.contextmanager
def storage(weed,s3):
    if not s3:
        yield {"BOARD_STORAGE_DRIVER":"local"}
        return
    server=LocalServer(weed)
    try:
        yield {"BOARD_STORAGE_DRIVER":"s3","BOARD_S3_ENDPOINT":server.endpoint,"BOARD_S3_REGION":REGION,
               "BOARD_S3_BUCKET":BUCKET,"BOARD_S3_ADDRESSING":"path","BOARD_S3_PREFIX":"plasma-test",
               "BOARD_S3_ACCESS_KEY_ID":server.service[0],"BOARD_S3_SECRET_ACCESS_KEY":server.service[1]}
    finally:server.close()


def db_query(root,env,pg,statement,params=()):
    if pg:
        import psycopg
        with psycopg.connect(env["BOARD_DB_URL"],autocommit=True) as db:
            cur=db.execute(statement.replace("?","%s"),params)
            return cur.fetchall() if cur.description else []
    with sqlite3.connect(root/"data"/"board.sqlite3",timeout=10) as db:
        db.execute("PRAGMA foreign_keys=ON")
        cur=db.execute(statement,params); rows=cur.fetchall() if cur.description else []
        db.commit(); return rows

def check_direct_uploads(owner,browser,base,port,root,env,pg,ws):
    """Board direct-upload flow, hidden-channel surfaces and denial cases on the actual listener."""
    HIDDEN="plasma-direct-uploads-v1"
    LEGACY="plasma-direct-uploads"
    def call(actor,path,method="POST",payload=None,headers=None):
        h=actor.headers(method!="GET")
        if headers:h.update(headers)
        body=json.dumps(payload).encode() if payload is not None else None
        return bench.request(port,path,method,body,h,30)
    def error_code(raw):
        try:return json.loads(raw).get("error",{}).get("code")
        except Exception:return None
    def json_call(actor,path,method="POST",payload=None):
        st,raw,_=call(actor,path,method,payload)
        assert st in (200,201),(path,st,raw[:300])
        return json.loads(raw)
    def start(actor,payload):
        st,raw,_=call(actor,base+"/attachments/uploads","POST",payload)
        assert st==200,(st,raw[:300])
        ticket=json.loads(raw)
        assert set(ticket)=={"id","url","headers","expiresAt"},ticket
        assert len(ticket["id"])==22 and ticket["id"][0]!="-",ticket
        assert "content-type" in ticket["headers"] and "x-board-upload" in ticket["headers"],ticket
        assert ticket["url"].startswith(browser.origin+"/workspaces/"+ws+"/attachments/uploads/"),ticket
        return ticket
    def put(ticket,data,headers_extra=None,use_headers=None):
        parsed=urlsplit(ticket["url"])
        assert parsed.netloc==browser.origin.split("//",1)[1],ticket
        headers=dict(use_headers if use_headers is not None else ticket["headers"])
        if headers_extra:headers.update(headers_extra)
        st,raw,_=bench.request(port,parsed.path,"PUT",data,headers,30)
        return st,raw
    def finish(actor,upload_id,payload=None,headers=None):
        return call(actor,base+"/attachments/uploads/"+upload_id,"POST",payload if payload is not None else {},headers)

    # A pre-existing user channel with the legacy quarantine-looking name must
    # remain an ordinary visible workspace channel; the quarantine uses a
    # distinct reserved path and fixed identity.
    legacy_channel=owner.json_call(base+"/channels","POST",{"path":LEGACY})
    assert legacy_channel["channel"]["path"]==LEGACY and legacy_channel["channel"]["visibility"]=="workspace",legacy_channel
    st,raw,_=call(owner,base+"/channels","POST",{"path":HIDDEN})
    assert st==400 and error_code(raw)=="invalid_request",(st,raw)

    # Enrollment of a separate member is needed only for wrong-owner checks.
    invitation=owner.json_call("/api/invitations/issue","POST",{"workspaceId":ws,"role":"member","email":"member@example.invalid"})
    member=bench.Browser(port);member.csrf=member.json_call("/api/session")["csrf"]
    invite=member.json_call("/auth/google/start","POST",{"enrollment":"invite","workspaceId":ws,"token":invitation["token"]})
    state=parse_qs(urlsplit(invite["authorizationUrl"]).query)["state"][0]
    st,_,_=member.call("/auth/google/callback?"+urlencode({"state":state,"code":"member"}))
    assert st==303
    info=member.json_call("/api/session");assert info["state"]=="signedIn";member.csrf=info["csrf"]
    assert info["actor"]["id"]!=owner.json_call("/api/session")["actor"]["id"]

    # Caller narrowing/profile headers are parsed on upload routes; malformed
    # and retired header names are refused, never ignored.
    preflight={"name":"header.bin","type":"application/octet-stream","size":4}
    for header_name,header_value,code in (("X-Board-Can","*=nope","invalid_scope"),("X-Board-Profile","not a profile","invalid_profile"),("X-Board-Scope","*=read","invalid_scope")):
        st,raw,_=call(owner,base+"/attachments/uploads","POST",preflight,{header_name:header_value})
        assert st==400 and error_code(raw)==code,("start",header_name,st,raw)

    data=b"direct upload bytes"
    digest=base64.b64encode(hashlib.sha256(data).digest()).decode()
    ticket=start(owner,{"name":"screens/run.bin","type":"Application/Octet-Stream; charset=binary","size":len(data),"sha256":digest})
    assert ticket["headers"]["content-type"]=="application/octet-stream",ticket

    hidden_rows=db_query(root,env,pg,"SELECT channel_id,visibility FROM channels WHERE workspace_id=? AND path=?",(ws,HIDDEN))
    assert len(hidden_rows)==1 and hidden_rows[0][1]=="restricted",hidden_rows
    hidden_id=hidden_rows[0][0]
    assert db_query(root,env,pg,"SELECT count(*) FROM channel_access WHERE workspace_id=? AND channel_id=?",(ws,hidden_id))[0][0]==0
    pending=db_query(root,env,pg,"SELECT channel_id,status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,ticket["id"]))
    assert pending==[(hidden_id,"pending")],pending

    # Visible channels on both sides of the quarantine path, including siblings
    # under its prefix, make limit=1 pagination prove the hidden row is filtered
    # before LIMIT and never consumes a page or a next cursor.
    marker_paths=("pa-before-quarantine","plasma-direct-uploads-v0","plasma-direct-uploads-v2","pz-after-quarantine")
    for path in marker_paths:
        made=owner.json_call(base+"/channels","POST",{"path":path})
        assert made["channel"]["path"]==path and made["channel"]["visibility"]=="workspace",made

    # A plain restricted channel with no access row is the ordinary hidden
    # case. Reserved, hidden and missing paths must answer the same to a
    # caller without read access on read paths (channel_read_auth uses syntax
    # validation, not the creation-name reservation).
    restricted_path="fixture-restricted-channel"
    db_query(root,env,pg,"INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES (?,?,?,?,?)",
             (ws,"fixture-restricted-channel",restricted_path,1,"restricted"))
    assert db_query(root,env,pg,"SELECT count(*) FROM channel_access WHERE workspace_id=? AND channel_id=?",(ws,"fixture-restricted-channel"))[0][0]==0
    missing_path="fixture-missing-channel"
    narrowed={"X-Board-Can":"integration=read"}
    message_answers=[]
    actor_answers=[]
    for path in (HIDDEN,restricted_path,missing_path):
        st,raw,_=call(member,base+"/messages?channel="+path,"GET",headers=narrowed)
        assert st==200,("hidden-read",path,st,raw[:300])
        body=json.loads(raw)
        assert body["messages"]==[] and body["older"] is None,("hidden-read",path,body)
        message_answers.append((st,body["messages"],body["older"]))
        st,raw,_=call(member,base+"/actors?channel="+path,"GET",headers=narrowed)
        assert st==404 and error_code(raw)=="channel_not_found",("hidden-actors",path,st,raw[:300])
        actor_answers.append(raw)
    assert message_answers[0]==message_answers[1]==message_answers[2],message_answers
    assert actor_answers[0]==actor_answers[1]==actor_answers[2],actor_answers

    # Finish parses the headers but, like Board ownUpload, needs no post there:
    # read-only and a same-person profile both reach the pending-file check.
    st,raw,_=finish(owner,ticket["id"],headers={"X-Board-Can":"*=read"})
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    st,raw,_=finish(owner,ticket["id"],headers={"X-Board-Profile":"helper"})
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    for header_name,header_value in (("X-Board-Can","*=read"),("X-Board-Profile","helper")):
        st,raw=put(ticket,data,headers_extra={header_name:header_value})
        assert st==403 and error_code(raw)=="forbidden",(header_name,st,raw)

    # Hidden restricted channels are absent from every browser-facing surface,
    # including for the workspace owner and wildcard-grant callers.
    def assert_hidden(actor,label,can_list_grants=False):
        forbidden_names=(HIDDEN.encode(),hidden_id.encode(),restricted_path.encode())
        def no_hidden(raw):
            return all(name not in raw for name in forbidden_names)
        listed=actor.json_call(base+"/channels?limit=500")
        paths=[c["path"] for c in listed["channels"]]
        assert HIDDEN not in paths and restricted_path not in paths,(label,paths)
        assert LEGACY in paths and all(p in paths for p in marker_paths),(label,paths)
        for ch in listed["channels"]:
            # No stats/count projection exists to leak a restricted row; the
            # browser channel object carries only these four fields.
            assert set(ch)=={"id","path","visibility","createdAt"},(label,ch)
        # limit=1 through every page: hidden rows are filtered before LIMIT,
        # next cursor never names one, and all visible rows still arrive.
        seen=[];after=None;pages=0
        while True:
            qs={"limit":"1"}
            if after is not None:qs["after"]=after
            st,raw,_=call(actor,base+"/channels?"+urlencode(qs),"GET")
            assert st==200 and no_hidden(raw),(label,"channels-page",st,raw[:300])
            page=json.loads(raw)
            assert len(page["channels"])==1,(label,page)
            seen.extend(c["path"] for c in page["channels"])
            after=page.get("next");pages+=1
            assert pages<100,(label,"channel pages")
            if after is None:break
        assert seen==paths,(label,seen,paths)
        assert all(p not in seen for p in (HIDDEN,restricted_path)),(label,seen)
        for prefix,expected in ((LEGACY,{LEGACY}),
                                ("plasma-direct-uploads-v0",{"plasma-direct-uploads-v0"}),
                                ("plasma-direct-uploads-v2",{"plasma-direct-uploads-v2"}),
                                ("plasma-direct-uploads-v",set())):
            tree=actor.json_call(base+"/channels?"+urlencode({"prefix":prefix,"limit":"500"}))
            got={c["path"] for c in tree["channels"]}
            assert got==expected,(label,prefix,got)
            assert no_hidden(json.dumps(tree).encode()),(label,prefix,tree)
        for prefix in (HIDDEN,HIDDEN+"/"):
            tree=actor.json_call(base+"/channels?"+urlencode({"prefix":prefix,"limit":"500"}))
            assert tree["channels"]==[] and no_hidden(json.dumps(tree).encode()),(label,prefix,tree)
        message_shapes={};actor_bodies={};event_bodies={};post_bodies={};search_bodies={}
        for path in (HIDDEN,restricted_path,missing_path):
            tree=actor.json_call(base+"/channels?"+urlencode({"prefix":path}))
            assert tree["channels"]==[],(label,path,tree)
            st,raw,_=call(actor,base+"/messages?"+urlencode({"channel":path}),"GET")
            assert st==200 and no_hidden(raw),(label,path,st,raw[:300])
            body=json.loads(raw)
            assert body["messages"]==[] and body["older"] is None,(label,path,body)
            message_shapes[path]=(body["messages"],body["older"])
            if path!=missing_path:
                st,raw,_=call(actor,base+"/messages","POST",{"channel":path,"text":"must not land"})
                assert st in (400,403,404) and error_code(raw) in {"channel_not_found","invalid_request","forbidden"},(label,path,st,raw)
                assert no_hidden(raw),(label,"post",path,raw)
                post_bodies[path]=raw
            st,raw,_=call(actor,base+"/threads?"+urlencode({"channel":path,"limit":"500"}),"GET")
            assert st==200 and json.loads(raw)["threads"]==[] and no_hidden(raw),(label,path,st,raw[:300])
            for query in ({"channel":path,"limit":"500","text":"direct"},
                          {"channel":path+"/","limit":"500","text":"direct"}):
                st,raw,_=call(actor,base+"/threads?"+urlencode(query),"GET")
                assert no_hidden(raw),(label,query,raw[:300])
                if query["channel"].endswith("/"):
                    assert st==200 and json.loads(raw)["threads"]==[],(label,query,st,raw[:300])
                else:
                    assert st==404 and error_code(raw)=="channel_not_found",(label,query,st,raw[:300])
                    search_bodies[path]=raw
            st,raw,_=call(actor,base+"/actors?"+urlencode({"channel":path}),"GET")
            assert st==404 and error_code(raw)=="channel_not_found",(label,path,st,raw[:300])
            assert no_hidden(raw),(label,"actors",path,raw)
            actor_bodies[path]=raw
            explained=actor.json_call(base+"/grants/explain?"+urlencode({"channel":path}))
            assert explained.get("channel")==path,(label,path,explained)
            visible_explained={k:v for k,v in explained.items() if k!="channel"}
            if path!=missing_path:
                assert explained.get("pattern") is None and explained.get("can")==[] and explained.get("grants")==[],(label,path,explained)
            assert no_hidden(json.dumps(visible_explained).encode()),(label,"explain",path,visible_explained)
            st,raw,_=call(actor,base+"/events?"+urlencode({"channel":path,"last":"100","all":"true"}),"GET")
            assert st==200 and no_hidden(raw),(label,"events",path,st,raw[:300])
            body=json.loads(raw)
            assert body["events"]==[],(label,"events",path,body)
            event_bodies[path]=body["events"]
        assert message_shapes[HIDDEN]==message_shapes[restricted_path]==message_shapes[missing_path],(label,message_shapes)
        assert actor_bodies[HIDDEN]==actor_bodies[restricted_path]==actor_bodies[missing_path],(label,actor_bodies)
        assert event_bodies[HIDDEN]==event_bodies[restricted_path]==event_bodies[missing_path],(label,event_bodies)
        assert post_bodies[HIDDEN]==post_bodies[restricted_path],(label,post_bodies)
        assert search_bodies[HIDDEN]==search_bodies[restricted_path]==search_bodies[missing_path],(label,search_bodies)
        st,raw,_=call(actor,base+"/threads?"+urlencode({"limit":"500","text":"direct"}),"GET")
        assert st==200 and no_hidden(raw),(label,st,raw[:300])
        global_threads=json.loads(raw)["threads"]
        assert all(t["message"]["channel"] not in (HIDDEN,restricted_path) for t in global_threads),(label,global_threads)
        st,raw,_=call(actor,base+"/events?"+urlencode({"last":"100","all":"true"}),"GET")
        assert st==200 and no_hidden(raw),(label,st,raw[:300])
        st,raw,_=call(actor,base+"/actors?"+urlencode({"channel":"integration"}),"GET")
        assert st==200 and no_hidden(raw),(label,st,raw[:300])
        for route in ("/me","/me/inbox","/me/inbox/events","/me/inbox/follows",
                      "/typing","/tasks?state=all","/api/session"):
            target=route if route.startswith("/api/") else base+route
            st,raw,_=call(actor,target,"GET")
            assert st==200 and no_hidden(raw),(label,"listing",route,st,raw[:300])
        for path in (HIDDEN,missing_path):
            st,raw,_=call(actor,base+"/typing?"+urlencode({"channel":path}),"GET")
            assert st==200,(label,"typing",path,st,raw[:300])
            assert json.loads(raw)["typing"]==[] and no_hidden(raw),(label,"typing",path,raw[:300])
        st,raw,_=call(actor,"/api/grants/manage/"+ws,"GET")
        assert st in (200,403,404) and no_hidden(raw),(label,"manage",st,raw[:300])
        st,raw,_=call(actor,base+"/grants","GET")
        if can_list_grants:
            assert st==200 and no_hidden(raw),(label,st,raw[:300])
        else:
            assert st==403 and no_hidden(raw),(label,st,raw[:300])

    def assert_channel_locked(actor,label):
        for old in (HIDDEN,restricted_path):
            st,raw,_=call(actor,base+"/channels/rename","POST",{"from":old,"to":"escaped-"+old})
            assert st==404 and error_code(raw)=="channel_not_found",(label,old,st,raw)
        st,raw,_=call(actor,base+"/channels/rename","POST",{"from":"integration","to":HIDDEN})
        assert st==400 and error_code(raw)=="invalid_request",(label,st,raw)
        st,raw,_=call(actor,base+"/channels","POST",{"path":HIDDEN})
        assert st==400 and error_code(raw)=="invalid_request",(label,st,raw)
        for suffix in ("/channels/"+HIDDEN+"/access","/channels/"+restricted_path+"/visibility"):
            st,raw,_=call(actor,base+suffix,"POST",{"visibility":"workspace","actorId":"x"})
            assert st in (400,404,405),(label,suffix,st,raw[:300])
        assert db_query(root,env,pg,"SELECT path,visibility FROM channels WHERE workspace_id=? AND channel_id=?",(ws,hidden_id))==[(HIDDEN,"restricted")]
        assert db_query(root,env,pg,"SELECT path,visibility FROM channels WHERE workspace_id=? AND channel_id=?",(ws,"fixture-restricted-channel"))==[(restricted_path,"restricted")]
        assert db_query(root,env,pg,"SELECT count(*) FROM channel_access WHERE workspace_id=? AND channel_id IN (?,?)",(ws,hidden_id,"fixture-restricted-channel"))[0][0]==0

    assert_hidden(owner,"owner",can_list_grants=True)
    assert_hidden(member,"member")
    assert_channel_locked(owner,"owner")
    assert HIDDEN not in json.dumps(owner.json_call("/api/grants/manage/"+ws))
    assert HIDDEN not in json.dumps(owner.json_call("/api/session"))
    legacy_posted=owner.json_call(base+"/messages","POST",{"channel":LEGACY,"text":"legacy channel remains ordinary","id":"provider-legacy-user-channel"})
    assert legacy_posted["message"]["channel"]==LEGACY,legacy_posted

    # Before bytes: finish is 409 not_uploaded and nothing is readable.
    st,raw,_=finish(owner,ticket["id"])
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    st,_,_=bench.request(port,base+"/attachments/"+ticket["id"],"GET",None,browser.headers(),30)
    assert st==404,st

    # Short PUT is refused before storage and leaves the ticket retryable.
    sized=start(owner,{"name":"short.bin","type":"application/octet-stream","size":5})
    st,raw=put(sized,b"tiny")
    assert st==400 and error_code(raw)=="size_mismatch",(st,raw)
    st,raw,_=finish(owner,sized["id"])
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    assert put(sized,b"12345")[0]==200
    st,raw,_=finish(owner,sized["id"])
    assert st==201 and json.loads(raw)["attachment"]["size"]==5,(st,raw[:300])

    # Overlong PUT is refused before storage and leaves the ticket retryable.
    longer=start(owner,{"name":"long.bin","type":"application/octet-stream","size":4})
    st,raw=put(longer,b"12345")
    assert st==413 and error_code(raw)=="too_large",(st,raw)
    st,raw,_=finish(owner,longer["id"])
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    assert put(longer,b"1234")[0]==200
    st,raw,_=finish(owner,longer["id"])
    assert st==201 and json.loads(raw)["attachment"]["size"]==4,(st,raw[:300])

    # A ticket for one upload cannot write another upload's path.
    one=start(owner,{"name":"one.bin","type":"application/octet-stream","size":len(data)})
    two=start(owner,{"name":"two.bin","type":"application/octet-stream","size":len(data)})
    st,raw=put(two,data,use_headers=one["headers"])
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    st,raw,_=finish(owner,two["id"])
    assert st==409 and error_code(raw)=="not_uploaded",(st,raw)
    assert put(two,data)[0]==200
    st,raw,_=finish(owner,two["id"])
    assert st==201,(st,raw[:300])

    # Finish the main upload: only its owner may see or finish it, and only
    # its owner may link it; a second finish answers the same attachment.
    st,raw=put(ticket,data)
    assert st==200,(st,raw[:200])
    # Pending bytes are not a readable attachment even for the owner.
    st,raw,_=bench.request(port,base+"/attachments/"+ticket["id"],"GET",None,browser.headers(),30)
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw[:100])
    st,raw,_=member.call(base+"/attachments/"+ticket["id"])
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    st,raw,_=finish(member,ticket["id"])
    assert st==404 and error_code(raw)=="upload_not_found",(st,raw)
    st,raw,_=call(member,base+"/messages","POST",{"channel":"integration","text":"foreign link","attachments":[ticket["id"]]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    first=finish(owner,ticket["id"])
    assert first[0]==201,(first[0],first[1][:300])
    made=json.loads(first[1])["attachment"]
    assert made=={"id":ticket["id"],"name":"run.bin","type":"application/octet-stream","size":len(data)},made
    second=finish(owner,ticket["id"])
    assert second[0]==201 and json.loads(second[1])==json.loads(first[1]),(second[0],second[1][:300])
    # Still staged: owner reads it, other members cannot.
    st,got,_=bench.request(port,base+"/attachments/"+ticket["id"],"GET",None,browser.headers(),30)
    assert st==200 and got==data,(st,got[:100])
    st,raw,_=member.call(base+"/attachments/"+ticket["id"])
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    st,raw,_=call(member,base+"/messages","POST",{"channel":"integration","text":"foreign link after finish","attachments":[ticket["id"]]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    linked=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"direct upload post","id":"provider-direct-upload","attachments":[ticket["id"]]})["message"]
    assert linked["attachments"]==[made],linked
    st,raw,_=member.call(base+"/attachments/"+ticket["id"])
    assert st==200 and raw==data,(st,raw[:100])
    assert db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,ticket["id"]))[0][0]=="attached"
    # A direct upload attached in one channel cannot be linked again by its
    # owner into another channel or by another member into the same one.
    st,raw,_=call(owner,base+"/messages","POST",{"channel":LEGACY,"text":"direct relink elsewhere","attachments":[ticket["id"]]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    st,raw,_=call(member,base+"/messages","POST",{"channel":"integration","text":"direct relink by other","attachments":[ticket["id"]]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    assert_hidden(owner,"owner-post-link",can_list_grants=True)
    assert_hidden(member,"member-post-link")
    # The visible linked post remains in global search and the feed. The
    # quarantine row is not a message and adds no event anywhere.
    for actor,label in ((owner,"owner"),(member,"member")):
        st,raw,_=call(actor,base+"/threads?"+urlencode({"limit":"500","text":"direct"}),"GET")
        assert st==200,(label,st,raw[:300])
        found=json.loads(raw)["threads"]
        assert any(t["message"]["text"]=="direct upload post" and any(a["id"]==ticket["id"] for a in t["message"]["attachments"]) for t in found),(label,found)
        assert all(t["message"]["channel"] not in (HIDDEN,restricted_path) for t in found),(label,found)
        assert HIDDEN.encode() not in raw and hidden_id.encode() not in raw and restricted_path.encode() not in raw,(label,raw[:300])
        for query,token in (({"last":"100","all":"true"},b"direct upload post"),
                            ({"channel":LEGACY,"last":"100","all":"true"},b"legacy channel remains ordinary")):
            st,raw,_=call(actor,base+"/events?"+urlencode(query),"GET")
            assert st==200 and token in raw,(label,query,st,raw[:300])
            assert HIDDEN.encode() not in raw and hidden_id.encode() not in raw and restricted_path.encode() not in raw,(label,query,raw[:300])

    # Existing one-request uploads keep exact-owner and same-channel binding
    # when link_staged supplies object_id plus owner_actor_id to policy.
    old_headers={**browser.headers(True),"Content-Type":"application/octet-stream",
                 "X-Board-Channel":"integration","X-Board-Filename":"old-path.bin"}
    st,raw,_=bench.request(port,base+"/attachments","POST",b"old upload bytes",old_headers,30)
    assert st==201,(st,raw[:300])
    old_id=json.loads(raw)["attachment"]["id"]
    st,raw,_=call(member,base+"/messages","POST",{"channel":"integration","text":"old foreign link","attachments":[old_id]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    st,raw,_=call(owner,base+"/messages","POST",{"channel":LEGACY,"text":"old wrong channel","attachments":[old_id]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    old_posted=owner.json_call(base+"/messages","POST",{"channel":"integration","text":"old path linked","id":"provider-old-upload-link","attachments":[old_id]})
    assert old_posted["message"]["attachments"][0]["id"]==old_id,old_posted
    st,raw,_=call(member,base+"/messages","POST",{"channel":"integration","text":"old repeated link","attachments":[old_id]})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)

    # A read-only Board grant cannot start a direct upload (Board requires
    # post or sync anywhere), and creates neither metadata nor objects.
    before=db_query(root,env,pg,"SELECT count(*) FROM attachments WHERE workspace_id=?",(ws,))[0][0]
    st,raw,_=call(owner,base+"/grants/default/update","POST",{"can":{"*":["read"]}})
    assert st==200,(st,raw[:300])
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"blocked.bin","type":"application/octet-stream","size":4})
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    after=db_query(root,env,pg,"SELECT count(*) FROM attachments WHERE workspace_id=?",(ws,))[0][0]
    assert after==before,(before,after)
    st,raw,_=call(owner,base+"/grants/default/update","POST",{"can":{"*":"all"}})
    assert st==200,(st,raw[:300])

    # Narrowing/profiles on upload (POST /attachments), uploadStart and uploadFinish.
    owner_actor=owner.json_call("/api/session")["actor"]["id"]
    def raw_upload(actor,body,headers=None,channel="integration",name="file.bin"):
        h=actor.headers(True)
        h.update({"Content-Type":"application/octet-stream","X-Board-Channel":channel,"X-Board-Filename":name})
        if headers:h.update(headers)
        return bench.request(port,base+"/attachments","POST",body,h,30)
    def download(actor,att,headers=None):
        h=actor.headers(False)
        if headers:h.update(headers)
        return bench.request(port,base+"/attachments/"+att,"GET",None,h,30)
    for header_name,header_value,code in (("X-Board-Can","*=nope","invalid_scope"),("X-Board-Profile","not a profile","invalid_profile"),("X-Board-Scope","*=read","invalid_scope")):
        hdr={header_name:header_value}
        st,raw,_=finish(owner,"AAAAAAAAAAAAAAAAAAAAAA",headers=hdr)
        assert st==400 and error_code(raw)==code,("finish",header_name,st,raw)
        st,raw,_=raw_upload(owner,b"x",hdr)
        assert st==400 and error_code(raw)==code,("upload",header_name,st,raw)

    # Read-only cannot upload or start; post elsewhere may start, but linking
    # still needs post in the destination channel.
    st,raw,_=call(owner,base+"/attachments/uploads","POST",preflight,{"X-Board-Can":"*=read"})
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    st,raw,_=raw_upload(owner,b"x",{"X-Board-Can":"*=read"})
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    owner.json_call(base+"/channels","POST",{"path":"elsewhere"})
    narrow={"X-Board-Can":"elsewhere/=post"}
    narrow_post={"X-Board-Can":"elsewhere/=read,post"}
    st,raw,_=raw_upload(owner,b"wrong channel",narrow,name="denied.bin")
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    st,raw,_=raw_upload(owner,b"narrow upload",narrow_post,channel="elsewhere",name="allowed.bin")
    assert st==201,(st,raw[:300])
    st,raw,_=call(owner,base+"/attachments/uploads","POST",preflight,narrow)
    assert st==200,(st,raw[:300]); scoped=json.loads(raw)
    assert put(scoped,b"post")[0]==200
    st,raw,_=finish(owner,scoped["id"],headers=narrow)
    assert st==201,(st,raw[:300])
    st,raw,_=call(owner,base+"/messages","POST",{"channel":"integration","text":"wrong target","attachments":[scoped["id"]]},narrow_post)
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    st,raw,_=call(owner,base+"/messages","POST",{"channel":"elsewhere","text":"read only target","attachments":[scoped["id"]]},{"X-Board-Can":"elsewhere/=read"})
    assert st==403 and error_code(raw)=="forbidden",(st,raw)
    st,got,_=download(owner,scoped["id"])
    assert st==200 and got==b"post",(st,got[:80])
    st,raw,_=call(owner,base+"/messages","POST",{"channel":"elsewhere","text":"allowed target","attachments":[scoped["id"]]},narrow_post)
    assert st==201,(st,raw[:300]); scoped_msg=json.loads(raw)["message"]
    assert scoped_msg["attachments"][0]["id"]==scoped["id"],scoped_msg
    st,got,_=download(member,scoped["id"])
    assert st==200 and got==b"post",(st,got[:80])

    # The uploader is the acting profile. Board owns an upload by principal
    # (a2.ts:865,870,873-874; blob.ts:77,183), so another profile of the same
    # person may finish/link/read it, while another principal cannot.
    profile_preflight={"name":"profile.bin","type":"application/octet-stream","size":len(b"profile bytes")}
    st,raw,_=call(owner,base+"/attachments/uploads","POST",profile_preflight,{"X-Board-Profile":"draft"})
    assert st==200,(st,raw[:300]); drafted=json.loads(raw)
    assert db_query(root,env,pg,"SELECT owner_actor_id FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,drafted["id"]))==[(owner_actor+"+draft",)]
    assert put(drafted,b"profile bytes")[0]==200
    st,raw,_=finish(member,drafted["id"],headers={"X-Board-Profile":"helper"})
    assert st==404 and error_code(raw)=="upload_not_found",(st,raw)
    st,raw,_=finish(owner,drafted["id"],headers={"X-Board-Profile":"review"})
    assert st==201,(st,raw[:300])
    st,got,_=download(owner,drafted["id"],{"X-Board-Profile":"review"})
    assert st==200 and got==b"profile bytes",(st,got[:80])
    st,raw,_=download(member,drafted["id"])
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    st,raw,_=call(owner,base+"/messages","POST",{"channel":"integration","text":"profile direct link","attachments":[drafted["id"]]},{"X-Board-Profile":"review"})
    assert st==201,(st,raw[:300]); profile_msg=json.loads(raw)["message"]
    assert profile_msg["by"]["actor"]==owner_actor+"+review" and profile_msg["by"]["profile"]=="review",profile_msg["by"]
    st,got,_=download(member,drafted["id"])
    assert st==200 and got==b"profile bytes",(st,got[:80])
    st,raw,_=raw_upload(owner,b"regular profile",{"X-Board-Profile":"draft"},name="draft.txt")
    assert st==201,(st,raw[:300]); regular=json.loads(raw)["attachment"]
    assert db_query(root,env,pg,"SELECT owner_actor_id FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,regular["id"]))==[(owner_actor+"+draft",)]
    st,raw,_=call(owner,base+"/messages","POST",{"channel":"integration","text":"profile regular link","attachments":[regular["id"]]},{"X-Board-Profile":"review"})
    assert st==201,(st,raw[:300])

    # GET/HEAD/Range parse the same claims: attached files use their channel,
    # own staged files remain visible to the uploader principal.
    st,got,_=download(owner,drafted["id"],{"X-Board-Can":"integration/=read"})
    assert st==200 and got==b"profile bytes",(st,got[:80])
    st,raw,_=download(owner,drafted["id"],{"X-Board-Can":"elsewhere/=read"})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    missing_raw=download(owner,"AAAAAAAAAAAAAAAAAAAAAA",{"X-Board-Can":"elsewhere/=read"})[1]
    assert raw==missing_raw,(raw,missing_raw)
    for header_name,header_value,code in (("X-Board-Can","*=nope","invalid_scope"),("X-Board-Profile","not a profile","invalid_profile"),("X-Board-Scope","*=read","invalid_scope")):
        hdr={header_name:header_value}
        st,raw,_=download(owner,drafted["id"],hdr)
        assert st==400 and error_code(raw)==code,("get",header_name,st,raw)
        st,raw,_=bench.request(port,base+"/attachments/"+drafted["id"],"HEAD",None,{**owner.headers(False),**hdr},30)
        assert st==400 and raw==b"",("head",header_name,st,raw[:200])
    st,got,_=download(owner,drafted["id"],{"X-Board-Can":"integration/=read","Range":"bytes=0-1"})
    assert st==206 and got==b"pr",(st,got)
    st,raw,_=download(owner,drafted["id"],{"X-Board-Can":"elsewhere/=read","Range":"bytes=0-1"})
    assert st==404 and error_code(raw)=="attachment_not_found",(st,raw)
    for hdr,status in (({"X-Board-Can":"integration/=read"},200),({"X-Board-Can":"elsewhere/=read"},404)):
        st,body,heads=bench.request(port,base+"/attachments/"+drafted["id"],"HEAD",None,{**owner.headers(False),**hdr},30)
        assert st==status and body==b"",(hdr,st,body[:100],heads)
    own=start(owner,preflight)
    assert put(own,b"own!")[0]==200
    st,raw,_=finish(owner,own["id"])
    assert st==201,(st,raw[:300])
    for hdr in ({"X-Board-Can":"elsewhere/=read"},{"X-Board-Profile":"review","X-Board-Can":"elsewhere/=read"}):
        st,got,_=download(owner,own["id"],hdr)
        assert st==200 and got==b"own!",(hdr,st,got[:80])

    # A linked file in a restricted channel stays hidden without explicit access
    # and follows narrowing for the member who has it.
    private_id="fixture-private-files"; private_path="private-files"
    db_query(root,env,pg,"INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES (?,?,?,?,?)",(ws,private_id,private_path,1,"restricted"))
    db_query(root,env,pg,"INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES (?,?,?)",(ws,private_id,owner_actor))
    st,raw,_=raw_upload(owner,b"private file",channel=private_path,name="private.txt")
    assert st==201,(st,raw[:300]); private_att=json.loads(raw)["attachment"]
    st,raw,_=call(owner,base+"/messages","POST",{"channel":private_path,"text":"private linked","attachments":[private_att["id"]]})
    assert st==201,(st,raw[:300])
    for actor,hdr in ((member,None),(member,{"X-Board-Can":"private-files/=read"}),(owner,{"X-Board-Can":"integration/=read"})):
        st,raw,_=download(actor,private_att["id"],hdr)
        assert st==404 and error_code(raw)=="attachment_not_found",(hdr,st,raw)
    st,got,_=download(owner,private_att["id"],{"X-Board-Can":"private-files/=read"})
    assert st==200 and got==b"private file",(st,got[:80])

    # Board ownUpload finishes by read + ownership even after the grant narrowed
    # or the request is narrowed to read; the post right is checked at linking.
    changed=start(owner,{"name":"changed.bin","type":"application/octet-stream","size":6})
    assert put(changed,b"revoke")[0]==200
    st,raw,_=call(owner,base+"/grants/default/update","POST",{"can":{"*":["read"]}})
    assert st==200,(st,raw[:300])
    st,raw,_=finish(owner,changed["id"])
    assert st==201,(st,raw[:300])
    st,raw,_=call(owner,base+"/grants/default/update","POST",{"can":{"*":"all"}})
    assert st==200,(st,raw[:300])
    narrow_finish=start(owner,{"name":"read-finish.bin","type":"application/octet-stream","size":4})
    assert put(narrow_finish,b"read")[0]==200
    st,raw,_=finish(owner,narrow_finish["id"],headers={"X-Board-Can":"*=read"})
    assert st==201,(st,raw[:300])

    # MCP read tools use the same restricted ACL and never return or name the
    # hidden channel. Enroll owner and admin with a global read rule so the
    # widest delegated grant is covered, plus every read scope used below.
    redirect="http://127.0.0.1:38080/callback"
    read_scopes=["board:read","actor:read","events:read","inbox:read"]
    def mint_token(actor,name):
        client=bench.dcr_register(actor,name,redirect,read_scopes)
        _,verifier,code=bench.dcr_enroll(actor,client,redirect,read_scopes,channels="x:1")
        fields={"grant_type":"authorization_code","client_id":client,"redirect_uri":redirect,
                "resource":actor.origin+"/mcp","code":code,"code_verifier":verifier}
        st,raw,_=bench.request(port,"/oauth/token","POST",urlencode(fields).encode(),
                               {"Content-Type":"application/x-www-form-urlencoded"},30)
        assert st==200,(name,st,raw[:300])
        return json.loads(raw)["access_token"]
    def mcp_request(token,name,args=None):
        mcp_body={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
            "_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},
            "name":name,"arguments":args or {}}}
        mcp_headers={"Authorization":"Bearer "+token,"Content-Type":"application/json",
                     "Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28",
                     "Mcp-Method":"tools/call","Mcp-Name":name}
        st,raw,_=bench.request(port,"/mcp","POST",json.dumps(mcp_body).encode(),mcp_headers,30)
        return st,raw
    def mcp_rpc(token,name,args=None):
        st,raw=mcp_request(token,name,args)
        assert st==200,(name,args,st,raw[:300])
        data=json.loads(raw)
        assert "result" in data,(name,args,data)
        return data["result"],raw
    def mcp_ok(token,name,args=None):
        result,raw=mcp_rpc(token,name,args)
        assert not result.get("isError"),(name,args,result)
        return result["structuredContent"],raw
    def mcp_error(token,name,args=None):
        result,raw=mcp_rpc(token,name,args)
        assert result.get("isError") is True,(name,args,result)
        return result["content"][0]["text"],result,raw
    def mcp_invalid(token,name,args=None):
        st,raw=mcp_request(token,name,args)
        assert st==400,(name,args,st,raw[:300])
        body=json.loads(raw)
        assert body.get("error",{}).get("code")==-32602,(name,args,body)
        assert HIDDEN.encode() not in raw and hidden_id.encode() not in raw and restricted_path.encode() not in raw,(name,args,raw[:300])
    def assert_mcp_hidden(token,label):
        forbidden=(HIDDEN.encode(),hidden_id.encode(),restricted_path.encode())
        def no_hidden(raw):return all(name not in raw for name in forbidden)
        seen=[];cursor=None;pages=0
        while True:
            args={"limit":1}
            if cursor is not None:args["cursor"]=cursor
            data,raw=mcp_ok(token,"board_channels_list",args)
            assert no_hidden(raw),(label,"channels",raw[:300])
            assert len(data["channels"])==1,(label,data)
            for ch in data["channels"]:
                assert ch["path"] not in (HIDDEN,restricted_path),(label,ch)
                assert all(k not in ch for k in ("messages","threads","lastIndex")),(label,ch)
            seen.extend(ch["path"] for ch in data["channels"])
            cursor=data.get("nextCursor");pages+=1
            assert pages<100,(label,"mcp channel pages")
            if cursor is None:break
        assert "integration" in seen and LEGACY in seen and all(p in seen for p in marker_paths),(label,seen)
        assert len(seen)==len(set(seen)) and all(p not in seen for p in (HIDDEN,restricted_path)),(label,seen)
        data,raw=mcp_ok(token,"board_channel_messages",{"channel":"integration","limit":50})
        assert no_hidden(raw) and any(m["text"]=="direct upload post" and any(a["id"]==ticket["id"] for a in m["attachments"]) for m in data["messages"]),(label,data)
        # MCP Path/Tree schemas reject the reserved quarantine path before any
        # workspace lookup (same invalid_request for everyone); ordinary
        # restricted/missing paths reach the tool and answer identically.
        mcp_invalid(token,"board_channel_messages",{"channel":HIDDEN})
        for path in (restricted_path,missing_path):
            code,result,raw=mcp_error(token,"board_channel_messages",{"channel":path})
            assert code=="not_found" and no_hidden(raw),(label,"messages",path,code,raw[:300])
        data,raw=mcp_ok(token,"board_search",{"query":"direct","limit":50})
        assert no_hidden(raw) and any(m["text"]=="direct upload post" and any(a["id"]==ticket["id"] for a in m["attachments"]) for m in data["messages"]),(label,data)
        mcp_invalid(token,"board_search",{"query":"direct","channel":HIDDEN})
        mcp_invalid(token,"board_search",{"query":"direct","channel":HIDDEN+"/"})
        for path in (restricted_path,missing_path):
            code,result,raw=mcp_error(token,"board_search",{"query":"direct","channel":path})
            assert code=="not_found" and no_hidden(raw),(label,"search",path,code,raw[:300])
            data,raw=mcp_ok(token,"board_search",{"query":"direct","channel":path+"/"})
            assert data["messages"]==[] and no_hidden(raw),(label,"search-subtree",path,data,raw[:300])
        data,raw=mcp_ok(token,"board_actors_list",{"channel":"integration","limit":50})
        assert no_hidden(raw),(label,"actors",raw[:300])
        mcp_invalid(token,"board_actors_list",{"channel":HIDDEN})
        for path in (restricted_path,missing_path):
            code,result,raw=mcp_error(token,"board_actors_list",{"channel":path})
            assert code=="not_found" and no_hidden(raw),(label,"actors-hidden",path,code,raw[:300])
        data,raw=mcp_ok(token,"board_events_replay",{"start":"checkpoint","limit":50})
        assert data["events"]==[] and no_hidden(raw),(label,"events",data,raw[:300])
        mcp_invalid(token,"board_typing_list",{"channel":HIDDEN})
        for name,args in (("board_typing_list",{}),("board_typing_list",{"channel":missing_path}),
                          ("board_follows_list",{"limit":50}),
                          ("board_inbox_list",{"state":"all","limit":50}),
                          ("board_identity_get",{}),("board_workspace_get",{})):
            data,raw=mcp_ok(token,name,args)
            assert no_hidden(raw),(label,name,args,raw[:300])
            if name=="board_typing_list":assert data["typing"]==[],(label,args,data)
        return seen
    owner_token=mint_token(owner,"Direct upload hidden check")
    assert_mcp_hidden(owner_token,"owner-mcp")
    assert HIDDEN not in json.dumps(owner.json_call("/api/grants/manage/"+ws))
    assert_hidden(owner,"owner-with-grants",can_list_grants=True)

    # Promote the non-owner caller to admin so its seeded `*` all board grant
    # can also list/explain grants; restricted visibility/access stays locked.
    member_user=db_query(root,env,pg,"SELECT user_id FROM memberships WHERE workspace_id=? AND role='member'",(ws,))[0][0]
    db_query(root,env,pg,"UPDATE memberships SET role='admin' WHERE workspace_id=? AND user_id=?",(ws,member_user))
    member.csrf=member.json_call("/api/session")["csrf"]
    assert_hidden(member,"admin-*grant",can_list_grants=True)
    assert_channel_locked(member,"admin-*grant")
    admin_token=mint_token(member,"Direct upload hidden check admin")
    assert_mcp_hidden(admin_token,"admin-mcp")

    # Every staged read rechecks the live workspace principal. Cover an
    # ordinary staged upload in a visible channel and a direct staged upload in
    # quarantine; channel narrowing away from the staging channel still allows
    # the uploader principal to read its own staged file.
    st,raw,_=raw_upload(member,b"member ordinary staged",channel="integration",name="member-staged.txt")
    assert st==201,(st,raw[:300]); member_ordinary=json.loads(raw)["attachment"]
    st,raw,_=call(member,base+"/attachments/uploads","POST",{"name":"member-direct.bin","type":"application/octet-stream","size":len(b"member direct staged")})
    assert st==200,(st,raw[:300]); member_direct_ticket=json.loads(raw)
    assert put(member_direct_ticket,b"member direct staged")[0]==200
    st,raw,_=finish(member,member_direct_ticket["id"])
    assert st==201,(st,raw[:300]); member_direct=json.loads(raw)["attachment"]
    for att,body,label in ((member_ordinary,b"member ordinary staged","ordinary"),(member_direct,b"member direct staged","direct")):
        assert db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,att["id"]))==[("staged",)],label
        st,got,_=download(member,att["id"],{"X-Board-Can":"elsewhere/=read"})
        assert st==200 and got==body,(label,st,got[:80])
    db_query(root,env,pg,"UPDATE memberships SET active=FALSE WHERE workspace_id=? AND user_id=?",(ws,member_user))
    try:
        for att,body,label in ((member_ordinary,b"member ordinary staged","ordinary"),(member_direct,b"member direct staged","direct")):
            st,got,_=download(member,att["id"])
            assert st!=200 and got!=body,(label,st,got[:80])
            assert st in (401,403,404),(label,st,got[:80])
    finally:
        db_query(root,env,pg,"UPDATE memberships SET active=TRUE WHERE workspace_id=? AND user_id=?",(ws,member_user))
    for att,body,label in ((member_ordinary,b"member ordinary staged","ordinary"),(member_direct,b"member direct staged","direct")):
        st,got,_=download(member,att["id"])
        assert st==200 and got==body,(label,st,got[:80])

    # Size mismatch and checksum mismatch are rejected and stay quarantined.
    expected_digest=base64.b64encode(hashlib.sha256(b"good").digest()).decode()
    hashed=start(owner,{"name":"hash.bin","type":"application/octet-stream","size":4,"sha256":expected_digest})
    assert put(hashed,b"evil")[0]==200
    st,raw,_=finish(owner,hashed["id"])
    assert st==400 and error_code(raw)=="checksum_mismatch",(st,raw)

    # Expired pending upload cannot finish.
    expired=start(owner,{"name":"expired.bin","type":"application/octet-stream","size":4})
    assert put(expired,b"late")[0]==200
    db_query(root,env,pg,"UPDATE attachments SET expires_ms=? WHERE workspace_id=? AND attachment_id=?",(1,ws,expired["id"]))
    st,raw,_=finish(owner,expired["id"])
    assert st==404 and error_code(raw)=="upload_not_found",(st,raw)

    # Abandoned upload cleanup: a later start expires the old pending row and
    # removes its stored object, marking the metadata deleted.
    abandoned=start(owner,{"name":"abandon.bin","type":"application/octet-stream","size":8})
    assert put(abandoned,b"orphaned")[0]==200
    object_key=db_query(root,env,pg,"SELECT object_key FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,abandoned["id"]))[0][0]
    if env["BOARD_STORAGE_DRIVER"]=="local":
        local_path=root/"data"/"objects"/"objects"/"v1"/object_key[11:13]/object_key[14:]
        assert local_path.is_file(),local_path
    else:
        import boto3
        from botocore.config import Config as BotoConfig
        s3=boto3.client("s3",endpoint_url=env["BOARD_S3_ENDPOINT"],region_name=env["BOARD_S3_REGION"],
            aws_access_key_id=env["BOARD_S3_ACCESS_KEY_ID"],aws_secret_access_key=env["BOARD_S3_SECRET_ACCESS_KEY"],
            config=BotoConfig(s3={"addressing_style":"path"}))
        s3_key=(env["BOARD_S3_PREFIX"]+"/" if env.get("BOARD_S3_PREFIX") else "")+object_key
        assert s3.head_object(Bucket=env["BOARD_S3_BUCKET"],Key=s3_key)["ContentLength"]==8
    db_query(root,env,pg,"UPDATE attachments SET expires_ms=? WHERE workspace_id=? AND attachment_id=?",(1,ws,abandoned["id"]))
    replacement=start(owner,{"name":"replacement.bin","type":"application/octet-stream","size":2})
    no_bytes=finish(owner,replacement["id"])
    assert no_bytes[0]==409 and error_code(no_bytes[1])=="not_uploaded",no_bytes
    state=db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,abandoned["id"]))[0][0]
    assert state=="deleted",state
    if env["BOARD_STORAGE_DRIVER"]=="local":
        assert not local_path.exists(),local_path
    else:
        from botocore.exceptions import ClientError
        try:
            s3.head_object(Bucket=env["BOARD_S3_BUCKET"],Key=s3_key)
        except ClientError as error:
            assert error.response["ResponseMetadata"]["HTTPStatusCode"]==404,error
        else:
            raise AssertionError("abandoned S3 object remained")

    # Limits: well-formed size over Board's 100 MiB start cap is 400
    # invalid_request; malformed, non-positive and bad checksum start bodies
    # are 400 invalid_request too. A lower operator upload.max_bytes cap stays
    # an operator-only 413 too_large check.
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"too.bin","type":"application/octet-stream","size":100*1024*1024+1})
    assert st==400 and error_code(raw)=="invalid_request",(st,raw)
    for bad in ({"size":0},{"size":-1},{"size":"100"},{"size":1.5},{"name":"missing.bin","type":"application/octet-stream"}):
        st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"bad.bin","type":"application/octet-stream",**bad})
        assert st==400 and error_code(raw)=="invalid_request",(bad,st,raw)
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"bad.bin","type":"application/octet-stream","size":1,"sha256":"not-base64"})
    assert st==400 and error_code(raw)=="invalid_request",(st,raw)

    # Two OAuth apps of the same human are distinct principals: neither may
    # finish, read or link the other's staged uploads (principal_of differs).
    redirect="http://127.0.0.1:38080/callback"
    scopes=["board:read","message:write","attachment:write"]
    def app(name):
        client=bench.dcr_register(owner,name,redirect,scopes)
        _,verifier,code=bench.dcr_enroll(owner,client,redirect,scopes,channels="x:3")
        fields={"grant_type":"authorization_code","client_id":client,"redirect_uri":redirect,"resource":owner.origin+"/mcp","code":code,"code_verifier":verifier}
        st,raw,_=bench.request(port,"/oauth/token","POST",urlencode(fields).encode(),{"Content-Type":"application/x-www-form-urlencoded"},30)
        assert st==200,(name,st,raw[:300]); token=json.loads(raw)["access_token"]
        actor,grant=bench.dcr_actor_grant(owner,ws,client)
        return token,actor,grant
    def rpc_response(token,name,args):
        body={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},"name":name,"arguments":args}}
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/call","Mcp-Name":name}
        return bench.request(port,"/mcp","POST",json.dumps(body).encode(),headers,30)
    def rpc(token,name,args):
        st,raw,_=rpc_response(token,name,args)
        assert st==200,(name,st,raw[:300])
        return json.loads(raw)["result"]
    def tool(token,name,args):
        result=rpc(token,name,args)
        assert not result.get("isError"),(name,args,result)
        return result["structuredContent"]
    def refusal(token,name,args,code):
        result=rpc(token,name,args)
        assert result.get("isError") and result["content"][0]["text"]==code,(name,args,result)
    token_a,actor_a,grant_a=app("Upload app A")
    token_b,actor_b,grant_b=app("Upload app B")
    assert actor_a!=actor_b and actor_a.split("+",1)[0]!=actor_b.split("+",1)[0],(actor_a,actor_b)
    app_data=b"app a file"
    uploaded=tool(token_a,"board_attachment_upload",{"channel":"integration","name":"app-a.txt","mediaType":"text/plain","data":base64.b64encode(app_data).decode()})["attachment"]
    refusal(token_b,"board_attachment_get",{"id":uploaded["id"],"offset":0},"not_found")
    refusal(token_b,"board_attachment_download_url",{"id":uploaded["id"]},"not_found")
    refusal(token_b,"board_post",{"channel":"integration","text":"cross-app link","attachments":[uploaded["id"]],"idempotencyKey":"cross-app-link"},"not_found")
    assert db_query(root,env,pg,"SELECT count(*) FROM messages WHERE text=?",("cross-app link",))[0][0]==0
    assert tool(token_a,"board_attachment_get",{"id":uploaded["id"],"offset":0})["data"]==base64.b64encode(app_data).decode()
    pending=tool(token_a,"board_attachment_upload_url",{"channel":"integration","name":"app-a-transfer.txt","mediaType":"application/octet-stream","size":4,"sha256":hashlib.sha256(b"data").hexdigest()})
    transfer_headers=pending["transfer"]["headers"]
    transfer_path=urlsplit(pending["transfer"]["url"]).path
    st,raw,_=bench.request(port,transfer_path,"PUT",b"data",{"X-Board-Transfer":transfer_headers["X-Board-Transfer"],"Content-Type":"application/octet-stream","Authorization":"Bearer "+token_b},30)
    assert st==403,(st,raw[:200])
    finished=tool(token_a,"board_attachment_upload_url",{"channel":"integration","name":"app-a-finish.txt","mediaType":"application/octet-stream","size":4,"sha256":hashlib.sha256(b"done").hexdigest()})
    st,raw,_=bench.request(port,urlsplit(finished["transfer"]["url"]).path,"PUT",b"done",{"X-Board-Transfer":finished["transfer"]["headers"]["X-Board-Transfer"],"Content-Type":"application/octet-stream"},30)
    assert st==200,(st,raw[:300])
    refusal(token_b,"board_attachment_get",{"id":finished["attachment_id"],"offset":0},"not_found")
    refusal(token_b,"board_reply",{"parent":profile_msg["id"],"text":"cross-app reply","attachments":[finished["attachment_id"]],"idempotencyKey":"cross-app-reply"},"not_found")

    # A revoked OAuth grant stops an app from reading its staged file over MCP
    # and from using /mcp/files tickets minted before the revocation.
    token_c,actor_c,grant_c=app("Revoked upload app")
    revoked_data=b"revoked app staged"
    revoked_att=tool(token_c,"board_attachment_upload",{"channel":"integration","name":"revoked-staged.txt","mediaType":"text/plain","data":base64.b64encode(revoked_data).decode()})["attachment"]
    assert db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,revoked_att["id"]))==[("staged",)]
    assert tool(token_c,"board_attachment_get",{"id":revoked_att["id"],"offset":0})["data"]==base64.b64encode(revoked_data).decode()
    minted_download=tool(token_c,"board_attachment_download_url",{"id":revoked_att["id"]})
    minted_upload=tool(token_c,"board_attachment_upload_url",{"channel":"integration","name":"revoked-upload.txt","mediaType":"application/octet-stream","size":4,"sha256":hashlib.sha256(b"late").hexdigest()})
    st,raw,_=owner.call("/api/grants/revoke","POST",{"workspaceId":ws,"grantId":grant_c})
    assert st==204,(st,raw[:300])
    st,raw,_=rpc_response(token_c,"board_attachment_get",{"id":revoked_att["id"],"offset":0})
    assert st==401 and revoked_data not in raw,(st,raw[:300])
    st,raw,_=bench.request(port,urlsplit(minted_download["transfer"]["url"]).path,"GET",None,{"X-Board-Transfer":minted_download["transfer"]["headers"]["X-Board-Transfer"]},30)
    assert st==401 and revoked_data not in raw,(st,raw[:300])
    st,raw,_=bench.request(port,urlsplit(minted_upload["transfer"]["url"]).path,"PUT",b"late",{"X-Board-Transfer":minted_upload["transfer"]["headers"]["X-Board-Transfer"],"Content-Type":"application/octet-stream"},30)
    assert st==401,(st,raw[:300])
    assert db_query(root,env,pg,"SELECT count(*) FROM attachments WHERE workspace_id=? AND name=?",(ws,"revoked-upload.txt"))[0][0]==0
    return {"linked":made,"member":member,"hidden_path":HIDDEN,"restricted_path":restricted_path,"legacy_path":LEGACY}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary",required=True,type=pathlib.Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--google-venv",required=True,type=pathlib.Path)
    parser.add_argument("--s3-venv",required=True,type=pathlib.Path)
    parser.add_argument("--pg-native",required=True,type=pathlib.Path)
    parser.add_argument("--weed",required=True,type=pathlib.Path)
    parser.add_argument("--scratch",required=True,type=pathlib.Path)
    parser.add_argument("--only",choices=["sqlite-local","sqlite-s3","pg-local","pg-s3"])
    parser.add_argument("--mode",choices=["single","shared"],help="explicit test mode; default preserves historical fixture modes")
    parser.add_argument("--previous-binary",type=pathlib.Path,help="older-compatible binary started on the same DB after the upload check")
    a=parser.parse_args();a.binary=a.binary.resolve();a.scratch=a.scratch.resolve()
    if a.previous_binary is not None:a.previous_binary=a.previous_binary.resolve()
    if a.mode=="shared" and a.only!="pg-s3":parser.error("shared mode requires --only pg-s3")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="provider-pack-") as raw:
        providers=pathlib.Path(raw)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.google_venv.resolve(),revision=a.revision),providers)
        s3_path=providers/"s3";s3_path.mkdir()
        source=a.s3_venv.resolve()
        shutil.copytree(source,s3_path/"venv",symlinks=False,ignore=lambda path,names:["lib64"] if pathlib.Path(path)==source and "lib64" in names else [])
        shutil.copyfile(repo/"src/storage/s3/helper.py",s3_path/"helper.py")
        mcp_path=providers/"mcp";mcp_path.mkdir()
        oauth_venv=a.google_venv.resolve()
        shutil.copytree(oauth_venv,mcp_path/"venv",symlinks=False,ignore=lambda path,names:["lib64"] if pathlib.Path(path)==oauth_venv and "lib64" in names else [])
        shutil.copyfile(repo/"src/auth/mcp/helper.py",mcp_path/"helper.py")
        shutil.copyfile(repo/"src/auth/mcp/authorization.py",mcp_path/"authorization.py")

        for pg in (False,True):
            for s3 in (False,True):
                name=("pg" if pg else "sqlite")+"-"+("s3" if s3 else "local")
                if a.only and a.only!=name:continue
                with tempfile.TemporaryDirectory(dir=a.scratch,prefix=name+"-") as data,database(a.pg_native,pg) as db,storage(a.weed,s3) as blob:
                    root=pathlib.Path(data);port=bench.free_port();browser=bench.Browser(port)
                    env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
                        "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
                        "BOARD_DATA_DIR":str(root/"data"),"BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":browser.origin,
                        "BOARD_AUTH_PROVIDER_ROOT":str(providers),"BOARD_MCP_ENABLED":"true","BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
                        "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),"BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
                        "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8",
                        **db,**blob}
                    env["BOARD_MODE"]=a.mode or ("shared" if pg and s3 else "single")
                    bench.operator(a.binary,"migrate",root,env,60)
                    proof=bench.operator(a.binary,"bootstrap-owner",root,env,60).decode().strip()
                    for removed in ("mcp-client-provision","mcp-client-disable"):
                        result=subprocess.run([a.binary,removed],cwd=root,env=env,input=b"{}",capture_output=True,timeout=60)
                        assert result.returncode!=0, "removed operator command remained available"
                    with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                        base,_=browser.login(proof,60)
                        bench.dcr_register(browser,"Fixture connector","http://127.0.0.1:38080/callback",["board:read"])
                        meta=browser.json_call("/.well-known/oauth-authorization-server")
                        assert meta["issuer"]==browser.origin
                        resource=browser.json_call("/.well-known/oauth-protected-resource/mcp")
                        assert resource["resource"]==browser.origin+"/mcp"
                        status,_,_=bench.request(port,"/mcp","POST",b'{"jsonrpc":"2.0","id":1,"method":"ping"}',{"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":"ping"},30)
                        assert status==401, f"unauthenticated MCP returned {status}"

                        ch=browser.json_call(base+"/channels","POST",{"path":"integration"})
                        assert ch["channel"]["path"]=="integration"
                        # Keep the matrix lean; the local SQLite lane covers the exact
                        # new HTTP max. S1/S2 separately exercise 100 MiB storage.
                        payload=bytes(range(256))*(409600 if name=="sqlite-local" else 102400)
                        headers=browser.headers(True)
                        headers.update({"Content-Type":"application/octet-stream","X-Board-Channel":"integration","X-Board-Filename":"probe.bin"})
                        status,raw,_=bench.request(port,base+"/attachments","POST",payload,headers,30)
                        assert status==201, f"upload status {status}"
                        attachment=json.loads(raw)["attachment"]
                        assert set(attachment)=={"id","name","type","size"} and attachment["size"]==len(payload)
                        attachment_url=base+"/attachments/"+quote(attachment["id"],safe="")
                        status,data,_=bench.request(port,attachment_url,headers=browser.headers(),timeout=30)
                        assert status==200 and data==payload
                        assert bench.request(port,attachment_url,timeout=30)[0]==401
                        status,data,_=bench.request(port,attachment_url,headers={**browser.headers(),"Range":"bytes=3-9"},timeout=30)
                        assert status==206 and data==payload[3:10]
                        linked=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"actual linked binary","id":"provider-attachment","attachments":[attachment["id"]]})["message"]
                        assert linked["attachments"]==[attachment]
                        direct=check_direct_uploads(browser,browser,base,port,root,env,pg,base.rsplit("/",1)[1])

                        m=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"actual persisted thread","id":"provider-root"})["message"]
                        root_id=m["id"]
                        browser.json_call(base+"/messages","POST",{"re":root_id,"text":"actual reply","id":"provider-reply"})
                        first=browser.json_call(base+"/tasks","POST",{"channel":"integration","text":"first real task","id":"provider-task","claim":True,"lease":3600})
                        task=first["task"];task_id=task["id"];proof=first["claim"]
                        assert task["task"]["state"]=="claimed" and proof["epoch"]>0
                        second=browser.json_call(base+"/tasks","POST",{"channel":"integration","text":"dependent task","needs":[task_id]})["task"]
                        second_id=second["id"]
                        assert second["task"]["state"]=="waiting"
                        browser.json_call(base+"/tasks/"+task_id+"/complete","POST",{"epoch":proof["epoch"],"token":proof["token"],"result":"verified"})
                        assert browser.json_call(base+"/messages/"+second_id)["message"]["task"]["state"]=="ready"
                    assert proc.returncode==0
                    env["BOARD_MIGRATIONS"]="check"
                    if a.previous_binary is not None:
                        with bench.process([a.previous_binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                            for actor,label in ((browser,"owner"),(direct["member"],"member")):
                                actor.csrf=actor.json_call("/api/session")["csrf"]
                                listed=actor.json_call(base+"/channels?limit=500")
                                paths=[c["path"] for c in listed["channels"]]
                                assert direct["hidden_path"] not in paths and direct["restricted_path"] not in paths,(label,paths)
                                assert direct["legacy_path"] in paths,(label,paths)
                                for hidden_path in (direct["hidden_path"],direct["restricted_path"]):
                                    st,raw,_=bench.request(port,base+"/messages","POST",
                                        json.dumps({"channel":hidden_path,"text":"old binary must not post"}).encode(),
                                        actor.headers(True),30)
                                    assert st==404 and json.loads(raw)["error"]["code"]=="channel_not_found",(label,hidden_path,st,raw[:300])
                        assert proc.returncode==0
                    with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                        thread=browser.json_call(base+"/messages/"+root_id)
                        assert thread["message"]["text"]=="actual persisted thread" and thread["replies"][0]["text"]=="actual reply"
                        assert browser.json_call(base+"/messages/"+task_id)["message"]["task"]["state"]=="completed"
                        assert browser.json_call(base+"/messages/"+second_id)["message"]["task"]["state"]=="ready"
                        assert browser.json_call(base+"/messages/"+linked["id"])["message"]["attachments"]==[attachment]
                        status,data,_=bench.request(port,attachment_url,headers=browser.headers(),timeout=30)
                        assert status==200 and data==payload
                    assert proc.returncode==0
                    if pg:assert not (root/"data"/"board.sqlite3").exists(), "DB fallback"
                    print(name,"actual startup/login/channel/post/reply/task/attachment bytes/range/restart and MCP public metadata + unauthenticated denial PASS; actual bearer tool calls separate M2 fixture",flush=True)
if __name__=="__main__":main()
