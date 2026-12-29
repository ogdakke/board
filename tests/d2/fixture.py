#!/usr/bin/env python3
"""Disposable real PG 18.7 TLS/SCRAM server, actual native Blood→libpq tests."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

def run(args,**kw):
    return subprocess.run([str(x) for x in args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kw)

@contextlib.contextmanager
def cluster(base):
    base=Path(base).resolve()
    server_env=os.environ.copy()
    server_env["LD_LIBRARY_PATH"]=str(base/"lib")
    version=subprocess.check_output([base/"bin/postgres","--version"],env=server_env,text=True).strip()
    if "18.7" not in version:
        raise RuntimeError("expected pinned PostgreSQL 18.7")
    with tempfile.TemporaryDirectory(prefix="d2-pg-") as rootdir:
        root=Path(rootdir);data=root/"data"
        password=secrets.token_urlsafe(36)
        pwfile=root/"pw";pwfile.write_text(password+"\n");pwfile.chmod(0o600)
        run([base/"bin/initdb","-D",data,"-U","d2fixture","--auth-host=scram-sha-256","--auth-local=reject","--encoding=UTF8","--locale=C",f"--pwfile={pwfile}"],env=server_env)
        pwfile.unlink()
        ca=root/"ca.crt";cakey=root/"ca.key";key=root/"server.key";csr=root/"server.csr";crt=root/"server.crt"
        run(["openssl","req","-new","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=D2 disposable CA","-keyout",cakey,"-out",ca])
        run(["openssl","req","-new","-newkey","rsa:2048","-nodes","-subj","/CN=plasma.test","-keyout",key,"-out",csr])
        ext=root/"extensions";ext.write_text("subjectAltName=DNS:plasma.test,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n")
        run(["openssl","x509","-req","-in",csr,"-CA",ca,"-CAkey",cakey,"-CAcreateserial","-days","1","-extfile",ext,"-out",crt])
        key.chmod(0o600)
        (data/"pg_hba.conf").write_text("hostssl all all 127.0.0.1/32 scram-sha-256\nhostnossl all all 127.0.0.1/32 reject\n")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        cfg=dict(host="plasma.test",hostaddr="127.0.0.1",port=port,database="postgres",user="d2fixture",password=password,ca=str(ca),statement_ms=5000,lock_ms=3500,transaction_ms=12000)
        with (root/"server.log").open("w+b") as log:
            srv=subprocess.Popen([base/"bin/postgres","-D",data,"-h","127.0.0.1","-p",str(port),"-k","","-c","ssl=on","-c",f"ssl_cert_file={crt}","-c",f"ssl_key_file={key}","-c","ssl_min_protocol_version=TLSv1.2","-c","password_encryption=scram-sha-256"],env=server_env,stdout=log,stderr=log)
            try:
                for _ in range(100):
                    if srv.poll() is not None:
                        # Synthetic server config only; never output password/logged requests.
                        raise RuntimeError("disposable PostgreSQL failed startup")
                    try:
                        with socket.create_connection(("127.0.0.1",port),.15):break
                    except OSError:time.sleep(.1)
                else:raise RuntimeError("fixture startup timeout")
                yield cfg,data
            finally:
                srv.terminate()
                try:srv.wait(timeout=10)
                except subprocess.TimeoutExpired:srv.kill();srv.wait(timeout=5)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--pg-native",required=True)
    parser.add_argument("--binary",required=True)
    parser.add_argument("--smoke-only",action="store_true")
    args=parser.parse_args()
    binary=Path(args.binary).resolve()
    with cluster(args.pg_native) as (cfg,data):
        def invoke(action,**extra):
            p=subprocess.run([binary],input=json.dumps(dict(cfg,action=action,**extra)),capture_output=True,text=True,timeout=20)
            if p.returncode!=0:raise RuntimeError(f"Native {action} failed (exit {p.returncode}; no credential output)")
            if cfg["password"] in p.stdout+p.stderr:raise RuntimeError("Credential leak")
            return p.stdout.strip()
        if args.smoke_only:
            got=invoke("smoke")
            print("native TLS smoke:",got)
            if got!="OK":raise SystemExit(1)
            assert invoke("smoke",host="wrong.test")=="CONNECTION"
            assert invoke("smoke",password="wrong-password")=="CONNECTION"
        else:
            from native_tests import suite
            suite(binary,cfg,data,invoke)
if __name__=="__main__":main()
