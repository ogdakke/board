#!/usr/bin/env python3
"""Required C2 live cases using the actual listener and signed A2 fixture.
Never points at a real service, loads real Google accounts, or prints proofs.
"""
import argparse
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / 'tests/perf'))
import bench


def invited_member(owner, port, base):
    workspace = base.rsplit('/', 1)[-1]
    invite = owner.json_call('/api/invitations/issue', 'POST', {
        'workspaceId': workspace, 'role': 'member', 'email': 'member@example.invalid',
    })
    member = bench.Browser(port)
    session = member.json_call('/api/session')
    assert session['state'] == 'signedOut'
    member.csrf = session['csrf']
    started = member.json_call('/auth/google/start', 'POST', {
        'enrollment': 'invite', 'token': invite['token'], 'workspaceId': workspace,
    })
    auth = urlsplit(started['authorizationUrl'])
    assert auth.scheme == 'https' and auth.hostname == 'accounts.google.com'
    state = parse_qs(auth.query)['state'][0]
    status, _, headers = member.call('/auth/google/callback?' + urlencode({'state': state, 'code': 'member'}))
    assert status == 303 and any(k.lower() == 'location' and v == '/board/workspaces' for k,v in headers)
    established = member.json_call('/api/session')
    assert established['state'] == 'signedIn'
    assert len(established['workspaces']) == 1 and established['workspaces'][0]['apiBase'] == base
    member.csrf = established['csrf']
    actual_owner = owner.json_call('/api/session')
    assert actual_owner['actor']['id'] != established['actor']['id']
    return member


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=pathlib.Path)
    p.add_argument('google_venv', type=pathlib.Path)
    p.add_argument('revision')
    p.add_argument('scratch', type=pathlib.Path)
    a = p.parse_args()
    binary = a.binary.resolve()
    a.scratch.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch.resolve(), prefix='c2-fixture-') as pack, tempfile.TemporaryDirectory(dir=a.scratch.resolve(), prefix='c2-data-') as data:
        provider, root = pathlib.Path(pack), pathlib.Path(data)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=a.google_venv.resolve(), revision=a.revision), provider)
        port = bench.free_port()
        browser = bench.Browser(port)
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(root),
               'LD_LIBRARY_PATH': os.environ.get('LD_LIBRARY_PATH',''),
               'BOARD_DATA_DIR': str(root/'data'), 'BOARD_BIND':'127.0.0.1', 'BOARD_PORT':str(port),
               'BOARD_PUBLIC_URL':browser.origin, 'BOARD_AUTH_PROVIDER_ROOT':str(provider),
               'BOARD_GOOGLE_CLIENT_ID':'perf-fixture.apps.googleusercontent.com',
               'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),
               'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32), 'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),
               'BOARD_DB_DRIVER':'sqlite', 'BOARD_STORAGE_DRIVER':'local', 'BOARD_MODE':'single',
               'BOARD_MIGRATIONS':'auto', 'BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'8'}
        bench.operator(binary, 'migrate', root, env, 60)
        proof = bench.operator(binary, 'bootstrap-owner', root, env, 60).decode().strip()
        with bench.process([binary, 'serve'], root, env, port, 60, grace=25) as (proc,*_):
            base,_ = browser.login(proof, 60)
            member = invited_member(browser, port, base)
            file = root/'c2-fixture.json'
            file.write_text(json.dumps({'url':browser.origin+base, 'origin':browser.origin,
                'actors':[{'cookie':b.headers()['Cookie'],'csrf':b.csrf} for b in (browser,member)]}))
            # Deleted during the scope cleanup. No user account material, only
            # freshly generated disposable sessions. Do not print this file.
            result = subprocess.run(['node','--test','--test-reporter=tap',str(repo/'tests/c2/http.test.mjs')],
                env={'PATH':env['PATH'],'HOME':str(root),'BOARD_C2_FIXTURE':str(file),'BOARD_C2_REQUIRE_LIVE':'1'},
                capture_output=True,text=True,timeout=120)
            print(result.stdout,end='')
            if result.returncode or '# pass 2' not in result.stdout or '# skipped 0' not in result.stdout:
                raise RuntimeError('required real C2 tests failed or skipped')
        assert proc.returncode == 0
        print('Q1 C2 real listener: 2 passed, 0 skipped; SQLite/local synthetic signed actor fixture only')

if __name__ == '__main__':
    run()
