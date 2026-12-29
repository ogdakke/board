"""Native signed A2/A4/A5 replay integration. Reconstructed after reset.

Direct SQL observer injects only explicitly marked malformed stored rows,
fixture ACL setup, and clock-floor advancement. All normal event producers,
permissions, data replay, cursor protection and epoch checks are native.
"""
import base64,importlib.util,json,os,secrets,sys,unittest
from pathlib import Path
from urllib.parse import urlencode
root=Path(__file__).resolve().parents[2]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m4=module("m4_signed_events",root/"tests/m4/test_native.py")
a5=m4.a5
SCOPES=["board:read","message:write","task:read","task:work","events:read","inbox:read"]
NAMES=("test_filtered_checkpoint_and_bindings","test_byte_floor_expiry_malformed","test_fresh_epoch_and_inbox_tombstone","test_task_event_projection_and_scope")

def filt(kinds=None,channel_id=None,subject_type=None,subject_id=None):
    return dict(kinds=kinds,channel_id=channel_id,subject_type=subject_type,subject_id=subject_id)
class NativeEvents(m4.NativeTools):
    def setup_e2(self,restricted=False):
        h,ws=self.bootstrap()
        ch=self.assert_ok(self.admin("create_channel",h,ws,path="general"))["channel_id"]
        other=self.assert_ok(self.admin("create_channel",h,ws,path="hidden"))["channel_id"]
        if restricted:
            self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch))
            self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,h["actor"]))
        self.sql("INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)")
        g=self.assert_ok(self.admin("grant",h,ws,agent="agent-a",owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        self.assert_ok(self.call("mcp_register",client="registered",agent="agent-a",redirect=a5.REDIRECT,scopes=SCOPES))
        token=self.issue_scope(h,ws,g,SCOPES)
        return h,ws,g,ch,other,token
    def reqe(self,ws,token=None,h=None,action="e2_replay",f=None,**kw):
        cfg=dict(workspace=ws,cursor_key=m4.CURSOR,event_filter=f or filt());cfg.update(kw)
        if token is not None:cfg["access"]="Bearer "+token
        if h is not None:cfg.update(session=h["token"],csrf=h["csrf"],origin=a5.ORIGIN)
        return self.call(action,**cfg)
    def page(self,ws,token=None,h=None,**kw):
        p=self.assert_ok(self.reqe(ws,token,h,**kw))["oauth"]
        self.assertEqual(set(p),{"events","cursor"})
        self.assertIsInstance(p["cursor"],str);self.assertTrue(p["cursor"])
        for e in p["events"]:
            self.assertEqual(set(e),{"schemaVersion","id","kind","workspaceId","channelId","actorId","occurredAt","subject","data"})
            self.assertEqual(e["workspaceId"],ws)
            self.assertEqual(set(e["subject"]),{"type","id"})
            self.assertNotIn("seq",e);self.assertNotIn("policy_ref",e)
        return p
    def post(self,h,ws,path,text):
        return self.assert_ok(self.admin("fixture_browser_post",h,ws,path=path,text=text))["message_id"]
    def err(self,code,ws,t,**kw):
        self.assertEqual(self.reqe(ws,t,**kw)["error"],code)
    def test_filtered_checkpoint_and_bindings(self):
        h,ws,g,ch,other,t=self.setup_e2()
        t2=self.issue_scope(h,ws,g,["board:read","events:read"])
        cat=self.assert_ok(self.reqe(ws,t,action="e2_catalog"))["oauth"]
        self.assertEqual(len(cat),19);self.assertNotIn("message.label.changed",[d["kind"] for d in cat])
        cp=self.page(ws,t)
        self.assertEqual(cp["events"],[])
        hidden=self.post(h,ws,"hidden","must never be delivered")
        one=self.post(h,ws,"general","visible body one")
        two=self.post(h,ws,"general","visible body two")
        first=self.page(ws,t,event_cursor=cp["cursor"],scan_limit=1,event_limit=1)
        self.assertEqual(first["events"],[])
        second=self.page(ws,t,event_cursor=first["cursor"],scan_limit=1,event_limit=1)
        self.assertEqual([x["subject"]["id"] for x in second["events"]],[one])
        third=self.page(ws,t,event_cursor=second["cursor"],scan_limit=1,event_limit=1)
        self.assertEqual([x["subject"]["id"] for x in third["events"]],[two])
        self.assertEqual(self.page(ws,t,event_cursor=second["cursor"],event_limit=1)["events"],third["events"])
        self.assertEqual(self.page(ws,t,event_cursor=third["cursor"])["events"],[])
        self.assertNotIn(hidden,json.dumps([first,second,third]));self.assertNotIn("visible body",json.dumps([first,second,third]))
        self.assertEqual(len({len(x["cursor"]) for x in (cp,first,second,third)}),1)
        new_key=base64.urlsafe_b64encode(bytes([19])*32).decode().rstrip("=")
        rotated=self.page(ws,t,event_cursor=third["cursor"],cursor_key=new_key,previous_key=m4.CURSOR)
        self.assertEqual(rotated["events"],[])
        self.err("CURSOR_INVALID",ws,t,event_cursor=rotated["cursor"])
        bad=cp["cursor"];bad=("A" if bad[0]!="A" else "B")+bad[1:]
        self.err("CURSOR_INVALID",ws,t,event_cursor=bad)
        self.err("CURSOR_INVALID",ws,t,event_cursor=cp["cursor"],namespace_id="foreign")
        self.err("CURSOR_INVALID",ws,t2,event_cursor=cp["cursor"])
        self.err("CURSOR_INVALID",ws,t,event_cursor=cp["cursor"],f=filt(["message.created"]))
        self.err("INVALID_FILTER",ws,t2,f=filt(["task.created"]))
        self.err("INVALID_FILTER",ws,t,f=filt([]))
        self.err("INVALID_FILTER",ws,t,f=filt(subject_id=one))
        norm=self.page(ws,t,f=filt(["message.updated","message.created","message.created"]))
        self.assertEqual(self.page(ws,t,f=filt(["message.created","message.updated"]),event_cursor=norm["cursor"])["events"],[])
        # Cross a decimal position-width boundary using real B2 writes.
        for i in range(8):self.post(h,ws,"general",f"boundary {i}")
        later=self.page(ws,t,event_cursor=third["cursor"])
        self.assertEqual(len(later["events"]),8)
        self.assertEqual(len(later["cursor"]),len(cp["cursor"]))
    def test_byte_floor_expiry_malformed(self):
        h,ws,g,ch,other,t=self.setup_e2()
        cp=self.page(ws,t)
        one=self.post(h,ws,"general","one")
        two=self.post(h,ws,"general","two")
        p1=self.page(ws,t,event_cursor=cp["cursor"],byte_limit=700,per_event_limit=700)
        self.assertEqual([x["subject"]["id"] for x in p1["events"]],[one])
        p2=self.page(ws,t,event_cursor=p1["cursor"],byte_limit=700,per_event_limit=700)
        self.assertEqual([x["subject"]["id"] for x in p2["events"]],[two])
        self.assert_ok(self.call("fixture_prune",workspace=ws,through=2))
        self.err("CURSOR_EXPIRED",ws,t,event_cursor=p1["cursor"])
        self.assertEqual(self.page(ws,t,event_cursor=p2["cursor"])["events"],[])
        short=self.page(ws,t,cursor_ttl=1000)
        self.sql("UPDATE stream_heads SET last_wall_ms=last_wall_ms+3000 WHERE workspace_id=?",(ws,))
        self.err("CURSOR_EXPIRED",ws,t,event_cursor=short["cursor"])
        cp=self.page(ws,t,f=filt(["task.completed"]))
        seq,now=self.sql("SELECT last_seq,last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0]
        self.sql("INSERT INTO events(workspace_id,seq,event_id,kind,channel_id,actor_id,occurred_ms,subject_type,subject_id,data_json,policy_ref) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(ws,seq+1,secrets.token_urlsafe(32),"message.created",ch,h["actor"],now,"message",one,'{"rootId":"'+one+'","parentId":null,"version":1,"version":1}',ch))
        self.sql("UPDATE stream_heads SET last_seq=? WHERE workspace_id=?",(seq+1,ws))
        self.err("INTEGRITY",ws,t,event_cursor=cp["cursor"],f=filt(["task.completed"]))
    def test_fresh_epoch_and_inbox_tombstone(self):
        h,ws,g,ch,other,t=self.setup_e2(restricted=True)
        inv=self.invite(h,ws,email="member@example.invalid")
        member=self.assert_ok(self.finish(self.begin("invite",inv["token"],ws),"member"))
        self.post(h,ws,"hidden","hello @["+member["actor"]+"]")
        kind=filt(["inbox.changed"])
        self.assertEqual(self.page(ws,h=h,event_start="retained",f=kind)["events"],[])
        delivered=self.page(ws,h=member,event_start="retained",f=kind)["events"]
        self.assertEqual(len(delivered),1)
        self.assertEqual(set(delivered[0]["data"]),{"version"})
        self.assertEqual(self.page(ws,t,event_start="retained",f=kind)["events"],[])
        obj=self.post(h,ws,"general","private deleted text")
        self.assert_ok(self.admin("fixture_browser_delete",h,ws,message_id=obj))
        ev=self.page(ws,t,event_start="retained",f=filt(["message.deleted"]))["events"]
        self.assertEqual([x["subject"]["id"] for x in ev],[obj])
        self.assertNotIn("private deleted text",json.dumps(ev))
        cp=self.page(ws,t)
        self.post(h,ws,"general","will be revoked")
        result=self.reqe(ws,t,h,action="e2_prepare_remove",event_cursor=cp["cursor"],channel=ch,access_remove=h["actor"])
        self.assertEqual(result["error"],"CURSOR_SCOPE_CHANGED")
        self.err("CURSOR_SCOPE_CHANGED",ws,t,event_cursor=cp["cursor"])
        self.assertEqual(self.page(ws,t,event_start="retained")["events"],[])
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        self.err("PERMISSION_DENIED",ws,t)
        self.err("PERMISSION_DENIED",ws,t,f=filt(["unregistered.private"]))
    def test_task_event_projection_and_scope(self):
        h,ws,g,ch,other,t=self.setup_e2()
        f=filt(subject_type="task")
        cp=self.page(ws,t,f=f)
        hidden=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
        first=self.ok(t,"task_claim",{"id":task,"lease":30})
        proof={"id":task,"epoch":first["epoch"],"token":first["token"]}
        self.ok(t,"task_renew",dict(proof,lease=3600))
        self.ok(t,"task_release",proof)
        second=self.ok(t,"task_claim",{"id":task})
        self.ok(t,"task_complete",dict(id=task,epoch=second["epoch"],token=second["token"],result="private task result"))
        proofs=[first["token"],second["token"]]
        for op,detail in (("task_fail","private failure detail"),("task_block","private block detail")):
            item=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
            claim=self.ok(t,"task_claim",{"id":item})
            proofs.append(claim["token"])
            self.ok(t,op,dict(id=item,epoch=claim["epoch"],token=claim["token"],reason=detail))
        p=self.page(ws,t,f=f,event_cursor=cp["cursor"])
        expected=self.sql("SELECT event_id,kind,actor_id,subject_id,data_json FROM events WHERE subject_type='task' AND channel_id=? ORDER BY seq",(ch,))
        self.assertEqual([(e["id"],e["kind"],e["actorId"],e["subject"]["id"],e["data"]) for e in p["events"]],[(i,k,a,sub,json.loads(d)) for i,k,a,sub,d in expected])
        self.assertGreaterEqual({e["kind"] for e in p["events"]},{"task.created","task.claimed","task.renewed","task.released","task.completed","task.failed","task.blocked"})
        for e in p["events"]:self.assertEqual(set(e["data"]),{"state","version"})
        encoded=json.dumps(p)
        for secret in proofs+[hidden,"private task result","private failure detail","private block detail"]:self.assertNotIn(secret,encoded)
        self.assertEqual(self.page(ws,t,f=f,event_cursor=p["cursor"])["events"],[])
if __name__=="__main__":
    tests=unittest.TestSuite(NativeEvents(n) for n in NAMES)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
