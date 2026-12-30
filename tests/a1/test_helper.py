"""Synthetic signed Google-like responses; never call a live OAuth endpoint."""
import base64
import copy
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from joserfc import jwt
from joserfc.jwk import RSAKey
from authlib.oidc.core import CodeIDToken

HELPER = Path(__file__).resolve().parents[2] / "src/auth/google/helper.py"
spec = importlib.util.spec_from_file_location("board_google_helper", HELPER)
h = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = h
spec.loader.exec_module(h)
CONFIG = {"clientId": "fixture-client.apps.googleusercontent.com", "clientSecret": "fixture-only-secret",
          "publicOrigin": "https://board.example.invalid", "localDevelopment": False,
          "sessionKey": h.b64(bytes(range(32)))}
SECRET_STRINGS = [CONFIG["clientSecret"], CONFIG["sessionKey"], "fixture-access-token", "fixture-refresh-token"]
NOW = 1_850_000_000


class WireFixture:
    def __init__(self, keys):
        self.keys = keys
        self.token = None
        self.calls = []
        self.token_form = None
        self.bad_discovery = None
        self.rotated_keys = None
        self.key_reads = 0

    def request(self, method, url, data=None):
        self.calls.append((method, url))
        if (method, url) == ("GET", h.DISCOVERY):
            value = {"issuer": h.ISSUER, "authorization_endpoint": h.AUTHORIZE,
                     "token_endpoint": h.TOKEN, "jwks_uri": h.JWKS,
                     "id_token_signing_alg_values_supported": ["RS256"],
                     "code_challenge_methods_supported": ["S256"]}
            if self.bad_discovery:
                value.update(self.bad_discovery)
            return value
        if (method, url) == ("GET", h.JWKS):
            self.key_reads += 1
            return {"keys": self.rotated_keys if self.key_reads > 1 and self.rotated_keys else self.keys}
        if (method, url) == ("POST", h.TOKEN):
            self.token_form = dict(data)
            return {"id_token": self.token, "access_token": "fixture-access-token",
                    "refresh_token": "fixture-refresh-token", "token_type": "Bearer"}
        raise AssertionError("unexpected destination")


class AttemptStoreFixture:
    """Test-only CAS model. A2 owns real durable attempt storage and policy."""
    def __init__(self, attempt):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE attempt(id TEXT PRIMARY KEY, digest TEXT, binding TEXT, expires INTEGER, consumed INTEGER)")
        self.db.execute("INSERT INTO attempt VALUES(?,?,?,?,NULL)", (attempt["attemptId"], attempt["stateDigest"], attempt["browserBindingDigest"], attempt["expiresAt"]))
        self.db.commit()
    def consume(self, prepared):
        result = self.db.execute("UPDATE attempt SET consumed=? WHERE id=? AND digest=? AND binding=? AND expires>? AND consumed IS NULL",
                                 (NOW, prepared["attemptId"], prepared["stateDigest"], prepared["browserBindingDigest"], NOW))
        self.db.commit()
        return {**prepared, "consumedAt": NOW} if result.rowcount == 1 else None
    def close(self):
        self.db.close()


class GoogleWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = RSAKey.generate_key(2048, parameters={"kid": "fixture-key"})
        cls.other = RSAKey.generate_key(2048, parameters={"kid": "rotated-key"})
        cls.jwks = [cls.key.as_dict(private=False)]

    def setUp(self):
        self.wire = WireFixture(self.jwks)
        self.provider = h.Provider(h.Config.load(CONFIG), self.wire, lambda: NOW)
        self.browser = h.random_token()
        self.start = self.provider.start({"browserBinding": self.browser, "intent": "signIn", "initiatingUserId": None})
        self.attempt = self.start["attempt"]
        self.query = parse_qs(urlsplit(self.start["authorizationUrl"]).query)
        self.inputs = {"attempt": self.attempt, "returnedState": self.query["state"][0], "browserBinding": self.browser}
        self.store = AttemptStoreFixture(self.attempt)
        self.addCleanup(self.store.close)
        self.proof = self.store.consume(self.provider.prepare(self.inputs)["consume"])
        self.finish = {**self.inputs, "authorizationCode": "synthetic-grant", "consumption": self.proof}
        self.wire.calls.clear()

    def token(self, changes=None, remove=(), key=None, header=None):
        claims = {"iss": h.ISSUER, "sub": "subject-123", "aud": CONFIG["clientId"],
                  "iat": NOW-1, "exp": NOW+600, "nonce": self.query["nonce"][0],
                  "email": "fixture@example.invalid", "email_verified": True, "name": "Fixture User"}
        claims.update(changes or {})
        for k in remove:
            claims.pop(k, None)
        key = key or self.key
        return jwt.encode(header or {"alg": "RS256", "kid": key.kid}, claims, key)

    def reject(self, args, code="LOGIN_REPLAY"):
        before = len(self.wire.calls)
        with self.assertRaises(h.AuthFailure) as err:
            self.provider.finish(args)
        self.assertEqual(err.exception.code, code)
        self.assertEqual(len(self.wire.calls), before, "invalid attempt contacted provider")

    def test_start_token_exchange_and_verified_metadata(self):
        self.assertEqual(urlsplit(self.start["authorizationUrl"]).scheme, "https")
        self.assertEqual(self.query["redirect_uri"], ["https://board.example.invalid/auth/google/callback"])
        self.assertEqual(self.query["scope"][0].split(), ["openid", "email", "profile"])
        self.assertEqual(self.query["access_type"], ["online"])
        self.assertEqual(self.query["code_challenge_method"], ["S256"])
        self.assertEqual(len(set((self.browser, self.query["state"][0], self.query["nonce"][0], self.attempt["attemptId"]))), 4)
        self.assertNotIn(self.query["state"][0], json.dumps(self.attempt))
        self.assertNotIn(self.query["nonce"][0], json.dumps(self.attempt))
        self.assertEqual(self.attempt["expiresAt"], NOW + 600)
        self.wire.token = self.token()
        verified = self.provider.finish(self.finish)
        self.assertEqual(verified, {"issuer": h.ISSUER, "subject": "subject-123", "verifiedEmail": "fixture@example.invalid", "displayName": "Fixture User"})
        form = self.wire.token_form
        self.assertEqual(form["code"], "synthetic-grant")
        self.assertEqual(form["redirect_uri"], self.attempt["redirectUri"])
        self.assertEqual(form["client_id"], CONFIG["clientId"])
        self.assertEqual(form["client_secret"], CONFIG["clientSecret"])
        self.assertEqual(h.b64(h.hashlib.sha256(form["code_verifier"].encode()).digest()), self.query["code_challenge"][0])
        self.assertNotIn(form["code_verifier"], json.dumps(self.attempt))
        self.assertNotIn(form["code_verifier"], json.dumps(verified))
        for secret in SECRET_STRINGS + [self.wire.token, self.finish["authorizationCode"]]:
            self.assertNotIn(secret, json.dumps(verified))
        self.assertEqual(self.wire.calls, [("GET", h.DISCOVERY), ("POST", h.TOKEN), ("GET", h.JWKS)])

    def test_invalid_state_binding_tampered_attempt_and_proof_before_network(self):
        self.reject({**self.finish, "returnedState": h.random_token()})
        self.reject({**self.finish, "browserBinding": h.random_token()})
        self.reject({**self.finish, "consumption": None})
        for field, value in [("attemptId", h.random_token()), ("redirectUri", "https://evil.invalid/cb"),
                             ("pkceVerifierEncrypted", h.b64(b"x"*40)), ("intent", "link"),
                             ("nonceDigest", "0"*64), ("expiresAt", NOW+599)]:
            with self.subTest(field=field):
                self.reject({**self.finish, "attempt": {**self.attempt, field: value}})
        for field, value in [("attemptId", h.random_token()), ("browserBindingDigest", "0"*64),
                             ("intent", "link"), ("consumedAt", NOW+1), ("consumedAt", NOW-1)]:
            with self.subTest(proof=field):
                self.reject({**self.finish, "consumption": {**self.proof, field: value}})

    def test_atomic_consumption_rejects_reuse_in_fixture(self):
        self.assertIsNone(self.store.consume(self.provider.prepare(self.inputs)["consume"]))
        self.reject({**self.finish, "consumption": None})
        # Cross-process durable replay authority remains A2; provider cannot distinguish
        # copying an already issued internal consumption proof and must never be directly exposed.

    def test_expired_boundary_and_new_config_key(self):
        later = h.Provider(h.Config.load(CONFIG), self.wire, lambda: NOW+600)
        with self.assertRaises(h.AuthFailure) as err:
            later.prepare(self.inputs)
        self.assertEqual(err.exception.code, "EXPIRED_CREDENTIAL")
        other = h.Provider(h.Config.load({**CONFIG, "sessionKey": h.random_token()}), self.wire, lambda: NOW)
        with self.assertRaises(h.AuthFailure) as err:
            other.prepare(self.inputs)
        self.assertEqual(err.exception.code, "LOGIN_REPLAY")
        self.assertEqual(self.wire.calls, [])

    def test_token_claim_negative_cases(self):
        cases = [({"iss": "https://evil.invalid"}, (), None, "INVALID_CREDENTIAL"),
                 ({"aud": "wrong"}, (), None, "INVALID_CREDENTIAL"),
                 ({"aud": [CONFIG["clientId"], "other"]}, (), None, "INVALID_CREDENTIAL"),
                 ({"aud": [CONFIG["clientId"], "other"], "azp": "other"}, (), None, "INVALID_CREDENTIAL"),
                 ({"azp": "wrong"}, (), None, "INVALID_CREDENTIAL"),
                 ({"exp": NOW}, (), None, "EXPIRED_CREDENTIAL"),
                 ({"iat": NOW+61}, (), None, "INVALID_CREDENTIAL"),
                 ({"iat": NOW-661}, (), None, "INVALID_CREDENTIAL"),
                 ({"nbf": NOW+1}, (), None, "INVALID_CREDENTIAL"),
                 ({"nonce": "wrong"}, (), None, "INVALID_CREDENTIAL"),
                 ({}, ("nonce",), None, "INVALID_CREDENTIAL"),
                 ({"sub": ""}, (), None, "INVALID_CREDENTIAL"),
                 ({}, (), self.other, "INVALID_CREDENTIAL"),
                 ({"at_hash": "wrong"}, (), None, "INVALID_CREDENTIAL"),
                 ({"at_hash": ""}, (), None, "INVALID_CREDENTIAL"),
                 ({"exp": "9999999999"}, (), None, "INVALID_CREDENTIAL")]
        for claims, remove, key, expected in cases:
            with self.subTest(claims=claims, remove=remove, key=key is not None):
                self.wire.token = self.token(claims, remove, key)
                with self.assertRaises(h.AuthFailure) as err:
                    self.provider.finish(self.finish)
                self.assertEqual(err.exception.code, expected)

    def test_unverified_email_not_returned_and_issuer_alias_canonical(self):
        self.wire.token = self.token({"email_verified": False, "iss": "accounts.google.com", "aud": [CONFIG["clientId"], "other"], "azp": CONFIG["clientId"]})
        result = self.provider.finish(self.finish)
        self.assertEqual(result["issuer"], h.ISSUER)
        self.assertIsNone(result["verifiedEmail"])

    def test_jwks_unknown_key_refresh_only_once_and_bad_header(self):
        self.wire.rotated_keys = [self.other.as_dict(private=False)]
        self.wire.token = self.token(key=self.other)
        self.assertEqual(self.provider.finish(self.finish)["subject"], "subject-123")
        self.assertEqual(self.wire.key_reads, 2)
        self.wire.token = self.token(header={"alg": "RS256", "kid": self.key.kid, "jku": "https://evil.invalid/jwks"})
        with self.assertRaises(h.AuthFailure) as err:
            self.provider.finish(self.finish)
        self.assertEqual(err.exception.code, "INVALID_CREDENTIAL")
        self.assertEqual(self.wire.key_reads, 2)

    def test_invalid_discovery_never_redirects_or_exchanges(self):
        self.wire.bad_discovery = {"token_endpoint": "https://evil.invalid/token"}
        with self.assertRaises(h.AuthFailure) as err:
            self.provider.finish(self.finish)
        self.assertEqual(err.exception.code, "AUTH_UNAVAILABLE")
        self.assertEqual(self.wire.calls, [("GET", h.DISCOVERY)])

    def test_unsigned_and_tampered_signature(self):
        good = self.token()
        head, body, signature = good.split(".")
        for token in (h.b64(b'{"alg":"none","kid":"fixture-key"}')+"."+body+".",
                      head+"."+body+"."+h.b64(b"x" * 256),
                      head+"."+h.b64(b'{"sub":"a","sub":"b"}')+"."+signature):
            self.wire.token = token
            with self.assertRaises(h.AuthFailure) as err:
                self.provider.finish(self.finish)
            self.assertEqual(err.exception.code, "INVALID_CREDENTIAL")


class MultiIssuer(unittest.TestCase):
    issuer = "https://idp.example.invalid/realms/plasma"
    def setUp(self):
        self.key = RSAKey.generate_key(2048, parameters={"kid": "oidc-test"})
        self.discovery = self.issuer + "/.well-known/openid-configuration"
        self.cfg = {**CONFIG, "provider": {"id": "staff", "issuer": self.issuer}, "clientId":"other:app"}
        self.metadata = {"issuer":self.issuer, "authorization_endpoint":self.issuer+"/authorize",
                         "token_endpoint": self.issuer+"/token", "jwks_uri":self.issuer+"/keys",
                         "id_token_signing_alg_values_supported":["RS256"], "code_challenge_methods_supported":["S256"]}
        self.provider = h.Provider(h.Config.load(self.cfg), self, lambda: NOW)
        self.calls = []
    def request(self, method, url, data=None, basic=None):
        self.calls.append((method,url))
        if (method,url) == ("GET",self.discovery):
            return self.metadata
        if (method,url) == ("GET",self.metadata["jwks_uri"]):
            return {"keys":[self.key.as_dict(private=False)]}
        if (method,url) == ("POST",self.metadata["token_endpoint"]):
            self.assertEqual(basic, ("other%3Aapp", CONFIG["clientSecret"]))
            self.assertNotIn("client_secret",data)
            return {"id_token":self.token,"access_token":"synthetic"}
        raise AssertionError("unapproved call")
    def test_signed_flow_issuer_alias_and_cross_provider_attempt_denied(self):
        browser = h.random_token()
        start = self.provider.start({"browserBinding":browser,"intent":"signIn","initiatingUserId":None})
        q = parse_qs(urlsplit(start["authorizationUrl"]).query)
        self.assertNotIn("access_type",q)
        self.assertEqual(q["redirect_uri"],[CONFIG["publicOrigin"]+"/auth/staff/callback"])
        self.assertEqual(q["code_challenge_method"],["S256"])
        args = {"attempt":start["attempt"],"returnedState":q["state"][0],"browserBinding":browser}
        google = h.Provider(h.Config.load(CONFIG), self, lambda: NOW)
        with self.assertRaises(h.AuthFailure): google.prepare(args)
        proof = {**self.provider.prepare(args)["consume"],"consumedAt":NOW}
        args.update(authorizationCode="synthetic",consumption=proof)
        claims = {"iss":self.issuer,"sub":"same-sub","aud":self.cfg["clientId"],
                  "iat":NOW-1,"exp":NOW+600,"nonce":q["nonce"][0]}
        for issuer in [h.ISSUER, self.issuer]:
            self.token=jwt.encode({"alg":"RS256","kid":self.key.kid},{**claims,"iss":issuer},self.key)
            if issuer != self.issuer:
                with self.assertRaises(h.AuthFailure): self.provider.finish(args)
            else:
                self.assertEqual(self.provider.finish(args)["issuer"],self.issuer)
    def test_metadata_cannot_redirect_tokens_or_keys(self):
        for field in ("issuer","authorization_endpoint","token_endpoint","jwks_uri"):
            original=self.metadata[field]
            with self.subTest(field=field):
                self.metadata[field]="https://different.example.invalid/elsewhere"
                self.calls.clear()
                with self.assertRaises(h.AuthFailure):self.provider.ready()
                self.assertEqual(self.calls,[("GET",self.discovery)])
            self.metadata[field]=original

class ProtocolBoundary(unittest.TestCase):
    def test_configuration_rejects_arbitrary_hosts_paths_and_bad_keys(self):
        for origin, local in [("http://board.example.invalid", True), ("https://evil.invalid/path", False),
                              ("https://a.example?x=1", False), ("http://localhost:9000", True),
                              ("https://user:pass@board.invalid", False), ("http://127.0.0.1", False)]:
            with self.subTest(origin=origin), self.assertRaises(h.AuthFailure):
                h.Config.load({**CONFIG, "publicOrigin": origin, "localDevelopment": local})
        self.assertEqual(h.Config.load({**CONFIG, "publicOrigin":"http://127.0.0.1:8080", "localDevelopment":True}).redirect_uri,
                         "http://127.0.0.1:8080/auth/google/callback")
        with self.assertRaises(h.AuthFailure):
            h.Config.load({**CONFIG, "sessionKey": "x"*43})

    def test_tls_adapter_explicit_floor_hostname_ca(self):
        adapter = h.TLSAdapter()
        ctx = adapter.poolmanager.connection_pool_kw["ssl_context"]
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, h.ssl.CERT_REQUIRED)
        self.assertEqual(ctx.minimum_version, h.ssl.TLSVersion.TLSv1_2)
        request = h.requests.Request("GET", h.DISCOVERY).prepare()
        _, per_request = adapter.build_connection_pool_key_attributes(request, h.requests.certs.where())
        self.assertIs(per_request["ssl_context"], ctx)
        with self.assertRaises(h.AuthFailure):
            adapter.build_connection_pool_key_attributes(request, False)
        with self.assertRaises(h.AuthFailure):
            h.OIDCTransport().request("GET", "https://evil.invalid/")

    def test_wire_duplicate_invalid_and_overflow_redacted(self):
        req = {"version": 1, "operation": "unknown", "config": CONFIG, "arguments": {}}
        for raw in (json.dumps(req).encode(), b'{"version":1,"version":1}', b"x" * (h.MAX_FRAME+1), b"\xff"):
            p = subprocess.run([sys.executable, "-I", str(HELPER)], input=raw, capture_output=True, timeout=5, env={})
            self.assertEqual(p.returncode, 0)
            self.assertEqual(p.stderr, b"")
            self.assertEqual(json.loads(p.stdout), {"ok":False,"error":"INVALID_INPUT"})
            for secret in SECRET_STRINGS:
                self.assertNotIn(secret.encode(), p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
