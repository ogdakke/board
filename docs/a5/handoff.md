# A5: delegated MCP OAuth authority

The private Authlib 1.10.0 provider implements authorization code + mandatory S256,
RFC 9207 issuer, RFC 8414 AS metadata and RFC 9728 resource metadata, explicit
consent and denial, short-lived opaque bearer tokens, local trusted bearer
validation and RFC 7009 revocation. No refresh, dynamic registration or client
metadata URL advertised. Register exact public client ID + redirect URI +
scope ceiling in the authoritative DB. Real client interoperability remains
Q5; configure Executor manually only if it supports pre-registration.

The canonical resource is `https://board.danielwargh.com/mcp`, issuer is the
origin, and endpoints are `/oauth/authorize`, `/oauth/token`, `/oauth/revoke`.
Metadata paths are `/.well-known/oauth-authorization-server` and
`/.well-known/oauth-protected-resource/mcp`. Local explicitly enabled loopback
origin `http://127.0.0.1:8080`; no arbitrary insecure origin. C7 owns the chosen
config. Never derive resource from untrusted Host or forwarded headers.
Google OIDC and browser session cookies never substitute for a Board token.

## Native integration contract

`board.auth.mcp.invoke(Installation, Config, Operation, arguments)` uses a fixed
absolute installed Python executable and helper script (Python -I, empty
environment, stderr discarded, bounded private inherited JSON-lines pipes,
20s deadline). Package authorization.py, helper.py, requirements in a
read-only trusted directory. Requirements are exactly pinned. Invoke on a
bounded worker (not reactor); don't log frames, requests or responses.
No HTTP service, port or database credentials belong to the Python helper.
The default Store.Unavailable rejects every authority call. The native
authority adapter is not yet implemented; no auth routes should be published
as ready, and no store fixture may be used in production.

Input operation arguments:
* metadata: empty object
* Preview: raw_query (original form-encoded string)
* Authorize: raw_query, session_digest, approval_digest; H2 first verifies
  browser session, invite/current membership, CSRF, explicit approve/deny;
  create one-use approval binding session + exact preview digest + grant.
* Token/Revoke: raw_form (original form-encoded POST body, enforce content
  type and size in H2). Return response status/body/headers exactly.
* Authenticate: authorization header or null, expected_resource from fixed
  config, required_scopes from native tool policy. Never take scope/audience
  needed for authorization from untrusted client input. This is NOT a public
  token introspection endpoint.

The native Store layer is request/worker-local, authoritative DB transaction
binding, not Python state. Each call accepts a fixed operation and typed JSON
records as defined in authorization.py dataclasses and helper.py Transaction.
Return Some(JSON null) on successful void/not-found calls, None on failure.
Begin/commit/rollback have empty args; commit must be durable before reply.
Abort is idempotent and rolls back an unfinished transaction. No generic SQL,
network access or raw credential/approval handles in store calls. The store
clock is authoritative epoch seconds (convert C4 milliseconds consistently).
All grant reads use workspace_id + grant_id composite isolation and recheck
membership/role, active service/actor and current grant scope and expiry.
Consent is atomic one-use lookup/consume with session_digest, approval_digest,
request_digest, client_id; result {approved, grant} or null. Code rows persist
only digest plus client, redirect, resource, grant, scopes, S256 challenge,
expiry and consumed marker; issue atomically CAS unconsumed code and create
C3 delegated credential plus client/issuer/code digest linkage in same
transaction. Replay revokes previous code-linked access credential;
revoke_credential is client-bound. Persist only SHA256 domain-separated
digests (board-mcp:access NUL + raw, board-mcp:code NUL + raw).
Credential reads and revoke are digest keyed. Never store raw token/code.

Remaining blockers: actual C4 migration and A2/A4 durable store adapter,
H2 consent/CSRF flow and route installation, M2 authorization integration,
Q5 external client setup. Authlib implements OAuth wire protocol; native
business and policy authority remains with Board as above. No deployment.

## Tests

With Python 3 virtual environment, install `src/auth/mcp/requirements.txt`.
`python -m unittest discover -s tests/a5 -v` runs 16 tests including actual
localhost HTTP fixture, SQLite atomic race/replay, wrong audience, wrong
PKCE, expiry, actor and grant drift, credential revocation, redaction and
closed default store. Fixture is exclusively under tests. Native probe
compiles under Blood 0.0.26 and executes real helper metadata + preview
with fixture and closed default store. Run `tests/a5/run-native.sh /absolute/path/to/venv/bin/python`.
