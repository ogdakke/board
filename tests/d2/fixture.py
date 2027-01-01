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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "perf"))
import bench

def run(args,**kw):
    return subprocess.run([str(x) for x in args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kw)


READY_TIMEOUT_SECONDS = 15.0
READY_CONNECT_TIMEOUT_SECONDS = 2
READY_RETRY_SECONDS = 0.1

def _retryable_startup(error):
    """Retry only the own postmaster's pre-readiness outcomes.
    psycopg's connect-time exception may not retain SQLSTATE for FATAL,
    so recognize the precise C-locale server message as well. A TLS error,
    password failure, protocol failure or generic timeout is not startup.
    """
    state=getattr(error,"sqlstate",None)
    primary=getattr(getattr(error,"diag",None),"message_primary",None)
    lines=str(error).splitlines()
    startup={"the database system is starting up",
             "the database system is not yet accepting connections"}
    # A connection refused before the owned process binds has no SQLSTATE.
    # Do not retry every OperationalError/function timeout.
    if state is None and any(line.rstrip().endswith("Connection refused") for line in lines):
        return True
    if state not in (None,"57P03"):
        return False
    if primary in startup:
        return True
    return any(line.rstrip().endswith("FATAL:  "+msg) for line in lines for msg in startup)

def _wait_ready(srv,cfg,data,timeout=READY_TIMEOUT_SECONDS):
    """Actual authenticated SQL readiness, never just TCP port acceptance."""
    import psycopg
    deadline=time.monotonic()+timeout
    expected=(180007,str(Path(data).resolve()),cfg["user"],cfg["database"],True,True,False)
    while True:
        if srv.poll() is not None:
            raise RuntimeError("disposable PostgreSQL failed startup")
        if time.monotonic()>=deadline:
            raise RuntimeError("disposable PostgreSQL authenticated readiness timeout")
        try:
            db=psycopg.connect(host=cfg["host"],hostaddr=cfg["hostaddr"],port=cfg["port"],
                dbname=cfg["database"],user=cfg["user"],password=cfg["password"],
                sslmode="verify-full",sslrootcert=cfg["ca"],channel_binding="require",gssencmode="disable",
                connect_timeout=READY_CONNECT_TIMEOUT_SECONDS,autocommit=True,
                options="-c statement_timeout=1000 -c lock_timeout=1000")
        except psycopg.OperationalError as error:
            if not _retryable_startup(error):
                # Never print exception details or credentials; only the
                # sanitized failure class is exposed by this fixture.
                raise RuntimeError("disposable PostgreSQL authenticated readiness rejected") from None
            left=deadline-time.monotonic()
            if left>0:time.sleep(min(READY_RETRY_SECONDS,left))
            continue
        except psycopg.Error:
            raise RuntimeError("disposable PostgreSQL authenticated readiness rejected") from None
        try:
            with db:
                row=db.execute("""SELECT current_setting('server_version_num')::int,
                    current_setting('data_directory'),current_user,current_database(),
                    (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()),
                    (SELECT rolpassword LIKE 'SCRAM-SHA-256$%' FROM pg_authid
                     WHERE rolname=current_user),pg_is_in_recovery()""").fetchone()
        except psycopg.Error:
            # Successful TLS+SCRAM connection followed by a failed SQL query
            # is not an allowed startup retry.
            raise RuntimeError("disposable PostgreSQL readiness query failed") from None
        # PostgreSQL may normalize a local path differently; compare the
        # resolved data directory exactly, never merely a matching suffix.
        if row is not None and len(row)==7:
            row=(row[0],str(Path(row[1]).resolve()),*row[2:])
        if row!=expected:
            raise RuntimeError("disposable PostgreSQL readiness identity mismatch")
        if srv.poll() is not None:
            raise RuntimeError("disposable PostgreSQL failed startup")
        if time.monotonic()>=deadline:
            raise RuntimeError("disposable PostgreSQL authenticated readiness timeout")
        return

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
        port=bench.free_port()
        cfg=dict(host="plasma.test",hostaddr="127.0.0.1",port=port,database="postgres",user="d2fixture",password=password,ca=str(ca),statement_ms=5000,lock_ms=3500,transaction_ms=12000)
        with (root/"server.log").open("w+b") as log:
            srv=subprocess.Popen([base/"bin/postgres","-D",data,"-h","127.0.0.1","-p",str(port),"-k","","-c","ssl=on","-c",f"ssl_cert_file={crt}","-c",f"ssl_key_file={key}","-c","ssl_min_protocol_version=TLSv1.2","-c","password_encryption=scram-sha-256"],env=server_env,stdout=log,stderr=log)
            try:
                _wait_ready(srv,cfg,data)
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
