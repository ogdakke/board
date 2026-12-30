# A5: delegated MCP OAuth authority

The private Authlib 1.10.0 provider implements authorization code + mandatory S256,
RFC 9207 issuer, RFC 8414 AS metadata and RFC 9728 resource metadata, explicit
consent and denial, short-lived opaque bearer tokens, local trusted bearer
validation, refresh rotation and RFC 7009 revocation. RFC 7591 dynamic client
registration is advertised, so a standard MCP app needs only the server URL.
Client ID metadata documents are not supported or advertised. An operator can
still register an exact public client ID, redirect URI and scope ceiling.

### Dynamic registration

`POST /oauth/register` (route 430109) accepts JSON and returns a public client:
`token_endpoint_auth_method` is always `none` and no secret is ever issued. A
request for `client_secret_basic` or `client_secret_post` is registered as
`none`, which the response states. Key-based methods are refused. Unknown
metadata is ignored and unsupported scopes are dropped, as the response shows.

The client ID is a sealed, issuer-bound record, so registration writes nothing
to the database. The actor and client rows are created in the same transaction
as the first approved grant. Preview runs the same checks and rolls back. The
consent page calls the app unverified and shows its callback origin. Loopback
callbacks may use another port at each login (RFC 8252); operator-registered
clients keep an exact URI. An omitted scope means `board:read` only.

IDs are sealed with the server's cursor key. Rotating that key makes apps
register again. Disabling a client in the database takes effect at once.

The issuer is the configured public origin. The canonical resource is that origin
plus `/mcp` (for example, `https://board.example.test/mcp`). Endpoints are `/oauth/authorize`, `/oauth/token`, `/oauth/revoke`
and `/oauth/register`.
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

## Stage 3: PostgreSQL 18.7 equivalent durable OAuth authority

The repository's D2 shared dialect facade is the single native adapter for
both SQLite and PostgreSQL. All previously frozen SQLite v1/v2 and PG v1
statements, checksums and catalog references remain unchanged. The new
PostgreSQL v2 maps the same six OAuth schema statements to TEXT COLLATE "C",
BIGINT clocks and BOOLEAN flags, preserving FK, unique session/request/client
and one-code/one-access constraints. No fallback to SQLite, no destructive
migration. D3 native PostgreSQL advisory lock guard installs the immutable
migration only under exclusive migration lock, holds shared guard after
verified catalog, and checks exact history. Version 2 checksum:
`98987fa46ec1e1f8f040750402b2e59fa41289c8728fe49c590a3c0768299457`;
cumulative PG18 catalog:
`2e30a19aa6d32dbcf8e448c1607087a6726f853203f14869549a42ac92162998`
(1132 metadata rows, independently calculated from frozen PG18.7 SQL).

Native PG auth writer acquires D2 auth_clock FOR UPDATE before actual human
credential/actor/user locks and workspace FOR UPDATE; grant and code issuance
remain serialized while the private Authlib helper executes. D1 global read
is PostgreSQL REPEATABLE READ READ ONLY; admission proof is not a permission.
For delegated domain mutations, use the new A4
`auth_locks(v:VerifiedAccess)` deriving actual credential, delegated actor,
current immutable owner user and human actor from private verified snapshot.
Then `board.db.sqlite.write_authorized(workspace,auth_locks(v),...)` and
`agents.revalidate(scope,v,rid)`, resolve actual target and consume A3
permit in that transaction. Never accept lock IDs from request input.
A4 native manual grant lifecycle now uses global-clock lock (cross-workspace
first-binding cannot race), verified human row locks, and workspace lock.
Revoking a specific credential resolves scoped credential first and locks
human and target credential rows in sorted order FOR UPDATE before workspace,
preventing inverse lock order with domain writes. Disabling an OAuth client
locks linked credential rows in sorted order before revoking and bumps global
authorization epoch. Global clock prevents competing provider credential
issuance/revocation; workspace lock protects grant/member/channel state.
PostgreSQL OAuth flags use the existing D2 dialect helpers for BOOLEAN and
null-safe equality, not SQLite integer or IS parameter syntax.

Test commands:
- `bash tests/d3/pg/run.sh` with `PG_NATIVE`, `LIBPQ_INCLUDE_ROOT`,
  `LIBPQ_LIBRARY` supplied to pinned disposable PG18.7 distribution and
  maintained libpq. Actual v1→v2 lock exclusion, process-death rollback,
  frozen v1 marker, preserved data, idempotency, exact catalog tamper
  rejection, and independent reference fingerprint passed.
- `A2_PYTHON=/absolute/path/to/venv/python D2_PG_NATIVE=/path/to/pg18.7
  D2_LIBPQ_INCLUDE=/path/to/include/postgresql sh tests/a5/durable/run.sh`.
  Requires maintained libpq development headers/runtime plus pinned
  A2/Authlib Python dependencies and psycopg fixture-only driver. Native
  auth fixture runs SQLite baseline and real PostgreSQL TLS/SCRAM on
  dedicated non-superuser database owner, no live DSN. PostgreSQL uses
  actual D3 guard per native fixture operation and asserts no SQLite file.
  A2 signed provider fixture, actual native A4 grant, Authlib code/PKCE flow,
  native credential verification and locked A4 domain permit; no seeded
  bearer. Root still owns actual H2/M2 HTTP dispatch and deployment.

## Stage 4: HTTP consent adapter and M2 authentication port

board.api.mcp_auth.routes, owns and handle are the native HTTP adapter;
root R2 must register it on a bounded worker, not reactor. Exact route IDs:
430101 GET AS metadata, 430102 GET resource metadata, 430103 GET authorize,
430104 POST authorize, 430105 POST token, 430106 POST revoke, 430107 GET
static consent JS. No collision with M2 /mcp 420101..420104. Config holds
actual admin config, trusted installed MCP helper, canonical OAuth Config
and a canonical 32-byte URL-safe review key. Startup must independently
preflight MCP helper/dependency subtree via A0, and keep metadata unadvertised
if provider is not installed or durable migration unavailable.

Browser GET runs actual A2 session verification, Authlib exact query
validation and current D1/A4 consent choices. It shows client, resource,
requested scopes, actor/workspace and grant channel constraint (bounded to
32 current eligible grants). No raw token, session/CSRF, authorization code,
state, verifier or query is embedded in HTML. Static same-origin JS obtains
synchronizer proof from actual /api/session on explicit button press,
copies original location.query into a form and performs ordinary same-origin
POST navigation. Strict-origin referrer policy prevents original query
leakage while preserving Origin; callback response is no-referrer. CSP
blocks framing, arbitrary resources and forms, permits same-origin form
and the actual Authlib-validated registered redirect origin for browsers
that check form redirects. Existing admin's authenticate_form uses the
exact same cookie parser, exact Origin, Sec-Fetch-Site and actual A2
unsafe synchronizer verification as header-authenticated JSON routes. A
signed-out account must sign in separately and reload authorization; no
unchecked return-to redirect.

Sealed AEAD review purpose board-mcp-consent-v1 binds exact session
credential, issuer, request digest, displayed choice digest, and five-minute
expiry. Use a configured distinct review key if available; the payload
has explicit purpose and cannot be accepted as an event/list cursor.
Review is not authority: POST re-renders authoritative choices, compares
digest, validates selected index, and authorize_reviewed compares the
selected current grant snapshot and Authlib request digest again in the
native writer. Existing DB one-use approval and UNIQUE session/request/client
reject identical approval/denial replay. Operators register client ID,
exact redirect(s), current actor and scope ceiling via existing native
register_client; create the actor/grant through reviewed native operator/A4
paths. NO HTTP registration, no DCR, no auto-grant, no client ID metadata
URL, no refresh. Disabled client retains immutable historical linkage and
revokes actual credential rows. Do not register an arbitrary redirect or
grant from consent user input.

Token/revoke are exact application/x-www-form-urlencoded POST, max 16 KiB,
optional UTF-8 charset only, no query parameters/compression, no duplicate
Content-Type/Origin, no cross-origin browser CORS. Public clients with no
Origin (native/CLI) are accepted. OAuth responses preserve Authlib status,
fixed safe body and validated Location/WWW-Authenticate; no raw credential
logging and no-store throughout. Metadata routes are public and disclose
no private account or client listing.

### M2 backend integration

Root real producer must pass actual registry Vec<board.mcp.protocol.Method>
to authenticate_mcp(Config,bearer,audience,methods,deadline_ns) and
revalidate_mcp(Config,Verified,audience,methods,deadline_ns). Initial
bearer MUST traverse Authlib authenticate_durable; thereafter only
internal opaque credential reference (not a raw bearer) is retained.
Native D1 checks exact linked code/client/issuer/resource/credential/grant
scope and expiry on every reference use, then A4 native proof validates.
Principal key is derived from actual workspace+actor, not a caller ID;
allowed methods are only actual registry descriptors whose required scope
is present. No fabricated methods, no token ref public endpoint. A valid
method projection is not permission for a specific object/action.

Before actual invoked domain handler, use invocation_proof(Config,Verified,
registeredMethod,rid) returning private A4 proof, actual workspace and
scopes, or deny. Native B1/B2/B3/B4/etc handler must then lock
agents.auth_locks(proof) via D2 write_authorized or read snapshot,
revalidate A4 proof in its own transaction, resolve real domain target
and consume C3/A3 permit. Never synthesize a browser principal, expose
internal credential ref, or cache permission. M2 producer remains
coordinator-owned; this adapter supplies actual auth and revalidation,
not a fake tool catalog or untested domain handler.

Tests: tests/a5/http/run.sh builds actual native dispatch fixture with
both SQLite migration and disposable PostgreSQL TLS/SCRAM non-superuser
owner/guard, runs signed A2 browser-cookie login, actual HTTP routes,
metadata, AEAD consent/CSRF/origin/replay, Authlib PKCE code/token,
M2 native auth/ref permit and revocation without seeded bearer. This is
native HTTP router dispatch using raw method/target/headers/body via
maintained http.call; production socket listener and actual external MCP
client Q5 remain separate integration gates. No deployment.
