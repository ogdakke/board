#!/usr/bin/env python3
"""Native ephemeral typing acceptance: pinned upstream 6 semantics, browser surface.
Private synthetic actors, temporary database, localhost only. No live credentials.
"""
import argparse, concurrent.futures, json, os, secrets, sys, tempfile, time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit,urlencode
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/"tests/perf")); import bench

def suite(owner,base,port,connection):
    owner_info=owner.json_call("/api/session"); owner_id=owner_info["actor"]["id"]; ws=owner_info["workspaces"][0]["id"]
    def enroll(code,email,role):
        token=owner.json_call("/api/invitations/issue","POST",{"workspaceId":ws,"role":role,"email":email})["token"]
        b=bench.Browser(port);b.csrf=b.json_call("/api/session")["csrf"]
        result=b.json_call("/auth/google/start","POST",{"enrollment":"invite","workspaceId":ws,"token":token})
        state=parse_qs(urlsplit(result["authorizationUrl"]).query)["state"][0]
        st,_,_=b.call("/auth/google/callback?"+urlencode({"state":state,"code":code}));assert st==303
        info=b.json_call("/api/session");assert info["state"]=="signedIn";b.csrf=info["csrf"]
        return b,info["actor"]["id"]
    peer,peer_id=enroll("member","member@example.invalid","member")
    viewer,_=enroll("intruder","intruder@example.invalid","viewer")
    post=lambda b, payload:b.json_call(base+"/messages","POST",payload)["message"]["id"]
    for name in ("presence","presence/child","elsewhere","restricted"):
        owner.json_call(base+"/channels","POST",{"path":name})
    root=post(owner,{"channel":"presence","text":"typing fixture"});child=post(owner,{"re":root,"text":"nested reply"})
    childroot=post(owner,{"channel":"presence/child","text":"subtree fixture"})
    hiddenroot=post(owner,{"channel":"restricted","text":"restricted fixture"})
    hdel=owner.json_call(base+"/messages","POST",{"channel":"restricted","text":"restricted deleted"})["message"]
    owner.json_call(base+"/messages/"+hdel["id"]+"/delete","POST",{"revision":hdel["revision"]})
    rdel=owner.json_call(base+"/messages","POST",{"channel":"presence","text":"readable deleted"})["message"]
    owner.json_call(base+"/messages/"+rdel["id"]+"/delete","POST",{"revision":rdel["revision"]})
    # Fixture-only ACL arrangement, on this disposable DB. The native API has
    # no channel-visibility management route yet. All verdicts below are actual
    # native HTTP authorization and never trust fixture actor IDs from callers.
    with connection() as (db,mark):
        channel_id=db.execute(f"SELECT channel_id FROM channels WHERE workspace_id={mark} AND path={mark}",(ws,"restricted")).fetchone()[0]
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND channel_id={mark}",("restricted",ws,channel_id))
        db.execute(f"INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES ({mark},{mark},{mark})",(ws,channel_id,owner_id))
    def events():
        with connection() as (db,_):return db.execute("SELECT count(*) FROM events").fetchone()[0]
    def path(id):return base+"/messages/"+id+"/typing"
    def start(actor,id,lease=5,status=None):
        body={"lease":lease}
        if status is not None:body["status"]=status
        assert actor.json_call(path(id),"POST",body)=={"targets":[]}
    def listing(actor,channel="presence",**kwargs):
        return actor.json_call(base+"/typing?"+urlencode({"channel":channel,**kwargs}))
    def entries(actor,channel="presence",**kwargs):return listing(actor,channel,**kwargs)["typing"]
    count_before=events()
    all_before=viewer.json_call(base+"/typing")
    start(owner,hiddenroot,lease=120,status="private fixture")
    assert viewer.json_call(base+"/typing")==all_before
    assert entries(viewer,"restricted")==[] and len(entries(owner,"restricted"))==1
    assert peer.call(path(hiddenroot),"POST",{"lease":1})[0]==404
    def refusal(actor, mid):
        status, raw, _ = actor.call(path(mid), "POST", {"lease": 1})
        return status, json.loads(raw)
    missing=secrets.token_urlsafe(32)
    # A member who cannot read the channel gets the same 404/body for live,
    # deleted and nonexistent targets.
    hidden_refusals=[refusal(peer,mid) for mid in (hiddenroot,hdel["id"],missing)]
    assert hidden_refusals[0]==hidden_refusals[1]==hidden_refusals[2], hidden_refusals
    assert hidden_refusals[0][0]==404 and hidden_refusals[0][1]["error"]["code"]=="message_not_found"
    # A readable but post-less member gets 403 on the live target and 404 on
    # the deleted one; neither leaks the other's disposition.
    live_refusal=refusal(viewer,root);deleted_refusal=refusal(viewer,rdel["id"])
    assert live_refusal[0]==403 and live_refusal[1]["error"]["code"]=="forbidden", live_refusal
    assert deleted_refusal[0]==404 and deleted_refusal[1]["error"]["code"]=="message_not_found", deleted_refusal
    # A valid session whose membership is inactive gets one identical answer
    # for live, deleted and nonexistent targets.
    outsider,outsider_id=enroll("outsider","outsider@example.invalid","member")
    with connection() as (db,mark):
        db.execute(f"UPDATE memberships SET active={mark} WHERE workspace_id={mark} AND user_id=(SELECT user_id FROM actors WHERE actor_id={mark})",(False,ws,outsider_id))
    nonmember=[refusal(outsider,mid) for mid in (root,rdel["id"],missing)]
    assert nonmember[0]==nonmember[1]==nonmember[2], nonmember
    empty=listing(viewer);assert empty["typing"]==[]
    start(owner,child,status="  writing  ")
    current=entries(viewer);assert len(current)==1 and current[0]["thread"]==root and current[0]["channel"]=="presence" and current[0]["status"]=="writing" and current[0]["actor"]["id"]==owner_id
    start(peer,root,status="second");start(owner,root,status=None)
    current=entries(peer);assert [v["actor"]["id"] for v in current]==[owner_id,peer_id] and "status" not in current[0]
    # Read-only viewer may see but never publish; no mutation on denial. A
    # signed-out reader, bad lease/status and nonexistent thread fail closed.
    assert viewer.call(path(root),"POST",{"lease":1})[0]==403
    assert len(entries(viewer))==2
    for data in ({"lease":0},{"lease":121},{"status":" "},{"status":"x"*51}):
        assert owner.call(path(root),"POST",data)[0]==400
    assert owner.call(path("no-such-thread"),"POST",{})[0]==404
    assert bench.Browser(port).call(base+"/typing")[0]==401
    assert entries(viewer,"elsewhere")==[]
    before=listing(viewer,"elsewhere")["cursor"]
    start(owner,childroot)
    assert listing(viewer,"elsewhere")["cursor"]==before
    assert len(entries(viewer,"presence/"))==3
    assert events()==count_before, "typing must not append durable events"
    # A committed reply ends only its own author's typing. A later delete
    # cannot revive it; starting again is a new arrival behind the peer.
    sent=post(owner,{"re":root,"text":"written"})
    assert [v["actor"]["id"] for v in entries(viewer)]==[peer_id]
    start(owner,root);assert [v["actor"]["id"] for v in entries(viewer)]==[peer_id,owner_id]
    owner.json_call(base+"/messages/"+sent+"/delete","POST",{})
    assert len(entries(viewer))==2
    # Distinct channel to avoid the other actors' test leases expiring.
    waitroot=post(owner,{"channel":"elsewhere","text":"wait fixture"})
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        old=listing(viewer,"elsewhere")
        waiting=pool.submit(listing,viewer,"elsewhere",after=old["cursor"],wait=5)
        time.sleep(.25);assert not waiting.done()
        start(owner,waitroot,lease=1)
        shown=waiting.result(timeout=6);assert len(shown["typing"])==1 and shown["typing"][0]["thread"]==waitroot
        gone=listing(viewer,"elsewhere",after=shown["cursor"],wait=5)
        assert gone["typing"]==[] and gone["cursor"]==old["cursor"]
    start(owner,waitroot,lease=120)
    assert len(entries(viewer,"elsewhere"))==1
    print("Typing browser wire: nested target, renewal, stable actor ordering, lease/wait, commit stop, read-only denial, hidden/deleted/nonexistent/non-member identical refusals, filter/subtree and cursor isolation passed",flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--binary",type=Path,required=True);p.add_argument("--venv",type=Path,required=True);p.add_argument("--revision",required=True);p.add_argument("--pg",type=Path);a=p.parse_args()
    if a.pg:
        from providers import database
        db=database(a.pg,True)
    else:db=nullcontext({"BOARD_DB_DRIVER":"sqlite"})
    os.umask(0o077)
    with db as envdb,tempfile.TemporaryDirectory() as raw:
        root=Path(raw);provider=root/"provider";provider.mkdir();port=bench.free_port()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.venv,revision=a.revision),provider)
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":raw,"BOARD_DATA_DIR":str(root/"data"),**envdb,
             "BOARD_STORAGE_DRIVER":"local","BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":f"http://127.0.0.1:{port}",
             "BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_GOOGLE_CLIENT_ID":"typing-fixture","BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
             "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),"BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8"}
        bench.operator(a.binary,"migrate",root,env,60);proof=bench.operator(a.binary,"bootstrap-owner",root,env,60).decode().strip()
        @contextmanager
        def connection():
            if a.pg:
                import psycopg
                with psycopg.connect(envdb["BOARD_DB_URL"]) as db:yield db,"%s"
            else:
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(root/"data/board.sqlite3")) as db:
                    with db:yield db,"?"
        with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
            owner=bench.Browser(port);base,_=owner.login(proof,60);suite(owner,base,port,connection)
        assert proc.returncode==0
if __name__=="__main__":main()
