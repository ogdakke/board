"""Actual A1 helper with only the Google HTTPS transport substituted for tests."""
import importlib.util
import json
from pathlib import Path
import sys
import time
from joserfc import jwt
from joserfc.jwk import RSAKey

root = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("board_google_helper", root / "provider.py")
h = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = h
spec.loader.exec_module(h)

class Wire:
    def __init__(self, request):
        self.request_data = request
        self.key = None
        self.issuer = h.Config.load(request["config"]).issuer
        google = self.issuer == h.ISSUER
        self.authorize = h.AUTHORIZE if google else self.issuer+"/authorize"
        self.token = h.TOKEN if google else self.issuer+"/token"
        self.jwks = h.JWKS if google else self.issuer+"/keys"
    def request(self, method, url, data=None, basic=None):
        if (method, url) == ("GET", self.issuer+"/.well-known/openid-configuration"):
            return {"issuer": self.issuer, "authorization_endpoint": self.authorize,
                    "token_endpoint": self.token, "jwks_uri": self.jwks,
                    "id_token_signing_alg_values_supported": ["RS256"],
                    "code_challenge_methods_supported": ["S256"]}
        if (method, url) == ("POST", self.token):
            args = self.request_data["arguments"]
            provider = h.Provider(h.Config.load(self.request_data["config"]), self)
            material = provider._validate_attempt(args["attempt"], args["returnedState"], args["browserBinding"])
            code = data["code"]
            identities = {"wrong-issuer": ("owner-sub", "owner@example.invalid"), "owner": ("owner-sub", "owner@example.invalid"),
                          "other-owner-email": ("other-sub", "owner@example.invalid"),
                          "member": ("member-sub", "member@example.invalid"),
                          "intruder": ("intruder-sub", "intruder@example.invalid"),
                          "link": ("linked-sub", "new@example.invalid"),
                          "same-member-email": ("other-member-sub", "member@example.invalid")}
            if code not in identities:
                h.deny("INVALID_CREDENTIAL")
            subject, email = identities[code]
            with (root / "exchanges.log").open("a", encoding="utf-8") as f:
                # Not an actual token/code. Test marker records number of exchanges only.
                f.write("exchange\n")
            self.key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
            now = int(time.time())
            claims = {"iss": h.ISSUER if code=="wrong-issuer" else self.issuer, "sub": subject,
                      "aud": self.request_data["config"]["clientId"], "iat": now,
                      "exp": now + 600, "nonce": material["nonce"],
                      "email": email, "email_verified": True, "name": subject}
            signed = jwt.encode({"alg": "RS256", "kid": self.key.kid}, claims, self.key)
            return {"id_token": signed, "access_token": "fixture-only", "token_type": "Bearer"}
        if (method, url) == ("GET", self.jwks) and self.key is not None:
            return {"keys": [self.key.as_dict(private=False)]}
        raise AssertionError("unexpected network operation")

try:
    request = h.strict_json(sys.stdin.buffer.read(h.MAX_FRAME + 1))
    result = h.dispatch(request, transport=Wire(request))
    response = {"ok": True, "result": result}
except h.AuthFailure as exc:
    response = {"ok": False, "error": exc.code}
except Exception:
    response = {"ok": False, "error": "AUTH_UNAVAILABLE"}
sys.stdout.buffer.write(h.encoded(response) + b"\n")
