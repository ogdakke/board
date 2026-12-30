"""Actual native M2 over loopback HTTP/1.1. Synthetic provider is test-only."""
import base64
import http.client
import json
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time
import unittest

EXE = Path(sys.argv.pop(1)).absolute()
WIRE = Path(sys.argv.pop(1))
META = {"io.modelcontextprotocol/protocolVersion":"2026-07-28",
        "io.modelcontextprotocol/clientCapabilities":{}}
ORIGIN = "https://agent.example.test"
META_URL = "https://board.example.test/.well-known/oauth-protected-resource/mcp"

def call(method="ping", ident=1, **params):
    return {"jsonrpc":"2.0","id":ident,"method":method,
            "params":{"_meta":dict(META),**params}}

def headers(body, token="fixture-a"):
    h = {"Content-Type":"application/json","Accept":"application/json, text/event-stream",
         "MCP-Protocol-Version":body.get("params",{}).get("_meta",META).get("io.modelcontextprotocol/protocolVersion","2026-07-28"),
         "Mcp-Method":body.get("method","ping")}
    name = body.get("params",{}).get("uri" if body.get("method") == "resources/read" else "name")
    if body.get("method") in ("tools/call","resources/read","prompts/get","events/poll","events/stream") and name is not None:
        h["Mcp-Name"] = name
    if token is not None:
        h["Authorization"]="Bearer "+token
    return h

def sentinel(value):
    return "=?base64?"+base64.b64encode(value.encode()).decode()+"?="

class Server:
    def __init__(self, deny=False):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            self.port=sock.getsockname()[1]
        args=[str(EXE),str(self.port)] + (["deny"] if deny else [])
        self.proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            until=time.monotonic()+3
            while True:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"probe exited {self.proc.returncode}: {self.proc.stderr.read()!r}")
                try:
                    with socket.create_connection(("127.0.0.1",self.port),timeout=.1):
                        break
                except OSError:
                    if time.monotonic()>until: raise
                    time.sleep(.025)
        except BaseException:
            self.stop()
            raise
    def stop(self):
        if self.proc.poll() is None: self.proc.send_signal(signal.SIGTERM)
        try:
            out,err=self.proc.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            self.proc.kill();self.proc.communicate()
            raise AssertionError("M2 native probe did not drain")
        if self.proc.returncode != 0:
            raise AssertionError(f"native probe failed {self.proc.returncode}: {out!r} {err!r}")
    def connect(self,body=None,token="fixture-a",over=None,omit=(),method="POST",target="/mcp",raw=None,duplicate=None):
        body=body if body is not None else call()
        h=headers(body,token);h.update(over or {})
        for key in omit:h.pop(key,None)
        payload=raw if raw is not None else json.dumps(body,ensure_ascii=False).encode()
        if method!="POST":payload=b""
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        if duplicate:
            conn.putrequest(method,target)
            for k,v in h.items():conn.putheader(k,v)
            for k,v in duplicate:conn.putheader(k,v)
            conn.putheader("Content-Length",str(len(payload)))
            conn.endheaders(payload)
        else:
            conn.request(method,target,payload,h)
        return conn,conn.getresponse()
    def get(self,*a,**kw):
        conn,res=self.connect(*a,**kw)
        try:return res.status,dict((k.lower(),v) for k,v in res.getheaders()),res.read()
        finally:conn.close()
    def stats(self):
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=2)
        try:
            conn.request("GET","/test-stats")
            res=conn.getresponse()
            assert res.status==200,res.status
            return json.loads(res.read())
        finally:conn.close()
    def wait_closed(self,count):
        end=time.monotonic()+2
        while True:
            opened,closed,_,producers,active=self.stats()
            if closed>=count and active==producers==0:
                return opened,closed
            if time.monotonic()>end:raise AssertionError(self.stats())
            time.sleep(.05)

def frame(res):
    """Read one SSE data frame, skipping valid transport comments."""
    while True:
        line=res.readline()
        if not line: return None
        if line.startswith(b":") or line==b"\n": continue
        assert line.startswith(b"data: "),line
        assert res.readline()==b"\n"
        return json.loads(line[6:])

class NativeM2(unittest.TestCase):
    def setUp(self):
        self.server=Server()
        self.addCleanup(self.server.stop)
    def rpc(self,status,code,**kw):
        st,h,b=self.server.get(**kw)
        self.assertEqual(st,status,(h,b))
        obj=json.loads(b)
        self.assertEqual(obj["error"]["code"],code,obj)
        self.assertNotIn("fixture-a",b.decode())
        return obj
    def test_auth_failures_and_exact_origin(self):
        for token,status,error in [(None,401,None),("invalid",401,"invalid_token"),("fixture-insufficient",403,"insufficient_scope"),("fixture-down",503,None)]:
            st,h,b=self.server.get(token=token,over={"Origin":ORIGIN})
            self.assertEqual(st,status,(h,b))
            self.assertEqual(h.get("access-control-allow-origin"),ORIGIN)
            self.assertNotIn("access-control-allow-credentials",h)
            self.assertEqual(b,b"")
            if status in (401,403):
                expected='Bearer resource_metadata="'+META_URL+'"'
                if error:expected+=', error="'+error+'"'
                if status==403:expected+=', scope="board:read events:read"'
                self.assertEqual(h.get("www-authenticate"),expected)
        for origin in ("null","https://evil.example","https://board.example.test.evil","https://board.example.test/","*",ORIGIN+" https://evil.example"):
            st,h,b=self.server.get(over={"Origin":origin})
            self.assertEqual(st,403,(h,b));self.assertNotIn("access-control-allow-origin",h)
        for duplicate in [[("Origin",ORIGIN)],[("Authorization","Bearer fixture-b")]]:
            st,h,b=self.server.get(over={"Origin":ORIGIN},duplicate=duplicate)
            self.assertIn(st,(401,403))
        st,h,b=self.server.get(token=None,over={"Cookie":"session=browser-fixture","Host":"evil.example"})
        self.assertEqual(st,401)
        self.assertIn(META_URL,h["www-authenticate"])
        self.assertNotIn("evil.example",h["www-authenticate"])
    def test_preflight_and_post_only(self):
        st,h,b=self.server.get(method="OPTIONS",over={
            "Origin":ORIGIN,"Access-Control-Request-Method":"POST",
            "Access-Control-Request-Headers":"authorization, content-type, mcp-method, mcp-protocol-version"},token=None)
        self.assertEqual(st,204,(h,b));self.assertEqual(b,b"")
        self.assertEqual(h["access-control-allow-origin"],ORIGIN)
        self.assertEqual(h["access-control-allow-methods"],"POST")
        self.assertNotIn("*", h["access-control-allow-headers"])
        self.assertNotIn("access-control-allow-credentials",h)
        for over in ({"Origin":"https://evil.example","Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"authorization"},
                     {"Origin":ORIGIN,"Access-Control-Request-Method":"DELETE","Access-Control-Request-Headers":"authorization"},
                     {"Origin":ORIGIN,"Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"x-unsafe"}):
            self.assertEqual(self.server.get(method="OPTIONS",over=over,token=None)[0],403)
        for method in ("GET","DELETE","PUT","HEAD"):
            st,h,b=self.server.get(method=method)
            self.assertEqual(st,405,(method,h,b))
        self.assertEqual(self.server.get(method="GET",over={"Origin":"https://evil.example"})[0],403)
        self.assertEqual(self.server.get(target="/mcp?token=bogus")[0],404)
    def test_media_and_boundaries(self):
        for over,code in [
            ({"Content-Type":"text/plain"},415),
            ({"Content-Type":"application/json; charset=latin1"},415),
            ({"Content-Encoding":"gzip"},415),
            ({"Accept":"application/json"},406),
            ({"Accept":"*/*"},406),
            ({"Accept":"application/json, text/event-stream;q=0"},406),
            ({"Accept":"application/json;q=2, text/event-stream"},406),
            ({"Accept":"application/json;q=1;q=1, text/event-stream"},406),
            ({"Mcp-Session-Id":"old-session"},400),
            ({"Last-Event-ID":"old-cursor"},400),
        ]:
            self.assertEqual(self.server.get(over=over)[0],code,over)
        st,h,b=self.server.get(over={"Content-Type":"application/json; charset=UTF-8","Accept":"application/json;q=0.1, text/event-stream;q=1"})
        self.assertEqual(st,200,(h,b))
        self.assertEqual(self.server.get(raw=b'x'*9000)[0],413)
        self.rpc(400,-32700,raw=b"\xff")
        self.rpc(400,-32700,raw=b"["*80+b"]"*80)
        self.rpc(400,-32700,raw=b"{")
        self.rpc(400,-32600,raw=b"[]")
    def test_no_silent_request_attenuation_fallback(self):
        request=call("tools/call",name="profile-write-fixture",arguments={})
        before=self.server.stats()[2]
        for header in ("X-Board-Can","X-Board-Scope"):
            for value in ("",'{}','{"*":[]}'):
                self.assertEqual(self.server.get(body=request,over={header:value})[0],400)
            self.assertEqual(self.server.get(body=request,duplicate=[(header,"a"),(header.lower(),"b")])[0],400)
            self.assertEqual(self.server.get(body=request,over={header:"a","X-Board-Profile":"bot/child"})[0],400)
        self.assertEqual(self.server.stats()[2],before)
        self.assertEqual(self.server.get(body=request,over={"X-Board-Profile":"bot/child"})[0],200)
        self.assertEqual(self.server.stats()[2],before+1)
    def test_header_mirror(self):
        for omit in ("MCP-Protocol-Version","Mcp-Method"):
            self.rpc(400,-32020,omit=(omit,))
        for over in ({"Mcp-Method":"server/discover"},{"MCP-Protocol-Version":"2025-03-26"},{"Mcp-Name":"unexpected"},{"Mcp-Param-Foo":"bar"}):
            self.rpc(400,-32020,over=over)
        self.rpc(400,-32020,duplicate=[("mcp-method","ping")])
        self.rpc(400,-32020,duplicate=[("mcp-protocol-version","2026-07-28")])
        old=call();old["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"]="2025-03-26"
        obj=self.rpc(400,-32022,body=old)
        self.assertEqual(obj["error"]["data"]["supported"],["2026-07-28"])
        self.rpc(400,-32020,body=old,over={"MCP-Protocol-Version":"2026-07-28"})
        for value in ("hello","Hello, 世界"," padded ","line1\nline2","=?base64?literal?="):
            body=call("tools/call",name=value,arguments={})
            rawvalue=value if value=="hello" else sentinel(value)
            st,h,b=self.server.get(body=body,over={"Mcp-Name":rawvalue})
            self.assertEqual(st,200,(value,h,b))
            self.rpc(400,-32020,body=body,over={"Mcp-Name":"wrong"})
        self.rpc(400,-32020,body=call("tools/call",name="A"),over={"Mcp-Name":"=?base64?QR==?="})
        self.rpc(400,-32020,body=call("tools/call",name="A"),over={"Mcp-Name":"=?Base64?QQ==?="})
        self.rpc(400,-32020,body=call("resources/read",uri="skill://x/SKILL.md"),omit=("Mcp-Name",))
        self.rpc(400,-32020,body=call("events/poll",name="abc"),omit=("Mcp-Name",))
        self.rpc(400,-32020,body=call("events/stream",name="abc"),over={"Mcp-Name":"bad"})
    def test_stateless_discovery_and_c6_requests(self):
        st,h,b=self.server.get(body=call("server/discover"),token="fixture-limited")
        self.assertEqual(st,200)
        result=json.loads(b)["result"]
        self.assertEqual(result["capabilities"],{})
        self.assertEqual(result["ttlMs"],0)
        self.assertEqual(result["cacheScope"],"private")
        self.rpc(404,-32601,body=call("tools/call",name="foo"),token="fixture-limited")
        self.rpc(404,-32601,body=call("initialize"))
        self.rpc(404,-32601,body=call("subscriptions/listen"))
        st,h,b=self.server.get(body=call("server/discover"),token="fixture-a")
        self.assertEqual(st,200)
        caps=json.loads(b)["result"]["capabilities"]
        self.assertIn("tools",caps);self.assertIn("resources",caps);self.assertIn("io.modelcontextprotocol/events",caps["extensions"])
        self.assertNotIn("io.modelcontextprotocol/skills",caps["extensions"])
        self.assertEqual(h["cache-control"],"no-store")
        self.assertNotIn("mcp-session-id",h)
        for fixture in json.loads(WIRE.read_text()):
            if "headers" not in fixture or fixture["message"]["method"]=="events/stream":continue
            msg=fixture["message"]
            st,h,b=self.server.get(body=msg,over=fixture["headers"])
            expected=404 if msg["method"].startswith("skills/") else 200
            self.assertEqual(st,expected,(msg["method"],b))
            self.assertEqual(json.loads(b)["id"],msg["id"])
    def test_stream_frame_binding_revocation_and_cleanup(self):
        body=call("events/stream","req-A",name="finite")
        conn,res=self.server.connect(body=body,over={"Origin":ORIGIN})
        try:
            self.assertEqual(res.status,200)
            self.assertTrue(res.getheader("Content-Type").startswith("text/event-stream"))
            self.assertEqual(res.getheader("X-Accel-Buffering"),"no")
            self.assertEqual(res.getheader("Access-Control-Allow-Origin"),ORIGIN)
            a,b,c=frame(res),frame(res),frame(res)
            self.assertEqual(a["method"],"notifications/events/active")
            self.assertEqual(b["method"],"notifications/events/heartbeat")
            key="io.modelcontextprotocol/subscriptionId"
            self.assertEqual(a["params"]["_meta"][key],"req-A")
            self.assertEqual(b["params"]["_meta"][key],"req-A")
            self.assertEqual(c["id"],"req-A")
            self.assertEqual(c["result"]["_meta"][key],"req-A")
            self.assertIsNone(frame(res))
        finally:conn.close()
        self.assertEqual(self.server.wait_closed(1),(1,1))
        conn,res=self.server.connect(body=call("events/stream",2,name="revoke"),token="fixture-revoke")
        try:
            a=frame(res);self.assertEqual(a["method"],"notifications/events/active")
            terminated=frame(res);self.assertEqual(terminated["method"],"notifications/events/terminated")
            error=frame(res);self.assertEqual(error["error"]["code"],-32024)
            self.assertIsNone(frame(res))
            self.assertNotIn("secret-event",json.dumps([a,terminated,error]))
        finally:conn.close()
        self.assertEqual(self.server.wait_closed(2),(2,2))
    def test_disconnect_duplicate_ids_and_principal_stream_quota(self):
        first,res=self.server.connect(body=call("events/stream",1,name="waiting"))
        try:
            self.assertEqual(frame(res)["method"],"notifications/events/active")
            self.rpc(400,-32600,body=call("ping",1))
            self.rpc(429,-32025,body=call("events/stream",2,name="waiting"))
            # A different verified principal may reuse the same request ID.
            second,r2=self.server.connect(body=call("events/stream",1,name="waiting"),token="fixture-b")
            try:
                self.assertEqual(frame(r2)["method"],"notifications/events/active")
                notice={"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}
                st,h,b=self.server.get(body=notice)
                self.assertEqual(st,400);self.assertEqual(b,b"")
                self.assertEqual(self.server.stats()[3:],[2,2])
                # Close just one stream; reset rather than ambiguous half-close.
                res.fp.raw._sock.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack("ii",1,0))
                res.close();first.close()
                deadline=time.monotonic()+2
                while self.server.stats()[3:]!=[1,1]:
                    self.assertLess(time.monotonic(),deadline,self.server.stats())
                    time.sleep(.05)
                self.assertEqual(self.server.get(body=call("ping",1))[0],200)
                # The unrelated stream remains active.
                self.assertEqual(self.server.stats()[3:],[1,1])
            finally:
                if r2.fp:r2.fp.raw._sock.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack("ii",1,0))
                r2.close();second.close()
        finally:
            res.close();first.close()
        self.assertEqual(self.server.wait_closed(2),(2,2))
    def test_response_and_frame_caps(self):
        obj=self.rpc(500,-32603,body=call("tools/call","oversize-json",name="oversize"))
        self.assertEqual(obj["id"],"oversize-json")
        conn,res=self.server.connect(body=call("events/stream","oversize-sse",name="oversize"))
        try:
            self.assertEqual(frame(res)["method"],"notifications/events/active")
            # Deliberate abrupt termination without a forged successful final result.
            try:
                self.assertIsNone(frame(res))
            except http.client.IncompleteRead:
                pass
        finally:res.close();conn.close()
        self.assertEqual(self.server.wait_closed(1),(1,1))
    def test_no_fixed_request_budget_per_verified_principal(self):
        # Exercise only the MCP transport (not deployment-wide ingress admission).
        # The same credential must still work beyond the former 120-call limit.
        for ident in range(1,129):
            status,_,body=self.server.get(body=call("ping",ident))
            self.assertEqual(status,200)
            self.assertEqual(json.loads(body),{"jsonrpc":"2.0","id":ident,"result":{"resultType":"complete"}})
        self.assertEqual(self.server.get(token="invalid")[0],401)
    def test_no_authorizer_fails_closed(self):
        deny=Server(deny=True)
        self.addCleanup(deny.stop)
        self.assertEqual(deny.get()[0],503)
        self.assertEqual(deny.get(token=None)[0],401)
        self.assertEqual(deny.get(over={"Origin":"https://evil.example"})[0],403)

if __name__=="__main__":unittest.main(verbosity=2)
