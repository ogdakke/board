#!/usr/bin/env python3
"""Actual native MCP HTTP profile identity: header/as precedence, attribution,
isolation, invalid selectors, and claim fences. Disposable SQLite fixture only."""
import base64,importlib.util,json,os,sys,unittest
from pathlib import Path
from jsonschema import Draft202012Validator,FormatChecker

argv=sys.argv.copy()
root=Path(__file__).resolve().parents[2]
os.environ.setdefault("A5_HELPER",str(root/"src/auth/mcp/helper.py"))
_spec=importlib.util.spec_from_file_location("m2_native_fixture",root/"tests/m2/native/test_native.py")
m2=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(m2)
m4=m2.m4;a5=m2.a5

class ProfileMcp(m2.NativeMcp):
    def setup_live(self):
        self.files_root=Path(self.temp.name)/"objects"
        return super().setup_live()
    def call_extra(self,token,name,args=None,extra=None):
        status,headers,wire=self.request(token,"tools/call",{"name":"board_"+name,"arguments":args or {}},extra=extra)
        self.assertEqual(status,200,(status,wire if isinstance(wire,str) else json.dumps(wire)[:300]))
        self.assertIn("result",wire,wire)
        return wire["result"]
    def ok_extra(self,token,name,args=None,extra=None):
        r=self.call_extra(token,name,args,extra)
        self.assertFalse(r["isError"],r["content"])
        self.assertEqual(r["resultType"],"complete")
        return r["structuredContent"]
    def denied_extra(self,token,name,args,code,extra=None):
        r=self.call_extra(token,name,args,extra)
        self.assertTrue(r["isError"],r)
        self.assertEqual(r["content"][0]["text"],code)
        self.assertNotIn("structuredContent",r)
    def profile_rows(self,ws,actor):
        return self.sql("SELECT actor_id,principal_id FROM workspace_profiles WHERE workspace_id=? AND actor_id=?",(ws,actor))
    def actor(self,actor):
        rows=self.sql("SELECT handle,display_name,avatar,kind,active FROM actors WHERE actor_id=?",(actor,))
        return rows[0] if rows else None

    def test_header_and_selector_precedence(self):
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        root_actor=self.agent
        handle=self.sql("SELECT handle FROM actors WHERE actor_id=?",(root_actor,))[0][0]
        alpha=root_actor+"+alpha"; beta=root_actor+"+beta"; gamma=root_actor+"+gamma"

        # Header-only read names the profile but does not materialize rows.
        ident=self.ok_extra(full,"identity_get",{},{"x-board-profile":"Alpha"})
        self.assertEqual(ident,{"actor":alpha,"principal":root_actor,"profile":"alpha","handle":handle+"/alpha","name":"Alpha","avatar":None})
        self.assertEqual(self.profile_rows(ws,alpha),[])
        self.assertIsNone(self.actor(alpha))

        # First write introduces the profile and its full attribution.
        posted=self.ok_extra(full,"post",{"channel":"general","text":"alpha root","idempotencyKey":"alpha-root"},{"x-board-profile":"Alpha"})
        self.assertFalse(posted["replayed"])
        row=self.sql("SELECT actor_id,credential_id,grant_id,on_behalf_of_user_id FROM messages WHERE message_id=?",(posted["message_id"],))[0]
        self.assertEqual(row, (alpha, row[1], g, h["user"]))
        self.assertEqual(self.profile_rows(ws,alpha),[(alpha,root_actor)])
        self.assertEqual(self.actor(alpha), (handle+"/alpha","Alpha",None,"agent",True))
        thread=self.ok_extra(full,"thread_get",{"id":posted["message_id"]},{"x-board-profile":"Alpha"})
        self.assertEqual(thread["root"]["actor_id"],alpha)
        self.assertEqual(thread["root"]["on_behalf_of"],h["user"])

        # Case-insensitive name is the same canonical actor; no duplicate.
        again=self.ok_extra(full,"post",{"channel":"general","text":"alpha again","idempotencyKey":"alpha-again"},{"x-board-profile":"ALPHA"})
        self.assertEqual(self.sql("SELECT actor_id FROM messages WHERE message_id=?",(again["message_id"],))[0][0],alpha)
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id LIKE ?",(root_actor+"+%",)),[(1,)])
        self.assertIsNotNone(self.actor(alpha))

        # Per-call as wins over header; a read as does not materialize.
        over=self.ok_extra(full,"identity_get",{"as":"Beta"},{"x-board-profile":"Alpha"})
        self.assertEqual(over["actor"],beta); self.assertEqual(over["profile"],"beta")
        self.assertEqual(over["name"],"Beta")
        bpost=self.ok_extra(full,"post",{"channel":"general","text":"beta from header alpha","idempotencyKey":"beta-post","as":"Beta"},{"x-board-profile":"Alpha"})
        self.assertEqual(self.sql("SELECT actor_id FROM messages WHERE message_id=?",(bpost["message_id"],))[0][0],beta)
        self.assertEqual(self.profile_rows(ws,beta),[(beta,root_actor)])
        read_gamma=self.ok_extra(full,"identity_get",{"as":"Gamma"})
        self.assertEqual(read_gamma["actor"],gamma); self.assertEqual(read_gamma["profile"],"gamma")
        self.assertEqual(self.profile_rows(ws,gamma),[])

        # RFC 8941 avatar header is accepted and avatar inherits down profile paths.
        av="https://example.com/alpha.png"
        with_av=self.ok_extra(full,"identity_get",{},{"x-board-profile":f'Alpha;avatar="{av}"'})
        self.assertEqual(with_av["avatar"],av)
        ap=self.ok_extra(full,"post",{"channel":"general","text":"alpha with avatar","idempotencyKey":"alpha-av"},{"x-board-profile":f'Alpha;avatar="{av}"'})
        self.assertEqual(self.sql("SELECT actor_id FROM messages WHERE message_id=?",(ap["message_id"],))[0][0],alpha)
        self.assertEqual(self.actor(alpha), (handle+"/alpha","Alpha",av,"agent",True))
        child=root_actor+"+alpha/session-1"
        cp=self.ok_extra(full,"post",{"channel":"general","text":"child profile","idempotencyKey":"alpha-child"},{"x-board-profile":"Alpha/session-1"})
        self.assertEqual(self.sql("SELECT actor_id FROM messages WHERE message_id=?",(cp["message_id"],))[0][0],child)
        self.assertEqual(self.actor(child), (handle+"/alpha/session-1","Alpha",av,"agent",True))
        self.assertEqual(self.profile_rows(ws,child),[(child,root_actor)])
        ci=self.ok_extra(full,"identity_get",{},{"x-board-profile":"Alpha/session-1"})
        self.assertEqual(ci,{"actor":child,"principal":root_actor,"profile":"alpha/session-1","handle":handle+"/alpha/session-1","name":"Alpha","avatar":av})

        # asUser is the root user only with no connection header; header refuses it.
        user=self.ok_extra(full,"identity_get",{"asUser":True})
        self.assertEqual(user,{"actor":root_actor,"principal":root_actor,"profile":None,"handle":handle,"name":"Fixture client","avatar":None})
        before=self.sql("SELECT count(*) FROM messages")[0][0]
        self.denied_extra(full,"post",{"channel":"general","text":"must fail","idempotencyKey":"asuser-fail","asUser":True},"invalid_request",{"x-board-profile":"Alpha"})
        self.assertEqual(self.sql("SELECT count(*) FROM messages")[0][0],before)

        # Invalid selectors and malformed headers never write or impersonate.
        for bad in ["bad name","Bad_Name","root+alpha",alpha,"alpha/","-bad","1bad","a_b"]:
            self.denied_extra(full,"identity_get",{"as":bad},"invalid_profile")
        status,_,wire=self.request(full,"tools/call",{"name":"board_identity_get","arguments":{"as":""}})
        self.assertIn(status,(200,400));self.assertEqual(wire["error"]["code"],-32602)
        status,_,wire=self.request(full,"tools/call",{"name":"board_identity_get","arguments":{"as":"a"*129}})
        self.assertIn(status,(200,400));self.assertEqual(wire["error"]["code"],-32602)
        self.denied_extra(full,"post",{"channel":"general","text":"spoof","idempotencyKey":"spoof","as":root_actor+"+alpha"},"invalid_profile")
        self.assertEqual(self.sql("SELECT count(*) FROM messages")[0][0],before)
        # A profile-looking name is always a profile of this root, never the
        # human principal or another root. The fixture human IDs are random,
        # so use a deterministic grammar-valid selector here.
        imp=self.ok_extra(full,"identity_get",{"as":"owner-user"})
        self.assertEqual(imp["actor"],root_actor+"+owner-user")
        self.assertEqual(imp["principal"],root_actor)
        self.assertEqual(self.profile_rows(ws,imp["actor"]),[])
        self.denied_extra(full,"identity_get",{"as":h["user"]+"+x"},"invalid_profile")
        for header in ["bad name","Alpha;avatar=\"http://evil.example/a.png\"","Alpha;avatar=yes","Alpha extra","Alpha/","1bad"]:
            status,_,_=self.request(full,"tools/list",extra={"x-board-profile":header})
            self.assertEqual(status,400,(header,status))
        # asUser plus as is refused, and header plus asUser is refused.
        self.denied_extra(full,"identity_get",{"as":"Beta","asUser":True},"invalid_request")
        self.denied_extra(full,"identity_get",{"asUser":True},"invalid_request",{"x-board-profile":"Alpha"})

    def tool_catalog(self,token):
        status,_,wire=self.request(token,"tools/list",{})
        self.assertEqual(status,200,wire if isinstance(wire,str) else wire)
        self.assertIn("result",wire)
        catalog={}
        for tool in wire["result"]["tools"]:
            schema=tool["inputSchema"]
            Draft202012Validator.check_schema(schema)
            catalog[tool["name"]]=schema
        return catalog

    def strict_tool(self,token,catalog,name,args,extra=None,error=None):
        schema=catalog[name]
        # Build the call from the advertised schema, as a standard MCP client does.
        Draft202012Validator(schema,format_checker=FormatChecker()).validate(args)
        self.assertEqual(set(args)-set(schema["properties"]),set(),name)
        status,_,wire=self.request(token,"tools/call",{"name":name,"arguments":args},extra=extra)
        self.assertEqual(status,200,(name,status,wire if isinstance(wire,str) else json.dumps(wire)[:300]))
        self.assertIn("result",wire,wire)
        result=wire["result"]
        if error is not None:
            self.assertTrue(result["isError"],result)
            self.assertEqual(result["content"][0]["text"],error)
            self.assertNotIn("structuredContent",result)
            return None
        self.assertFalse(result["isError"],result["content"])
        self.assertEqual(result["resultType"],"complete")
        return result["structuredContent"]

    def test_schema_advertises_selectors_and_task_options_on_every_tool(self):
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        catalog=self.tool_catalog(full)
        for name,schema in catalog.items():
            props=schema["properties"]
            self.assertIn("as",props,name)
            self.assertIn("asUser",props,name)
            self.assertEqual((props["as"]["type"],props["as"]["maxLength"]),("string",128),name)
            self.assertTrue(props["as"].get("description"),name)
            self.assertEqual(props["asUser"]["type"],"boolean",name)
            self.assertTrue(props["asUser"].get("description"),name)
            self.assertFalse(schema["additionalProperties"],name)
        task=catalog["board_task_create"]["properties"]
        self.assertIn("claim",task)
        self.assertIn("lease",task)
        self.assertIn("token",task)

    def test_per_call_as_operations_schema_narrowing_and_claim_fence(self):
        h,ws,g0,ch,hidden=self.setup_live()
        scopes=[*m4.SCOPES,"attachment:write"]
        chosen=self.assert_ok(self.call("fixture_dcr",cursor_key=m4.CURSOR,redirect=a5.REDIRECT,scopes=scopes))
        self.client,self.agent=chosen["token"],chosen["actor"]
        g=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=scopes,channels=[ch]))["grant_id"]
        token=self.issue_scope(h,ws,g,scopes)
        catalog=self.tool_catalog(token)
        self.assertIn("board_attachment_upload",catalog)
        root=self.agent;writer=root+"+writer";sibling=root+"+other"
        def message_row(mid):
            return self.sql("SELECT actor_id,credential_id,grant_id,on_behalf_of_user_id FROM messages WHERE message_id=?",(mid,))[0]
        root_post=self.strict_tool(token,catalog,"board_post",{"channel":"general","text":"root author","idempotencyKey":"as-root-post"})["message_id"]
        writer_post=self.strict_tool(token,catalog,"board_post",{"channel":"general","text":"writer author","idempotencyKey":"as-writer-post","as":"writer"})["message_id"]
        rr=message_row(root_post);rw=message_row(writer_post)
        self.assertEqual(rr[0],root);self.assertEqual(rw[0],writer)
        self.assertEqual(rr[1:],rw[1:])
        ident=self.strict_tool(token,catalog,"board_identity_get",{"as":"writer"})
        self.assertEqual((ident["actor"],ident["principal"],ident["profile"]),(writer,root,"writer"))
        self.assertEqual(self.strict_tool(token,catalog,"board_identity_get",{})["actor"],root)
        # Per-call as beats the connection profile header; asUser rejects a header.
        head=self.strict_tool(token,catalog,"board_post",{"channel":"general","text":"writer over header","idempotencyKey":"as-over-header","as":"writer"},extra={"x-board-profile":"Gamma"})["message_id"]
        self.assertEqual(message_row(head)[0],writer)
        self.strict_tool(token,catalog,"board_post",{"channel":"general","text":"root as user","idempotencyKey":"as-user-post","asUser":True})
        self.strict_tool(token,catalog,"board_identity_get",{"asUser":True},extra={"x-board-profile":"Alpha"},error="invalid_request")
        # Reply
        root_reply=self.strict_tool(token,catalog,"board_reply",{"parent":root_post,"text":"root reply","idempotencyKey":"as-root-reply"})["message_id"]
        writer_reply=self.strict_tool(token,catalog,"board_reply",{"parent":root_post,"text":"writer reply","idempotencyKey":"as-writer-reply","as":"writer"})["message_id"]
        self.assertEqual(message_row(root_reply)[0],root)
        self.assertEqual(message_row(writer_reply)[0],writer)
        self.assertEqual(message_row(root_reply)[1:],message_row(writer_reply)[1:])
        # React
        self.strict_tool(token,catalog,"board_react",{"id":root_post,"emoji":"eyes","as":"writer"})
        self.strict_tool(token,catalog,"board_react",{"id":root_post,"emoji":"check"})
        self.assertEqual({r[0] for r in self.sql("SELECT actor_id FROM reactions WHERE workspace_id=? AND message_id=?",(ws,root_post))},{writer,root})
        # Label
        self.strict_tool(token,catalog,"board_label",{"id":root_post,"set":{"as_writer":"1"},"as":"writer"})
        self.strict_tool(token,catalog,"board_label",{"id":root_post,"set":{"as_root":"1"}})
        self.assertEqual([r[0] for r in self.sql("SELECT actor_id FROM events WHERE workspace_id=? AND kind='message.label.changed' AND subject_id=? ORDER BY seq",(ws,root_post))],[writer,root])
        # Follow and inbox
        self.assertTrue(self.strict_tool(token,catalog,"board_follow",{"channel":"general","as":"writer"})["changed"])
        self.assertTrue(self.strict_tool(token,catalog,"board_follow",{"channel":"general"})["changed"])
        self.assertEqual({r[0] for r in self.sql("SELECT actor_id FROM follows WHERE workspace_id=? AND target_type='channel'",(ws,))},{writer,root})
        self.strict_tool(token,catalog,"board_inbox_add",{"id":root_post,"as":"writer"})
        self.strict_tool(token,catalog,"board_inbox_add",{"id":root_post})
        self.assertEqual({r[0] for r in self.sql("SELECT actor_id FROM inbox WHERE workspace_id=? AND root_id=?",(ws,root_post))},{writer,root})
        self.assertIn(root_post,{i["root"] for i in self.strict_tool(token,catalog,"board_inbox_list",{"as":"writer","limit":50})["items"]})
        # Task create/claim/complete, with claim fence on acting profile.
        made_w=self.strict_tool(token,catalog,"board_task_create",{"channel":"general","text":"writer task","idempotencyKey":"as-writer-task","as":"writer"})["task"]
        self.assertEqual(made_w["by"],writer)
        self.assertEqual(self.sql("SELECT by_actor_id FROM tasks WHERE workspace_id=? AND root_message_id=?",(ws,made_w["id"])),[(writer,)])
        claim_w=self.strict_tool(token,catalog,"board_task_claim",{"id":made_w["id"],"lease":120,"as":"writer"})
        self.assertEqual(claim_w["task"]["claim"]["actor"],writer)
        wrong={"id":made_w["id"],"epoch":claim_w["epoch"],"token":claim_w["token"],"result":"nope"}
        self.strict_tool(token,catalog,"board_task_complete",dict(wrong,**{"as":"other"}),error="claim_lost")
        self.strict_tool(token,catalog,"board_task_complete",wrong,error="claim_lost")
        done_w=self.strict_tool(token,catalog,"board_task_complete",dict(wrong,result="done",**{"as":"writer"}))
        self.assertEqual(done_w["task"]["state"],"completed")
        made_root=self.strict_tool(token,catalog,"board_task_create",{"channel":"general","text":"root task","idempotencyKey":"as-root-task"})["task"]
        self.assertEqual(made_root["by"],root)
        claim_root=self.strict_tool(token,catalog,"board_task_claim",{"id":made_root["id"],"lease":120})
        self.assertEqual(claim_root["task"]["claim"]["actor"],root)
        done_root=self.strict_tool(token,catalog,"board_task_complete",{"id":made_root["id"],"epoch":claim_root["epoch"],"token":claim_root["token"],"result":"done"})
        self.assertEqual(done_root["task"]["state"],"completed")
        # Attachment
        data=base64.b64encode(b"profile attachment").decode()
        att_w=self.strict_tool(token,catalog,"board_attachment_upload",{"channel":"general","name":"writer.txt","mediaType":"text/plain","data":data,"as":"writer"})["attachment"]
        att_root=self.strict_tool(token,catalog,"board_attachment_upload",{"channel":"general","name":"root.txt","mediaType":"text/plain","data":data})["attachment"]
        owners=dict(self.sql("SELECT attachment_id,owner_actor_id FROM attachments WHERE workspace_id=? AND attachment_id IN (?,?)",(ws,att_w["id"],att_root["id"])))
        self.assertEqual(owners,{att_w["id"]:writer,att_root["id"]:root})
        got=self.strict_tool(token,catalog,"board_attachment_get",{"id":att_w["id"],"as":"writer"})
        self.assertEqual(got["attachment"]["id"],att_w["id"])
        self.assertEqual(base64.b64decode(got["data"]),b"profile attachment")
        # Invalid per-call selectors: another user id and an actor id are refused.
        before=self.sql("SELECT count(*) FROM messages WHERE workspace_id=?",(ws,))[0][0]
        for bad in (h["user"]+"+x",writer):
            self.strict_tool(token,catalog,"board_post",{"channel":"general","text":"bad","idempotencyKey":"bad-"+bad,"as":bad},error="invalid_profile")
        self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE workspace_id=?",(ws,))[0][0],before)
        # Narrowed grant stays narrowed even with a profile selector.
        hidden_before=self.sql("SELECT count(*) FROM messages WHERE workspace_id=? AND channel_id=?",(ws,hidden))[0][0]
        self.strict_tool(token,catalog,"board_post",{"channel":"hidden","text":"no","idempotencyKey":"narrow-post","as":"writer"},error="not_found")
        self.strict_tool(token,catalog,"board_attachment_upload",{"channel":"hidden","name":"no.txt","mediaType":"text/plain","data":data,"as":"writer"},error="not_found")
        self.strict_tool(token,catalog,"board_task_create",{"channel":"hidden","text":"no","idempotencyKey":"narrow-task","as":"writer"},error="not_found")
        self.strict_tool(token,catalog,"board_follow",{"channel":"hidden","as":"writer"},error="not_found")
        self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE workspace_id=? AND channel_id=?",(ws,hidden))[0][0],hidden_before)

    def test_profile_isolation_inbox_follows_tasks_audit(self):
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        root_actor=self.agent; alpha=root_actor+"+alpha"; beta=root_actor+"+beta"
        ha={"x-board-profile":"Alpha"}; hb={"x-board-profile":"Beta"}
        root_post=self.ok(full,"post",{"channel":"general","text":"root note","idempotencyKey":"root-note"})["message_id"]
        alpha_post=self.ok_extra(full,"post",{"channel":"general","text":"alpha note","idempotencyKey":"alpha-note"},ha)["message_id"]

        # Mentions and follow state are keyed by the acting profile actor.
        reply=self.ok_extra(full,"reply",{"parent":alpha_post,"text":f"beta asks @[{alpha}]","idempotencyKey":"beta-reply"},hb)["message_id"]
        self.assertEqual(self.sql("SELECT actor_id FROM messages WHERE message_id=?",(reply,))[0][0],beta)
        self.assertTrue(self.ok_extra(full,"follow",{"channel":"general"},ha)["changed"])
        self.assertTrue(self.ok_extra(full,"follow",{"channel":"general"},hb)["changed"])
        follows=self.sql("SELECT actor_id,target_type,target_id FROM follows WHERE workspace_id=? AND target_type='channel' ORDER BY actor_id",(ws,))
        self.assertEqual({r[0] for r in follows},{alpha,beta})
        fa=[f for f in self.ok_extra(full,"follows_list",{},ha)["follows"] if f["kind"]=="channel"]
        fb=[f for f in self.ok_extra(full,"follows_list",{},hb)["follows"] if f["kind"]=="channel"]
        self.assertEqual(len(fa),1); self.assertEqual(len(fb),1)
        self.assertEqual(fa[0]["channel"],"general"); self.assertEqual(fb[0]["channel"],"general")
        root_inbox=self.ok(full,"inbox_list",{})["items"]
        self.assertEqual([x for x in root_inbox if x.get("root")==alpha_post],[])
        ai=self.ok_extra(full,"inbox_list",{},ha)["items"]
        bi=self.ok_extra(full,"inbox_list",{},hb)["items"]
        self.assertTrue(any(x["root"]==alpha_post for x in ai),ai)
        self.assertFalse(any(x["root"]==alpha_post for x in bi),bi)

        # Task creation/claim fence is the acting profile, not the shared root.
        task=self.ok_extra(full,"task_create",{"channel":"general","text":"task by alpha","idempotencyKey":"task-alpha"},ha)["task"]
        self.assertEqual(task["by"],alpha)
        tid=task["id"]
        claimed=self.ok_extra(full,"task_claim",{"id":tid,"lease":120},ha)
        epoch=claimed["epoch"]; token=claimed["token"]
        self.assertEqual(claimed["task"]["claim"]["actor"],alpha)
        self.denied_extra(full,"task_renew",{"id":tid,"epoch":epoch,"token":token,"lease":120},"claim_lost",hb)
        self.denied_extra(full,"task_complete",{"id":tid,"epoch":epoch,"token":token},"claim_lost",hb)
        done=self.ok_extra(full,"task_complete",{"id":tid,"epoch":epoch,"token":token,"result":"ok"},ha)
        self.assertEqual(done["task"]["state"],"completed")
        self.assertEqual(self.sql("SELECT by_actor_id,claim_actor_id,state FROM tasks WHERE workspace_id=? AND root_message_id=?",(ws,tid)),[(alpha,None,"completed")])
        self.assertEqual(self.sql("SELECT actor_id FROM events WHERE kind='task.claimed' AND subject_id=?",(tid,)),[(alpha,)])

        # Message and task audit rows carry the distinct profile actors.
        self.assertEqual(self.sql("SELECT actor_id FROM events WHERE kind='message.created' AND subject_id=?",(alpha_post,)),[(alpha,)])
        self.assertEqual(self.sql("SELECT actor_id FROM events WHERE kind='message.created' AND subject_id=?",(reply,)),[(beta,)])
        by_alpha=self.ok_extra(full,"search",{"by":alpha},ha)["messages"]
        self.assertEqual({x["id"] for x in by_alpha},{alpha_post,tid})
        by_beta=self.ok_extra(full,"search",{"by":beta},hb)["messages"]
        self.assertEqual([x["id"] for x in by_beta],[reply])
        self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE actor_id=?",(root_actor,)),[(1,)])

    def test_avatar_upstream_and_denied_write_rollback(self):
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        root_actor=self.agent
        handle=self.sql("SELECT handle FROM actors WHERE actor_id=?",(root_actor,))[0][0]
        solo=root_actor+"+solo"; kid=root_actor+"+solo/kid"
        av="https://example.com/solo.png"
        self.ok_extra(full,"post",{"channel":"general","text":"solo av","idempotencyKey":"solo-av"},{"x-board-profile":f'Solo;avatar="{av}"'})
        self.assertEqual(self.actor(solo),(handle+"/solo","Solo",av,"agent",True))
        self.ok_extra(full,"post",{"channel":"general","text":"solo kid","idempotencyKey":"solo-kid"},{"x-board-profile":"Solo/kid"})
        self.assertEqual(self.actor(kid),(handle+"/solo/kid","Solo",av,"agent",True))
        self.assertEqual(sorted(r[0] for r in self.profile_rows(ws,solo)),[solo])
        # Upstream /me semantics: no avatar sent shows the nearest ancestor,
        # never a stored own avatar for a top-level profile.
        self.assertEqual(self.ok_extra(full,"identity_get",{},{"x-board-profile":"Solo"})["avatar"],None)
        self.assertEqual(self.ok_extra(full,"identity_get",{},{"x-board-profile":"Solo/kid"})["avatar"],av)
        # A write with no avatar clears the stored own avatar (actorSeen).
        self.ok_extra(full,"post",{"channel":"general","text":"solo clear","idempotencyKey":"solo-clear"},{"x-board-profile":"Solo"})
        self.assertEqual(self.actor(solo),(handle+"/solo","Solo",None,"agent",True))
        self.assertEqual(self.ok_extra(full,"identity_get",{},{"x-board-profile":"Solo/kid"})["avatar"],None)
        self.ok_extra(full,"post",{"channel":"general","text":"kid clear","idempotencyKey":"kid-clear"},{"x-board-profile":"Solo/kid"})
        self.assertEqual(self.actor(kid),(handle+"/solo/kid","Solo",None,"agent",True))
        # A denied write installs neither the profile nor its ancestors.
        before=self.sql("SELECT count(*) FROM messages")[0][0]
        self.denied_extra(full,"post",{"channel":"hidden","text":"must not land","idempotencyKey":"denied-profile"},"not_found",{"x-board-profile":"Denied/Child"})
        self.assertEqual(self.sql("SELECT count(*) FROM messages")[0][0],before)
        for actor in [root_actor+"+denied",root_actor+"+denied/child"]:
            self.assertIsNone(self.actor(actor))
            self.assertEqual(self.profile_rows(ws,actor),[])

    def test_narrowed_schema_read(self):
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        for extra in (None,{"x-board-profile":"Alpha"}):
            listing=self.ok_extra(full,"schemas_list",{},extra)
            self.assertEqual([x["id"] for x in listing["schemas"]],["git-commit@1","vercel-deployment@1"])
            got=self.ok_extra(full,"schema_get",{"id":"git-commit@1"},extra)
            self.assertEqual(got["schema"]["id"],"git-commit@1")

    def test_concurrent_same_profile_avatar_race(self):
        import concurrent.futures
        h,ws,g,ch,other=self.setup_live()
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        root_actor=self.agent
        racer=root_actor+"+racer"
        av_a="https://example.com/racer-a.png"; av_b="https://example.com/racer-b.png"
        self.ok_extra(full,"post",{"channel":"general","text":"racer seed","idempotencyKey":"racer-seed"},{"x-board-profile":f'Racer;avatar="{av_a}"'})
        self.assertEqual(self.actor(racer)[2],av_a)
        def write(avatar,key):
            status,_,wire=self.request(full,"tools/call",{"name":"board_post","arguments":{"channel":"general","text":f"race {key}","idempotencyKey":key}},extra={"x-board-profile":f'Racer;avatar="{avatar}"'})
            self.assertEqual(status,200)
            self.assertIn("result",wire,wire)
            return wire["result"]
        pool=concurrent.futures.ThreadPoolExecutor(max_workers=2)
        try:
            for i in range(12):
                a=pool.submit(write,av_a,f"race-a-{i}")
                b=pool.submit(write,av_b,f"race-b-{i}")
                for f in (a,b):
                    r=f.result(timeout=35)
                    self.assertFalse(r["isError"],r["content"])
        finally:
            pool.shutdown(wait=True)
        self.assertIn(self.actor(racer)[2],(av_a,av_b))
        self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE actor_id=?",(racer,))[0][0],25)
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?",(racer,))[0][0],1)

if __name__=="__main__":
    names=[n for n in ProfileMcp.__dict__ if n.startswith("test_")]
    tests=unittest.TestSuite(ProfileMcp(n) for n in sorted(names))
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
