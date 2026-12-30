"""Actual native Blood S2 -> isolated SDK -> disposable SeaweedFS. No AWS/user data.

C5's pinned disposable gateway fixture is reused, not its storage probe logic.
Private synthetic config is passed only on stdin. The native executable's
stdout is test output (raw bytes or size/digest), stderr stable error code.
"""
import base64
import concurrent.futures
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import tempfile
import socket
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"c5"))
from test_s3_probe import LocalServer, BUCKET, REGION

NATIVE=os.environ["S2_NATIVE"]
PYTHON=os.environ["S2_PYTHON"]
HELPER=os.environ["S2_HELPER"]
WEED=os.environ["S2_WEED"]
CAP=104857600
def key():
    ident=secrets.token_hex(16)
    return f"objects/v1/{ident[:2]}/{ident}"
def raw(n,offset=0):
    # Repeating 256-byte pattern; independent host digest oracle.
    p=bytes(((offset+i)*17+13)%256 for i in range(256))
    return (p*((n+255)//256))[:n]
def digest(n):
    h=hashlib.sha256()
    for pos in range(0,n,65536):
        h.update(raw(min(65536,n-pos),pos))
    return h.hexdigest()
class NativeS3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=LocalServer(WEED)
    @classmethod
    def tearDownClass(cls):
        cls.server.close()
    def setUp(self):
        self.keys=[]
        self.prefix="s2/"+secrets.token_hex(4)
    def tearDown(self):
        for k in self.keys:
            self.server.client().delete_object(Bucket=BUCKET,Key=self.prefix+"/"+k)
    def fresh(self):
        k=key();self.keys.append(k);return k
    def spec(self,**changes):
        config=dict(endpoint=self.server.endpoint,region=REGION,bucket=BUCKET,addressing="path",
                    prefix=self.prefix,access_key_id=self.server.service[0],
                    secret_access_key=self.server.service[1],session_token=None,
                    local_development=True,max_bytes=CAP,chunk_bytes=65536)
        timeout_seconds=changes.pop("timeout_seconds",60)
        helper=changes.pop("helper",HELPER)
        python=changes.pop("python",PYTHON)
        config.update(changes)
        return json.dumps(dict(config=config,python=python,helper=helper,timeout_seconds=timeout_seconds)).encode()
    def call(self,*args,ok=True,code=None,timeout=100,**changes):
        # The dummy first arg exists only because S1-shaped fixture command
        # selectors index arg[1]. No provider secrets or endpoint in argv.
        p=subprocess.run([NATIVE,"test",*map(str,args)],input=self.spec(**changes),
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
        sensitive=[self.server.service[0].encode(),self.server.service[1].encode(),self.server.endpoint.encode()]
        for secret in sensitive:self.assertNotIn(secret,p.stdout+p.stderr)
        if ok:self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
        else:
            self.assertNotEqual(p.returncode,0)
            if code:self.assertEqual(p.stderr.strip().decode(),code)
        return p.stdout
    def put(self,k,n,limit=None):
        d=digest(n)
        self.assertEqual(self.call("put",k,n,max(1,n) if limit is None else limit,n,d).decode().strip(),f"{n} {d}")
        return d
    def missing(self,k):
        self.call("stat",k,ok=False,code="NOT_FOUND")
    def test_real_readiness_signed_private_conditional_race(self):
        self.call("ready")
        self.call("ready",secret_access_key="wrong",ok=False,code="FORBIDDEN")
        a=self.call("key").decode();b=self.call("key").decode()
        self.assertRegex(a,r"^objects/v1/[0-9a-f]{2}/[0-9a-f]{32}$")
        self.assertNotEqual(a,b);self.assertEqual(a[11:13],a[14:16])
    def test_binary_roundtrip_ranges_delete_and_restart(self):
        k=self.fresh();n=256003;d=self.put(k,n)
        self.assertEqual(self.call("stat",k).decode().strip(),f"{n} {d}")
        self.assertEqual(self.call("read",k,n,d),raw(n))
        self.assertEqual(self.call("read",k,n,d,65533,3000),raw(3000,65533))
        for off,length in ((n,1),(0,0),(n-1,2),(2**64-1,1)):
            self.call("read",k,n,d,off,length,ok=False,code="INVALID_RANGE")
        self.call("read",k,n+1,d,ok=False,code="CORRUPT")
        self.call("read",k,n,"0"*64,ok=False,code="CORRUPT")
        self.server.stop();self.server.start()
        self.assertEqual(self.call("read",k,n,d),raw(n))
        self.call("delete",k);self.call("delete",k);self.missing(k)
    def test_empty_and_exact_size_digest_limit(self):
        k=self.fresh();d=self.put(k,0)
        self.assertEqual(self.call("read",k,0,d),b"")
        for size,limit,declared,sha,err in (
            (4097,4096,"-","-","LIMIT_EXCEEDED"),
            (3,10,2,"-","INVALID_CONTENT"),
            (3,10,4,"-","INVALID_CONTENT"),
            (3,10,3,"0"*64,"INVALID_CONTENT"),
            (3,10,11,"-","LIMIT_EXCEEDED"),
            (3,10,"-","z"*64,"INVALID_CONTENT"),
            (1,0,"-","-","LIMIT_EXCEEDED"),
        ):
            k=self.fresh();self.call("put",k,size,limit,declared,sha,ok=False,code=err);self.missing(k)
        k=self.fresh();self.put(k,2*1024*1024+1,CAP)
        self.assertEqual(self.call("read",k,2*1024*1024+1,digest(2*1024*1024+1)),raw(2*1024*1024+1))
    def test_actual_cap_and_cap_plus_one(self):
        # Runtime MUST pass readiness before exposing uploads. SeaweedFS
        # initializes its first volume during the actual private probe.
        self.call("ready")
        k=self.fresh();self.put(k,CAP,CAP)
        # Production helper performed a COMPLETE authenticated re-read/hash
        # after the 100 MiB conditional write, so this is not metadata-only.
        self.assertEqual(self.call("stat",k).decode().strip(),f"{CAP} {digest(CAP)}")
        k2=self.fresh();self.call("put",k2,CAP+1,CAP,"-","-",ok=False,code="LIMIT_EXCEEDED");self.missing(k2)
    def test_immutable_duplicate_race(self):
        k=self.fresh();self.put(k,4096)
        self.call("put",k,1,4096,"-","-",ok=False,code="ALREADY_EXISTS")
        self.assertEqual(self.call("read",k,4096,digest(4096)),raw(4096))
        k=self.fresh()
        def attempt(n):
            return subprocess.run([NATIVE,"test","put",k,str(n),"4096","-","-"],input=self.spec(),
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=80)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            outcomes=[f.result() for f in (pool.submit(attempt,1024),pool.submit(attempt,2048))]
        self.assertEqual(sorted(p.returncode for p in outcomes),[0,1])
        self.assertEqual(next(p.stderr.strip() for p in outcomes if p.returncode),b"ALREADY_EXISTS")
        winner=next(p.stdout.decode().split() for p in outcomes if not p.returncode)
        n=int(winner[0]);self.assertEqual(self.call("read",k,n,winner[1]),raw(n))
    def test_cancel_and_source_error_release(self):
        for op,err in (("cancel","CANCELLED"),("source_error","UNAVAILABLE"),("bad_chunk","INVALID_CONTENT"),("deadline","UNAVAILABLE")):
            k=self.fresh()
            # S1's test generator selects 4096 limit; configure smaller
            # chunk so a callback actually runs twice before EOF.
            self.call(op,k,ok=False,code=err,chunk_bytes=1024)
            self.missing(k)
        k=self.fresh();d=self.put(k,4096)
        self.call("cancel_read",k)
        self.assertEqual(self.call("read",k,4096,d),raw(4096))
        for op in ("quota","concurrency"):
            kk=self.fresh();self.call(op,kk);self.call("delete",kk)
    def test_key_security_and_provider_rejection(self):
        for bad in ("../escape","/objects/v1/ab/"+"ab"+"0"*30,
                    "objects/v1/00/"+"a"*32,"objects/v1/ab/"+"aB"+"0"*30,
                    "objects/v1/ab/"+("ab"+"0"*30)+"/","objects%2fv1/ab/"+"ab"+"0"*30):
            self.call("stat",bad,ok=False,code="INVALID_KEY")
        k=self.fresh();self.put(k,1)
        self.call("stat",k,ok=False,code="FORBIDDEN",secret_access_key="wrong")
        self.call("stat",k,ok=False,code="UNSUPPORTED",local_development=False)
        self.call("stat",k,ok=False,code="UNSUPPORTED",prefix="../test")
        self.call("stat",k,ok=False,code="UNSUPPORTED",addressing="virtual")
        self.call("stat",k,ok=False,code="UNSUPPORTED",endpoint=self.server.endpoint+"/x")
        # No fallback to a local upload directory if the chosen endpoint fails.
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
            self.call("stat",k,ok=False,code="UNAVAILABLE",endpoint=f"http://127.0.0.1:{port}",timeout_seconds=3)
    def test_corruption_full_read_and_meta(self):
        k=self.fresh();n=8192;d=self.put(k,n)
        c=self.server.client(self.server.admin)
        phys=self.prefix+"/"+k
        # Simulate malicious storage corruption / out-of-band operator write;
        # immutable client cannot do this through the production adapter.
        changed=b"x"*n
        c.put_object(Bucket=BUCKET,Key=phys,Body=io.BytesIO(changed),ContentLength=n,Metadata={"sha256":d},
            ChecksumSHA256=base64.b64encode(hashlib.sha256(changed).digest()).decode())
        self.call("read",k,n,d,ok=False,code="CORRUPT")
        c.put_object(Bucket=BUCKET,Key=phys,Body=io.BytesIO(changed),ContentLength=n,Metadata={"sha256":"0"*64})
        self.call("read",k,n,d,ok=False,code="CORRUPT")
        self.assertEqual(self.call("stat",k).decode().strip(),f"{n} {'0'*64}")
    def test_private_ipc_cancel_and_hard_deadline(self):
        helper=str(Path(__file__).with_name("stall_helper.py").absolute())
        k=self.fresh()
        start=time.monotonic()
        self.call("cancel_inflight",k,helper=helper,timeout_seconds=10,timeout=5)
        self.assertLess(time.monotonic()-start,3)
        start=time.monotonic()
        self.call("stat",k,helper=helper,timeout_seconds=1,timeout=5,ok=False,code="UNAVAILABLE")
        self.assertLess(time.monotonic()-start,4)
        start=time.monotonic()
        self.call("put",k,65536,65536,"-","-",helper=helper,timeout_seconds=1,timeout=5,ok=False,code="UNAVAILABLE")
        self.assertLess(time.monotonic()-start,4)
        self.missing(k)
    def test_verified_tls_real_gateway_and_hostname_rejection(self):
        # Only the disposable COPIED SDK trust bundle receives our fixture CA.
        # Production code always uses SDK verify=True; there is no request knob
        # to disable hostname/chain validation or insert another trust anchor.
        k=self.fresh()
        target=int(self.server.endpoint.rsplit(":",1)[1])
        with tempfile.TemporaryDirectory(prefix="s2-tls-") as work:
            root=Path(work)
            def openssl(*args):
                subprocess.run(["openssl",*args],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            openssl("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=Plasma-S2-Test-CA","-keyout","ca.key","-out","ca.pem")
            openssl("req","-new","-newkey","rsa:2048","-nodes","-subj","/CN=127.0.0.1","-keyout","server.key","-out","server.csr")
            (root/"ext").write_text("subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n")
            openssl("x509","-req","-in","server.csr","-CA","ca.pem","-CAkey","ca.key","-CAcreateserial","-days","1","-extfile","ext","-out","server.pem")
            source=Path(PYTHON).absolute().parent.parent
            copied=root/"venv"
            shutil.copytree(source,copied,symlinks=True)
            py=str(copied/"bin"/Path(PYTHON).name)
            bundle=Path(subprocess.check_output([py,"-I","-c","import botocore.httpsession as h; print(h.get_cert_path(True))"],text=True).strip()).resolve()
            self.assertTrue(bundle.is_relative_to(copied.resolve()))
            with bundle.open("ab") as f:f.write(b"\n"+(root/"ca.pem").read_bytes())
            handled=[]
            class Proxy(BaseHTTPRequestHandler):
                protocol_version="HTTP/1.1"
                def log_message(self,*_):pass
                def handle_s3(self):
                    handled.append(self.command)
                    c=http.client.HTTPConnection("127.0.0.1",target,timeout=30)
                    try:
                        b=self.rfile.read(int(self.headers.get("Content-Length","0")))
                        c.request(self.command,self.path,body=b if b else None,headers=dict(self.headers))
                        r=c.getresponse();data=r.read()
                        self.send_response(r.status)
                        for name,value in r.getheaders():
                            if name.lower() not in ("connection","transfer-encoding","server","date"):
                                self.send_header(name,value)
                        self.send_header("Connection","close");self.end_headers()
                        if self.command!="HEAD":self.wfile.write(data)
                    finally:c.close();self.close_connection=True
                do_PUT=handle_s3;do_GET=handle_s3;do_HEAD=handle_s3;do_DELETE=handle_s3
            srv=ThreadingHTTPServer(("127.0.0.1",0),Proxy)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(root/"server.pem",root/"server.key")
            srv.socket=ctx.wrap_socket(srv.socket,server_side=True)
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                endpoint=f"https://127.0.0.1:{srv.server_port}"
                # Original SDK CA bundle does not trust the fixture CA.
                self.call("stat",k,ok=False,code="UNAVAILABLE",endpoint=endpoint,local_development=False)
                self.assertEqual(handled,[])
                # Copy trust chain now validates actual TLS and S3 signed I/O.
                self.assertEqual(self.call("put",k,4096,4096,4096,digest(4096),endpoint=endpoint,
                    local_development=False,python=py).decode().strip(),f"4096 {digest(4096)}")
                self.assertEqual(self.call("read",k,4096,digest(4096),endpoint=endpoint,
                    local_development=False,python=py),raw(4096))
                count=len(handled)
                self.call("stat",k,ok=False,code="UNAVAILABLE",endpoint=f"https://localhost:{srv.server_port}",
                          local_development=False,python=py)
                self.assertEqual(len(handled),count)
                self.call("delete",k,endpoint=endpoint,local_development=False,python=py)
                self.missing(k)
            finally:srv.shutdown();srv.server_close();t.join()

    def test_real_unknown_commit_lost_http_response(self):
        # Real gateway commits a signed conditional put through a disposable
        # forwarding endpoint; deliberately lose ONLY the upstream response.
        k=self.fresh();physical=f"/{BUCKET}/{self.prefix}/{k}"
        target=self.server.endpoint.rsplit(":",1)[1]
        forwarded=[]
        class LostResponse(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def log_message(self,*_):pass
            def do_PUT(self):
                conn=http.client.HTTPConnection("127.0.0.1",int(target),timeout=30)
                try:
                    body=self.rfile.read(int(self.headers["Content-Length"]))
                    conn.request("PUT",self.path,body=body,headers=dict(self.headers))
                    response=conn.getresponse();response.read();forwarded.append((self.path,response.status))
                finally:conn.close()
                self.close_connection=True
        srv=ThreadingHTTPServer(("127.0.0.1",0),LostResponse)
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:
            self.call("put",k,31,4096,"-",digest(31),ok=False,code="UNKNOWN_COMMIT",
                      endpoint=f"http://127.0.0.1:{srv.server_port}",timeout_seconds=30)
            self.assertEqual(forwarded,[(physical,200)])
        finally:srv.shutdown();srv.server_close();thread.join()
        # Reconciliation reads exact original key and full expected bytes;
        # no second blind write/new key was attempted.
        self.assertEqual(self.call("read",k,31,digest(31)),raw(31))

if __name__=="__main__":
    unittest.main(verbosity=2)
