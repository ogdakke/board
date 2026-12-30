"""Private, one-operation, bounded S3 SDK bridge. Not an HTTP or network server.

Only an operator-installed isolated Python process may invoke it. Runtime
credentials arrive via anonymous stdin, never argv/env/files or diagnostics.
Protocol frames are u32be length followed by J (JSON), D (raw bytes), R
(u32be read bound), E (EOF), or C (explicit commit authorization). One reply
per command. No unbounded input/output buffering or background upload retries.
"""
import base64
import concurrent.futures
import errno
import hashlib
import json
import os
import re
import secrets
import struct
import sys
import tempfile
import time
from urllib.parse import urlsplit

# Force the credential/config chain off even when invoked outside the native
# empty-environment wrapper. All clients use explicitly supplied credentials.
for _name in tuple(os.environ):
    if _name.startswith(("AWS_", "BOTO_")) or _name.upper().endswith("_PROXY"):
        os.environ.pop(_name, None)
os.environ.update(AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull,
                  BOTO_CONFIG=os.devnull, AWS_EC2_METADATA_DISABLED="true")
import boto3
from botocore import UNSIGNED
from botocore.config import Config as SDKConfig
from botocore.exceptions import ClientError, BotoCoreError
from botocore.utils import S3RegionRedirectorv2

CAP = 100 * 1024 * 1024
CONTROL = 128 * 1024
CHUNK = 1024 * 1024
KEY = re.compile(r"objects/v1/([0-9a-f]{2})/([0-9a-f]{32})\Z", re.ASCII)
SHA = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
PREFIX = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\Z", re.ASCII)
BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]\Z", re.ASCII)
REGION = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z", re.ASCII)
HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\Z", re.ASCII)

class Refusal(Exception):
    def __init__(self, code):
        self.code = code

def reject(code):
    raise Refusal(code)

def exact_keys(obj, required):
    if type(obj) is not dict or set(obj) != set(required):
        reject("INVALID_CONTENT")

def unique(pairs):
    out = {}
    for k,v in pairs:
        if k in out:
            reject("INVALID_CONTENT")
        out[k]=v
    return out

def integer(x, lo, hi, code="INVALID_CONTENT"):
    if type(x) is not int or not lo <= x <= hi:
        reject(code)
    return x

def token(x, limit=65536):
    if type(x) is not str or not x or len(x) > limit or any(c in x for c in "\r\n\x00"):
        reject("UNSUPPORTED")
    return x

def valid_key(k):
    if type(k) is not str:
        reject("INVALID_KEY")
    m=KEY.fullmatch(k)
    if not m or m[1]!=m[2][:2]:
        reject("INVALID_KEY")
    return k

def valid_sha(s, code="INVALID_CONTENT"):
    if type(s) is not str or not SHA.fullmatch(s):
        reject(code)
    return s

def read_exact(n):
    x=bytearray()
    while len(x)<n:
        v=sys.stdin.buffer.read(n-len(x))
        if not v:
            raise EOFError()
        x.extend(v)
    return bytes(x)

def read_frame(limit):
    n=struct.unpack(">I",read_exact(4))[0]
    if not 1<=n<=limit:
        reject("INVALID_CONTENT")
    return read_exact(n)

def write_frame(tag, data=b""):
    if len(data)+1>CHUNK+CONTROL:
        reject("UNAVAILABLE")
    sys.stdout.buffer.write(struct.pack(">I",len(data)+1))
    sys.stdout.buffer.write(tag)
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()

def send(info=None):
    write_frame(b"J",json.dumps({"ok":True,"error":None,"info":info},separators=(",",":")).encode())

def error(code):
    write_frame(b"J",json.dumps({"ok":False,"error":code,"info":None},separators=(",",":")).encode())

def read_json():
    raw=read_frame(CONTROL)
    if raw[:1]!=b"J":
        reject("INVALID_CONTENT")
    return json.loads(raw[1:].decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda _:reject("INVALID_CONTENT"))

# Never include upstream URL, key, credential, XML, response message or
# exception details in the outward error. Write/delete ambiguity is preserved.
def sdk_error(exc, mutation=False):
    if isinstance(exc, ClientError):
        status=exc.response.get("ResponseMetadata",{}).get("HTTPStatusCode")
        code=exc.response.get("Error",{}).get("Code","")
        if status in (401,403) or code in ("AccessDenied","ExpiredToken","InvalidAccessKeyId","SignatureDoesNotMatch"):
            return "FORBIDDEN"
        if status==404 or code in ("NoSuchKey","NotFound"):
            return "NOT_FOUND"
        if status in (409,412) and mutation:
            return "ALREADY_EXISTS"
        # Reliable explicit client errors are not an unknown success.
        if status==400 or status in (405,411,416,501):
            return "UNSUPPORTED"
    return "UNKNOWN_COMMIT" if mutation else "UNAVAILABLE"

class Provider:
    def __init__(self,cfg,timeout_ms):
        exact_keys(cfg,("endpoint","region","bucket","addressing","prefix","access_key_id",
                        "secret_access_key","session_token","local_development","max_bytes","chunk_bytes"))
        self.endpoint=token(cfg["endpoint"],2048)
        try:
            u=urlsplit(self.endpoint)
            port=u.port
        except ValueError:
            reject("UNSUPPORTED")
        # No credentials, ambiguous hostname, path, query, redirect or custom
        # CA input. Operator-owned endpoint has exact canonical authority.
        if (u.scheme not in ("https","http") or not u.hostname or not HOST.fullmatch(u.hostname)
            or ".." in u.hostname or u.username is not None or u.password is not None
            or u.path not in ("","/") or u.query or u.fragment or type(cfg["local_development"]) is not bool
            or (port is not None and not 1<=port<=65535)):
            reject("UNSUPPORTED")
        if u.scheme=="http" and not (cfg["local_development"] and u.hostname=="127.0.0.1"):
            reject("UNSUPPORTED")
        # SDK URL path/virtual style is explicitly configured, not autodetected.
        self.region=cfg["region"]
        self.bucket=cfg["bucket"]
        self.addressing=cfg["addressing"]
        if (type(self.region) is not str or not REGION.fullmatch(self.region)
            or type(self.bucket) is not str or not BUCKET.fullmatch(self.bucket)
            or ".." in self.bucket or ".-" in self.bucket or "-." in self.bucket
            or re.fullmatch(r"\d+\.\d+\.\d+\.\d+",self.bucket)
            or self.addressing not in ("path","virtual")):
            reject("UNSUPPORTED")
        # Virtual-host style against literal IP or dotted bucket changes TLS
        # and addressing behavior; require an unambiguous supported hostname.
        if self.addressing=="virtual" and (u.hostname=="127.0.0.1" or "." in self.bucket):
            reject("UNSUPPORTED")
        self.base=u
        self.host=(self.bucket+"."+u.hostname) if self.addressing=="virtual" else u.hostname
        self.port=port or (443 if u.scheme=="https" else 80)
        canonical=u.hostname + (":"+str(port) if port is not None else "")
        if u.netloc!=canonical:
            reject("UNSUPPORTED")
        prefix=cfg["prefix"]
        if prefix is not None and (type(prefix) is not str or len(prefix)>256 or not PREFIX.fullmatch(prefix)):
            reject("UNSUPPORTED")
        self.prefix=prefix+"/" if prefix is not None else ""
        self.access=token(cfg["access_key_id"])
        self.secret=token(cfg["secret_access_key"])
        self.session=None if cfg["session_token"] is None else token(cfg["session_token"])
        self.max=integer(cfg["max_bytes"],1,CAP,"UNSUPPORTED")
        self.chunk=integer(cfg["chunk_bytes"],1024,CHUNK,"UNSUPPORTED")
        timeout_ms=integer(timeout_ms,1,600000,"UNAVAILABLE")
        self.end=time.monotonic()+timeout_ms/1000
        self.timeout=max(0.001,min(60,timeout_ms/1000))
        self.client=self.make_client()

    def guard(self):
        if time.monotonic()>=self.end:
            reject("UNAVAILABLE")

    def only_endpoint(self,request,**_):
        try:
            u=urlsplit(request.url)
            p=u.port or (443 if u.scheme=="https" else 80)
            if (u.scheme!=self.base.scheme or u.hostname!=self.host or p!=self.port
                or u.username is not None or u.password is not None or u.fragment):
                reject("UNSUPPORTED")
            expected="/"+self.bucket+"/" if self.addressing=="path" else "/"
            pre=expected+self.prefix
            if not u.path.startswith(pre):
                reject("UNSUPPORTED")
            valid_key(u.path[len(pre):])
        except ValueError:
            reject("UNSUPPORTED")
        self.guard()

    def make_client(self,unsigned=False,wrong=False):
        cfg=SDKConfig(signature_version=UNSIGNED if unsigned else "s3v4",
            connect_timeout=min(3,self.timeout),read_timeout=self.timeout,
            retries={"total_max_attempts":1,"mode":"standard"},proxies={},
            s3={"addressing_style":self.addressing,"use_accelerate_endpoint":False},
            request_checksum_calculation="when_required",response_checksum_validation="when_required")
        session=boto3.session.Session(aws_access_key_id=self.access,
            aws_secret_access_key=secrets.token_hex(32) if wrong else self.secret,
            aws_session_token=self.session,region_name=self.region)
        c=session.client("s3",endpoint_url=self.endpoint,config=cfg,verify=True)
        # In addition to no retry, stop SDK's S3 region-discovery redirector
        # before it can perform HeadBucket or reach another host/region.
        # Pinned botocore registers these bound methods without unique IDs.
        # Fail closed if that layout changes, instead of silently retaining a
        # credential-bearing auto-location discovery/retry handler.
        for event in ("needs-retry.s3","before-parameter-build.s3","before-endpoint-resolution.s3"):
            handlers=list(c.meta.events._emitter._handlers.prefix_search(event))
            matches=[h for h in handlers if isinstance(getattr(h,"__self__",None),S3RegionRedirectorv2)]
            if len(matches)!=1:
                c.close()
                reject("UNSUPPORTED")
            c.meta.events.unregister(event,matches[0])
            if any(isinstance(getattr(h,"__self__",None),S3RegionRedirectorv2)
                   for h in c.meta.events._emitter._handlers.prefix_search(event)):
                c.close()
                reject("UNSUPPORTED")
        c.meta.events.register_first("before-send.s3",self.only_endpoint)
        return c

    def params(self,k):
        return {"Bucket":self.bucket,"Key":self.prefix+valid_key(k)}

    def info(self,k,resp,size=None):
        actual=resp.get("ContentLength")
        if size is not None and actual!=size:
            reject("CORRUPT")
        if type(actual) is not int or not 0<=actual<=CAP:
            reject("CORRUPT")
        try:
            sha=valid_sha(resp["Metadata"]["sha256"],"CORRUPT")
        except (KeyError,TypeError):
            reject("CORRUPT")
        if resp.get("ContentEncoding") not in (None,"","identity"):
            reject("CORRUPT")
        return {"key":k,"size":actual,"sha256":sha}

    def head(self,k):
        self.guard()
        try:
            r=self.client.head_object(**self.params(k))
        except (ClientError,BotoCoreError) as e:
            reject(sdk_error(e))
        if r.get("ResponseMetadata",{}).get("HTTPStatusCode")!=200:
            reject("CORRUPT")
        return self.info(k,r)

    def open(self,k,expected,range_):
        actual=self.head(k)
        if expected!=actual:
            reject("CORRUPT")
        pos,n=0,actual["size"]
        kw={}
        if range_ is not None:
            exact_keys(range_,("offset","length"))
            pos=integer(range_["offset"],0,CAP,"INVALID_RANGE")
            n=integer(range_["length"],1,CAP,"INVALID_RANGE")
            if pos>=actual["size"] or n>actual["size"]-pos:
                reject("INVALID_RANGE")
            kw["Range"]=f"bytes={pos}-{pos+n-1}"
        self.guard()
        try:
            r=self.client.get_object(**self.params(k),**kw)
        except (ClientError,BotoCoreError) as e:
            reject(sdk_error(e))
        try:
            if r.get("ResponseMetadata",{}).get("HTTPStatusCode")!=(206 if range_ is not None else 200):
                reject("CORRUPT")
            if self.info(k,r,n)["sha256"]!=actual["sha256"]:
                reject("CORRUPT")
            if range_ is not None:
                if r.get("ContentRange")!=f"bytes {pos}-{pos+n-1}/{actual['size']}":
                    reject("CORRUPT")
            elif r.get("ContentRange") is not None:
                reject("CORRUPT")
            return Stream(self,r["Body"],n,actual["sha256"] if range_ is None else None)
        except Exception:
            if r.get("Body") is not None:
                r["Body"].close()
            raise

    def verify(self,k,info):
        with self.open(k,info,None) as s:
            while s.read(self.chunk):
                pass

    def conditional_put(self,k,file,info,client=None):
        self.guard()
        c=client or self.client
        file.seek(0)
        try:
            r=c.put_object(**self.params(k),Body=file,ContentLength=info["size"],
                IfNoneMatch="*",Metadata={"sha256":info["sha256"]},
                ChecksumSHA256=base64.b64encode(bytes.fromhex(info["sha256"])).decode())
        except (ClientError,BotoCoreError) as e:
            reject(sdk_error(e,True))
        if r.get("ResponseMetadata",{}).get("HTTPStatusCode") not in (200,201):
            reject("UNKNOWN_COMMIT")
        # Always complete an authenticated re-read and hash. Metadata alone or
        # an alleged checksum header is never considered a content proof.
        try:
            self.verify(k,info)
        except Exception:
            reject("UNKNOWN_COMMIT")

    def delete(self,k):
        self.guard()
        try:
            r=self.client.delete_object(**self.params(k))
        except (ClientError,BotoCoreError) as e:
            code=sdk_error(e,True)
            if code=="NOT_FOUND":
                return
            reject(code if code!="ALREADY_EXISTS" else "UNKNOWN_COMMIT")
        if r.get("ResponseMetadata",{}).get("HTTPStatusCode") not in (200,204):
            reject("UNKNOWN_COMMIT")
        try:
            self.head(k)
        except Refusal as e:
            if e.code=="NOT_FOUND":
                return
            reject("UNKNOWN_COMMIT")
        reject("UNKNOWN_COMMIT")

    def ready(self):
        # Race two independently authenticated conditional PUTs for one fresh
        # probe key. Exactly one winner; verify winner and privacy, then delete.
        ident=secrets.token_hex(16)
        k=f"objects/v1/{ident[:2]}/{ident}"
        import io
        known=[]
        def put_byte(b):
            info={"key":k,"size":len(b),"sha256":hashlib.sha256(b).hexdigest()}
            c=self.make_client()
            try:
                self.conditional_put(k,io.BytesIO(b),info,c)
                known.append(info)
                return (True,b,info)
            except Refusal as e:
                if e.code=="ALREADY_EXISTS":
                    return (False,b,info)
                raise
            finally:
                c.close()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(put_byte,b"x")
                b=pool.submit(put_byte,b"y")
                outcomes=[a.result(),b.result()]
            winners=[(v,i) for ok,v,i in outcomes if ok]
            if len(winners)!=1:
                reject("UNSUPPORTED")
            payload,info=winners[0]
            self.verify(k,info)
            with self.open(k,info,{"offset":0,"length":1}) as reader:
                if reader.read(1)!=payload or reader.read(1)!=b"":
                    reject("CORRUPT")
            for mode in ("unsigned","wrong"):
                c=self.make_client(unsigned=mode=="unsigned",wrong=mode=="wrong")
                try:
                    try:
                        r=c.get_object(**self.params(k))
                    except ClientError as e:
                        if e.response.get("ResponseMetadata",{}).get("HTTPStatusCode") not in (401,403):
                            reject("UNSUPPORTED")
                    else:
                        r["Body"].close()
                        reject("FORBIDDEN")
                finally:
                    c.close()
            self.delete(k)
            self.delete(k)
        except Exception:
            # Only a positively verified winner is eligible for cleanup.
            # A collision or ambiguous write never authorizes deleting some
            # other object; leave an uncertain probe for audited reconciliation.
            try:
                if len(known)==1 and self.head(k)==known[0]:
                    self.delete(k)
            except Exception:pass
            raise

class Stream:
    def __init__(self,provider,body,length,digest):
        self.provider=provider
        self.body=body
        self.remaining=length
        self.digest=digest
        self.hash=hashlib.sha256() if digest is not None else None
        self.finished=False
    def __enter__(self):return self
    def __exit__(self,*_):self.body.close()
    def read(self,want):
        if self.finished:return b""
        self.provider.guard()
        n=min(want,self.provider.chunk,self.remaining)
        try:
            data=self.body.read(n) if n else b""
            if len(data)!=n:
                reject("CORRUPT")
            self.remaining-=n
            if self.hash is not None:self.hash.update(data)
            if self.remaining==0:
                if self.body.read(1)!=b"" or (self.hash is not None and self.hash.hexdigest()!=self.digest):
                    reject("CORRUPT")
                self.finished=True
            self.provider.guard()
            return data
        except Refusal:raise
        except (BotoCoreError,OSError,ValueError):
            reject("CORRUPT")

def stage_upload(p,k,request):
    exact_keys(request,("size","expected_sha256","limit"))
    limit=integer(request["limit"],1,p.max,"LIMIT_EXCEEDED")
    size=request["size"]
    if size is not None:integer(size,0,limit,"LIMIT_EXCEEDED")
    expected=request["expected_sha256"]
    if expected is not None:valid_sha(expected)
    # O_TMPFILE where supported, otherwise mode0600 exclusive then unlink.
    # No persistent names or metadata. A killed helper drops its staging fd.
    with tempfile.TemporaryFile(mode="w+b") as f:
        send()
        count=0
        h=hashlib.sha256()
        while True:
            p.guard()
            frame=read_frame(p.chunk+1)
            if frame==b"E":break
            if frame[:1]!=b"D" or len(frame)==1:
                reject("INVALID_CONTENT")
            data=frame[1:]
            if len(data)>limit-count:
                reject("LIMIT_EXCEEDED")
            count+=len(data); h.update(data)
            if f.write(data)!=len(data):
                reject("RESOURCE_EXHAUSTED")
            send()
        sha=h.hexdigest()
        if (size is not None and count!=size) or (expected is not None and sha!=expected):
            reject("INVALID_CONTENT")
        f.flush()
        info={"key":k,"size":count,"sha256":sha}
        p.guard()
        send(info)
        # No SDK write before explicit native commit authorization.
        if read_frame(1)!=b"C":reject("INVALID_CONTENT")
        p.conditional_put(k,f,info)
        send(info)

def run():
    request=read_json()
    exact_keys(request,("version","operation","config","key","put","expected","range","timeout_ms"))
    if request["version"]!=1:reject("UNSUPPORTED")
    op=request["operation"]
    if op not in ("ready","put","stat","open","delete","allocate"):
        reject("UNSUPPORTED")
    if op=="allocate":
        # No provider config needed for a CSPRNG key; no network I/O.
        if any(request[k] is not None for k in ("config","key","put","expected","range")):
            reject("INVALID_CONTENT")
        ident=secrets.token_hex(16)
        send({"key":f"objects/v1/{ident[:2]}/{ident}","sha256":"0"*64,"size":0})
        return
    p=Provider(request["config"],request["timeout_ms"])
    try:
        if op=="ready":
            p.ready();send();return
        k=valid_key(request["key"])
        if op=="put":stage_upload(p,k,request["put"])
        elif op=="stat":send(p.head(k))
        elif op=="delete":
            # Parent acknowledges the precise point after which outcome may
            # be unknown. No provider mutation before C.
            send()
            if read_frame(1)!=b"C":reject("INVALID_CONTENT")
            p.delete(k);send()
        else:
            exp=request["expected"]
            exact_keys(exp,("key","size","sha256"))
            if exp["key"]!=k:reject("CORRUPT")
            integer(exp["size"],0,CAP,"CORRUPT");valid_sha(exp["sha256"],"CORRUPT")
            with p.open(k,exp,request["range"]) as stream:
                send(exp)
                while True:
                    p.guard()
                    f=read_frame(5)
                    if len(f)!=5 or f[:1]!=b"R":reject("INVALID_CONTENT")
                    want=integer(struct.unpack(">I",f[1:])[0],1,p.chunk,"INVALID_RANGE")
                    data=stream.read(want)
                    if not data:
                        write_frame(b"E")
                        return
                    write_frame(b"D",data)
                    if stream.finished:return
    finally:
        p.client.close()

def main():
    try:run()
    except Refusal as e:
        try:error(e.code)
        except (BrokenPipeError,OSError):pass
    except EOFError:
        # Parent closed/cancelled before commit. No traceback or stdout noise.
        pass
    except OSError as e:
        try:error("RESOURCE_EXHAUSTED" if e.errno in (errno.ENOSPC,errno.EDQUOT,errno.EMFILE,errno.ENFILE) else "UNAVAILABLE")
        except (BrokenPipeError,OSError):pass
    except Exception:
        try:error("UNAVAILABLE")
        except (BrokenPipeError,OSError):pass

if __name__=="__main__":
    main()
