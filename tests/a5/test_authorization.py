"""Actual Authlib AS wire/DB tests; synthetic identities, disposable DB only."""
from __future__ import annotations

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import sys
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/auth/mcp"))
import authorization as m

VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
SESSION = hashlib.sha256(b"test-browser-session").hexdigest()
APPROVAL = hashlib.sha256(b"test-approval").hexdigest()
CLIENT = "dcr1-" + "a" * 180
OTHER = "dcr1-" + "b" * 180
REDIRECT = "http://127.0.0.1:8765/callback"
GRANT_ID = "fixture-grant"
NOW = 2000000000


def encoded(row):
    d = asdict(row)
    if "scopes" in d: d["scopes"] = sorted(d["scopes"])
    return json.dumps(d, sort_keys=True)


def decoded(cls, value):
    if value is None: return None
    d = json.loads(value)
    if "scopes" in d: d["scopes"] = frozenset(d["scopes"])
    if "redirect_uris" in d: d["redirect_uris"] = tuple(d["redirect_uris"])
    return cls(**d)


class Tx:
    def __init__(self, db): self.db = db
    def one(self, sql, args=()):
        row = self.db.execute(sql, args).fetchone()
        return row[0] if row else None
    @property
    def now(self): return self.one("SELECT now FROM clock")
    def client(self, client_id): return decoded(m.Client, self.one("SELECT data FROM clients WHERE id=?", (client_id,)))
    def current_grant(self, workspace_id, grant_id):
        grant=decoded(m.Grant, self.one("SELECT data FROM grants WHERE id=? AND active=1", (grant_id,)))
        return grant if grant and grant.workspace_id==workspace_id else None
    def consume_consent(self, *, session_digest, approval_digest, request_digest, client_id, scopes, resource):
        # Synthetic persisted one-use approval, session and minimum authz proof.
        row = self.db.execute("SELECT grant_id,approved FROM approvals WHERE approval=? AND session=? AND fingerprint=? AND client=? AND scope=? AND resource=? AND used=0 AND expires>?",(approval_digest,session_digest,request_digest,client_id," ".join(sorted(scopes)),resource,self.now)).fetchone()
        if not row or self.one("SELECT active FROM sessions WHERE digest=?", (session_digest,)) != 1:
            return None
        grant=self.current_grant("workspace-test",row[0])
        if row[1] and (grant is None or not grant.usable(self.now,scopes)): return None
        if self.db.execute("UPDATE approvals SET used=1 WHERE approval=? AND used=0", (approval_digest,)).rowcount != 1: return None
        return m.Consent(bool(row[1]),grant if row[1] else None)
    def save_code(self, code):
        self.db.execute("INSERT INTO codes(digest,client,used,data) VALUES(?,?,0,?)",(code.digest,code.client_id,encoded(code)))
        self.db.execute("INSERT INTO refresh_families(code,client,expiry,generation,revoked) VALUES(?,?,NULL,0,0)",(code.digest,code.client_id))
    def code(self, digest, client_id):
        row=self.db.execute("SELECT data,used FROM codes WHERE digest=? AND client=?",(digest,client_id)).fetchone()
        if row:
            from dataclasses import replace
            return replace(decoded(m.CodeRow,row[0]),consumed=bool(row[1]))
    def refresh_eligible(self,code_digest,client_id,issuer):
        return bool(self.one("SELECT count(*) FROM refresh_families f JOIN codes c ON c.digest=f.code WHERE f.code=? AND c.client=? AND f.expiry IS NULL AND f.revoked=0 AND c.used=0",(code_digest,client_id)))
    def consume_code_and_issue(self, code, token, refresh_digest):
        grant = self.current_grant(code.workspace_id,code.grant_id)
        if bool(refresh_digest)!=self.refresh_eligible(code.digest,code.client_id,token.issuer): return False
        if not grant or not grant.usable(self.now, token.scopes) or token.expires_at > grant.expires_at or not self.now < code.expires_at: return False
        if self.db.execute("UPDATE codes SET used=1 WHERE digest=? AND client=? AND used=0",(code.digest,code.client_id)).rowcount != 1: return False
        self.db.execute("INSERT INTO credentials(digest,client,code,revoked,data) VALUES(?,?,?,0,?)",(token.digest,token.client_id,code.digest,encoded(token)))
        if refresh_digest:
            expiry=min(self.now+m.REFRESH_TTL,grant.expires_at)
            self.db.execute("UPDATE refresh_families SET expiry=? WHERE code=? AND expiry IS NULL",(expiry,code.digest))
            row=m.RefreshRow(refresh_digest,code.client_id,code.digest,code.grant_id,code.actor_id,code.kind,code.workspace_id,code.on_behalf_of_user_id,token.audience,token.issuer,code.scopes,0,self.now,expiry,False,False,self.now)
            self.db.execute("INSERT INTO refresh_tokens(digest,code,generation,used,data) VALUES(?,?,0,0,?)",(refresh_digest,code.digest,encoded(row)))
        return True
    def refresh(self,digest,client_id):
        row=self.db.execute("SELECT t.data,t.used,f.generation,f.revoked FROM refresh_tokens t JOIN refresh_families f ON f.code=t.code WHERE t.digest=? AND f.client=?",(digest,client_id)).fetchone()
        if row:
            from dataclasses import replace
            old=decoded(m.RefreshRow,row[0]);return replace(old,consumed=bool(row[1]) or old.generation!=row[2],revoked=bool(row[3]),now=self.now)
    def rotate_refresh(self,old,token,refresh_digest):
        from dataclasses import replace
        row=self.refresh(old.digest,old.client_id)
        if row!=old or not row.is_refresh_token_active():return False
        grant=self.current_grant(row.workspace_id,row.grant_id)
        if not grant or not grant.usable(self.now,row.scopes) or token.expires_at>min(grant.expires_at,row.expires_at):return False
        if self.db.execute("UPDATE refresh_tokens SET used=1 WHERE digest=? AND used=0",(row.digest,)).rowcount!=1:return False
        assert self.db.execute("UPDATE refresh_families SET generation=generation+1 WHERE code=? AND generation=? AND revoked=0",(row.code_digest,row.generation)).rowcount==1
        new=replace(row,digest=refresh_digest,generation=row.generation+1,issued_at=self.now,now=self.now)
        self.db.execute("INSERT INTO refresh_tokens(digest,code,generation,used,data) VALUES(?,?,?,0,?)",(refresh_digest,row.code_digest,new.generation,encoded(new)))
        self.db.execute("INSERT INTO credentials(digest,client,code,revoked,data) VALUES(?,?,?,0,?)",(token.digest,token.client_id,row.code_digest,encoded(token)))
        return True
    def revoke_refresh(self,digest,client_id,issuer,audience):
        row=self.refresh(digest,client_id)
        if row and row.issuer==issuer and row.audience==audience:self.revoke_code_tokens(row.code_digest,client_id)
    def revoke_code_tokens(self, digest, client_id):
        if self.one("SELECT used FROM codes WHERE digest=? AND client=?",(digest,client_id)) == 1:
            self.db.execute("UPDATE refresh_families SET revoked=1 WHERE code=? AND client=?",(digest,client_id))
            self.db.execute("UPDATE credentials SET revoked=1 WHERE code=? AND client=?", (digest,client_id))
    def credential(self, digest):
        row=self.db.execute("SELECT data,revoked FROM credentials WHERE digest=?",(digest,)).fetchone()
        if row:
            from dataclasses import replace
            return replace(decoded(m.Credential,row[0]),revoked=bool(row[1]),now=self.now)
    def revoke_credential(self,digest,client_id):
        code=self.one("SELECT code FROM credentials WHERE digest=? AND client=?",(digest,client_id))
        if code:self.revoke_code_tokens(code,client_id)


class TestStore:
    def __init__(self, path):
        self.path=path
        with sqlite3.connect(path) as db:
            db.executescript("""
            PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
            CREATE TABLE clock(now INTEGER); INSERT INTO clock VALUES(2000000000);
            CREATE TABLE clients(id TEXT PRIMARY KEY,data TEXT NOT NULL);
            CREATE TABLE grants(id TEXT PRIMARY KEY,active INTEGER NOT NULL,data TEXT NOT NULL);
            CREATE TABLE sessions(digest TEXT PRIMARY KEY,active INTEGER NOT NULL);
            CREATE TABLE approvals(approval TEXT PRIMARY KEY,session TEXT,fingerprint TEXT,client TEXT,scope TEXT,resource TEXT,grant_id TEXT,expires INTEGER,approved INTEGER,used INTEGER);
            CREATE TABLE codes(digest TEXT PRIMARY KEY,client TEXT,used INTEGER,data TEXT NOT NULL);
            CREATE TABLE credentials(digest TEXT PRIMARY KEY,client TEXT,code TEXT,revoked INTEGER,data TEXT NOT NULL);
            CREATE TABLE refresh_families(code TEXT PRIMARY KEY,client TEXT,expiry INTEGER,generation INTEGER,revoked INTEGER);
            CREATE TABLE refresh_tokens(digest TEXT PRIMARY KEY,code TEXT,generation INTEGER,used INTEGER,data TEXT NOT NULL,UNIQUE(code,generation));
            """)
            for id in (CLIENT,OTHER):
                db.execute("INSERT INTO clients VALUES(?,?)",(id,encoded(m.Client(id,"Fixture",(REDIRECT,),frozenset({"board:read","task:read"})))))
            db.execute("INSERT INTO grants VALUES(?,1,?)",(GRANT_ID,encoded(m.Grant(GRANT_ID,"actor-test","agent","workspace-test",frozenset({"board:read","task:read"}),NOW+7200,"user-test"))))
            db.execute("INSERT INTO sessions VALUES(?,1)",(SESSION,))
    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield Tx(db)
            db.commit()
        except BaseException:
            db.rollback();raise
        finally: db.close()
    def execute(self,sql,args=()):
        with self.transaction() as tx:return tx.db.execute(sql,args).fetchall()
    def approve(self,preview,approval=APPROVAL,approved=True):
        with self.transaction() as tx:
            tx.db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,0)",(approval,SESSION,preview.request_digest,preview.client_id," ".join(sorted(preview.scopes)),preview.audience,GRANT_ID,tx.now+300,int(approved)))


class TestWire(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=TestStore(Path(self.temp.name)/"board-test.sqlite")
        self.config=m.Config("https://board.example.test")
        self.asrv=m.McpAuthorization(self.config,self.store)
    def params(self,**changes):
        p={"response_type":"code","client_id":CLIENT,"redirect_uri":REDIRECT,"scope":"board:read","state":"fixture-state","code_challenge":CHALLENGE,"code_challenge_method":"S256","resource":self.config.resource};p.update(changes);return urlencode(p)
    def issue_code(self, raw=None, approval=APPROVAL):
        raw=raw or self.params();preview=self.asrv.preview(raw);self.assertIsInstance(preview,m.AuthorizationPreview,preview)
        self.store.approve(preview,approval)
        response=self.asrv.authorize(raw,session_digest=SESSION,approval_digest=approval)
        self.assertEqual(response.status,303,response.body)
        loc=dict(response.headers)["Location"];dest=urlsplit(loc);self.assertEqual(dest.hostname,"127.0.0.1");self.assertEqual(dest.path,"/callback")
        q=parse_qs(dest.query);self.assertEqual(q["state"],["fixture-state"]);self.assertEqual(q["iss"],[self.config.origin]);self.assertEqual(dict(response.headers)["Cache-Control"],"no-store")
        return q["code"][0]
    def exchange(self,code,**changes):
        p={"grant_type":"authorization_code","client_id":CLIENT,"code":code,"redirect_uri":REDIRECT,"resource":self.config.resource,"code_verifier":VERIFIER};p.update(changes);return self.asrv.token(urlencode(p))
    def issue_token(self):
        code=self.issue_code();res=self.exchange(code);self.assertEqual(res.status,200,res.body);self.assertEqual(res.body["token_type"],"Bearer");self.assertIn("refresh_token",res.body);self.last_refresh=res.body["refresh_token"];self.assertEqual(dict(res.headers)["Cache-Control"],"no-store");return code,res.body["access_token"]
    def auth(self,tok,**kw): return self.asrv.authenticate("Bearer "+tok,expected_resource=self.config.resource,**kw)
    def bad(self,res,code=None):
        self.assertGreaterEqual(res.status,400);self.assertNotIn("access_token",res.body);self.assertNotIn("Location",dict(res.headers));
        if code:self.assertEqual(res.body["error"],code)
    def test_metadata_and_challenges(self):
        r=self.config.resource_metadata();a=self.config.as_metadata();self.assertEqual(r["resource"],self.config.resource);self.assertEqual(r["authorization_servers"],[a["issuer"]]);self.assertEqual(a["code_challenge_methods_supported"],["S256"]);self.assertEqual(a["registration_endpoint"],a["issuer"]+"/oauth/register");self.assertNotIn("introspection_endpoint",a);self.assertIn("refresh_token",a["grant_types_supported"]);self.assertEqual(self.config.metadata_url,"https://board.example.test/.well-known/oauth-protected-resource/mcp")
        x=self.asrv.authenticate(None,expected_resource=self.config.resource);self.assertEqual(x.error.status,401);self.assertIn(self.config.metadata_url,dict(x.error.headers)["WWW-Authenticate"])
        local=m.Config("http://127.0.0.1:8080",local_development=True);self.assertEqual(local.resource_metadata()["resource"],"http://127.0.0.1:8080/mcp")
        for origin in ["http://example.test","https://board.example.test/","https://user@board.example.test","https://board.example.test?x=1"]:
            with self.assertRaises(ValueError):m.Config(origin)
    def test_success_and_digests_not_raw(self):
        code,tok=self.issue_token();x=self.auth(tok);self.assertIsNotNone(x.principal,x.error);self.assertEqual(x.principal.actor_id,"actor-test");self.assertEqual(x.principal.on_behalf_of_user_id,"user-test");self.assertEqual(x.principal.scopes,frozenset({"board:read"}));self.assertEqual(x.principal.expires_at,NOW+3600)
        dump="\n".join(sqlite3.connect(self.store.path).iterdump());self.assertNotIn(code,dump);self.assertNotIn(tok,dump)
    def test_scope_and_google_or_other_audience_rejected(self):
        code,tok=self.issue_token();x=self.auth(tok,required_scopes=frozenset({"task:read"}));self.assertEqual(x.error.status,403);self.assertIn('scope="task:read"',dict(x.error.headers)["WWW-Authenticate"])
        for value in ("ya29.fake-google-token","eyJhbGciOiJub25lIn0.fake.fake","board_at_"+"x"*64): self.assertEqual(self.auth(value).error.status,401)
        self.assertEqual(self.asrv.authenticate("Bearer "+tok,expected_resource="https://other.invalid/mcp").error.status,401)
    def test_pkce_redirect_resource_and_client_binding(self):
        c=self.issue_code()
        for changes in ({"code_verifier":"a"*43},{"redirect_uri":"http://127.0.0.1:8765/other"},{"resource":"https://other.invalid/mcp"},{"client_id":OTHER}):self.bad(self.exchange(c,**changes))
        self.assertEqual(self.exchange(c).status,200)
    def test_required_fields_duplicate_unknown_registration(self):
        for raw in [self.params(code_challenge_method="plain"),self.params(resource="https://evil.invalid/mcp"),self.params(client_id="unknown"),self.params(redirect_uri=REDIRECT+"?state=evil"),self.params(scope="workspace:manage"),self.params(scope="board:read board:read"),self.params()+"&resource=x",self.params()+"&scope=board%3Aread",self.params()+"&client_secret=x",self.params().replace("&state=fixture-state", "")]:
            self.bad(self.asrv.preview(raw))
        c=self.issue_code();self.bad(self.asrv.token(urlencode({"grant_type":"refresh_token","client_id":CLIENT})),"invalid_request");self.assertEqual(self.exchange(c).status,200)
    def test_self_registered_loopback_port_and_ignored_parameters(self):
        dynamic="dcr1-"+"A"*160;https="https://app.example.invalid/callback"
        self.store.execute("INSERT INTO clients VALUES(?,?)",(dynamic,encoded(m.Client(dynamic,"App",(REDIRECT,https),frozenset({"board:read","task:read"})))))
        other=REDIRECT.replace("8765","49152")
        ok=self.asrv.preview(self.params(client_id=dynamic,redirect_uri=other));self.assertIsInstance(ok,m.AuthorizationPreview,ok)
        for uri in (other.replace("/callback","/other"),other.replace("127.0.0.1","localhost"),other.replace("127.0.0.1","127.0.0.1.evil.invalid"),other.replace("http:","https:"),https.replace(".invalid",".invalid:8443")):
            self.bad(self.asrv.preview(self.params(client_id=dynamic,redirect_uri=uri)))
        # A non-loopback HTTPS callback must match its registered URI exactly.
        self.assertIsInstance(self.asrv.preview(self.params(client_id=dynamic,redirect_uri=https)),m.AuthorizationPreview)
        # Code stays bound to the callback used, not merely to a loopback one.
        code=self.issue_code(self.params(client_id=dynamic,redirect_uri=other))
        self.bad(self.exchange(code,client_id=dynamic),"invalid_grant");self.assertEqual(self.exchange(code,client_id=dynamic,redirect_uri=other).status,200)
        # RFC 6749: unrecognized parameters are ignored; duplicates are not.
        ok=self.asrv.preview(self.params()+"&prompt=consent&audience=");self.assertIsInstance(ok,m.AuthorizationPreview,ok)
        self.bad(self.asrv.preview(self.params()+"&prompt=consent&prompt=none"))
        # Omitted scope defaults to board:read; explicit scopes are not broadened.
        raw=self.params(client_id=dynamic).replace("&scope=board%3Aread","");self.assertEqual(self.asrv.preview(raw).scopes,frozenset({"board:read"}))
        self.assertEqual(self.asrv.preview(self.params().replace("&scope=board%3Aread","")).scopes,frozenset({"board:read"}))
    def test_no_consent_or_csrf_bound_to_exact_request(self):
        raw=self.params();self.bad(self.asrv.authorize(raw,session_digest=SESSION,approval_digest=APPROVAL),"access_denied")
        self.store.approve(self.asrv.preview(raw));self.bad(self.asrv.authorize(self.params(state="changed"),session_digest=SESSION,approval_digest=APPROVAL));self.bad(self.asrv.authorize(raw,session_digest="b"*64,approval_digest=APPROVAL));self.assertEqual(self.asrv.authorize(raw,session_digest=SESSION,approval_digest=APPROVAL).status,303);self.bad(self.asrv.authorize(raw,session_digest=SESSION,approval_digest=APPROVAL));self.assertEqual(self.store.execute("SELECT count(*) FROM codes")[0][0],1)
    def test_verified_denial_echoes_state_and_issuer(self):
        raw=self.params();self.store.approve(self.asrv.preview(raw),approved=False)
        res=self.asrv.authorize(raw,session_digest=SESSION,approval_digest=APPROVAL)
        self.assertEqual(res.status,303,res.body)
        q=parse_qs(urlsplit(dict(res.headers)["Location"]).query)
        self.assertEqual(q,{"error":["access_denied"],"state":["fixture-state"],"iss":[self.config.origin]})
        self.assertEqual(self.store.execute("SELECT count(*) FROM codes")[0][0],0)
        self.bad(self.asrv.authorize(raw,session_digest=SESSION,approval_digest=APPROVAL))
    def test_grant_binding_and_scope_drift_denied(self):
        c,t=self.issue_token();grant=decoded(m.Grant,self.store.execute("SELECT data FROM grants WHERE id=?",(GRANT_ID,))[0][0])
        from dataclasses import replace
        self.store.execute("UPDATE grants SET data=? WHERE id=?",(encoded(replace(grant,actor_id="different-actor")),GRANT_ID));self.assertEqual(self.auth(t).error.status,401)
        self.store.execute("UPDATE grants SET data=? WHERE id=?",(encoded(replace(grant,scopes=frozenset({"task:read"}))),GRANT_ID));self.assertEqual(self.auth(t).error.status,401)
    def test_code_expiry_replay_revokes_existing_token(self):
        c,t=self.issue_token();self.assertIsNotNone(self.auth(t).principal);self.bad(self.exchange(c),"invalid_grant");self.assertEqual(self.auth(t).error.status,401)
    def test_expiry_and_grant_revocation_at_boundary(self):
        c,t=self.issue_token();self.store.execute("UPDATE clock SET now=?",(NOW+3600,));self.assertEqual(self.auth(t).error.status,401)
        self.store.execute("UPDATE clock SET now=?",(NOW,));self.store.execute("UPDATE grants SET active=0 WHERE id=?",(GRANT_ID,));self.assertEqual(self.auth(t).error.status,401)
    def test_expired_code_and_inactive_grant_for_exchange(self):
        c=self.issue_code();self.store.execute("UPDATE clock SET now=?",(NOW+300,));self.bad(self.exchange(c),"invalid_grant")
        self.store.execute("UPDATE clock SET now=?",(NOW,));self.store.execute("UPDATE grants SET active=0 WHERE id=?",(GRANT_ID,));self.bad(self.exchange(c),"invalid_grant")
    def test_revoke_owned_credential_and_cross_client_nonoracle(self):
        c,t=self.issue_token();self.assertEqual(self.asrv.revoke(urlencode({"client_id":OTHER,"token":t})).status,200);self.assertIsNotNone(self.auth(t).principal);self.assertEqual(self.asrv.revoke(urlencode({"client_id":CLIENT,"token":t,"token_type_hint":"access_token"})).status,200);self.assertEqual(self.auth(t).error.status,401);self.assertEqual(self.asrv.revoke(urlencode({"client_id":CLIENT,"token":t})).status,200)
    def test_replay_race_single_token_and_revoke_winner(self):
        c=self.issue_code();barrier=threading.Barrier(2)
        def exchange():barrier.wait();return self.exchange(c)
        with ThreadPoolExecutor(max_workers=2) as pool:a,b=pool.submit(exchange),pool.submit(exchange);rs=[a.result(),b.result()]
        self.assertEqual(sorted(r.status for r in rs),[200,400]);winner=next(r for r in rs if r.status==200);self.assertEqual(self.auth(winner.body["access_token"]).error.status,401);self.assertEqual(self.store.execute("SELECT count(*) FROM credentials")[0][0],1)
    def refresh(self,token,**changes):
        p={"grant_type":"refresh_token","client_id":CLIENT,"refresh_token":token,"resource":self.config.resource};p.update(changes)
        return self.asrv.token(urlencode(p))
    def test_actual_refresh_rotation_and_replay(self):
        _,a=self.issue_token();rt=self.last_refresh
        self.assertRegex(rt,r"^board_rt_[A-Za-z0-9]{64}$")
        self.assertEqual(self.auth(rt).error.status,401)
        self.bad(self.refresh(rt,client_id=OTHER),"invalid_grant")
        self.bad(self.refresh(rt,resource="https://other.invalid/mcp"),"invalid_request")
        self.bad(self.refresh(rt,scope="task:read"),"invalid_scope")
        self.assertIsNotNone(self.auth(a).principal)
        r=self.refresh(rt);self.assertEqual(r.status,200,r.body)
        new=r.body["refresh_token"];b=r.body["access_token"]
        self.assertNotEqual(rt,new)
        self.assertIsNotNone(self.auth(b).principal)
        dump="\n".join(sqlite3.connect(self.store.path).iterdump())
        self.assertNotIn(rt,dump);self.assertNotIn(new,dump);self.assertNotIn(b,dump)
        self.bad(self.refresh(rt),"invalid_grant")
        self.assertEqual(self.auth(a).error.status,401);self.assertEqual(self.auth(b).error.status,401)
        self.bad(self.refresh(new),"invalid_grant")
    def test_refresh_fixed_expiry_revoke_and_no_resource(self):
        _,a=self.issue_token();rt=self.last_refresh
        self.store.execute("UPDATE clock SET now=?",(NOW+3500,))
        r=self.asrv.token(urlencode(dict(grant_type="refresh_token",client_id=CLIENT,refresh_token=rt)))
        self.assertEqual(r.status,200,r.body);self.assertEqual(r.body["expires_in"],3600)
        new=r.body["refresh_token"];b=r.body["access_token"]
        self.assertEqual(self.store.execute("SELECT expiry FROM refresh_families"),[(NOW+7200,)])
        self.assertEqual(self.asrv.revoke(urlencode(dict(client_id=CLIENT,token=new,token_type_hint="refresh_token"))).status,200)
        self.assertEqual(self.auth(a).error.status,401);self.assertEqual(self.auth(b).error.status,401)
        self.bad(self.refresh(new),"invalid_grant")
    def test_refresh_blank_optional_values_keep_exact_original_binding(self):
        self.issue_token()
        old = self.last_refresh
        form = dict(grant_type="refresh_token", client_id=CLIENT, refresh_token=old)
        self.bad(self.asrv.token(urlencode(dict(form, client_id="", scope="", resource=""))), "invalid_request")
        self.bad(self.asrv.token(urlencode(dict(form, refresh_token="", scope="", resource=""))), "invalid_request")
        self.bad(self.asrv.token(urlencode(form) + "&scope=&scope=board%3Aread"), "invalid_request")
        self.bad(self.asrv.token(urlencode(form) + "&resource=&resource="), "invalid_request")
        self.bad(self.refresh(old, client_id=OTHER, scope="", resource=""), "invalid_grant")
        self.bad(self.refresh(old, scope="", resource="https://other.invalid/mcp"), "invalid_request")
        r = self.refresh(old, scope="", resource="")
        self.assertEqual(r.status, 200, r.body)
        self.assertEqual(r.body["scope"], "board:read")
        self.assertNotEqual(r.body["refresh_token"], old)
        self.assertIsNotNone(self.auth(r.body["access_token"]).principal)
        bad = self.asrv.authenticate("Bearer " + r.body["access_token"], expected_resource="https://other.invalid/mcp")
        self.assertEqual(bad.error.status, 401)

    def test_refresh_ignores_redirect_uri_without_weakening_binding(self):
        self.issue_token()
        old = self.last_refresh
        form = dict(grant_type="refresh_token", client_id=CLIENT, refresh_token=old,
                    resource=self.config.resource, redirect_uri=REDIRECT)
        self.bad(self.asrv.token(urlencode(form) + "&redirect_uri="), "invalid_request")
        self.bad(self.asrv.token(urlencode(dict(form, client_secret="not-allowed"))), "invalid_request")
        self.bad(self.asrv.token(urlencode(dict(form, resource="https://other.invalid/mcp"))), "invalid_request")
        self.bad(self.asrv.token(urlencode(dict(form, client_id=OTHER))), "invalid_grant")
        r = self.asrv.token(urlencode(form))
        self.assertEqual(r.status, 200, r.body)
        self.assertNotEqual(r.body["refresh_token"], old)
        self.assertIsNotNone(self.auth(r.body["access_token"]).principal)
        self.assertFalse(any(k.lower() == "location" for k, _ in r.headers))

    def test_refresh_concurrent_one_winner_then_family_revoked(self):
        _,a=self.issue_token();rt=self.last_refresh
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda _:self.refresh(rt),range(2)))
        self.assertEqual(sorted(r.status for r in rs),[200,400])
        winner=next(r for r in rs if r.status==200)
        self.assertEqual(self.auth(winner.body["access_token"]).error.status,401)
        self.bad(self.refresh(winner.body["refresh_token"]),"invalid_grant")
    def test_legacy_code_does_not_gain_refresh(self):
        code=self.issue_code()
        self.store.execute("DELETE FROM refresh_families")
        r=self.exchange(code);self.assertEqual(r.status,200,r.body);self.assertNotIn("refresh_token",r.body)
    def test_no_adapter_outage_fails_closed(self):
        service=m.McpAuthorization(self.config,None);self.assertEqual(service.preview(self.params()).status,503);self.assertEqual(service.authenticate("Bearer board_at_"+"a"*64,expected_resource=self.config.resource).error.status,503)
    def test_no_debug_credential_logs(self):
        import logging,io
        log=io.StringIO();handler=logging.StreamHandler(log);root=logging.getLogger();old=root.level;root.setLevel(logging.DEBUG);root.addHandler(handler)
        try:c,t=self.issue_token();self.assertNotIn(c,log.getvalue());self.assertNotIn(t,log.getvalue())
        finally:root.removeHandler(handler);root.setLevel(old)

    def test_real_loopback_http_wire(self):
        fixture = self
        class WireHandler(BaseHTTPRequestHandler):
            # TEST ONLY: fixture adapter simulates a trusted H2 consent path;
            # never include this server in production or accept header as identity.
            def log_message(self, *_): pass
            def emit(self, r):
                self.send_response(r.status)
                data = (json.dumps(r.body) if isinstance(r.body,dict) else (r.body or "")).encode()
                for name,val in r.headers:self.send_header(name,val)
                self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
            def do_GET(self):
                p=urlsplit(self.path)
                if p.path=="/.well-known/oauth-authorization-server":self.emit(m._response(200,fixture.config.as_metadata()))
                elif p.path=="/.well-known/oauth-protected-resource/mcp":self.emit(m._response(200,fixture.config.resource_metadata()))
                elif p.path=="/oauth/authorize":
                    preview=fixture.asrv.preview(p.query)
                    if isinstance(preview,m.AuthorizationPreview):self.emit(m._response(200,{"client_id":preview.client_id,"scope":sorted(preview.scopes),"resource":preview.audience}))
                    else:self.emit(preview)
                else:self.emit(m._response(404,{}))
            def do_POST(self):
                p=urlsplit(self.path)
                if p.path=="/mcp":
                    result=fixture.asrv.authenticate(self.headers.get("Authorization"),expected_resource=fixture.config.resource,required_scopes=frozenset({"task:read"}))
                    self.emit(result.error if result.error else m._response(200,{"fixture_authenticated":True}));return
                if p.path=="/oauth/authorize":self.emit(fixture.asrv.authorize(p.query,session_digest=SESSION,approval_digest=APPROVAL));return
                if self.headers.get("Content-Type")!="application/x-www-form-urlencoded":self.emit(m._response(415,{}));return
                size=int(self.headers.get("Content-Length","0"));
                if size>m.MAX_FORM:self.emit(m._response(413,{}));return
                raw=self.rfile.read(size).decode("ascii")
                if p.path=="/oauth/token":self.emit(fixture.asrv.token(raw))
                elif p.path=="/oauth/revoke":self.emit(fixture.asrv.revoke(raw))
                else:self.emit(m._response(404,{}))
        server=ThreadingHTTPServer(("127.0.0.1",0),WireHandler)
        port=server.server_port
        self.config=m.Config(f"http://127.0.0.1:{port}",local_development=True)
        self.asrv=m.McpAuthorization(self.config,self.store)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def call(method,path,body=None,headers=None):
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=4)
            try:
                conn.request(method,path,body=body,headers=headers or {});r=conn.getresponse();data=r.read();return r.status,dict(r.getheaders()),json.loads(data) if data else None
            finally:conn.close()
        try:
            status,_,metadata=call("GET","/.well-known/oauth-protected-resource/mcp");self.assertEqual(status,200);self.assertEqual(metadata["resource"],self.config.resource)
            status,_,asmeta=call("GET","/.well-known/oauth-authorization-server");self.assertEqual(status,200);self.assertEqual(asmeta["issuer"],self.config.origin)
            status,headers,_=call("POST","/mcp");self.assertEqual(status,401);self.assertIn(self.config.metadata_url,headers["WWW-Authenticate"])
            raw=self.params(scope="task:read")
            status,_,preview=call("GET","/oauth/authorize?"+raw);self.assertEqual(status,200);self.assertEqual(preview["scope"],["task:read"])
            self.store.approve(self.asrv.preview(raw))
            status,headers,_=call("POST","/oauth/authorize?"+raw);self.assertEqual(status,303);code=parse_qs(urlsplit(headers["Location"]).query)["code"][0]
            form=urlencode({"grant_type":"authorization_code","client_id":CLIENT,"code":code,"redirect_uri":REDIRECT,"resource":self.config.resource,"code_verifier":VERIFIER})
            form_headers={"Content-Type":"application/x-www-form-urlencoded"}
            status,heads,token=call("POST","/oauth/token",form,form_headers);self.assertEqual(status,200);self.assertEqual(heads["Cache-Control"],"no-store")
            auth={"Authorization":"Bearer "+token["access_token"]};status,_,payload=call("POST","/mcp",headers=auth);self.assertEqual((status,payload),(200,{"fixture_authenticated":True}))
            status,_,_=call("POST","/oauth/revoke",urlencode({"client_id":CLIENT,"token":token["access_token"]}),form_headers);self.assertEqual(status,200)
            status,headers,_=call("POST","/mcp",headers=auth);self.assertEqual(status,401);self.assertIn('invalid_token',headers["WWW-Authenticate"])
        finally:server.shutdown();server.server_close();thread.join(timeout=3)

if __name__ == "__main__": unittest.main(verbosity=2)
