#!/usr/bin/env python3
"""Authlib + joserfc OIDC wire feasibility probe with wholly synthetic provider.
No networking or real Google client/token. No production verifier code.
"""
import base64
import hashlib
import json
import secrets
import time
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

import authlib
from authlib.integrations.requests_client import OAuth2Session
from authlib.oauth2.rfc6749.errors import MismatchingStateException
from authlib.oidc.core import CodeIDToken
import joserfc
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from joserfc.errors import JoseError
import requests
from requests.adapters import BaseAdapter

ISSUER = "https://issuer.example.invalid"
AUTH_URL = ISSUER + "/authorize"
TOKEN_URL = ISSUER + "/token"
CLIENT_ID = "fixture-client"
REDIRECT_URI = "https://board.example.invalid/callback"
NONCE = "fixture-nonce"
STATE = "fixture-state"
CODE = "fixture-code"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"


def challenge(v):
    return base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


class FixtureProvider(BaseAdapter):
    def __init__(self, token):
        self.token = token
        self.calls = 0

    def send(self, request, **kwargs):
        self.calls += 1
        assert request.url == TOKEN_URL
        assert request.method == "POST"
        body = request.body.decode() if isinstance(request.body, bytes) else request.body
        data = parse_qs(body)
        assert data["code"] == [CODE]
        assert data["grant_type"] == ["authorization_code"]
        assert data["redirect_uri"] == [REDIRECT_URI]
        assert data["client_id"] == [CLIENT_ID]
        assert data["code_verifier"] == [VERIFIER]
        result = requests.Response()
        result.status_code = 200
        result.url = TOKEN_URL
        result.request = request
        result.headers["Content-Type"] = "application/json"
        result._content = json.dumps({
            "access_token": "fixture-access",
            "token_type": "Bearer", "expires_in": 600,
            "id_token": self.token,
        }).encode()
        return result

    def close(self):
        pass


class MaintainedOidcProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = RSAKey.generate_key(2048, parameters={"kid": "fixture-key"})
        cls.untrusted = RSAKey.generate_key(2048, parameters={"kid": "other-key"})
        cls.keys = KeySet.import_key_set({"keys": [cls.key.as_dict(private=False)]})
        cls.base = {"iss": ISSUER, "sub": "fixture-sub", "aud": CLIENT_ID,
                    "iat": int(time.time()) - 1, "exp": int(time.time()) + 600,
                    "nonce": NONCE}

    def encode(self, changes=None, remove=(), key=None):
        data = dict(self.base, **(changes or {}))
        for name in remove:
            data.pop(name)
        selected = self.key if key is None else key
        return jwt.encode({"alg": "RS256", "kid": selected.kid}, data, selected)

    def verify(self, token):
        # Trust only the synthetic fixed public key set, explicit algorithm,
        # exact issuer/audience and saved nonce. This is a feasibility probe.
        parsed = jwt.decode(token, self.keys, algorithms=["RS256"])
        claims = CodeIDToken(parsed.claims, parsed.header,
                             options={"iss": {"value": ISSUER}},
                             params={"client_id": CLIENT_ID,
                                     "nonce": NONCE,
                                     "access_token": "fixture-access"})
        claims.validate(leeway=0)
        return claims

    def session(self, provider):
        client = OAuth2Session(CLIENT_ID, scope="openid email profile",
                               redirect_uri=REDIRECT_URI, state=STATE,
                               code_challenge_method="S256",
                               token_endpoint_auth_method="none")
        client.mount("https://", provider)
        return client

    def test_oauth_redirect_and_pkce_and_oidc(self):
        provider = FixtureProvider(self.encode())
        with self.session(provider) as client:
            url, state = client.create_authorization_url(AUTH_URL, state=STATE,
                                                         nonce=NONCE, code_verifier=VERIFIER)
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(state, STATE)
            self.assertEqual(params["state"], [STATE])
            self.assertEqual(params["nonce"], [NONCE])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertEqual(params["code_challenge"], [challenge(VERIFIER)])
            self.assertEqual(params["redirect_uri"], [REDIRECT_URI])
            callback = REDIRECT_URI + "?" + urlencode({"code": CODE, "state": STATE})
            token = client.fetch_token(TOKEN_URL, authorization_response=callback,
                                       state=STATE, code_verifier=VERIFIER)
            self.assertEqual(self.verify(token["id_token"])["sub"], "fixture-sub")
        self.assertEqual(provider.calls, 1)

    def test_wrong_state_sends_no_token_request(self):
        provider = FixtureProvider(self.encode())
        with self.session(provider) as client:
            callback = REDIRECT_URI + "?" + urlencode({"code": CODE, "state": "wrong"})
            with self.assertRaises(MismatchingStateException):
                client.fetch_token(TOKEN_URL, authorization_response=callback,
                                   state=STATE, code_verifier=VERIFIER)
        self.assertEqual(provider.calls, 0)

    def test_id_token_rejections(self):
        bad = [
            self.encode({"iss": "https://other.example.invalid"}),
            self.encode({"aud": "wrong-client"}),
            self.encode({"exp": int(time.time()) - 2}),
            self.encode({"nonce": "wrong"}),
            self.encode(remove=["nonce"]),
            self.encode(key=self.untrusted),
            self.encode({"aud": [CLIENT_ID, "another-client"], "azp": "another-client"}),
        ]
        for n, token in enumerate(bad):
            with self.subTest(case=n):
                with self.assertRaises(JoseError):
                    self.verify(token)


if __name__ == "__main__":
    print(f"Authlib {authlib.__version__}, joserfc {joserfc.__version__}, requests {requests.__version__}", flush=True)
    unittest.main(verbosity=2)
