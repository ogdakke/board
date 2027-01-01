"""Board MCP OAuth server boundary. Authlib implements OAuth, PKCE and Bearer.

No network listener, default datastore, browser identity or implicit consent.
The native coordinator must provide an authoritative transactional adapter.
Never expose this Python boundary as a generic HTTP/RPC execution surface.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
import re
from typing import ContextManager, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit

from authlib.common.security import generate_token
from authlib.oauth2.rfc6749 import (
    AuthorizationCodeMixin, AuthorizationServer, ClientMixin, OAuth2Payload,
    OAuth2Request, ResourceProtector, TokenMixin,
)
from authlib.oauth2.rfc6749.errors import (
    AccessDeniedError, InvalidGrantError, InvalidRequestError, InvalidScopeError, OAuth2Error,
)
from authlib.oauth2.rfc6749.grants import AuthorizationCodeGrant, RefreshTokenGrant
from authlib.oauth2.rfc6749 import AuthorizationResponse
from authlib.oauth2.rfc6750 import BearerTokenGenerator, BearerTokenValidator
from authlib.oauth2.rfc7009 import RevocationEndpoint
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oauth2.rfc8414 import AuthorizationServerMetadata
from authlib.oauth2.rfc9207 import AuthorizationServerMetadata as IssuerMetadata, IssuerParameter
from authlib.oauth2.rfc9728 import ProtectedResourceMetadata, ResourceMetadataExtension, get_well_known_url

# Authlib 1.10 logs raw issued tokens at DEBUG; fail closed against accidental
# logging settings. This module is intended for its own trusted process.
for _name in ("authlib.oauth2.rfc6749.grants.authorization_code",
              "authlib.oauth2.rfc6749.grants.refresh_token",
              "authlib.oauth2.rfc6749.authenticate_client"):
    logging.getLogger(_name).disabled = True

SCOPES = frozenset({"board:read", "actor:read", "message:write", "interaction:write", "inbox:read",
                   "inbox:write", "task:read", "task:work", "task:manage", "attachment:write",
                   "events:read", "workspace:manage", "skills:read"})
CODE_TTL = 300
TOKEN_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600
MAX_FORM = 16384
ID = re.compile(r"dcr1-[A-Za-z0-9_-]{124,2043}\Z")
CODE = re.compile(r"[A-Za-z0-9]{48}\Z")
HANDLE = re.compile(r"board_at_[A-Za-z0-9]{64}\Z")
REFRESH = re.compile(r"board_rt_[A-Za-z0-9]{64}\Z")
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}\Z")
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def _digest(kind: str, secret: str) -> str:
    return hashlib.sha256(("board-mcp:" + kind + "\x00" + secret).encode("ascii")).hexdigest()


def _scope_set(scope: str | None) -> frozenset[str]:
    if not scope or not isinstance(scope, str):
        raise InvalidScopeError()
    pieces = scope.split(" ")
    if len(set(pieces)) != len(pieces) or not set(pieces) <= SCOPES:
        raise InvalidScopeError()
    return frozenset(pieces)


def _safe_uri(value: str, *, origin=False) -> bool:
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in value) or "\\" in value:
        return False
    try:
        p = urlsplit(value)
        if p.username is not None or p.password is not None or p.fragment or not p.hostname or re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)", value, re.I):
            return False
        port = p.port
        if p.scheme != "https" and not (p.scheme == "http" and (p.hostname == "127.0.0.1" or (not origin and p.hostname == "localhost")) and port):
            return False
        if origin:
            return bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", p.hostname)) and not p.path and not p.query and p.netloc == p.hostname + (f":{port}" if port is not None else "") and not (p.scheme == "https" and port == 443)
        # Avoid ambiguous callback append and fragment-based redirects.
        keys = [k for k, _ in parse_qsl(p.query, keep_blank_values=True)]
        return not set(keys).intersection({"code", "state", "error", "error_description", "iss"})
    except (ValueError, UnicodeError):
        return False


def _loopback_key(uri: str):
    """Everything except the port, for a literal loopback HTTP callback only."""
    if not _safe_uri(uri):
        return None
    p = urlsplit(uri)
    if p.scheme != "http" or p.hostname not in ("127.0.0.1", "localhost") or p.netloc != f"{p.hostname}:{p.port}":
        return None
    return (p.hostname, p.path, p.query)


@dataclass(frozen=True)
class Config:
    origin: str
    local_development: bool = False
    token_ttl: int = TOKEN_TTL

    def __post_init__(self):
        if not _safe_uri(self.origin, origin=True) or (self.origin.startswith("http:") and not self.local_development):
            raise ValueError("canonical trusted HTTPS origin required")
        if self.local_development and not self.origin.startswith("http://127.0.0.1:"):
            raise ValueError("development mode requires literal loopback origin")
        if type(self.token_ttl) is not int or not 1 <= self.token_ttl <= TOKEN_TTL:
            raise ValueError("invalid credential TTL")

    @property
    def resource(self):
        return self.origin + "/mcp"

    @property
    def metadata_url(self):
        return get_well_known_url(self.resource, external=True)

    def as_metadata(self) -> dict:
        result = {
            "issuer": self.origin,
            "registration_endpoint": self.origin + "/oauth/register",
            "authorization_endpoint": self.origin + "/oauth/authorize",
            "token_endpoint": self.origin + "/oauth/token",
            "revocation_endpoint": self.origin + "/oauth/revoke",
            "response_types_supported": ["code"], "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
            "authorization_response_iss_parameter_supported": True,
            "scopes_supported": sorted(SCOPES - {"skills:read"}),
        }
        AuthorizationServerMetadata(result).validate([IssuerMetadata])
        return result

    def resource_metadata(self) -> dict:
        result = {"resource": self.resource, "authorization_servers": [self.origin],
                  "scopes_supported": sorted(SCOPES - {"skills:read"}), "bearer_methods_supported": ["header"]}
        # RFC 9728 requires HTTPS; explicit C7 loopback HTTP dev is a test-only
        # exception and never advertised as production-conformant transport.
        if not self.local_development:
            ProtectedResourceMetadata(result).validate()
        return result


@dataclass(frozen=True)
class Client(ClientMixin):
    client_id: str
    display_name: str
    redirect_uris: tuple[str, ...]
    scopes: frozenset[str]
    active: bool = True

    def __post_init__(self):
        if not ID.fullmatch(self.client_id) or not self.display_name or len(self.display_name) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in self.display_name):
            raise ValueError("invalid registered client")
        if not self.redirect_uris or not all(_safe_uri(u) for u in self.redirect_uris):
            raise ValueError("invalid registered redirects")
        if not self.scopes or not self.scopes <= SCOPES:
            raise ValueError("invalid registered scopes")

    def get_client_id(self): return self.client_id
    def get_default_redirect_uri(self): return None  # exact explicit redirect mandatory
    def check_redirect_uri(self, uri):
        if uri in self.redirect_uris:
            return True
        # RFC 8252 section 7.3: a native app picks its loopback port per login.
        wanted = _loopback_key(uri)
        return wanted is not None and any(_loopback_key(u) == wanted for u in self.redirect_uris)
    def check_client_secret(self, secret): return False
    def check_endpoint_auth_method(self, method, endpoint): return self.active and method == "none" and endpoint in ("token", "revocation")
    def check_response_type(self, response): return response == "code"
    def check_grant_type(self, grant_type): return grant_type in ("authorization_code", "refresh_token")
    def get_allowed_scope(self, scope):
        pieces = _scope_set(scope)
        return scope if pieces <= self.scopes else None


@dataclass(frozen=True)
class Grant:
    """Current authoritative A4 grant snapshot, never constructed from HTTP.

    Store must return None on revoked/inactive grant, delegator membership or
    service identity; scopes already intersect role/client/grant policy cap.
    """
    grant_id: str
    actor_id: str
    kind: str  # agent or service, not a Google identity/browser user
    workspace_id: str
    scopes: frozenset[str]
    expires_at: int | None
    on_behalf_of_user_id: str | None = None

    @property
    def binding(self):
        return (self.grant_id, self.actor_id, self.kind, self.workspace_id, self.on_behalf_of_user_id)

    def usable(self, now: int, scopes: frozenset[str]) -> bool:
        return (self.kind in ("agent", "service") and bool(self.grant_id and self.actor_id and self.workspace_id)
                and (self.on_behalf_of_user_id is not None if self.kind == "agent" else self.on_behalf_of_user_id is None)
                and now >= 0 and (self.expires_at is None and self.kind == "agent" or self.expires_at is not None and now < self.expires_at) and bool(scopes) and scopes <= self.scopes <= SCOPES)


@dataclass(frozen=True)
class Consent:
    """One-use trusted decision; denial is distinct from absent proof."""
    approved: bool
    grant: Grant | None = None


@dataclass(frozen=True)
class CodeRow(AuthorizationCodeMixin):
    digest: str = field(repr=False)
    client_id: str
    redirect_uri: str
    scopes: frozenset[str]
    resource: str
    grant_id: str
    actor_id: str
    kind: str
    workspace_id: str
    on_behalf_of_user_id: str | None
    code_challenge: str = field(repr=False)
    issued_at: int
    expires_at: int
    code_challenge_method: str = "S256"
    consumed: bool = False

    @property
    def binding(self):
        return (self.grant_id, self.actor_id, self.kind, self.workspace_id, self.on_behalf_of_user_id)

    def get_redirect_uri(self): return self.redirect_uri
    def get_scope(self): return " ".join(sorted(self.scopes))


@dataclass(frozen=True)
class Credential(TokenMixin):
    digest: str = field(repr=False)
    credential_id: str
    client_id: str
    code_digest: str = field(repr=False)
    grant_id: str
    actor_id: str
    kind: str
    workspace_id: str
    on_behalf_of_user_id: str | None
    audience: str
    issuer: str
    scopes: frozenset[str]
    issued_at: int
    expires_at: int
    revoked: bool = False
    now: int = 0

    @property
    def binding(self):
        return (self.grant_id, self.actor_id, self.kind, self.workspace_id, self.on_behalf_of_user_id)

    def get_scope(self): return " ".join(sorted(self.scopes))
    def check_client(self, client): return self.client_id == client.get_client_id()
    def get_expires_in(self): return max(0, self.expires_at - self.now)
    def is_expired(self): return self.now < self.issued_at or self.now >= self.expires_at
    def is_revoked(self): return self.revoked
    def is_refresh_token_active(self): return False


@dataclass(frozen=True)
class RefreshRow(TokenMixin):
    digest: str = field(repr=False)
    client_id: str
    code_digest: str = field(repr=False)
    grant_id: str
    actor_id: str
    kind: str
    workspace_id: str
    on_behalf_of_user_id: str | None
    audience: str
    issuer: str
    scopes: frozenset[str]
    generation: int
    issued_at: int
    expires_at: int | None
    consumed: bool
    revoked: bool
    now: int

    @property
    def binding(self):
        return (self.grant_id, self.actor_id, self.kind, self.workspace_id, self.on_behalf_of_user_id)

    def check_client(self, client): return self.client_id == client.get_client_id()
    def get_scope(self): return " ".join(sorted(self.scopes))
    def get_expires_in(self): return 0 if self.expires_at is None else max(0, self.expires_at - self.now)
    def is_expired(self): return self.now < self.issued_at or (self.expires_at is not None and self.now >= self.expires_at)
    def is_revoked(self): return self.revoked or self.consumed
    def is_refresh_token_active(self): return not self.is_revoked() and not self.is_expired()


@dataclass(frozen=True)
class Principal:
    actor_id: str
    kind: str
    workspace_id: str
    grant_id: str
    credential_id: str
    audience: str
    scopes: frozenset[str]
    expires_at: int
    on_behalf_of_user_id: str | None
    credential_kind: str = "board-access"


class Transaction(Protocol):
    """All methods are authoritative DB operations inside one serialized tx.

    No production adapter here. Commit/rollback is owned by store.transaction;
    it MUST hold C3/C4 authorization locks, use a trusted clock, and finish
    before a response leaves Board. Replay and revoke mutations must commit
    before success/error is delivered. Never pass raw bearer/code/consent
    handles into this port (digests only).
    """
    @property
    def now(self) -> int: ...
    def client(self, client_id: str) -> Client | None: ...
    def current_grant(self, workspace_id: str, grant_id: str) -> Grant | None: ...
    def consume_consent(self, *, session_digest: str, approval_digest: str, request_digest: str,
                        client_id: str, scopes: frozenset[str], resource: str) -> Consent | None: ...
    def save_code(self, code: CodeRow) -> None: ...
    def code(self, digest: str, client_id: str) -> CodeRow | None: ...
    def refresh_eligible(self, code_digest: str, client_id: str, issuer: str) -> bool: ...
    def consume_code_and_issue(self, code: CodeRow, token: Credential, refresh_digest: str | None) -> bool: ...
    def refresh(self, digest: str, client_id: str) -> RefreshRow | None: ...
    def rotate_refresh(self, old: RefreshRow, token: Credential, refresh_digest: str) -> bool: ...
    def revoke_refresh(self, digest: str, client_id: str, issuer: str, audience: str) -> None: ...
    def revoke_code_tokens(self, digest: str, client_id: str) -> None: ...
    def credential(self, digest: str) -> Credential | None: ...
    def revoke_credential(self, digest: str, client_id: str) -> None: ...


class Store(Protocol):
    def transaction(self) -> ContextManager[Transaction]: ...


@dataclass(frozen=True)
class Response:
    status: int
    body: dict | str | None = field(repr=False)
    headers: tuple[tuple[str, str], ...] = field(repr=False)


@dataclass(frozen=True)
class AuthorizationPreview:
    client_id: str
    display_name: str
    scopes: frozenset[str]
    audience: str
    request_digest: str  # bind browser approval to exact OAuth request


@dataclass(frozen=True)
class AccessDecision:
    principal: Principal | None
    error: Response | None


class Payload(OAuth2Payload):
    def __init__(self, data): self._data = data
    @property
    def data(self): return self._data
    @property
    def datalist(self): return {k: [v] for k, v in self._data.items()}


class Request(OAuth2Request):
    def __init__(self, method, uri, data, headers=None):
        super().__init__(method, uri, headers=headers)
        self.payload = Payload(data)
    @property
    def args(self): return self.payload.data if self.method == "GET" else {}
    @property
    def form(self): return self.payload.data if self.method == "POST" else {}


def _params(raw: str, allowed: set[str], *, ignore_unknown=False, empty_as_omitted: frozenset[str] = frozenset()) -> dict[str, str]:
    if not isinstance(raw, str) or len(raw) > MAX_FORM or re.search(r"%(?![0-9A-Fa-f]{2})", raw):
        raise InvalidRequestError()
    try:
        items = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, encoding="utf-8", errors="strict", max_num_fields=16)
    except (ValueError, UnicodeError):
        raise InvalidRequestError() from None
    data = {}
    seen = set()
    for key, value in items:
        # Apply duplicate rejection before omitting an empty optional token
        # parameter (RFC 6749 §3.2), including empty + nonempty duplicates.
        if key in seen:
            raise InvalidRequestError()
        seen.add(key)
        if ignore_unknown and key not in allowed and key != "client_secret":
            continue
        if key in empty_as_omitted and value == "":
            continue
        if key not in allowed or not value or len(value) > 2048 or any(ord(c) < 32 or ord(c) >= 127 for c in value):
            raise InvalidRequestError()
        data[key] = value
    return data


AUTH_FIELDS = {"response_type", "client_id", "redirect_uri", "scope", "state", "code_challenge", "code_challenge_method", "resource"}
TOKEN_FIELDS = {"grant_type", "client_id", "code", "redirect_uri", "code_verifier", "resource"}
REFRESH_FIELDS = {"grant_type", "client_id", "refresh_token", "scope", "resource"}
REVOKE_FIELDS = {"client_id", "token", "token_type_hint"}


def _auth_params(raw, config):
    p = _params(raw, AUTH_FIELDS, ignore_unknown=True)
    # RFC 6749 default. Never silently request write capability.
    p.setdefault("scope", "board:read")
    if set(p) != AUTH_FIELDS or p["response_type"] != "code" or p["resource"] != config.resource or p["code_challenge_method"] != "S256" or not CHALLENGE.fullmatch(p["code_challenge"]) or not ID.fullmatch(p["client_id"]) or not _safe_uri(p["redirect_uri"]) or len(p["state"]) > 512:
        raise InvalidRequestError()
    _scope_set(p["scope"])
    return p


def _request_digest(p, config):
    return hashlib.sha256(json.dumps([config.origin, sorted(p.items())], ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _response(status, body=None, headers=()):
    # Never allow intermediary caching of credentials/errors/redirects.
    clean = [(k, v) for k, v in headers if k.lower() not in {"cache-control", "pragma", "referrer-policy", "x-content-type-options"}]
    if not any(k.lower() == "content-type" for k, _ in clean):
        clean.append(("Content-Type", "application/json"))
    clean.extend((("Cache-Control", "no-store"), ("Pragma", "no-cache"),
                  ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff")))
    return Response(status, body, tuple(clean))


def _oauth_error(e: OAuth2Error):
    # Fixed public code, never Echo library descriptions which may include
    # untrusted request fields. Do not construct redirects for invalid input.
    return _response(e.status_code, {"error": e.error})


def _unavailable(): return _response(503, {"error": "temporarily_unavailable"})


class S256(CodeChallenge):
    SUPPORTED_CODE_CHALLENGE_METHOD = ["S256"]
    def is_code_challenge_required(self, request): return True


class Issuer(IssuerParameter):
    def __init__(self, origin): self.origin = origin
    def get_issuer(self): return self.origin


class BoardGrant(AuthorizationCodeGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def save_authorization_code(self, code, request):
        server = self.server
        grant = request.user
        if not grant or not grant.usable(server.tx.now, _scope_set(request.scope)):
            raise InvalidGrantError()
        server.tx.save_code(CodeRow(
            _digest("code", code), request.client.client_id, request.payload.redirect_uri,
            _scope_set(request.scope), server.config.resource, grant.grant_id,
            grant.actor_id, grant.kind, grant.workspace_id, grant.on_behalf_of_user_id,
            request.payload.data["code_challenge"], server.tx.now,
            server.tx.now + CODE_TTL if grant.expires_at is None else min(server.tx.now + CODE_TTL, grant.expires_at)))

    def query_authorization_code(self, code, client):
        row = self.server.tx.code(_digest("code", code), client.client_id)
        if row and row.client_id == client.client_id and not row.consumed and row.resource == self.server.config.resource and row.issued_at <= self.server.tx.now < row.expires_at:
            return row
        return None

    def authenticate_user(self, code):
        grant = self.server.tx.current_grant(code.workspace_id, code.grant_id)
        if grant and grant.binding == code.binding and grant.usable(self.server.tx.now, code.scopes):
            return grant
        return None

    def revoke_authorization_code_tokens(self, code, client):
        self.server.tx.revoke_code_tokens(_digest("code", code), client.client_id)

    def delete_authorization_code(self, code):
        # Authlib calls save_token first. Our save_token atomically consumes
        # this exact code and inserts the credential; never split those writes.
        if self.server.consumed_digest != code.digest:
            raise InvalidGrantError()

    def should_issue_refresh_token(self, client, authorization_code):
        return self.server.tx.refresh_eligible(authorization_code.digest, client.client_id, self.server.config.origin)


class BoardRefresh(RefreshTokenGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]
    INCLUDE_NEW_REFRESH_TOKEN = True

    def authenticate_refresh_token(self, refresh_token):
        server = self.server
        client = self.request.client
        digest = _digest("refresh", refresh_token)
        row = server.tx.refresh(digest, client.client_id)
        if not row or not hmac.compare_digest(row.digest, digest) or row.client_id != client.client_id or row.audience != server.config.resource or row.issuer != server.config.origin or not row.is_refresh_token_active() or not row.scopes <= client.scopes:
            return None
        grant = server.tx.current_grant(row.workspace_id, row.grant_id)
        if not grant or grant.binding != row.binding or not grant.usable(server.tx.now, row.scopes):
            return None
        return row

    def _validate_token_scope(self, token):
        # Initially exact original scope only. No expansion or silent scope
        # drift; absent scope means original grant. Authlib validates subset.
        super()._validate_token_scope(token)
        scope = self.request.payload.scope
        if scope is not None and _scope_set(scope) != token.scopes:
            raise InvalidScopeError()

    def authenticate_user(self, token):
        grant = self.server.tx.current_grant(token.workspace_id, token.grant_id)
        if grant and grant.binding == token.binding and grant.usable(self.server.tx.now, token.scopes):
            return grant
        return None

    def revoke_old_credential(self, refresh_token):
        # save_token atomically consumes old generation and saves new family
        # linkage; Authlib requires acknowledgment, never split writes.
        if self.server.rotated_digest != refresh_token.digest:
            raise InvalidGrantError()

    def revoke_refresh_token_tokens(self, refresh_token, client):
        self.server.tx.revoke_refresh(_digest("refresh", refresh_token), client.client_id, self.server.config.origin, self.server.config.resource)



class BoardRevocation(RevocationEndpoint):
    CLIENT_AUTH_METHODS = ["none"]
    SUPPORTED_TOKEN_TYPES = ["access_token", "refresh_token"]

    def query_token(self, token_string, token_type_hint):
        if token_type_hint == "access_token" and HANDLE.fullmatch(token_string):
            row = self.server.tx.credential(_digest("access", token_string))
        elif token_type_hint == "refresh_token" and REFRESH.fullmatch(token_string):
            row = self.server.tx.refresh(_digest("refresh", token_string), self.server.revoking_client)
        else:
            return None
        if row and row.client_id == self.server.revoking_client and row.audience == self.server.config.resource and row.issuer == self.server.config.origin:
            return row
        return None

    def revoke_token(self, token, request):
        if isinstance(token, RefreshRow):
            self.server.tx.revoke_refresh(token.digest, token.client_id, self.server.config.origin, self.server.config.resource)
        else:
            self.server.tx.revoke_credential(token.digest, token.client_id)


class Server(AuthorizationServer):
    defer_anonymous_errors = False
    def __init__(self, config, tx):
        super().__init__(scopes_supported=sorted(SCOPES))
        self.config, self.tx = config, tx
        self.consumed_digest = None
        self.rotated_digest = None
        self.verified_redirect = None
        self.revoking_client = None
        self.register_grant(BoardGrant, [S256()])
        self.register_grant(BoardRefresh)
        self.register_extension(Issuer(config.origin))
        self.register_endpoint(BoardRevocation)
        generator = BearerTokenGenerator(lambda **kw: "board_at_" + generate_token(64), lambda **kw: "board_rt_" + generate_token(64))
        def generate(grant_type, client, user=None, scope=None, expires_in=None, include_refresh_token=False, request=None):
            ttl = self.config.token_ttl if user.expires_at is None else min(self.config.token_ttl, user.expires_at - self.tx.now)
            if grant_type == "refresh_token" and request.refresh_token.expires_at is not None:
                ttl = min(ttl, request.refresh_token.expires_at - self.tx.now)
            if ttl < 1:
                raise InvalidGrantError()
            return generator(grant_type, client, user, scope, ttl, include_refresh_token, request)
        self.register_token_generator("default", generate)

    def query_client(self, client_id):
        row = self.tx.client(client_id)
        return row if row and row.active and row.client_id == client_id else None

    def create_oauth2_request(self, request): return request
    def create_json_request(self, request): raise InvalidRequestError()
    def handle_response(self, status, body, headers): return _response(status, body, headers)
    def handle_error_response(self, request, error):
        # Only an explicitly verified browser consent decision can redirect
        # an OAuth denial. Never reflect an unregistered/anonymous URI.
        if self.verified_redirect is not None and error.error == "access_denied":
            uri, state = self.verified_redirect
            result = AuthorizationResponse(uri, [("error", "access_denied"), ("state", state)], "query")
            return self.handle_response(*self.encode_response(result))
        return _oauth_error(error)
    def send_signal(self, name, *args, **kwargs): pass  # no raw credential logging

    def save_token(self, token, request):
        grant = request.user
        scope = _scope_set(token.get("scope"))
        raw_refresh = token.get("refresh_token")
        refresh_digest = _digest("refresh", raw_refresh) if raw_refresh else None
        if request.payload.grant_type == "refresh_token":
            old = request.refresh_token
            if not refresh_digest or scope != old.scopes or old.audience != self.config.resource or old.issuer != self.config.origin or grant.binding != old.binding or not grant.usable(self.tx.now, scope):
                raise InvalidGrantError()
            row = Credential(_digest("access", token["access_token"]), generate_token(32), old.client_id,
                             old.code_digest, grant.grant_id, grant.actor_id, grant.kind, grant.workspace_id,
                             grant.on_behalf_of_user_id, self.config.resource, self.config.origin,
                             scope, self.tx.now, self.tx.now + token["expires_in"])
            if not self.tx.rotate_refresh(old, row, refresh_digest):
                self.tx.revoke_refresh(old.digest, old.client_id, old.issuer, old.audience)
                raise InvalidGrantError()
            self.rotated_digest = old.digest
            return
        code = request.authorization_code
        if scope != code.scopes or code.resource != self.config.resource or grant.binding != code.binding or not grant.usable(self.tx.now, scope):
            raise InvalidGrantError()
        row = Credential(_digest("access", token["access_token"]), generate_token(32), code.client_id,
                         code.digest, grant.grant_id, grant.actor_id, grant.kind, grant.workspace_id,
                         grant.on_behalf_of_user_id, self.config.resource, self.config.origin,
                         scope, self.tx.now, self.tx.now + token["expires_in"])
        if not self.tx.consume_code_and_issue(code, row, refresh_digest):
            self.tx.revoke_code_tokens(code.digest, code.client_id)
            raise InvalidGrantError()
        self.consumed_digest = code.digest


class Validator(BearerTokenValidator):
    def __init__(self, config, tx):
        super().__init__()
        self.config, self.tx = config, tx
        self.grant = None

    def authenticate_token(self, token_string):
        if not HANDLE.fullmatch(token_string):
            return None
        from dataclasses import replace
        row = self.tx.credential(_digest("access", token_string))
        if not row or row.audience != self.config.resource or row.issuer != self.config.origin or not hmac.compare_digest(row.digest, _digest("access", token_string)):
            return None
        client = self.tx.client(row.client_id)
        grant = self.tx.current_grant(row.workspace_id, row.grant_id)
        if not client or not client.active or not row.scopes <= client.scopes or not grant or grant.binding != row.binding or not grant.usable(self.tx.now, row.scopes):
            return None
        self.grant = grant
        return replace(row, now=self.tx.now)


class McpAuthorization:
    def __init__(self, config: Config, store: Store | None = None):
        self.config, self.store = config, store

    def _transaction(self):
        if self.store is None:
            raise RuntimeError("no authoritative MCP store")
        return self.store.transaction()

    def preview(self, raw_query: str) -> AuthorizationPreview | Response:
        """GET validation only; H2 must authenticate browser before consent UI.
        Never grant on GET. Persist one-use consent in authoritative A2/A4.
        """
        try:
            p = _auth_params(raw_query, self.config)
            with self._transaction() as tx:
                server = Server(self.config, tx)
                rq = Request("GET", self.config.origin + "/oauth/authorize?" + urlencode(p), p)
                grant = server.get_authorization_grant(rq)
                grant.validate_authorization_request()
                return AuthorizationPreview(rq.client.client_id, rq.client.display_name,
                                            _scope_set(rq.scope), self.config.resource,
                                            _request_digest(p, self.config))
        except OAuth2Error as exc:
            return _oauth_error(exc)
        except Exception:
            return _unavailable()

    def authorize(self, raw_query: str, *, session_digest: str, approval_digest: str) -> Response:
        """POST after CSRF-checked consent. Port must bind one-use approval to
        current browser session, actor/grant, exact digest, consent and scope.
        Denied/expired consent creates no code and no redirect to unknown URL.
        """
        try:
            p = _auth_params(raw_query, self.config)
            if not all(isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d) for d in (session_digest, approval_digest)):
                raise InvalidRequestError()
            with self._transaction() as tx:
                server = Server(self.config, tx)
                rq = Request("GET", self.config.origin + "/oauth/authorize?" + urlencode(p), p)
                g = server.get_authorization_grant(rq)
                g.validate_authorization_request()
                scopes = _scope_set(rq.scope)
                consent = tx.consume_consent(session_digest=session_digest, approval_digest=approval_digest,
                    request_digest=_request_digest(p, self.config), client_id=rq.client.client_id,
                    scopes=scopes, resource=self.config.resource)
                if consent is None:
                    return _response(403, {"error": "access_denied"})
                if not consent.approved:
                    # The verified one-use browser refusal is a standard OAuth
                    # error response to the exact registered redirect and state.
                    server.verified_redirect = (p["redirect_uri"], p["state"])
                    return server.handle_error_response(rq, AccessDeniedError())
                user = consent.grant
                if user is None or not user.usable(tx.now, scopes):
                    return _response(403, {"error": "access_denied"})
                grant = server.get_consent_grant(rq, end_user=user)
                return server.create_authorization_response(rq, grant_user=user, grant=grant)
        except OAuth2Error as exc:
            return _oauth_error(exc)
        except Exception:
            return _unavailable()

    def deny(self, raw_query: str) -> Response:
        """Explicit grant-less browser refusal. Validate exact registered
        client/redirect/PKCE first; never create a grant, consent row or code.
        A repeated refusal is harmless, and the client validates its state.
        """
        try:
            p = _auth_params(raw_query, self.config)
            with self._transaction() as tx:
                server = Server(self.config, tx)
                rq = Request("GET", self.config.origin + "/oauth/authorize?" + urlencode(p), p)
                server.get_authorization_grant(rq).validate_authorization_request()
                server.verified_redirect = (p["redirect_uri"], p["state"])
                return server.handle_error_response(rq, AccessDeniedError())
        except OAuth2Error as exc:
            return _oauth_error(exc)
        except Exception:
            return _unavailable()

    def token(self, raw_form: str) -> Response:
        try:
            p = _params(raw_form, TOKEN_FIELDS | REFRESH_FIELDS, ignore_unknown=True, empty_as_omitted=frozenset({"resource", "scope"}))
            if p.get("grant_type") == "authorization_code":
                if set(p) != TOKEN_FIELDS or p["resource"] != self.config.resource or not ID.fullmatch(p["client_id"]) or not CODE.fullmatch(p["code"]) or not _safe_uri(p["redirect_uri"]) or not VERIFIER.fullmatch(p["code_verifier"]):
                    raise InvalidRequestError()
            elif p.get("grant_type") == "refresh_token":
                # RFC 6749 §3.2: redirect_uri is not a refresh-grant parameter.
                # It is never consulted to redirect or authorize this grant.
                p.pop("redirect_uri", None)
                if not {"grant_type", "client_id", "refresh_token"} <= p.keys() or not p.keys() <= REFRESH_FIELDS or p.get("resource", self.config.resource) != self.config.resource or not ID.fullmatch(p["client_id"]) or not REFRESH.fullmatch(p["refresh_token"]):
                    raise InvalidRequestError()
                if "scope" in p:
                    _scope_set(p["scope"])
            else:
                return _response(400, {"error": "unsupported_grant_type"})
            with self._transaction() as tx:
                server = Server(self.config, tx)
                rq = Request("POST", self.config.origin + "/oauth/token", p)
                return server.create_token_response(rq)
        except OAuth2Error as exc:
            return _oauth_error(exc)
        except Exception:
            return _unavailable()

    def revoke(self, raw_form: str) -> Response:
        try:
            p = _params(raw_form, REVOKE_FIELDS)
            if not {"client_id", "token"} <= p.keys() or not ID.fullmatch(p["client_id"]):
                raise InvalidRequestError()
            with self._transaction() as tx:
                server = Server(self.config, tx)
                server.revoking_client = p["client_id"]
                rq = Request("POST", self.config.origin + "/oauth/revoke", p)
                return server.create_endpoint_response("revocation", rq)
        except OAuth2Error as exc:
            return _oauth_error(exc)
        except Exception:
            return _unavailable()

    def authenticate(self, authorization: str | None, *, expected_resource: str, required_scopes: frozenset[str] = frozenset()) -> AccessDecision:
        """Trusted internal introspection called for every HTTP request/stream
        delivery. Caller must still revalidate same Principal in transaction
        of actual operation. Not a public introspection endpoint.
        """
        if expected_resource != self.config.resource or not required_scopes <= SCOPES:
            return AccessDecision(None, _response(401, {"error": "invalid_token"}, self.challenge("invalid_token")))
        if authorization is None:
            return AccessDecision(None, _response(401, {"error": "invalid_token"}, self.challenge(None, required_scopes)))
        if not isinstance(authorization, str) or not re.fullmatch(r"(?i:Bearer) board_at_[A-Za-z0-9]{64}", authorization):
            return AccessDecision(None, _response(401, {"error": "invalid_token"}, self.challenge("invalid_token")))
        try:
            with self._transaction() as tx:
                protector = ResourceProtector()
                validator = Validator(self.config, tx)
                protector.register_token_validator(validator)
                protector.register_extension(ResourceMetadataExtension(self.config.resource_metadata()))
                rq = Request("POST", self.config.resource, {}, {"Authorization": authorization})
                row = protector.acquire_request_token(rq, sorted(required_scopes))
                grant = validator.grant
                if grant is None:
                    raise RuntimeError("missing validated grant")
                return AccessDecision(Principal(grant.actor_id, grant.kind, grant.workspace_id,
                    grant.grant_id, row.credential_id, row.audience, row.scopes,
                    row.expires_at if grant.expires_at is None else min(row.expires_at, grant.expires_at), grant.on_behalf_of_user_id), None)
        except OAuth2Error as exc:
            scope = required_scopes if exc.error == "insufficient_scope" else frozenset()
            return AccessDecision(None, _response(exc.status_code, {"error": exc.error}, self.challenge(exc.error, scope)))
        except Exception:
            return AccessDecision(None, _unavailable())

    def challenge(self, error: str | None, scopes: frozenset[str] = frozenset()):
        if error not in (None, "invalid_token", "insufficient_scope") or not scopes <= SCOPES:
            raise ValueError("invalid challenge")
        attrs = [f'resource_metadata="{self.config.metadata_url}"']
        if error: attrs.append(f'error="{error}"')
        if scopes: attrs.append('scope="' + ' '.join(sorted(scopes)) + '"')
        return (("WWW-Authenticate", "Bearer " + ", ".join(attrs)),)
