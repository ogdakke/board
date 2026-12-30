#!/usr/bin/env python3
"""Private one-request OIDC verifier. Never expose this protocol via HTTP.

This process authenticates provider identities only. Board's A2 account service
must persist and atomically consume attempts before requesting finish.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import ssl
import sys
import time
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from authlib.integrations.requests_client import OAuth2Session
from authlib.oidc.core import CodeIDToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from joserfc import jwt
from joserfc.jwk import KeySet
from joserfc.errors import JoseError

MAX_FRAME = 128 * 1024
MAX_UPSTREAM = 512 * 1024
MAX_TOKEN = 48 * 1024
ATTEMPT_TTL = 600
CALLBACK = "/auth/google/callback"
ISSUER = "https://accounts.google.com"
ISSUERS = frozenset((ISSUER, "accounts.google.com"))
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
AUTHORIZE = ISSUER + "/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
JWKS = "https://www.googleapis.com/oauth2/v3/certs"
SCOPES = "openid email profile"
KEY_FIELDS = frozenset(("attemptId", "stateDigest", "nonceDigest", "browserBindingDigest",
                        "pkceVerifierEncrypted", "expiresAt", "redirectUri", "intent", "initiatingUserId"))
ERR_CODES = frozenset(("INVALID_INPUT", "INVALID_CREDENTIAL", "EXPIRED_CREDENTIAL",
                       "LOGIN_REPLAY", "AUTH_UNAVAILABLE"))
B64 = re.compile(r"[A-Za-z0-9_-]+\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")


class AuthFailure(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def deny(code="INVALID_INPUT"):
    raise AuthFailure(code)


def obj(value, keys, code="INVALID_INPUT"):
    if not isinstance(value, dict) or set(value) != set(keys):
        deny(code)
    return value


def string(value, maximum, code="INVALID_INPUT", allow_empty=False):
    if (not isinstance(value, str) or (not value and not allow_empty)
            or len(value.encode("utf-8")) > maximum or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        deny(code)
    return value


def integer(value, code="INVALID_INPUT"):
    if type(value) is not int or value < 0 or value >= 2**53:
        deny(code)
    return value


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def unb64(value, maximum, code="INVALID_INPUT"):
    if not isinstance(value, str) or not value or len(value) > maximum or not B64.fullmatch(value):
        deny(code)
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        deny(code)
    if b64(raw) != value:
        deny(code)
    return raw


def random_token():
    return b64(secrets.token_bytes(32))


def random32(value, code="INVALID_INPUT"):
    if len(unb64(value, 43, code)) != 32:
        deny(code)
    return value


def digest(value):
    # High-entropy random values, not passwords. Domain separation is via fields.
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def digest_string(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        deny("LOGIN_REPLAY")
    return value


def matches(a, b):
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def strict_json(raw, maximum=MAX_FRAME):
    if len(raw) > maximum:
        deny("INVALID_INPUT")
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                deny("INVALID_INPUT")
            out[k] = v
        return out
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=lambda _: deny("INVALID_INPUT"))
    except (UnicodeError, ValueError, RecursionError):
        deny("INVALID_INPUT")


def encoded(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")


def canonical_origin(origin, local_development):
    string(origin, 2048)
    if type(local_development) is not bool:
        deny()
    try:
        u = urlsplit(origin)
        host, port = u.hostname, u.port
    except ValueError:
        deny()
    if (not host or u.username is not None or u.password is not None or u.query or u.fragment
            or u.path not in ("", "/") or "\\" in origin or "%" in u.netloc
            or host.endswith(".") or any(ord(c) > 127 for c in host)):
        deny()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
        if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in host.split(".")):
            deny()
    if u.scheme != "https" and not (u.scheme == "http" and local_development and ip and ip.is_loopback):
        deny()
    authority = f"[{host}]" if ":" in host else host
    if port is not None:
        if not (1 <= port <= 65535):
            deny()
        if (u.scheme, port) not in (("https", 443), ("http", 80)):
            authority += f":{port}"
    normalized = f"{u.scheme}://{authority}"
    if origin.rstrip("/") != normalized or origin.count("//") != 1:
        deny()
    return normalized


def issuer_url(raw):
    string(raw, 2048)
    u = urlsplit(raw)
    origin = canonical_origin(urlunsplit((u.scheme, u.netloc, "", "", "")), False)
    if (u.query or u.fragment or "%" in raw or "\\" in raw or raw.endswith("/")
            or any(p in (".", "..") for p in u.path.split("/")) or raw != origin + u.path):
        deny()
    return raw


@dataclass(frozen=True, repr=False)
class Config:
    client_id: str
    client_secret: str
    origin: str
    session_key: bytes
    provider_id: str = "google"
    issuer: str = ISSUER

    @property
    def redirect_uri(self):
        return self.origin + f"/auth/{self.provider_id}/callback"

    @classmethod
    def load(cls, raw):
        if not isinstance(raw, dict):
            deny()
        raw = dict(raw)
        provider = raw.pop("provider", None)
        obj(raw, ("clientId", "clientSecret", "publicOrigin", "localDevelopment", "sessionKey"))
        provider_id, issuer = "google", ISSUER
        if provider is not None:
            obj(provider, ("id", "issuer"))
            provider_id = string(provider["id"], 40)
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", provider_id):
                deny()
            issuer = issuer_url(provider["issuer"])
            if (provider_id == "google") != (issuer == ISSUER):
                deny()
        client_id = string(raw["clientId"], 1024)
        client_secret = string(raw["clientSecret"], 65536)
        origin = canonical_origin(raw["publicOrigin"], raw["localDevelopment"])
        raw_key = unb64(raw["sessionKey"], 43)
        if len(raw_key) != 32:
            deny()
        # Separate AEAD use from other providers' session/credential key usage.
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        from cryptography.hazmat.primitives import hashes
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=(b"board/auth/google/attempt/v1" if provider_id == "google" else
                         b"board/auth/oidc/attempt/v1\0" + encoded([provider_id, issuer]))).derive(raw_key)
        return cls(client_id, client_secret, origin, key, provider_id, issuer)


class TLSAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context(cafile=requests.certs.where())
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        # Requests versions may supply their own context in per-request pool keys.
        # Explicitly retain our verified context rather than relying on pool defaults.
        if verify != requests.certs.where() or cert is not None:
            deny("AUTH_UNAVAILABLE")
        host, kwargs = super().build_connection_pool_key_attributes(request, verify, cert)
        kwargs["ssl_context"] = self.poolmanager.connection_pool_kw["ssl_context"]
        return host, kwargs


class OIDCTransport:
    """Fixed destinations, independent CA/hostname/TLS floor, no proxy/redirects."""
    def __init__(self, discovery=DISCOVERY):
        self.allowed = {("GET", discovery)}

    def configure(self, metadata):
        self.allowed.update({("GET", metadata["jwks_uri"]), ("POST", metadata["token_endpoint"])})

    def request(self, method, url, data=None, basic=None):
        if (method, url) not in self.allowed or basic is not None and method != "POST":
            deny("AUTH_UNAVAILABLE")
        try:
            with requests.Session() as session:
                session.trust_env = False
                session.mount("https://", TLSAdapter(max_retries=0))
                with session.request(method, url, data=data, auth=basic, timeout=(3, 5), stream=True,
                                     verify=requests.certs.where(), allow_redirects=False,
                                     headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as reply:
                    if 300 <= reply.status_code < 400:
                        deny("AUTH_UNAVAILABLE")
                    if reply.status_code != 200:
                        # One rejected authorization code is a credential failure;
                        # rate-limit or infrastructure failure is retryable only by new login.
                        if method == "POST" and reply.status_code in (400, 401):
                            deny("INVALID_CREDENTIAL")
                        deny("AUTH_UNAVAILABLE")
                    if reply.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                        deny("AUTH_UNAVAILABLE")
                    chunks = bytearray()
                    for block in reply.iter_content(16384):
                        chunks.extend(block)
                        if len(chunks) > MAX_UPSTREAM:
                            deny("AUTH_UNAVAILABLE")
                    try:
                        return strict_json(bytes(chunks), MAX_UPSTREAM)
                    except AuthFailure:
                        deny("AUTH_UNAVAILABLE")
        except requests.RequestException:
            deny("AUTH_UNAVAILABLE")


class Provider:
    def __init__(self, config, transport=None, clock=time.time):
        self.config = config
        self.discovery_url = config.issuer + "/.well-known/openid-configuration"
        self.transport = transport if transport is not None else OIDCTransport(self.discovery_url)
        self.metadata = None
        self.clock = clock
        self.keys = None

    def discovery(self):
        data = self.transport.request("GET", self.discovery_url)
        if (not isinstance(data, dict) or data.get("issuer") != self.config.issuer
                or not isinstance(data.get("id_token_signing_alg_values_supported"), list)
                or "RS256" not in data["id_token_signing_alg_values_supported"]
                or not isinstance(data.get("code_challenge_methods_supported"), list)
                or "S256" not in data["code_challenge_methods_supported"]):
            deny("AUTH_UNAVAILABLE")
        # No URL from a browser or token is ever fetched. Only this configured
        # issuer's HTTPS origin may supply generic endpoints; Google has a fixed
        # split-origin preset. No redirects, ambient proxies, or arbitrary hosts.
        expected = {"authorization_endpoint": AUTHORIZE, "token_endpoint": TOKEN, "jwks_uri": JWKS}
        for field, google_url in expected.items():
            value = data.get(field)
            if self.config.issuer == ISSUER:
                if value != google_url: deny("AUTH_UNAVAILABLE")
            else:
                try:
                    string(value, 2048)
                    u = urlsplit(value)
                    if (u.scheme != "https" or u.netloc != urlsplit(self.config.issuer).netloc
                            or u.fragment or u.query or not u.path.startswith("/")
                            or "%" in value or "\\" in value or any(p in (".", "..") for p in u.path.split("/"))):
                        deny("AUTH_UNAVAILABLE")
                except (ValueError, AuthFailure):
                    deny("AUTH_UNAVAILABLE")
        methods = data.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
        if not isinstance(methods, list) or not any(m in methods for m in ("client_secret_basic","client_secret_post")):
            deny("AUTH_UNAVAILABLE")
        # Google's pinned preset historically uses client_secret_post. Generic
        # OIDC discovery defaults to client_secret_basic when methods are omitted.
        self.use_post = ("client_secret_post" in methods if self.config.issuer != ISSUER
                         else "token_endpoint_auth_methods_supported" not in data or "client_secret_post" in methods)
        if isinstance(self.transport, OIDCTransport):
            self.transport.configure(data)
        self.metadata = data
        return data

    def trusted_keys(self, refresh=False):
        if self.keys is not None and not refresh:
            return self.keys
        data = self.transport.request("GET", (self.metadata or self.discovery())["jwks_uri"])
        keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(keys, list) or not 1 <= len(keys) <= 32:
            deny("AUTH_UNAVAILABLE")
        checked = {}
        for key in keys:
            if not isinstance(key, dict) or key.get("kty") != "RSA":
                continue
            if key.get("alg", "RS256") != "RS256" or key.get("use", "sig") != "sig":
                continue
            kid = key.get("kid")
            if (not isinstance(kid, str) or not kid or len(kid) > 256 or kid in checked
                    or any(name in key for name in ("d", "p", "q", "dp", "dq", "qi", "oth"))):
                deny("AUTH_UNAVAILABLE")
            try:
                n = unb64(key.get("n"), 2048, "AUTH_UNAVAILABLE")
                e = unb64(key.get("e"), 16, "AUTH_UNAVAILABLE")
                if not 2048 <= int.from_bytes(n, "big").bit_length() <= 8192 or int.from_bytes(e, "big") < 3:
                    deny("AUTH_UNAVAILABLE")
                checked[kid] = {"kid": kid, "kty": "RSA", "alg": "RS256", "use": "sig", "n": key["n"], "e": key["e"]}
            except (TypeError, ValueError):
                deny("AUTH_UNAVAILABLE")
        if not checked:
            deny("AUTH_UNAVAILABLE")
        try:
            imported = KeySet.import_key_set({"keys": list(checked.values())})
        except (ValueError, TypeError, JoseError):
            deny("AUTH_UNAVAILABLE")
        self.keys = (checked, imported)
        return self.keys

    def ready(self):
        self.discovery()
        self.trusted_keys()
        return {"ready": True}

    def start(self, args):
        obj(args, ("browserBinding", "intent", "initiatingUserId"))
        browser = random32(args["browserBinding"])
        intent = args["intent"]
        user = args["initiatingUserId"]
        if intent == "signIn" and user is not None or intent == "link" and user is None or intent not in ("signIn", "link"):
            deny()
        if user is not None:
            string(user, 256)
        self.discovery()
        # These are independently generated. Raw nonce/state appear only in the redirect
        # and encrypted envelope; the persisted record contains digests.
        attempt_id, state, nonce, verifier = (random_token() for _ in range(4))
        now = int(self.clock())
        meta = {"attemptId": attempt_id, "stateDigest": digest(state), "nonceDigest": digest(nonce),
                "browserBindingDigest": digest(browser), "expiresAt": now + ATTEMPT_TTL,
                "redirectUri": self.config.redirect_uri, "intent": intent, "initiatingUserId": user}
        iv = secrets.token_bytes(12)
        plaintext = encoded({"state": state, "nonce": nonce, "verifier": verifier})
        aad = self._aad(meta)
        ciphertext = AESGCM(self.config.session_key).encrypt(iv, plaintext, aad)
        attempt = dict(meta, pkceVerifierEncrypted=b64(iv + ciphertext))
        with OAuth2Session(self.config.client_id, scope=SCOPES, redirect_uri=self.config.redirect_uri,
                           state=state, code_challenge_method="S256") as session:
            url, generated_state = session.create_authorization_url(self.metadata["authorization_endpoint"], state=state, nonce=nonce,
                                                                   code_verifier=verifier, **({"access_type": "online"} if self.config.issuer == ISSUER else {}))
        if not matches(generated_state, state):
            deny("AUTH_UNAVAILABLE")
        return {"authorizationUrl": url, "attempt": attempt}

    def _aad(self, meta):
        return encoded({"version": 1, "clientId": self.config.client_id, **meta})

    def _validate_attempt(self, attempt, returned_state, browser):
        obj(attempt, KEY_FIELDS, "LOGIN_REPLAY")
        random32(attempt["attemptId"], "LOGIN_REPLAY")
        random32(returned_state, "LOGIN_REPLAY")
        random32(browser, "LOGIN_REPLAY")
        for key in ("stateDigest", "nonceDigest", "browserBindingDigest"):
            digest_string(attempt[key])
        expires = integer(attempt["expiresAt"], "LOGIN_REPLAY")
        now = int(self.clock())
        if now >= expires:
            deny("EXPIRED_CREDENTIAL")
        if expires - now > ATTEMPT_TTL:
            deny("LOGIN_REPLAY")
        if attempt["redirectUri"] != self.config.redirect_uri or not matches(digest(returned_state), attempt["stateDigest"]) or not matches(digest(browser), attempt["browserBindingDigest"]):
            deny("LOGIN_REPLAY")
        meta = {key: value for key, value in attempt.items() if key != "pkceVerifierEncrypted"}
        sealed = unb64(attempt["pkceVerifierEncrypted"], 4096, "LOGIN_REPLAY")
        if len(sealed) < 28:
            deny("LOGIN_REPLAY")
        try:
            plaintext = AESGCM(self.config.session_key).decrypt(sealed[:12], sealed[12:], self._aad(meta))
            decoded = strict_json(plaintext)
        except Exception:
            deny("LOGIN_REPLAY")
        obj(decoded, ("state", "nonce", "verifier"), "LOGIN_REPLAY")
        for key in decoded:
            random32(decoded[key], "LOGIN_REPLAY")
        if not matches(decoded["state"], returned_state) or not matches(digest(decoded["nonce"]), attempt["nonceDigest"]):
            deny("LOGIN_REPLAY")
        if (attempt["intent"] not in ("signIn", "link") or
                (attempt["intent"] == "link") != (attempt["initiatingUserId"] is not None)):
            deny("LOGIN_REPLAY")
        if attempt["initiatingUserId"] is not None:
            string(attempt["initiatingUserId"], 256, "LOGIN_REPLAY")
        return decoded

    def prepare(self, args):
        obj(args, ("attempt", "returnedState", "browserBinding"))
        self._validate_attempt(args["attempt"], args["returnedState"], args["browserBinding"])
        attempt = args["attempt"]
        # A2 compares these exact values and atomically consumes the DB row. Never accept
        # consume metadata from browser/request wire. Return no plaintext verifier.
        return {"consume": {k: attempt[k] for k in ("attemptId", "stateDigest", "browserBindingDigest",
                       "intent", "initiatingUserId", "expiresAt")}}

    def finish(self, args):
        obj(args, ("attempt", "returnedState", "browserBinding", "authorizationCode", "consumption"))
        attempt = args["attempt"]
        material = self._validate_attempt(attempt, args["returnedState"], args["browserBinding"])
        expected = {k: attempt[k] for k in ("attemptId", "stateDigest", "browserBindingDigest", "intent", "initiatingUserId", "expiresAt")}
        proof = obj(args["consumption"], (*expected, "consumedAt"), "LOGIN_REPLAY")
        if any(proof[k] != expected[k] for k in expected):
            deny("LOGIN_REPLAY")
        when = integer(proof["consumedAt"], "LOGIN_REPLAY")
        now = int(self.clock())
        if not attempt["expiresAt"] - ATTEMPT_TTL <= when <= now < attempt["expiresAt"]:
            deny("LOGIN_REPLAY")
        code = string(args["authorizationCode"], 4096, "INVALID_CREDENTIAL")
        self.discovery()
        # Explicit OAuth2 token request body, confidential client_secret_post; this
        # avoids Authlib's unbounded response decoding. PKCE and redirect are exact.
        form = {"grant_type": "authorization_code", "code": code,
                "code_verifier": material["verifier"], "redirect_uri": self.config.redirect_uri}
        if self.use_post:
            form.update(client_id=self.config.client_id, client_secret=self.config.client_secret)
            token = self.transport.request("POST", self.metadata["token_endpoint"], form)
        else:
            basic = (quote_plus(self.config.client_id), quote_plus(self.config.client_secret))
            token = self.transport.request("POST", self.metadata["token_endpoint"], form, basic=basic)
        if not isinstance(token, dict):
            deny("AUTH_UNAVAILABLE")
        raw = string(token.get("id_token"), MAX_TOKEN, "INVALID_CREDENTIAL")
        access = string(token.get("access_token"), MAX_TOKEN, "INVALID_CREDENTIAL")
        return self.verify_token(raw, access, material["nonce"])

    def verify_token(self, raw, access, nonce):
        # Inspect untrusted header ONLY to choose a key in the pinned Google set;
        # no token-provided URI or embedded key. Verify signature via JOSE.
        try:
            parts = raw.split(".")
            if len(parts) != 3:
                deny("INVALID_CREDENTIAL")
            header = strict_json(unb64(parts[0], 4096, "INVALID_CREDENTIAL"), 4096)
            if (not isinstance(header, dict) or header.get("alg") != "RS256"
                    or set(header) - {"alg", "kid", "typ"} or not isinstance(header.get("kid"), str)
                    or not 1 <= len(header["kid"]) <= 256):
                deny("INVALID_CREDENTIAL")
            # Reject duplicate JSON claim names before library parsing as well.
            strict_json(unb64(parts[1], MAX_TOKEN, "INVALID_CREDENTIAL"), MAX_TOKEN)
            keys, imported = self.trusted_keys()
            if header["kid"] not in keys:
                keys, imported = self.trusted_keys(refresh=True)
                if header["kid"] not in keys:
                    deny("INVALID_CREDENTIAL")
            parsed = jwt.decode(raw, imported, algorithms=["RS256"])
            claims = parsed.claims
            issuer = claims.get("iss")
            if issuer != self.config.issuer and not (self.config.issuer == ISSUER and issuer in ISSUERS):
                deny("INVALID_CREDENTIAL")
            subject = string(claims.get("sub"), 255, "INVALID_CREDENTIAL")
            audience = claims.get("aud")
            if isinstance(audience, str):
                if audience != self.config.client_id:
                    deny("INVALID_CREDENTIAL")
            elif (not isinstance(audience, list) or not 1 <= len(audience) <= 8
                  or any(not isinstance(a, str) for a in audience) or len(set(audience)) != len(audience)
                  or self.config.client_id not in audience):
                deny("INVALID_CREDENTIAL")
            if ("azp" in claims and claims["azp"] != self.config.client_id or
                    isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != self.config.client_id):
                deny("INVALID_CREDENTIAL")
            now = int(self.clock())
            expires = integer(claims.get("exp"), "INVALID_CREDENTIAL")
            issued = integer(claims.get("iat"), "INVALID_CREDENTIAL")
            if now >= expires:
                deny("EXPIRED_CREDENTIAL")
            if not now - ATTEMPT_TTL - 60 <= issued <= now + 60 or expires <= issued:
                deny("INVALID_CREDENTIAL")
            if "nbf" in claims and integer(claims["nbf"], "INVALID_CREDENTIAL") > now:
                deny("INVALID_CREDENTIAL")
            if not isinstance(claims.get("nonce"), str) or not matches(claims["nonce"], nonce):
                deny("INVALID_CREDENTIAL")
            if "at_hash" in claims and (not isinstance(claims["at_hash"], str) or len(claims["at_hash"]) != 22 or not B64.fullmatch(claims["at_hash"])):
                deny("INVALID_CREDENTIAL")
            oidc = CodeIDToken(claims, parsed.header, options={"iss": {"value": issuer}},
                              params={"client_id": self.config.client_id, "nonce": nonce, "access_token": access})
            # Authlib validates dates, audience, issuer, nonce, azp and optional at_hash.
            # Only bounded future iat tolerance; expiry and nbf enforced separately above.
            oidc.validate(now=now, leeway=60)
            result = {"issuer": self.config.issuer, "subject": subject, "verifiedEmail": None, "displayName": None}
            if claims.get("email_verified") is True and isinstance(claims.get("email"), str):
                result["verifiedEmail"] = string(claims["email"], 320, "INVALID_CREDENTIAL")
            if isinstance(claims.get("name"), str) and claims["name"]:
                result["displayName"] = string(claims["name"], 512, "INVALID_CREDENTIAL")
            return result
        except AuthFailure as exc:
            # strict_json's invalid-frame errors are credential failures here.
            if exc.code == "INVALID_INPUT":
                deny("INVALID_CREDENTIAL")
            raise
        except (TypeError, ValueError, KeyError, UnicodeError, JoseError):
            deny("INVALID_CREDENTIAL")


def dispatch(request, transport=None, clock=time.time):
    obj(request, ("version", "operation", "config", "arguments"))
    if type(request["version"]) is not int or request["version"] != 1:
        deny()
    provider = Provider(Config.load(request["config"]), transport, clock)
    args = request["arguments"]
    op = request["operation"]
    if op == "ready":
        obj(args, ())
        return provider.ready()
    if op == "newBrowserBinding":
        obj(args, ())
        return {"browserBinding": random_token()}
    if op == "digestState":
        obj(args, ("returnedState",))
        return {"stateDigest": digest(random32(args["returnedState"], "LOGIN_REPLAY"))}
    if op == "startLogin":
        return provider.start(args)
    if op == "prepareConsume":
        return provider.prepare(args)
    if op == "exchangeAndVerify":
        return provider.finish(args)
    deny()


def main():
    # Fixed private stdin protocol, byte and time limits also enforced by native caller.
    # No exception, request, provider body or credential ever reaches logs/stderr.
    logging.disable(logging.CRITICAL)
    try:
        data = sys.stdin.buffer.read(MAX_FRAME + 1)
        result = {"ok": True, "result": dispatch(strict_json(data))}
        payload = encoded(result)
        if len(payload) > MAX_FRAME:
            deny("AUTH_UNAVAILABLE")
    except AuthFailure as exc:
        payload = encoded({"ok": False, "error": exc.code if exc.code in ERR_CODES else "AUTH_UNAVAILABLE"})
    except Exception:
        payload = encoded({"ok": False, "error": "AUTH_UNAVAILABLE"})
    sys.stdout.buffer.write(payload + b"\n")
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
