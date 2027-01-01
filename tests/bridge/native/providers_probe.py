#!/usr/bin/env python3
"""Native self-hosted sync providers probe against loopback contract servers.

Exercises signed Slack managed mirror/webhook/slash/interactivity/source read/join,
GitHub PR/comment inbound and opt-in outbound comments, and Linear issue/comment
inbound and outbound issue/comment creation. No live provider credentials or calls.
"""
import argparse, hashlib, hmac, json, os, secrets, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, parse_qs, urlsplit

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/b5"))
import bench
from live import database

SLACK_SECRET="slack-test-secret"
GH_SECRET="gh-test-secret"
LINEAR_SECRET="linear-test-secret"

class Fixture:
    def __init__(self):
        self.lock=threading.Lock()
        self.slack_calls=[]
        self.gh_calls=[]
        self.linear_calls=[]
        self.ts_counter=100
        self.issue_counter=0
        self.comment_counter=0
        self.fail_next={}
        self.always_fail={}
        self.slack_members={"C0ALERTS":{"U_MEMBER","U_ADA","U_GRACE"},"C0SHARED":set(),"C0JOIN":set(),"C0CONFIG":{"U_ADA"},"C0FAIL":{"U_ADA"}}
        self.slack_messages=[]
        self.server=ThreadingHTTPServer(("127.0.0.1",0), self.handler())
        self.port=self.server.server_address[1]
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def close(self): self.server.shutdown(); self.server.server_close()
    def base(self): return f"http://127.0.0.1:{self.port}"
    def handler(self):
        f=self
        class H(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def log_message(self,*a): pass
            def reply(self,code,obj):
                data=obj if isinstance(obj,bytes) else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
                self.end_headers(); self.wfile.write(data)
            def body(self):
                n=int(self.headers.get("Content-Length","0"))
                return self.rfile.read(n) if n else b""
            def do_GET(self): self.route("GET")
            def do_POST(self): self.route("POST")
            def do_PATCH(self): self.route("PATCH")
            def do_DELETE(self): self.route("DELETE")
            def route(self,method):
                raw=self.body(); u=urlsplit(self.path); path=u.path
                try: js=json.loads(raw.decode() or "{}") if raw else {}
                except Exception: js={}
                if path.startswith("/slack/api/"):
                    name=path[len("/slack/api/"):]
                    with f.lock:
                        f.slack_calls.append((name,js,self.headers.get("Authorization")))
                        if name=="auth.test": return self.reply(200,{"ok":True,"team_id":"T_TEAM","user_id":"U_BOT","response_metadata":{"scopes":["chat:write","chat:write.customize","channels:read","channels:history","groups:history","reactions:write","users:read","channels:join"]}})
                        if name=="users.info":
                            uid=js.get("user","U_ADA")
                            names={"U_ADA":("Ada","Ada Lovelace"),"U_GRACE":("Grace","Grace Hopper"),"U_MEMBER":("Member","Channel Member")}
                            handle,real=names.get(uid,(uid,uid))
                            return self.reply(200,{"ok":True,"user":{"id":uid,"name":handle,"real_name":real,"is_bot":False,"profile":{"display_name":handle,"real_name":real,"image_72":None}}})
                        if name=="conversations.info":
                            cid=js.get("channel")
                            chans={"C0ALERTS":("alerts",False,False),"C0SHARED":("shared",False,True),"C0JOIN":("join",False,False),"C0CONFIG":("integration",False,False),"C0FAIL":("failchan",False,False)}
                            if cid not in chans: return self.reply(200,{"ok":False,"error":"channel_not_found"})
                            nm,priv,ext=chans[cid]
                            return self.reply(200,{"ok":True,"channel":{"id":cid,"name":nm,"is_private":priv,"is_ext_shared":ext,"is_archived":False,"is_member":cid in f.slack_members and bool(f.slack_members[cid])}})
                        if name=="conversations.list":
                            chans=[{"id":"C0ALERTS","name":"alerts","is_private":False,"is_ext_shared":False,"is_archived":False,"is_member":True},
                                   {"id":"C0SHARED","name":"shared","is_private":False,"is_ext_shared":True,"is_archived":False,"is_member":False},
                                   {"id":"C0JOIN","name":"join","is_private":False,"is_ext_shared":False,"is_archived":False,"is_member":False},
                                   {"id":"C0CONFIG","name":"integration","is_private":False,"is_ext_shared":False,"is_archived":False,"is_member":True},
                                   {"id":"C0FAIL","name":"failchan","is_private":False,"is_ext_shared":False,"is_archived":False,"is_member":True}]
                            return self.reply(200,{"ok":True,"channels":chans,"response_metadata":{"next_cursor":""}})
                        if name=="conversations.members":
                            cid=js.get("channel","")
                            return self.reply(200,{"ok":True,"members":sorted(f.slack_members.get(cid,set())),"response_metadata":{"next_cursor":""}})
                        if name=="conversations.join":
                            cid=js.get("channel","")
                            f.slack_members.setdefault(cid,set()).add("U_BOT")
                            return self.reply(200,{"ok":True,"channel":{"id":cid}})
                        if name=="conversations.history":
                            cid=js.get("channel","")
                            msgs=[m for m in f.slack_messages if m.get("channel")==cid]
                            return self.reply(200,{"ok":True,"messages":list(reversed(msgs)),"has_more":False})
                        if name=="conversations.replies":
                            cid=js.get("channel",""); ts=js.get("ts","")
                            root=None
                            for m in f.slack_messages:
                                if m.get("channel")==cid and m.get("ts")==ts:
                                    root=m; break
                            if root is None: root={"channel":cid,"ts":ts,"user":"U_ADA","text":"thread root"}
                            msgs=[root]+[m for m in f.slack_messages if m.get("channel")==cid and m.get("thread_ts")==ts]
                            return self.reply(200,{"ok":True,"messages":msgs,"has_more":False})
                        if name=="chat.postMessage":
                            cid=js.get("channel","")
                            if f.always_fail.get(cid):
                                err=f.always_fail[cid]
                                if err=="http500": return self.reply(500,{"ok":False,"error":"internal_error"})
                                return self.reply(200,{"ok":False,"error":err})
                            if f.fail_next.get(cid,0)>0:
                                f.fail_next[cid]-=1
                                return self.reply(500,{"ok":False,"error":"internal_error"})
                            f.ts_counter+=1
                            ts=f"1700000000.{f.ts_counter:06d}"
                            f.slack_messages.append({"channel":cid,"ts":ts,"thread_ts":js.get("thread_ts"),"user":"U_BOT","text":js.get("text","")})
                            return self.reply(200,{"ok":True,"channel":cid,"ts":ts,"message":{"text":js.get("text","")}})
                        if name=="chat.update":
                            return self.reply(200,{"ok":True,"channel":js.get("channel"),"ts":js.get("ts")})
                        if name=="chat.delete":
                            return self.reply(200,{"ok":True,"channel":js.get("channel"),"ts":js.get("ts")})
                        if name in ("reactions.add","reactions.remove","assistant.threads.setStatus"):
                            return self.reply(200,{"ok":True})
                        if name=="chat.getPermalink":
                            return self.reply(200,{"ok":True,"permalink":f"https://acme.slack.com/archives/{js.get('channel')}/p1700000000000000"})
                        return self.reply(200,{"ok":True})
                if path.startswith("/github/"):
                    gp=path[len("/github"):]
                    with f.lock:
                        f.gh_calls.append((method,gp,js,{k:v for k,v in self.headers.items()}))
                        if method=="POST" and gp.endswith("/comments"):
                            f.comment_counter+=1
                            return self.reply(201,{"id":9000+f.comment_counter,"body":js.get("body","")})
                        if method in ("PATCH","DELETE"):
                            return self.reply(200,{"id":1})
                        return self.reply(404,{"message":"not found"})
                if path=="/linear/graphql":
                    with f.lock:
                        q=js.get("query","")
                        f.linear_calls.append((q,js.get("variables",{}),self.headers.get("Authorization")))
                        if "teams(filter" in q:
                            return self.reply(200,{"data":{"teams":{"nodes":[{"id":"team-eng-id","key":"ENG","name":"Engineering"}]}}})
                        if "BoardReadProject" in q:
                            return self.reply(200,{"data":{"projects":{"nodes":[{"id":"project-id-1","name":"Checkout","url":"https://linear.app/acme/project/checkout-abc123"}]}}})
                        if "BoardReadIssues" in q:
                            issue={"id":"issue-uuid-7","identifier":"ENG-7","title":"Fix login","description":"Details here","url":"https://linear.app/acme/issue/ENG-7","createdAt":"2027-01-01T00:00:00.000Z","priority":1,"priorityLabel":"Urgent","state":{"name":"In Progress"},"assignee":{"name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada"},"creator":{"name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada"},"project":{"name":"Checkout"},"labels":{"nodes":[{"name":"bug"}]},"comments":{"nodes":[{"id":"c1","createdAt":"2027-01-01T00:01:00.000Z"}]}}
                            return self.reply(200,{"data":{"issues":{"nodes":[issue],"pageInfo":{"hasNextPage":False,"endCursor":None}}}})
                        if "BoardReadIssue" in q:
                            issue={"id":"issue-uuid-7","identifier":"ENG-7","title":"Fix login","description":"Full description here","url":"https://linear.app/acme/issue/ENG-7","createdAt":"2027-01-01T00:00:00.000Z","priority":1,"priorityLabel":"Urgent","state":{"name":"In Progress"},"assignee":{"name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada"},"creator":{"name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada"},"project":{"name":"Checkout"},"labels":{"nodes":[{"name":"bug"}]},"comments":{"nodes":[{"id":"c1","body":"first comment","createdAt":"2027-01-01T00:01:00.000Z","user":{"name":"Grace","displayName":"Grace","url":"https://linear.app/acme/profiles/grace"}}],"pageInfo":{"hasNextPage":False,"endCursor":None}}}
                            return self.reply(200,{"data":{"issue":issue}})
                        if "issueCreate" in q:
                            f.issue_counter+=1
                            iid=f"issue-uuid-{f.issue_counter}"
                            return self.reply(200,{"data":{"issueCreate":{"success":True,"issue":{"id":iid,"identifier":f"ENG-{40+f.issue_counter}","url":f"https://linear.app/acme/issue/ENG-{40+f.issue_counter}"}}}})
                        if "commentCreate" in q:
                            f.comment_counter+=1
                            return self.reply(200,{"data":{"commentCreate":{"success":True,"comment":{"id":f"comment-uuid-{f.comment_counter}"}}}})
                        if "issueUpdate" in q:
                            return self.reply(200,{"data":{"issueUpdate":{"success":True,"issue":{"id":js.get("variables",{}).get("id","")}}}})
                        if "commentUpdate" in q:
                            return self.reply(200,{"data":{"commentUpdate":{"success":True}}})
                        if "commentDelete" in q:
                            return self.reply(200,{"data":{"commentDelete":{"success":True}}})
                        if "reactionCreate" in q:
                            return self.reply(200,{"data":{"reactionCreate":{"success":True}}})
                        return self.reply(200,{"data":{}})
                self.reply(404,{"error":"unknown fixture route","path":path,"method":method})
        return H

def slack_sign(secret,ts,body):
    return hmac.new(secret.encode(), f"v0:{ts}:{body}".encode(), hashlib.sha256).hexdigest()

def gh_sign(body):
    return "sha256="+hmac.new(GH_SECRET.encode(), body, hashlib.sha256).hexdigest()

def lin_sign(body):
    return hmac.new(LINEAR_SECRET.encode(), body, hashlib.sha256).hexdigest()

def err(browser, route, method, want, code, body=None):
    status, raw, _ = browser.call(route, method, body)
    assert status == want, (route, method, status, want, raw[:400])
    data = json.loads(raw)
    assert data["error"]["code"] == code, (route, data["error"], code)
    return data

def ok(browser, route, method="GET", body=None):
    status, raw, _ = browser.call(route, method, body)
    assert status in (200, 201), (route, method, status, raw[:500])
    return json.loads(raw)

def webhook(port, route, body, headers, content_type="application/json"):
    if isinstance(body,str): body=body.encode()
    h={"Content-Type":content_type,**headers}
    return bench.request(port, route, "POST", body, h, 30)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,required=True)
    p.add_argument("--revision",required=True)
    p.add_argument("--auth-venv",type=Path,required=True)
    p.add_argument("--pg-native",type=Path,required=True)
    p.add_argument("--scratch",type=Path,required=True)
    p.add_argument("--postgres",action="store_true")
    a=p.parse_args()
    os.umask(0o077)
    a.scratch.mkdir(parents=True,exist_ok=True)
    fixture=Fixture()
    try:
        with tempfile.TemporaryDirectory(dir=a.scratch,prefix="bridge-providers-") as pack, \
             tempfile.TemporaryDirectory(dir=a.scratch,prefix="bridge-data-") as data, \
             database(a.pg_native,a.postgres) as (db_env,pg):
            provider=Path(pack)
            bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.auth_venv.resolve(),revision=a.revision),provider)
            root=Path(data); port=bench.free_port(); browser=bench.Browser(port)
            cfg={"workspaces":{"*":{
                "slack":{"key":"slack","app":"slack/vercel","botToken":"xoxb-test","signingSecret":SLACK_SECRET,
                         "apiBase":fixture.base()+"/slack/api/","channels":{"C0CONFIG":"integration"},"outbound":True,"join":True,
                         "slashCommand":"/vercel","workspace":"T_TEAM"},
                "github":{"key":"github","token":"ghp_test","webhookSecret":GH_SECRET,"apiBase":fixture.base()+"/github",
                          "repos":{"acme/www":{"pulls":"prs","issues":"issues","outbound":True}},"outbound":False},
                "linear":{"key":"linear","apiKey":"lin_api_test","webhookSecret":LINEAR_SECRET,
                          "apiBase":fixture.base()+"/linear/graphql","teams":{"ENG":"eng"},"outbound":True}
            }}}
            env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
                 "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
                 "BOARD_DATA_DIR":str(root/"data"),"BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),
                 "BOARD_PUBLIC_URL":browser.origin,"BOARD_AUTH_PROVIDER_ROOT":str(provider),
                 "BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
                 "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
                 "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
                 "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),
                 "BOARD_STORAGE_DRIVER":"local","BOARD_MODE":"single",
                 "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8",
                 "PLASMA_SYNC_CONFIG":json.dumps(cfg),**db_env}
            bench.operator(a.binary.resolve(),"migrate",root,env,60)
            proof=bench.operator(a.binary.resolve(),"bootstrap-owner",root,env,60).decode().strip()
            with bench.process([a.binary.resolve(),"serve"],root,env,port,60,grace=25) as (proc,*_):
                base,_=browser.login(proof,60)
                for path in ("integration","alerts","prs","issues","eng","failchan"):
                    ok(browser,base+"/channels","POST",{"path":path})
                # invalid Slack signature
                st,raw,_=webhook(port,base+"/webhooks/slack","{}",{"X-Slack-Request-Timestamp":str(int(time.time())),"X-Slack-Signature":"v0="+"0"*64})
                assert st==401,(st,raw)
                # Slack managed create/resolve pending
                made=ok(browser,base+"/syncs","POST",{"channel":"alerts","source":"slack","slack":{"app":"slack/vercel","channel":"#alerts"}})
                sync=made["sync"]; sid=sync["id"]
                assert sync["state"]=="pending" and sync["slack"]["channel"]=="C0ALERTS" and sync["slack"]["name"]=="alerts", sync
                assert sync["reason"] and f"/vercel board sync accept {sid}" in sync["reason"], sync
                listed=ok(browser,base+"/syncs")
                assert [s["id"] for s in listed["syncs"]]==[sid],listed
                # shared channel refused
                err(browser,base+"/syncs","POST",409,"channel_shared",{"channel":"alerts","source":"slack","slack":{"app":"slack/vercel","channel":"#shared"}})
                # Slack slash accept preview by nonmember refused
                ts=str(int(time.time()))
                form=f"command=%2Fvercel&text=board+sync+accept+{sid}&channel_id=C0ALERTS&user_id=U_OUTSIDE"
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200 and b"member" in raw.lower(),(st,raw)
                assert ok(browser,base+"/syncs")["syncs"][0]["state"]=="pending"
                # Preview by member shows confirm action and remains pending
                form=f"command=%2Fvercel&text=board+sync+accept+{sid}&channel_id=C0ALERTS&user_id=U_MEMBER"
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200,(st,raw)
                preview=json.loads(raw); assert "accept_sync" in raw.decode(), preview
                assert ok(browser,base+"/syncs")["syncs"][0]["state"]=="pending"
                # Interactivity accept button activates
                payload={"type":"block_actions","user":{"id":"U_MEMBER"},"channel":{"id":"C0ALERTS"},"actions":[{"action_id":"accept_sync","value":sid}]}
                form="payload="+quote(json.dumps(payload),safe="")
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200,(st,raw)
                active=ok(browser,base+"/syncs")["syncs"][0]
                assert active["state"]=="active" and "reason" not in active,active
                assert any(c[0]=="chat.postMessage" and c[1].get("channel")=="C0ALERTS" for c in fixture.slack_calls),fixture.slack_calls[-5:]
                # Inbound Slack root
                ev={"type":"event_callback","event_id":"Ev1","team_id":"T_TEAM","event":{"type":"message","channel":"C0ALERTS","ts":"1700000100.000100","user":"U_ADA","text":"hello from slack <@U_GRACE>"}}
                raw_ev=json.dumps(ev,separators=(",",":"))
                st,raw,_=webhook(port,base+"/webhooks/slack",raw_ev,{"X-Slack-Request-Timestamp":str(int(time.time())),"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,str(int(time.time())),raw_ev)})
                # note ts computed twice may differ by 1s; sign corrected below
                if st!=200:
                    ts=str(int(time.time()))
                    st,raw,_=webhook(port,base+"/webhooks/slack",raw_ev,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,raw_ev)})
                assert st==200,(st,raw)
                fixture.slack_messages.append({"channel":"C0ALERTS","ts":"1700000100.000100","user":"U_ADA","text":"hello from slack <@U_GRACE>"})
                msgs=ok(browser,base+"/messages?channel=alerts")["messages"]
                assert len(msgs)==1,msgs
                root_msg=msgs[0]; root_id=root_msg["id"]
                assert root_msg["text"].startswith("hello from slack @[") and "slack:user:U_GRACE]" in root_msg["text"],root_msg["text"]
                assert root_msg["author"]["kind"]=="external" and root_msg["author"]["platform"]=="slack" and root_msg["author"]["name"]=="Ada Lovelace",root_msg["author"]
                assert root_msg["origin"]["thread"]=="slack:C0ALERTS:1700000100.000100",root_msg["origin"]
                # Slack reply
                ev2={"type":"event_callback","event_id":"Ev2","team_id":"T_TEAM","event":{"type":"message","channel":"C0ALERTS","ts":"1700000100.000200","thread_ts":"1700000100.000100","user":"U_GRACE","text":"reply from slack"}}
                raw_ev2=json.dumps(ev2,separators=(",",":")); ts=str(int(time.time()))
                st,raw,_=webhook(port,base+"/webhooks/slack",raw_ev2,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,raw_ev2)})
                assert st==200,(st,raw)
                tv=ok(browser,base+"/messages/"+quote(root_id,safe=""))
                assert len(tv["replies"])==1 and tv["replies"][0]["author"]["name"]=="Grace Hopper",tv.get("replies")
                # Slack edit inbound
                ev3={"type":"event_callback","event_id":"Ev3","team_id":"T_TEAM","event":{"type":"message","subtype":"message_changed","channel":"C0ALERTS","ts":"1700000100.000300","event_ts":"1700000100.000301","message":{"ts":"1700000100.000200","thread_ts":"1700000100.000100","user":"U_GRACE","text":"edited in slack"}}}
                raw_ev3=json.dumps(ev3,separators=(",",":")); ts=str(int(time.time()))
                st,raw,_=webhook(port,base+"/webhooks/slack",raw_ev3,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,raw_ev3)})
                assert st==200,(st,raw)
                tv=ok(browser,base+"/messages/"+quote(root_id,safe="")); assert tv["replies"][0]["text"]=="edited in slack",tv["replies"]
                # Slack reaction inbound
                ev4={"type":"event_callback","event_id":"Ev4","team_id":"T_TEAM","event":{"type":"reaction_added","user":"U_ADA","reaction":"thumbsup","item":{"channel":"C0ALERTS","ts":"1700000100.000100"}}}
                raw_ev4=json.dumps(ev4,separators=(",",":")); ts=str(int(time.time()))
                st,raw,_=webhook(port,base+"/webhooks/slack",raw_ev4,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,raw_ev4)})
                assert st==200,(st,raw)
                root_now=ok(browser,base+"/messages/"+quote(root_id,safe=""))["message"]
                assert root_now["reactions"].get("thumbs_up"),root_now["reactions"]
                # Outbound board reply -> Slack thread_ts
                reply=ok(browser,base+"/messages","POST",{"re":"1700000100.000100" if False else root_id,"text":"board reply"})
                # Outbound reply should go to root thread; Slack fixture messages contain our root ts
                sent=[c for c in fixture.slack_calls if c[0]=="chat.postMessage" and c[1].get("text")=="board reply"]
                assert sent and sent[-1][1].get("channel")=="C0ALERTS" and sent[-1][1].get("thread_ts")=="1700000100.000100",fixture.slack_calls[-10:]
                reply_id=reply["message"]["id"]
                # Edit/delete/reaction outbound best effort
                ok(browser,base+"/messages/"+quote(reply_id,safe="")+"/edit","POST",{"text":"board reply edited"})
                assert any(c[0]=="chat.update" and c[1].get("text")=="board reply edited" for c in fixture.slack_calls),fixture.slack_calls[-10:]
                ok(browser,base+"/messages/"+quote(reply_id,safe="")+"/reactions","POST",{"emoji":"thumbsup"})
                assert any(c[0]=="reactions.add" and c[1].get("name")=="thumbsup" for c in fixture.slack_calls),fixture.slack_calls[-10:]
                ok(browser,base+"/messages/"+quote(reply_id,safe="")+"/delete","POST",{"revision":2})
                assert any(c[0]=="chat.delete" for c in fixture.slack_calls),fixture.slack_calls[-10:]
                # Outbound board root in channel with configured mapping starts Slack thread
                mid=ok(browser,base+"/messages","POST",{"channel":"integration","text":"from integration"})["message"]["id"]
                assert any(c[0]=="chat.postMessage" and c[1].get("channel")=="C0CONFIG" and c[1].get("text")=="from integration" for c in fixture.slack_calls),fixture.slack_calls[-10:]
                # Retry then success
                fixture.fail_next["C0ALERTS"]=2
                ok(browser,base+"/messages","POST",{"channel":"alerts","text":"retry me"})
                posts=[c for c in fixture.slack_calls if c[0]=="chat.postMessage" and c[1].get("channel")=="C0ALERTS" and c[1].get("text")=="retry me"]
                assert len(posts)==3,len(posts)
                # Source read Slack
                read=ok(browser,base+"/sources/slack/read?target=%23alerts&limit=10")
                assert read["channel"]=="C0ALERTS" and read["name"]=="alerts" and isinstance(read["messages"],list),read
                assert any(m["author"]=="Ada Lovelace" for m in read["messages"]),read["messages"]
                # Source join Slack
                joined=ok(browser,base+"/sources/slack/join","POST",{"target":"#join"})
                assert joined["channel"]=="C0JOIN" and joined["joined"] is True,joined
                # Source read permission: PAT read-only refused
                rt=ok(browser,"/api/tokens/issue","POST",{"workspaceId":browser.json_call("/api/session")["workspaces"][0]["id"],"name":"read only provider","access":"read","days":1})["token"]
                st,raw,_=bench.request(port,base+"/sources/slack/read?target=%23alerts&limit=10","GET",None,{"Authorization":"Bearer "+rt},30)
                assert st==403,(st,raw[:300])
                # GitHub PR opened inbound
                pr={"action":"opened","number":12,"repository":{"id":123,"full_name":"acme/www","name":"www","owner":{"login":"acme"}},
                    "pull_request":{"number":12,"title":"Add sync","html_url":"https://github.com/acme/www/pull/12","state":"open","draft":False,"merged":False,"head":{"sha":"abc123"},"labels":[{"name":"bug"}],"assignees":[],"user":{"id":9,"login":"octo","type":"User","avatar_url":None}},
                    "sender":{"id":9,"login":"octo","type":"User","avatar_url":None}}
                raw_pr=json.dumps(pr,separators=(",",":")).encode()
                st,raw,_=webhook(port,base+"/webhooks/github",raw_pr,{"X-GitHub-Event":"pull_request","X-GitHub-Delivery":"d1","X-Hub-Signature-256":gh_sign(raw_pr)})
                assert st==200,(st,raw)
                prmsgs=ok(browser,base+"/messages?channel=prs")["messages"]
                assert len(prmsgs)==1,prmsgs
                prroot=prmsgs[0]; prroot_id=prroot["id"]
                assert prroot["text"].startswith("PR #12: Add sync"),prroot["text"]
                assert prroot["labels"].get("pr")=="acme/www#12" and prroot["labels"].get("state")=="open" and prroot["labels"].get("tag.bug")=="bug",prroot["labels"]
                # GitHub issue comment inbound creates reply
                cm={"action":"created","repository":{"id":123,"full_name":"acme/www","name":"www","owner":{"login":"acme"}},
                    "issue":{"number":12,"title":"Add sync","html_url":"https://github.com/acme/www/pull/12","state":"open","user":{"id":9,"login":"octo","type":"User"},"labels":[{"name":"bug"}],"assignees":[],"pull_request":{}},
                    "comment":{"id":55,"body":"looks good","user":{"id":10,"login":"rev","type":"User","avatar_url":None}},
                    "sender":{"id":10,"login":"rev","type":"User"}}
                raw_cm=json.dumps(cm,separators=(",",":")).encode()
                st,raw,_=webhook(port,base+"/webhooks/github",raw_cm,{"X-GitHub-Event":"issue_comment","X-GitHub-Delivery":"d2","X-Hub-Signature-256":gh_sign(raw_cm)})
                assert st==200,(st,raw)
                tv=ok(browser,base+"/messages/"+quote(prroot_id,safe="")); assert any(r["text"]=="looks good" and r["author"]["name"]=="rev" for r in tv["replies"]),tv["replies"]
                # GitHub outbound reply opt-in comment
                ok(browser,base+"/messages","POST",{"re":prroot_id,"text":"board github reply"})
                ghc=[c for c in fixture.gh_calls if c[0]=="POST" and c[1]=="/repos/acme/www/issues/12/comments"]
                assert ghc and json.loads(json.dumps(ghc[-1][2])).get("body")=="board github reply",fixture.gh_calls[-5:]
                # Linear issue create inbound
                issue={"type":"Issue","action":"create","data":{"id":"issue-uuid-7","identifier":"ENG-7","title":"Fix login","description":"Details here","url":"https://linear.app/acme/issue/ENG-7","team":{"key":"ENG"},"state":{"name":"In Progress","type":"started"},"priority":1,"priorityLabel":"Urgent","project":{"name":"Checkout"},"labels":[{"name":"bug"}],"assignee":{"id":"u1","name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada","type":"user"}},"actor":{"id":"u1","name":"Ada","displayName":"Ada","url":"https://linear.app/acme/profiles/ada","type":"user"}}
                raw_issue=json.dumps(issue,separators=(",",":")).encode()
                st,raw,_=webhook(port,base+"/webhooks/linear",raw_issue,{"Linear-Signature":lin_sign(raw_issue)})
                assert st==200,(st,raw)
                lmsgs=ok(browser,base+"/messages?channel=eng")["messages"]
                assert len(lmsgs)==1,lmsgs
                lroot=lmsgs[0]; lroot_id=lroot["id"]
                assert lroot["text"].startswith("ENG-7: Fix login"),lroot["text"]
                for k,v in {"issue":"ENG-7","state":"started","priority":"urgent","project":"checkout","tag.bug":"bug","assignee.ada":"ada"}.items():
                    assert lroot["labels"].get(k)==v,(k,lroot["labels"])
                # Linear comment inbound
                comment={"type":"Comment","action":"create","data":{"id":"comment-uuid-8","body":"linear comment","issueId":"issue-uuid-7","issue":{"id":"issue-uuid-7","identifier":"ENG-7","title":"Fix login","url":"https://linear.app/acme/issue/ENG-7"},"user":{"id":"u2","name":"Grace","displayName":"Grace","url":"https://linear.app/acme/profiles/grace","type":"user"}}}
                raw_comment=json.dumps(comment,separators=(",",":")).encode()
                st,raw,_=webhook(port,base+"/webhooks/linear",raw_comment,{"Linear-Signature":lin_sign(raw_comment)})
                assert st==200,(st,raw)
                tv=ok(browser,base+"/messages/"+quote(lroot_id,safe="")); assert any(r["text"]=="linear comment" and r["author"]["name"]=="Grace" for r in tv["replies"]),tv["replies"]
                # Linear outbound root creates issue (first line title, full body description)
                lnew=ok(browser,base+"/messages","POST",{"channel":"eng","text":"Create this issue\nMore detail body"})
                lnew_id=lnew["message"]["id"]
                creates=[c for c in fixture.linear_calls if "issueCreate" in c[0]]
                assert creates,fixture.linear_calls
                iv=creates[-1][1]["input"]
                assert iv["title"]=="Create this issue" and iv["description"].endswith("More detail body") and iv["teamId"]=="team-eng-id",iv
                synced=ok(browser,base+"/messages/"+quote(lnew_id,safe="")+"/sync")["targets"]
                assert any(t["target"]=="linear:ENG" and t["thread"].startswith("linear:ENG:issue-uuid-") and t["message"]=="issue" for t in synced),synced
                # Linear outbound reply creates comment on opened issue
                issue_id=[t["thread"].split(":")[2] for t in synced if t["target"]=="linear:ENG"][0]
                ok(browser,base+"/messages","POST",{"re":lnew_id,"text":"linear reply"})
                ccs=[c for c in fixture.linear_calls if "commentCreate" in c[0]]
                assert ccs and ccs[-1][1]["input"]["issueId"]==issue_id and ccs[-1][1]["input"]["body"]=="linear reply",fixture.linear_calls[-5:]
                # Linear edit root updates issue description; delete leaves issue open
                ok(browser,base+"/messages/"+quote(lnew_id,safe="")+"/edit","POST",{"text":"Create this issue\nEdited body"})
                ups=[c for c in fixture.linear_calls if "issueUpdate" in c[0]]
                assert ups and ups[-1][1]["input"]["description"].endswith("Edited body"),ups[-1:]
                ok(browser,base+"/messages/"+quote(lnew_id,safe="")+"/delete","POST",{"revision":2})
                # linear source read team and issue
                lread=ok(browser,base+"/sources/linear/read?target=ENG")
                assert lread["channel"]=="ENG" and len(lread["messages"])==1 and lread["messages"][0]["id"]=="ENG-7",lread
                assert "Fix login" in lread["messages"][0]["text"] and "assigned to ada" in lread["messages"][0]["text"] and "bug" in lread["messages"][0]["text"],lread
                iread=ok(browser,base+"/sources/linear/read?target=ENG-7")
                assert iread["thread"]=="ENG-7" and len(iread["messages"])==2 and iread["messages"][1]["text"]=="first comment" and iread["messages"][1]["author"]=="grace",iread
                # raw events are recorded for routed webhooks
                inbox=ok(browser,base+"/inbox/slack")
                assert any(e["raw"].get("event_id")=="Ev1" for e in inbox["events"]),inbox
                # slash stop by non-member is refused; by member pauses it
                ts=str(int(time.time()))
                form=f"command=%2Fvercel&text=board+sync+stop+{sid}&channel_id=C0ALERTS&user_id=U_OUTSIDE"
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200 and ok(browser,base+"/syncs")["syncs"][0]["state"]=="active",(st,raw)
                form=f"command=%2Fvercel&text=board+sync+stop+{sid}&channel_id=C0ALERTS&user_id=U_MEMBER"
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200 and ok(browser,base+"/syncs")["syncs"][0]["state"]=="paused",(st,raw,ok(browser,base+"/syncs"))
                # asking again replaces the paused mirror with a new pending one; slash confirm activates it
                again=ok(browser,base+"/syncs","POST",{"channel":"alerts","source":"slack","slack":{"app":"slack/vercel","channel":"#alerts"}})["sync"]
                sid2=again["id"]; assert sid2!=sid and again["state"]=="pending" and len(ok(browser,base+"/syncs")["syncs"])==1,again
                ts=str(int(time.time()))
                form=f"command=%2Fvercel&text=board+sync+accept+{sid2}+confirm&channel_id=C0ALERTS&user_id=U_MEMBER"
                st,raw,_=webhook(port,base+"/webhooks/slack",form,{"X-Slack-Request-Timestamp":ts,"X-Slack-Signature":"v0="+slack_sign(SLACK_SECRET,ts,form)},"application/x-www-form-urlencoded")
                assert st==200 and ok(browser,base+"/syncs")["syncs"][0]["state"]=="active",(st,raw,ok(browser,base+"/syncs"))
                # remove managed sync leaves imported content
                st,raw,_=browser.call(base+"/syncs/"+sid2+"/remove","POST",{})
                assert st==200,(st,raw)
                assert ok(browser,base+"/syncs")["syncs"]==[]
                # outbound failure 5 attempts -> sync_failed, root stays on board
                fail_map_cfg=None
                # use configured C0CONFIG? make fail on integration (C0CONFIG)
                fixture.always_fail["C0CONFIG"]="not_in_channel"
                failed_mid=ok(browser,base+"/messages","POST",{"channel":"integration","text":"will fail"})["message"]["id"]
                calls=[c for c in fixture.slack_calls if c[0]=="chat.postMessage" and c[1].get("channel")=="C0CONFIG" and c[1].get("text")=="will fail"]
                assert len(calls)==5,len(calls)
                fmsg=ok(browser,base+"/messages/"+quote(failed_mid,safe=""))["message"]
                assert fmsg["undelivered"].get("slack:C0CONFIG")=="sync_failed",fmsg["undelivered"]
                print(json.dumps({"database":"PG18 TLS/SCRAM" if a.postgres else "SQLite","slackCalls":len(fixture.slack_calls),"githubCalls":len(fixture.gh_calls),"linearCalls":len(fixture.linear_calls)}),flush=True)
            assert proc.returncode==0,proc.returncode
    finally:
        fixture.close()

if __name__=="__main__":
    main()
