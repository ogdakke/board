"""Real local S3-compatible server probe (SeaweedFS, no cloud credentials).
Run with C5_WEED pointing to pinned weed executable, Python venv + pinned deps.
All server credentials are random and short-lived, never taken from host env.
Only loopback requests to server spawned by this test are allowed.
"""
import base64
import concurrent.futures
import hashlib
import io
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


BUCKET = "board-c5-probe"
REGION = "eu-west-1"
CHUNK = 65536


def digest(b):
    return hashlib.sha256(b).hexdigest()


def key():
    ident = secrets.token_hex(16)
    return f"objects/v1/{ident[:2]}/{ident}"


def ports():
    # Keep HTTP and corresponding gRPC ports available until launch; use
    # documented +10000 convention below Linux ephemeral range.
    result=[]
    held=[]
    try:
        while len(result)<4:
            n=19000+secrets.randbelow(9000)
            pair=[]
            try:
                for p in (n,n+10000):
                    sock=socket.socket()
                    pair.append(sock)
                    sock.bind(("127.0.0.1",p))
            except OSError:
                for sock in pair:sock.close()
                continue
            held.extend(pair)
            result.append(n)
        return result
    finally:
        for sock in held:sock.close()


class LocalServer:
    def __init__(self, path):
        self.binary = str(Path(path).resolve(strict=True))
        self.temp = tempfile.TemporaryDirectory(prefix="board-c5-s3-")
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.data.mkdir(mode=0o700)
        self.admin = ("probe-"+secrets.token_hex(12), secrets.token_hex(32))
        self.service = ("probe-"+secrets.token_hex(12), secrets.token_hex(32))
        self.config = self.root/"s3.json"
        cfg = {"identities": [
            {"name":"fixture-admin","credentials":[{"accessKey":self.admin[0],"secretKey":self.admin[1]}],
             "actions":["Admin","Read","Write","List","Tagging"]},
            {"name":"fixture-service","credentials":[{"accessKey":self.service[0],"secretKey":self.service[1]}],
             "actions":[f"Read:{BUCKET}",f"Write:{BUCKET}",f"List:{BUCKET}"]},
        ]}
        fd=os.open(self.config,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:json.dump(cfg,f)
        self.processes=[]
        self.log=None
        (self.data/"master").mkdir(mode=0o700)
        (self.data/"volume").mkdir(mode=0o700)
        (self.root/"filer.toml").write_text('[leveldb2]\nenabled = true\ndir = "'+str(self.data/"filerldb2")+'"\n')
        try:self.start()
        except BaseException:
            self.close()
            raise

    def start(self):
        master,volume,filer,s3=ports()
        self.endpoint=f"http://127.0.0.1:{s3}"
        # Never pass ambient AWS credentials, shared config, proxy or cloud config.
        env = {"HOME":str(self.root),"TMPDIR":str(self.root),"PATH":os.defpath,
               "NO_PROXY":"127.0.0.1,localhost","AWS_EC2_METADATA_DISABLED":"true"}
        self.log=open(self.root/"server.log","ab")
        addr=lambda port:f"127.0.0.1:{port}"
        def launch(command,port,*args):
            argv=[self.binary,command,"-ip=127.0.0.1","-ip.bind=127.0.0.1",
                  f"-port={port}",f"-port.grpc={port+10000}",*args]
            proc=subprocess.Popen(argv,cwd=self.root,env=env,stdout=self.log,stderr=self.log)
            self.processes.append(proc)
            for _ in range(120):
                if proc.poll() is not None:
                    self.stop()
                    raise RuntimeError(f"local SeaweedFS {command} exited at startup: "+self.last_log())
                try:
                    with socket.create_connection(("127.0.0.1",port),timeout=.1):
                        return
                except OSError:
                    time.sleep(.25)
            self.stop()
            raise RuntimeError(f"local SeaweedFS {command} did not listen: "+self.last_log())
        launch("master",master,f"-mdir={self.data/'master'}","-peers=none","-volumeSizeLimitMB=64")
        launch("volume",volume,f"-dir={self.data/'volume'}",f"-master={addr(master)}","-max=4","-preStopSeconds=1")
        launch("filer",filer,f"-master={addr(master)}",f"-s3.config={self.config}")
        launch("s3",s3,f"-filer={addr(filer)}",f"-config={self.config}",f"-region={REGION}",
               "-port.iceberg=0","-port.lance=0","-iam=false")
        for _ in range(120):
            try:
                admin=self.client(self.admin)
                try:admin.head_bucket(Bucket=BUCKET)
                except ClientError as err:
                    if err.response["ResponseMetadata"]["HTTPStatusCode"]!=404:raise
                    admin.create_bucket(Bucket=BUCKET,CreateBucketConfiguration={"LocationConstraint":REGION})
                time.sleep(1)
                return
            except (ClientError, EndpointConnectionError):
                time.sleep(0.25)
        self.stop()
        raise RuntimeError("local SeaweedFS did not become ready: "+self.last_log())

    def last_log(self):
        text=(self.root/"server.log").read_text(errors="replace")
        for value in self.admin+self.service:text=text.replace(value,"[fixture]")
        return "\n".join([line for line in text.splitlines() if not line.startswith("\t")][-50:])

    def client(self, creds=None, *, unsigned=False):
        a,b=creds or self.service
        # The test creates a fresh session with explicit synthetic credentials;
        # boto3 cannot consult AWS credential chain for this client.
        config=Config(signature_version=UNSIGNED if unsigned else "s3v4",
                      connect_timeout=1,read_timeout=30,retries={"max_attempts":0},
                      proxies={},s3={"addressing_style":"path"},
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required")
        return boto3.session.Session(
            aws_access_key_id=a,aws_secret_access_key=b,region_name=REGION
        ).client("s3",endpoint_url=self.endpoint,config=config)

    def stop(self):
        for proc in reversed(self.processes):
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.wait(timeout=3)
        if self.log:self.log.close()
        self.processes=[]
        self.log=None

    def close(self):
        self.stop()
        self.temp.cleanup()


def put(c, k, payload, checksum=None):
    return c.put_object(Bucket=BUCKET,Key=k,Body=io.BytesIO(payload),
                        ContentLength=len(payload),IfNoneMatch="*",
                        Metadata={"sha256":digest(payload)},
                        ChecksumSHA256=checksum or base64.b64encode(hashlib.sha256(payload).digest()).decode())


def read_all(r):
    body=r["Body"]
    try:
        return b"".join(iter(lambda:body.read(CHUNK),b""))
    finally:
        body.close()


class S3Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=os.environ.get("C5_WEED")
        if not path:
            raise RuntimeError("C5_WEED must point to a local pinned executable")
        cls.server=LocalServer(path)
    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def setUp(self):
        self.client=self.server.client()
        self.keys=[]
    def tearDown(self):
        for k in self.keys:
            self.server.client().delete_object(Bucket=BUCKET,Key=k)
    def fresh(self):
        k=key();self.keys.append(k);return k

    def denial(self, f, *args, codes=(401,403), **kwargs):
        with self.assertRaises(ClientError) as cm:
            f(*args,**kwargs)
        self.assertIn(cm.exception.response["ResponseMetadata"]["HTTPStatusCode"],codes)

    def test_authenticated_private_roundtrip_stat_range_delete(self):
        k=self.fresh()
        payload=bytes(range(256))*1000
        self.assertEqual(200,put(self.client,k,payload)["ResponseMetadata"]["HTTPStatusCode"])
        h=self.client.head_object(Bucket=BUCKET,Key=k)
        self.assertEqual(len(payload),h["ContentLength"])
        self.assertEqual(digest(payload),h["Metadata"]["sha256"])
        self.assertEqual(payload,read_all(self.client.get_object(Bucket=BUCKET,Key=k)))
        r=self.client.get_object(Bucket=BUCKET,Key=k,Range="bytes=65533-65538")
        self.assertEqual(206,r["ResponseMetadata"]["HTTPStatusCode"])
        self.assertEqual(f"bytes 65533-65538/{len(payload)}",r["ContentRange"])
        self.assertEqual(6,r["ContentLength"])
        self.assertEqual(payload[65533:65539],read_all(r))
        self.denial(self.server.client(unsigned=True).get_object,Bucket=BUCKET,Key=k)
        self.denial(self.server.client((self.server.service[0],secrets.token_hex(32))).get_object,
                    Bucket=BUCKET,Key=k)
        self.client.delete_object(Bucket=BUCKET,Key=k)
        self.client.delete_object(Bucket=BUCKET,Key=k)
        self.denial(self.client.head_object,Bucket=BUCKET,Key=k,codes=(404,))

    def test_conditional_no_replacement(self):
        k=self.fresh();put(self.client,k,b"first")
        self.denial(put,self.client,k,b"second",codes=(409,412))
        self.assertEqual(b"first",read_all(self.client.get_object(Bucket=BUCKET,Key=k)))

    def test_conditional_concurrent_no_replacement(self):
        k=self.fresh();barrier=threading.Barrier(2)
        def attempt(payload):
            c=self.server.client()
            barrier.wait(timeout=4)
            try:return (put(c,k,payload)["ResponseMetadata"]["HTTPStatusCode"],payload)
            except ClientError as err:return (err.response["ResponseMetadata"]["HTTPStatusCode"],payload)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            outcomes=[f.result(timeout=45) for f in [pool.submit(attempt,b"A"),pool.submit(attempt,b"B")]]
        self.assertEqual(1,sum(status==200 for status,_ in outcomes),outcomes)
        self.assertEqual(1,sum(status in (409,412) for status,_ in outcomes),outcomes)
        winner=next(payload for status,payload in outcomes if status==200)
        self.assertEqual(winner,read_all(self.client.get_object(Bucket=BUCKET,Key=k)))

    def test_empty_and_checksum_mismatch(self):
        k=self.fresh()
        put(self.client,k,b"")
        self.assertEqual(b"",read_all(self.client.get_object(Bucket=BUCKET,Key=k)))
        bad=self.fresh()
        self.denial(put,self.client,bad,b"not empty",base64.b64encode(bytes(32)).decode(),codes=(400,))
        self.denial(self.client.head_object,Bucket=BUCKET,Key=bad,codes=(404,))

    def test_restart_read(self):
        k=self.fresh(); data=b"restart-proof"
        put(self.client,k,data)
        self.server.stop()
        self.server.start()
        self.assertEqual(data,read_all(self.server.client().get_object(Bucket=BUCKET,Key=k)))


if __name__=="__main__":
    unittest.main()
