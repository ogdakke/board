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

## Stage 2: authoritative native SQLite adapter

The previous stage's default Store.Unavailable and test-only protocol probe
remain intentionally fail-closed. Production integration now uses the new
**explicit durable entry points** in `src/auth/mcp/durable.blood`, not the
default `invoke` store. All protocol decisions occur in Authlib; all business
authority and persistence occur in D1/A2/A4/A3. A native global writer
serializes consent, code and credential CAS, durable issuance/revocation
and scope epochs; read-only validation uses native snapshot. The helper's
commit acknowledgement completes the private protocol only. No result or
raw credential escapes the enclosing native callback until SQLite commit
succeeds; rollback/malformed reply/crash/unknown commit aborts. A read-only
Authlib denial may legitimately roll back its helper context and return the
standard denial without a mutation. Native read-only operations have an
explicit store-operation allowlist.

**API for coordinator** (trusted internal ports, not standalone HTTP handlers):

- `register_client(id,actor,name,redirects,scopes)`: operator-only insertion
  bound to an existing active distinct A4 actor. No client can self-register,
  change redirect/scope/actor or impersonate another client's agent. Invalid
  OAuth configuration cannot authorize; Authlib performs exact full validation.
  `disable_client(id)` permanently disables this registration, revokes all its
  OAuth-linked access credentials and bumps authorization epoch atomically.
- `preview_durable(inst,config,raw_query)`: Authlib preview JSON or protocol
  error. GET may render consent but never issue a code. Do not mix authorized
  browser UI and anonymous remote auth. Use configured exact origin/resource.
- `authorize_durable(inst,config,h:accounts.Principal,raw_query,workspace_id,
  grant_id,approved,rid)`: ONLY after H2 has displayed exact client, grant,
  requested scopes and resource to the human and received explicit approve or
  deny with A2 authenticate_unsafe (actual Origin and CSRF). Re-evaluates
  original query and A2 session/membership in one native writer. Agent grants
  require same current human owner (not admin impersonation) and member or
  stronger role; service grants require owner/admin. Grant's actor must match
  immutable client actor, and scopes must fit current grant and client ceiling.
  One-use native consent binds session credential, request digest, client,
  workspace/grant, scope/resource, expiry; repeated identical request for the
  same session/client is rejected (including an earlier denial). No caller
  supplies an approval secret or authority ID. Only digest stored. Caller
  must not invoke this operation for GET or auto-approve requests.
- `token_durable(inst,config,raw_form)`, `revoke_durable(...)`: form POST only,
  strict content type/body limits in HTTP transport. Exact Authlib Response
  serialized with status/body/headers. Never log any raw forms or responses.
- `authenticate_durable(inst,config,authorization:Option<str>,
  required_scopes:Vec<str>,rid)`: returns `DurableAccess` with private
  `A4.VerifiedAccess` or protocol error response. Authlib checks client, code
  linkage, issuer, exact resource, scope, expiry and current grant, then A4
  rechecks persisted native credential and authorization; native SHA-256
  hashes exact MCP namespace+NUL+Authlib handle (different format from A0's
  local-cli canonical 43-char token helper). Native MCP dispatcher must pass
  opaque proof into A4 revalidate in every actual DB operation and use A3
  permits; never cache the admission as permission. Do not expose public
  introspection or project the credential metadata to unauthenticated callers.

The private helper and runtime dependencies must be installed as a trusted
read-only package; use A0 installation preflight at startup, not caller
provided script or interpreter. A bounded worker, concurrency/rate limits
and redaction are required at public routes. SQLite deliberately holds the
single writer while the helper completes (hard 20 s private process timeout);
this is a correctness-first adapter, not throughput benchmark.

### Migration v2

D3's v1 SQL, checksum and catalog remain immutable. v2 creates
mcp_oauth_clients, mcp_oauth_consents, mcp_oauth_codes, mcp_oauth_access and
two supporting indexes, with FK bindings to existing native actor, browser
session, grant and credential. No user-data rewrite or generated reset.
Version marker and catalog committed atomically using native migration
lock; v1 binary refuses v2 rather than downgrade. New checksum
`4637f4507f5761abaae8ff88b010a1cb1d7dad40c191429ca8c22b563f1ad843`,
v2 cumulative catalog fingerprint
`5e7889ffb7355de6b8a86c12c020cd5300baef234b91f85177bf6dc58588857f`.
Exact migration SQL is pinned in `src/db/migrate/migrate.blood`; D3's v1
fixture remains separate and actual v2 upgrade/crash/recovery is exercised
in the D3 blackbox. Root must report schema version 2 and preserve the
migration history. PG does not yet support this adapter: D2/D3 must add
equivalent reviewed migration, transaction/authorization locking, and actual
independent driver coverage. Never fall back to SQLite for PG config.

### Native test commands

`A2_PYTHON=/absolute/path/to/venv/python sh tests/a5/durable/run.sh` uses
actual native Blood compiler 0.0.26, pinned SQLite library and D3 migration,
A2 signed test-only Google provider, real A4 grant issuance, real Authlib
authorization/PKCE exchange and native digest/verified credential, replay,
scope/audience and token/revocation/expiry checks. No manually seeded bearer.
Only operator actor registration and negative DB expiry injection are fixture
SQL. `bash tests/d3/run.sh` checks actual v1→v2 migration with native lock,
SIGKILL rollback and data preservation, exact catalog/marker checks.
The root integrated server/H2 consent UI, M2 real tool dispatch, externally
registered client interoperability Q5, production installation and public
deployment remain separate gates.
