"""One-shot actual listener attachment conformance (no restart or external credentials)."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import quote

MAX_FILE=100*1024*1024

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--repo",required=True,type=Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--venv",required=True,type=Path)
    parser.add_argument("--scratch",required=True,type=Path)
    a=parser.parse_args()
    repo=a.repo.resolve()
    binary=a.binary.resolve()
    assert subprocess.check_output(["git","-C",repo,"rev-parse","HEAD"],text=True).strip()==a.revision
    assert not subprocess.check_output(["git","-C",repo,"status","--porcelain"],text=True).strip()
    sys.path.insert(0,str(repo/"tests/perf"))
    import bench
    os.umask(0o077)
    a.scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="attachment-parity-") as raw:
        root=Path(raw);providers=root/"providers";providers.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.venv.resolve(),revision=a.revision),providers)
        port=bench.free_port()
        browser=bench.Browser(port)
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
             "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
             "BOARD_DATA_DIR":str(root/"data"),"BOARD_DB_DRIVER":"sqlite",
             "BOARD_STORAGE_DRIVER":"local","BOARD_MODE":"single","BOARD_BIND":"127.0.0.1",
             "BOARD_PORT":str(port),"BOARD_PUBLIC_URL":browser.origin,
             "BOARD_AUTH_PROVIDER_ROOT":str(providers),"BOARD_MCP_ENABLED":"false",
             "BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
             "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
             "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
             "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_MIGRATIONS":"auto",
             "BLOOD_WORKERS":"5"}
        bench.operator(binary,"migrate",root,env,60)
        proof=bench.operator(binary,"bootstrap-owner",root,env,60).decode().strip()
        with bench.process([binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
            base,_=browser.login(proof,60)
            browser.json_call(base+"/channels","POST",{"path":"integration"})
            route=base+"/attachments"
            headers={**browser.headers(True),"Content-Type":"application/octet-stream",
                     "X-Board-Channel":"integration","X-Board-Filename":"large.bin"}
            # Exact cap+1 is refused from the HTTP head alone; do not send the
            # oversized body or retry after an unknown response.
            connection=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
            try:
                connection.request("POST",route,headers={**headers,"Content-Length":str(MAX_FILE+1)})
                refusal=connection.getresponse()
                assert refusal.status==413,("oversize HTTP head",refusal.status)
            finally:connection.close()
            db=root/"data/board.sqlite3"
            with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as dbconn:
                assert dbconn.execute("SELECT COUNT(*) FROM attachments").fetchone()==(0,)
            payload=bytes(range(256))*(MAX_FILE//256)
            expected=hashlib.sha256(payload).hexdigest()
            def upload(data,name):
                st,raw,_=bench.request(port,route,"POST",data,{**headers,"X-Board-Filename":quote(name,safe="")},30)
                assert st==201,("upload",st)
                info=json.loads(raw)["attachment"];assert info["size"]==len(data)
                return info
            large=upload(payload,"large.bin")
            message=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"attachment parity",
                "id":"large-attachment","attachments":[large["id"]]})["message"]
            assert message["attachments"]==[large]
            st,back,heads=bench.request(port,route+"/"+large["id"],headers=browser.headers(),timeout=30)
            heads={k.lower():v for k,v in heads}
            assert st==200 and len(back)==MAX_FILE and hashlib.sha256(back).hexdigest()==expected
            assert heads["accept-ranges"]=="bytes"
            del payload,back
            data=b"conformance: task file 0123456789\n"
            small=upload(data,"task.txt")
            task=browser.json_call(base+"/tasks","POST",{"channel":"integration","text":"task with file",
                "id":"task-attachment","attachments":[small["id"]]})["task"]
            assert task["attachments"]==[small] and task["task"]["state"]=="ready"
            assert browser.json_call(base+"/messages/"+task["id"])["message"]["attachments"]==[small]
            for range_,start,end in (("bytes=0-1",0,1),("bytes=5-",5,len(data)-1),("bytes=-3",len(data)-3,len(data)-1)):
                st,back,heads=bench.request(port,route+"/"+small["id"],headers={**browser.headers(),"Range":range_})
                heads={k.lower():v for k,v in heads}
                assert st==206 and back==data[start:end+1]
                assert heads["content-range"]==f"bytes {start}-{end}/{len(data)}"
                assert heads["content-length"]==str(len(back))
            st,raw,heads=bench.request(port,route+"/"+small["id"],headers={**browser.headers(),"Range":f"bytes={len(data)}-"})
            assert st==416 and json.loads(raw)["error"]["code"]=="range_not_satisfiable"
            assert dict((k.lower(),v) for k,v in heads)["content-range"]==f"bytes */{len(data)}"
            st,raw,_=bench.request(port,route,"POST",b"fixture",{**headers,"X-Board-Filename":".conformance"})
            assert st==400 and json.loads(raw)["error"]["code"]=="invalid_attachment"
        assert proc.returncode==0
    print(json.dumps({"productSha":a.revision,"bytes":MAX_FILE,"uploadDownload":"pass",
        "capPlusOneNoMutation":"pass","rangeForms":"pass","dotfileRejection":"pass","taskRootAttachment":"pass"}))

if __name__=="__main__":
    main()
