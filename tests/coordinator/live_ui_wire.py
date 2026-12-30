#!/usr/bin/env python3
"""Exercise the actual listener and built static web app, never real Google or production."""
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
from types import SimpleNamespace
sys.path.insert(0,str(pathlib.Path(__file__).parents[1]/"perf"))
import bench

repo=pathlib.Path(__file__).parents[2].resolve()
binary=pathlib.Path(sys.argv[1]).absolute()
venv=pathlib.Path(sys.argv[2]).absolute()
revision=sys.argv[3]
scratch=pathlib.Path(sys.argv[4]).resolve()
os.umask(0o077)
with tempfile.TemporaryDirectory(dir=scratch,prefix="plasma-browser-provider-") as raw, tempfile.TemporaryDirectory(dir=scratch,prefix="plasma-browser-data-") as data:
    provider=pathlib.Path(raw);root=pathlib.Path(data)
    bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=venv,revision=revision),provider)
    # Copy a real built UI, not the mock fixtures. Trust preflight checks owner-only
    # installation; user content is never loaded from this tree.
    import shutil
    web=root/"web"
    shutil.copytree(repo/"web/dist",web,symlinks=False)
    port=bench.free_port()
    origin=f"http://127.0.0.1:{port}"
    env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
        "BOARD_DATA_DIR":str(root/"data"),"BOARD_DB_DRIVER":"sqlite",
        "BOARD_STORAGE_DRIVER":"local","BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),
        "BOARD_PUBLIC_URL":origin,"BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_WEB_ROOT":str(web),
        "BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com","BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
        "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),"BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),
        "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8"}
    from oidc_accounts import verify_identities, ISSUER
    env["BOARD_OIDC_PROVIDERS"]=json.dumps([{"id":"staff","issuer":ISSUER,"clientId":"staff-fixture","clientSecret":secrets.token_urlsafe(32)}])
    bench.operator(binary,"migrate",root,env,60)
    proof=bench.operator(binary,"bootstrap-owner",root,env,60)
    with bench.process([binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
        subprocess.run(["node",str(repo/"tests/coordinator/live-ui-wire.mjs"),origin],input=proof,timeout=120,check=True)
        verify_identities(bench.Browser,port)
    assert proc.returncode==0
