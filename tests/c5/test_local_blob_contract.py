"""C5 contract feasibility model on real POSIX filesystem, not Board driver.

Uses stdlib os's dirfd/no-follow ops and hashlib over bounded chunks. A single
fixed-length frame holds metadata+bytes, hard-link publication is create-only.
Run: python3 -m unittest discover -s tests/c5 -p test_local_blob_contract.py -v
"""
import concurrent.futures
import errno
import hashlib
import io
import os
import re
import secrets
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

CHUNK = 64 * 1024
LIMIT = 25 * 1024 * 1024
FRAME = struct.Struct(">8sQ32s")
MAGIC = b"BOARDv1\0"
KEY = re.compile(r"objects/v1/([0-9a-f]{2})/([0-9a-f]{32})", re.ASCII)


class BlobError(Exception):
    pass


def fail(code):
    raise BlobError(code)


def canonical_parts(key):
    m = KEY.fullmatch(key) if isinstance(key, str) else None
    if not m or m[1] != m[2][:2]:
        fail("INVALID_KEY")
    return ("objects", "v1", m[1], m[2])


def validate_range(size, offset, length):
    if (type(offset) is not int or type(length) is not int or
            offset < 0 or length <= 0 or offset >= size or length > size-offset):
        fail("INVALID_RANGE")
    return offset, length


def write_all(fd, b):
    with memoryview(b) as v:
        while v:
            n = os.write(fd, v)
            if n <= 0:
                fail("UNAVAILABLE")
            v = v[n:]


def read_exact(fd, length):
    buf = bytearray()
    while len(buf) < length:
        x = os.read(fd, length-len(buf))
        if not x:
            fail("CORRUPT")
        buf.extend(x)
    return bytes(buf)


class Model:
    def __init__(self, path):
        self.path = path
        self.root = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        st = os.fstat(self.root)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            os.close(self.root)
            fail("FORBIDDEN")

    def close(self):
        os.close(self.root)

    def directory(self, key, create=False):
        a,b,c,name = canonical_parts(key)
        fd = os.dup(self.root)
        try:
            for part in (a,b,c):
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=fd)
                        os.fsync(fd)
                    except FileExistsError:
                        pass
                try:
                    child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    fail("NOT_FOUND")
                except OSError as err:
                    if err.errno in (errno.ELOOP, errno.ENOTDIR):
                        fail("FORBIDDEN")
                    raise
                os.close(fd)
                fd = child
                st = os.fstat(fd)
                if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
                    fail("FORBIDDEN")
            return fd,name
        except BaseException:
            os.close(fd)
            raise

    def put(self, key, source, declared=None, digest=None, limit=LIMIT):
        if declared is not None and (declared < 0 or declared > limit):
            fail("LIMIT_EXCEEDED")
        d,name = self.directory(key, True)
        tmp = ".stage-"+secrets.token_hex(16)
        f = None
        try:
            f = os.open(tmp, os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,
                        0o600, dir_fd=d)
            write_all(f, bytes(FRAME.size))
            sha = hashlib.sha256()
            seen=0
            while True:
                block = source.read(CHUNK)
                if block == b"":
                    break
                if not isinstance(block, bytes) or len(block) > CHUNK:
                    fail("INVALID_CONTENT")
                seen += len(block)
                if seen > limit:
                    fail("LIMIT_EXCEEDED")
                sha.update(block)
                write_all(f, block)
            if ((declared is not None and declared!=seen) or
                    (digest is not None and digest!=sha.hexdigest())):
                fail("INVALID_CONTENT")
            os.lseek(f,0,os.SEEK_SET)
            write_all(f,FRAME.pack(MAGIC,seen,sha.digest()))
            os.fsync(f)
            os.close(f)
            f=None
            try:
                # Single file for metadata and bytes, atomically publish only
                # if absent. Never overwrite or follow a target.
                os.link(tmp,name,src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
            except FileExistsError:
                fail("ALREADY_EXISTS")
            os.fsync(d)
            return (seen, sha.hexdigest())
        finally:
            if f is not None:
                os.close(f)
            try:
                os.unlink(tmp,dir_fd=d)
                os.fsync(d)
            except FileNotFoundError:
                pass
            finally:
                os.close(d)

    def open(self, key, expected=None, rng=None):
        d,name = self.directory(key)
        fd=None
        try:
            try:
                fd=os.open(name,os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK,dir_fd=d)
            except FileNotFoundError:
                fail("NOT_FOUND")
            except OSError as err:
                if err.errno==errno.ELOOP:
                    fail("CORRUPT")
                raise
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o600:
                fail("CORRUPT")
            magic,size,sha=FRAME.unpack(read_exact(fd,FRAME.size))
            if magic!=MAGIC or st.st_size!=FRAME.size+size:
                fail("CORRUPT")
            info=(size,sha.hex())
            if expected is not None and expected!=info:
                fail("CORRUPT")
            off,length=(0,size) if rng is None else validate_range(size,*rng)
            os.lseek(fd,FRAME.size+off,os.SEEK_SET)
            return info,fd,length
        except BaseException:
            if fd is not None:
                os.close(fd)
            raise
        finally:
            os.close(d)

    def read(self,key,expected,rng=None):
        info,fd,length=self.open(key,expected,rng)
        try:
            remaining=length
            sha=hashlib.sha256()
            while remaining:
                b=os.read(fd,min(CHUNK,remaining))
                if not b:
                    fail("CORRUPT")
                remaining-=len(b)
                sha.update(b)
                yield b
            if rng is None and (os.read(fd,1) or sha.hexdigest()!=info[1]):
                fail("CORRUPT")
        finally:
            os.close(fd)

    def stat(self,key):
        info,fd,_=self.open(key)
        os.close(fd)
        return info

    def delete(self,key):
        try:
            d,name=self.directory(key)
        except BlobError as err:
            if str(err)=="NOT_FOUND":
                return
            raise
        try:
            try:
                os.unlink(name,dir_fd=d)
                os.fsync(d)
            except FileNotFoundError:
                pass
        finally:
            os.close(d)


def new_key():
    ident=secrets.token_hex(16)
    return f"objects/v1/{ident[:2]}/{ident}"


class BrokenReader:
    def __init__(self):
        self.step=0
    def read(self,n):
        self.step+=1
        if self.step==1:
            return b"partial"
        raise BlobError("CANCELLED")


class BoundReader(io.BytesIO):
    def read(self,n):
        if not 0<n<=CHUNK:
            raise AssertionError("unbounded read")
        return super().read(n)


@unittest.skipUnless(os.name=="posix" and hasattr(os,"O_NOFOLLOW"), "POSIX dirfd required")
class LocalContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Model(self.temp.name)
    def tearDown(self):
        self.store.close()
        self.temp.cleanup()
    def expect(self, code, fn, *args, **kwargs):
        with self.assertRaisesRegex(BlobError, "^"+code+"$"):
            fn(*args,**kwargs)
    def test_roundtrip_binary_chunking_restart_range_delete(self):
        key=new_key()
        payload=bytes(range(256))*1000
        info=self.store.put(key,BoundReader(payload),declared=len(payload),
                            digest=hashlib.sha256(payload).hexdigest())
        self.assertEqual(info,self.store.stat(key))
        # Close and reopen root, no process-local inventory.
        self.store.close(); self.store=Model(self.temp.name)
        self.assertEqual(payload,b"".join(self.store.read(key, info)))
        self.assertEqual(payload[65533:65539],b"".join(self.store.read(key,info,(65533,6))))
        self.store.delete(key);self.store.delete(key)
        self.expect("NOT_FOUND",self.store.stat,key)
    def test_empty_binary(self):
        key=new_key(); info=self.store.put(key,io.BytesIO(b""),declared=0)
        self.assertEqual((0,hashlib.sha256(b"").hexdigest()),info)
        self.assertEqual(b"",b"".join(self.store.read(key,info)))
        self.expect("INVALID_RANGE",list,self.store.read(key,info,(0,1)))
    def test_traversal_and_noncanonical(self):
        k=new_key()
        for bad in ["../secret","/tmp/x",k+"\n",k.replace("objects","Objects"),
                    k.replace("/","%2f"),k.replace("/","\\"),k[:-1]+"ｅ",
                    k+"\0", k.replace(k.split("/")[2],"xx",1),
                    "objects/v1/00/"+"a"*32]:
            self.expect("INVALID_KEY",self.store.put,bad,io.BytesIO(b"x"))
    def test_symlink_component_and_committed_object(self):
        k=new_key();target=Path(self.temp.name)/"objects"
        outside=tempfile.TemporaryDirectory()
        try:
            target.symlink_to(outside.name,target_is_directory=True)
            self.expect("FORBIDDEN",self.store.put,k,io.BytesIO(b"x"))
            self.assertEqual([],os.listdir(outside.name))
            target.unlink()
            d,name=self.store.directory(k,True)
            try:
                os.symlink("/dev/null",name,dir_fd=d)
                self.expect("CORRUPT",self.store.stat,k)
                self.expect("ALREADY_EXISTS",self.store.put,k,io.BytesIO(b"x"))
            finally:
                os.close(d)
        finally:
            outside.cleanup()
    def test_limit_checksum_length_cancel_and_no_partial(self):
        for code,reader,kwargs in [
            ("LIMIT_EXCEEDED",io.BytesIO(b"123456"),{"limit":5}),
            ("INVALID_CONTENT",io.BytesIO(b"123"),{"declared":4}),
            ("INVALID_CONTENT",io.BytesIO(b"123"),{"digest":"0"*64}),
            ("CANCELLED",BrokenReader(),{})]:
            key=new_key()
            self.expect(code,self.store.put,key,reader,**kwargs)
            self.expect("NOT_FOUND",self.store.stat,key)
            self.assertFalse(list(Path(self.temp.name).glob("**/.stage-*")))
        key=new_key();info=self.store.put(key,io.BytesIO(b"12345"),limit=5)
        self.assertEqual(5,info[0])
    def test_race_duplicate_create(self):
        key=new_key()
        barrier=threading.Barrier(2)
        def attempt(data):
            barrier.wait(timeout=3)
            try:return ("ok",self.store.put(key,io.BytesIO(data)))
            except BlobError as e:return (str(e),None)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            a,b=[f.result(timeout=5) for f in [pool.submit(attempt,b"A"),pool.submit(attempt,b"B")]]
        self.assertEqual(["ALREADY_EXISTS","ok"],sorted([a[0],b[0]]))
        info=next(x[1] for x in (a,b) if x[0]=="ok")
        got=b"".join(self.store.read(key,info))
        self.assertIn(got,(b"A",b"B"))
        self.assertEqual(info[1],hashlib.sha256(got).hexdigest())
    def test_corruption_and_wrong_expected(self):
        key=new_key();info=self.store.put(key,io.BytesIO(b"abc"))
        self.expect("CORRUPT",list,self.store.read(key,(4,info[1])))
        p=Path(self.temp.name)/key
        with open(p,"r+b") as f:
            f.seek(FRAME.size)
            f.write(b"z")
            f.flush(); os.fsync(f.fileno())
        self.expect("CORRUPT",list,self.store.read(key,info))
    def test_range_bounds(self):
        key=new_key();info=self.store.put(key,io.BytesIO(b"abc"))
        for r in [(-1,1),(3,1),(0,0),(1,3),(2,2**64),(True,1)]:
            self.expect("INVALID_RANGE",list,self.store.read(key,info,r))
    def test_interrupted_staging_invisible(self):
        key=new_key()
        d,_=self.store.directory(key,True); os.close(d)
        # Child dies before publication; durable staged bytes do not become key.
        p=Path(self.temp.name)/Path(key).parent/".stage-dead"
        code="import os,sys; f=os.open(sys.argv[1],os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.write(f,b'partial'); os.fsync(f); os._exit(3)"
        result=subprocess.run([sys.executable,"-c",code,str(p)],check=False)
        self.assertEqual(3,result.returncode)
        self.assertTrue(p.exists())
        self.store.close();self.store=Model(self.temp.name)
        self.expect("NOT_FOUND",self.store.stat,key)
        self.assertEqual(b"partial",p.read_bytes())


if __name__=="__main__":
    unittest.main()
