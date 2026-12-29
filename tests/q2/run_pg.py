#!/usr/bin/env python3
"""Create and destroy our own loopback-only PG cluster, then run Q2 suite.
Requires pinned PostgreSQL distribution and psycopg dependency; never takes DSN.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--pg-native",type=Path,required=True,help="PostgreSQL distribution root containing bin/ and lib/")
    args=parser.parse_args()
    base=args.pg_native.resolve()
    env=os.environ.copy()
    # Loader paths scoped to the child server; no installation/system changes.
    env["LD_LIBRARY_PATH"]=str(base/"lib")+(":"+env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    pg=base/"bin"/"postgres"
    version=subprocess.check_output([pg,"--version"],env=env,text=True).strip()
    if "18.7" not in version:
        raise SystemExit("Expected pinned PostgreSQL 18.7 distribution")
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    with tempfile.TemporaryDirectory(prefix="q2-pg-") as path:
        root=Path(path)
        data=root/"data"
        subprocess.run([base/"bin"/"initdb","-D",data,"-U","q2fixture","--auth=trust","--encoding=UTF8","--locale=C"],env=env,check=True,stdout=subprocess.DEVNULL)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        dsn=f"host=127.0.0.1 port={port} dbname=postgres user=q2fixture sslmode=disable connect_timeout=3"
        (root/"fixture.json").write_text(json.dumps({"conninfo":conninfo_to_dict(dsn)}))
        with (root/"server.log").open("w+b") as log:
            server=subprocess.Popen([pg,"-D",data,"-h","127.0.0.1","-p",str(port),"-k",""],env=env,stdout=log,stderr=log)
            try:
                for i in range(50):
                    if server.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(log.read().decode(errors="replace"))
                    try:
                        with psycopg.connect(dsn) as db:
                            assert Path(db.execute("SHOW data_directory").fetchone()[0]).resolve()==data.resolve()
                        break
                    except psycopg.OperationalError:
                        time.sleep(.15)
                else:
                    raise RuntimeError("PostgreSQL fixture startup timeout")
                test_env=os.environ.copy()
                test_env.update(Q2_PG_FIXTURE_DIR=str(root),Q2_PG_DSN=dsn)
                print(version+" synthetic local cluster, D2 NOT_RUN",flush=True)
                return subprocess.run([sys.executable,str(Path(__file__).with_name("test_repository.py"))],env=test_env,timeout=120).returncode
            finally:
                server.terminate()
                try: server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

if __name__=="__main__":
    raise SystemExit(main())
