#!/usr/bin/env python3
"""C3 feasibility probe; not production code, no real credentials.

Run: python3 tests/c3/crypto_probe.py [--live-google]
Pin exact reviewed dependencies in the production boundary instead of reusing
this script. This checks real library primitives, not Google login or A5.
"""
import base64
import hashlib
import hmac
import json
import secrets
import ssl
import sys
import time
import unittest
import urllib.error
import urllib.request

import cryptography
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt

ISS = "https://accounts.google.com"
AUD = "board-fixture-client.example.invalid"
NONCE = "fixture-nonce"
KID = "fixture-key"
DISCOVERY = "https://accounts.google.com/.well-known/openid-configuration"


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class CryptoLibraryProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public = cls.key.public_key()
        cls.base = {
            "iss": ISS, "aud": AUD, "sub": "fixture-subject",
            "nonce": NONCE, "iat": int(time.time()) - 1,
            "exp": int(time.time()) + 600,
        }

    def encode(self, changes=None, remove=(), key=None, header=None):
        data = dict(self.base, **(changes or {}))
        for name in remove:
            data.pop(name)
        return jwt.encode(data, self.key if key is None else key, algorithm="RS256",
                          headers={"kid": KID, **(header or {})})

    def decode_fixture(self, token):
        # Select only a fixed trust anchor and allow algorithm. This local
        # fixture has no JWKS fetch, code exchange or real login handling.
        if jwt.get_unverified_header(token).get("kid") != KID:
            raise jwt.InvalidTokenError("Unknown fixture key")
        claims = jwt.decode(token, self.public, algorithms=["RS256"],
                            issuer=[ISS, "accounts.google.com"], audience=AUD,
                            options={"require": ["iss", "aud", "sub", "nonce", "iat", "exp"]})
        if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"], NONCE):
            raise jwt.InvalidTokenError("Nonce mismatch")
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise jwt.InvalidTokenError("Missing subject")
        aud = claims["aud"]
        if (isinstance(aud, list) and len(aud) > 1) or "azp" in claims:
            if claims.get("azp") != AUD:
                raise jwt.InvalidTokenError("Wrong authorized party")
        return claims

    def reject(self, token):
        with self.assertRaises(jwt.InvalidTokenError):
            self.decode_fixture(token)

    def test_rs256_and_google_issuer_alias(self):
        for issuer in [ISS, "accounts.google.com"]:
            with self.subTest(issuer=issuer):
                result = self.decode_fixture(self.encode({"iss": issuer}))
                self.assertEqual(result["sub"], "fixture-subject")

    def test_tampered_signature(self):
        self.reject(self.encode(key=self.other))

    def test_algorithm_none(self):
        self.reject(jwt.encode(self.base, key="", algorithm="none", headers={"kid": KID}))

    def test_algorithm_confusion_hs256(self):
        # HMAC using public-key DER as if it were the shared key must fail.
        der = self.public.public_bytes(serialization.Encoding.DER,
                                       serialization.PublicFormat.SubjectPublicKeyInfo)
        self.reject(jwt.encode(self.base, key=der, algorithm="HS256", headers={"kid": KID}))

    def test_wrong_issuer_audience(self):
        self.reject(self.encode({"iss": "https://evil.example.invalid"}))
        self.reject(self.encode({"aud": "wrong-fixture-client"}))

    def test_time_claims(self):
        self.reject(self.encode({"exp": int(time.time()) - 1}))
        self.reject(self.encode({"iat": int(time.time()) + 600}))
        self.reject(self.encode({"nbf": int(time.time()) + 600}))

    def test_nonce_and_required_claims(self):
        self.reject(self.encode({"nonce": "wrong-nonce"}))
        self.reject(self.encode({"nonce": ["fixture-nonce"]}))
        self.reject(self.encode({"sub": ""}))
        for required in ("iss", "aud", "sub", "nonce", "iat", "exp"):
            with self.subTest(required=required):
                self.reject(self.encode(remove=[required]))

    def test_azp_multiple_audiences(self):
        self.reject(self.encode({"azp": "wrong-fixture-client"}))
        self.reject(self.encode({"aud": [AUD, "other"]}))
        self.assertEqual(self.decode_fixture(self.encode({"aud": [AUD, "other"], "azp": AUD}))["sub"],
                         "fixture-subject")

    def test_unknown_key(self):
        self.reject(self.encode(header={"kid": "unknown-key", "jku": "https://evil.example.invalid/jwks"}))

    def test_os_random_and_rfc7636_vector(self):
        values = {secrets.token_urlsafe(32) for _ in range(256)}
        self.assertEqual(len(values), 256)
        self.assertTrue(all(len(v) == 43 and "=" not in v for v in values))
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        self.assertEqual(b64url(hashlib.sha256(verifier.encode("ascii")).digest()),
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")

    def test_tls_verifies_chain_and_hostname_with_explicit_protocol_floor(self):
        ctx = ssl.create_default_context()
        # Do not depend on distro-specific OpenSSL minimum-version defaults.
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.minimum_version >= ssl.TLSVersion.TLSv1_2)

    @unittest.skipUnless("--live-google" in sys.argv, "pass --live-google for read-only public TLS probe")
    def test_live_google_discovery_and_untrusted_ca(self):
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        request = urllib.request.Request(DISCOVERY, headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=10, context=ctx) as result:
            self.assertEqual(result.geturl(), DISCOVERY)
            meta = json.loads(result.read(65536))
        self.assertEqual(meta["issuer"], ISS)
        self.assertEqual(meta["authorization_endpoint"], "https://accounts.google.com/o/oauth2/v2/auth")
        self.assertEqual(meta["token_endpoint"], "https://oauth2.googleapis.com/token")
        self.assertEqual(meta["jwks_uri"], "https://www.googleapis.com/oauth2/v3/certs")
        self.assertIn("RS256", meta["id_token_signing_alg_values_supported"])
        self.assertIn("S256", meta["code_challenge_methods_supported"])
        # Client context without configured trusted roots must fail TLS validation.
        empty_trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with self.assertRaises(urllib.error.URLError) as exc:
            urllib.request.urlopen(request, timeout=10, context=empty_trust)
        self.assertIsInstance(exc.exception.reason, ssl.SSLCertVerificationError)


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}, cryptography {cryptography.__version__}, "
          f"PyJWT {jwt.__version__}, {ssl.OPENSSL_VERSION}", flush=True)
    unittest.main(argv=[a for a in sys.argv if a != "--live-google"], verbosity=2)
