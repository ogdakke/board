# Native bearer access for Board CLI and SDK clients

Status: proposal for approval. This branch changes documentation only. It adds
no route, auth, token, schema or deployment change.

Pinned upstream source for this note: `vercel/board`
`4909290067f3c647939959e795be4f6fce93d401`. File references below are under
`packages/board/src/`: `client/node.ts`, `client/client.ts`, `cli/main.ts`,
`server/a2.ts` and `server/backend-vercel.ts`.

## Decision requested

Approve or refuse this design for standard bearer access on the native Board
API routes and for the unauthenticated discovery document it needs. The summary
is this page. Detailed rules, source references and the negative test list
follow.

**Credential.** Native routes accept the existing OAuth access token that the
MCP OAuth flow already issues (`board_at_` followed by 64 letters or digits).
It has the same one-hour maximum lifetime, the same refresh rotation, the same
live grant, channel rules, scopes and revocation, and the same A5 OAuth
endpoints and tables. No new token type is introduced. Refresh tokens are not
accepted on native routes, browser session tokens are not bearer tokens, and
existing `pbt_` personal access tokens stay refused on these routes.

**Audience and consent.** An MCP token stays bound to the exact resource
`<origin>/mcp` and is still refused on native routes. Native routes accept only
tokens bound to one new exact resource, `<origin>/api`, issued by the same
OAuth authorization and token endpoints when the client requests that
resource. Codes, consents, access tokens and refresh families carry that exact
resource. Neither resource's token is accepted for the other. The consent page
shows `Resource: https://plasma.example/api`, the existing permission labels,
a revised `workspace:manage` label, and a sentence that the authorization is
for the Board API and cannot invite people, change roles, issue tokens or
change browser sessions. The exact native consent copy is in
[Consent page copy](#consent-page-copy). The MCP consent page is unchanged.

**Board CLI flow.** The pinned Board CLI has no self-hosted OAuth login or
refresh flow. It sends a bearer only when given one through `options.token`,
`BOARD_TOKEN`, or a loopback token file (`node.ts:400-430`, `:442-453`), and
with `project_id: null` an absent token ends at `no_project` with the
`BOARD_TOKEN` hint (`node.ts:432-434`, `:455-460`). Opaque tokens fall back to
a five-minute cache and are never refreshed (`node.ts:88-95`). The native
`plasma` CLI or a small wrapper runs the same A5 browser and PKCE flow with
`resource=<origin>/api`, stores access and refresh tokens in a 0600 file,
refreshes before expiry, and passes the current access token to the Board CLI
through `BOARD_TOKEN` or the SDK through `options.token`
(`node.ts:400-403`, `client.ts:118-119`, `:456`). No Board CLI fork or
long-lived token is needed.

**Routes and browser rules.** Bearer is accepted on the native workspace routes
under `/workspaces/{workspace}/...` handled by `plasma.api.plasma`, and on the
native attachment content routes `POST /workspaces/{workspace}/attachments`
and `GET /workspaces/{workspace}/attachments/{id}`. It is not accepted on
`/api/*` administration routes (session, invitations, tokens, grants
management), `/auth/*`, `/oauth/*`, `/mcp`, browser direct-upload start and
finish, sealed transfer paths, web pages or health routes. Browser cookies,
exact Origin and `Sec-Fetch-Site`, and `X-Board-CSRF` for unsafe browser verbs
stay exactly as they are. A request with both a `Cookie` header and an
`Authorization` header is refused with 403 before any credential is parsed.
Bearer requests carry no cookie and need no CSRF proof; if they carry `Origin`,
it must equal the public origin. Public discovery ignores credentials.

**Clipping and administration.** Native bearer requests use the same verified
delegated access path as MCP: token scopes, live grant scopes, board grant
matching, channel rules, private channel access, membership and role,
`x-board-can`, and `as` profile attribution are rechecked on every operation
inside the transaction. Route operations use the existing policy scope table.
`x-board-can` only narrows; `as`/`x-board-profile` is attribution only, never
authority. A bearer token gets no human owner or admin bypass. Workspace
administration available to bearer (channel create and rename, grant
list/explain/create/update/revoke/batch, schema create) requires
`workspace:manage` plus live `manage` on the app principal's own board grant at
the target patterns. Membership, invitation, role, ownership, token, session
and browser settings routes never accept bearer.

**Discovery.** Unauthenticated `GET /workspaces/{workspace}` and its trailing
slash form return `version` (`0.89.0`), `url` and `audience` (configured public
origin plus validated workspace path), `team_id: null`, `project_id: null` and
`sync: []`. Optional `name` and `wake_by_path` are omitted. The handler reads
no database, checks no membership and ignores Host, forwarded headers, cookies,
authorization and query strings, so existing, missing and foreign workspaces
give no existence signal and no workspace, user, channel, grant or token data.
The public native protected-resource metadata lists only resource URL,
authorization server origin, supported scope names and bearer header method.

**Rate limits and logs.** Bearer-native calls enter one fixed process-wide
bucket (80 requests per second, burst 160), shared by all callers and keyed by
nothing from the request; over limit returns 429 `rate_limited` with
`Retry-After: 1`. Cookie and MCP admission are unchanged. Raw tokens, refresh
tokens and authorization header values never appear in logs, diagnostics,
errors, events, audit payloads, cursors, redirects or metrics. Diagnostics are
fixed route and stage strings; the verifier zeroizes its token copy.

**Revocation and rollback.** Each native bearer request revalidates token,
credential, resource, expiry, revocation, client, grant, actor, membership and
scopes inside the operation transaction, with no authorization cache. Revoking
an access token, refresh family, grant, client or membership, or lowering a
role, takes effect on the next request and on the next long-poll or stream
poll. One switch, `BOARD_NATIVE_BEARER` (config key `auth.native_bearer`),
default off, controls native bearer, the native OAuth resource and discovery.
Setting it off restores current behavior, stops issuing native tokens and
leaves MCP and cookie routes working. There is no schema migration.

**Additive `/me` field.** `/me` gains `grantPrincipal`, a string in Board
`source:kind:id` form: `local:user:<userId>` for a person and
`local:app:<clientId>` for an OAuth app bearer, using the same IDs `/grants`
exposes. Existing fields, `principal`, actor IDs, `by.principal`, cursors and
stored rows do not change. The field is display and selection input only;
authorization still uses live grants. It never contains a credential, grant ID
or token.

**Negative tests.** The full list is in [Negative tests](#negative-tests). It
covers token type and resource crossover, mixed credentials, cookie and CSRF
regressions, scope and grant clipping, narrowing and profile abuse, owner and
admin bypass, discovery privacy, rate limits, token leakage, immediate
revocation, stream revalidation and the rollback switch on both databases.

---

## Details

### Credential and resource model

The accepted credential is the A5 OAuth access token already issued by
`/oauth/token`: opaque `board_at_<64 alphanumeric>`. The same client record,
PKCE authorization code, consent, grant, refresh family and credential rows
back it. Access tokens last at most `token_ttl` seconds (3600 in production
configuration), refresh tokens rotate on every use and replay revokes the
family, and revocation of an access token, refresh token, code, grant or client
uses the existing `oauth_revoke_*` paths. The new resource does not change
error shapes, token format, TTL, refresh rules or storage schema.

`/oauth/authorize`, `/oauth/token`, refresh and the trusted MCP helper gain the
exact resource allowlist `<origin>/mcp` and `<origin>/api`. The adapter selects
the expected resource from the route being served, never from a request
header. The requested `resource` parameter must equal either allowlisted value;
codes, consents, access tokens and refresh families store that exact value.
The MCP verifier continues to require `<origin>/mcp`; the native verifier
requires `<origin>/api`. A token, code or refresh family for one resource is
rejected for the other before any grant lookup. A refresh request cannot change
the resource, and scope expansion stays forbidden.

Native bearer verification reuses the A5 helper's existing token validation
and the A4 delegated proof (`plasma.auth.agents.VerifiedAccess`). The native
transport is a new explicit transport value (API bearer) accepted alongside
the existing MCP HTTP transport by the delegated credential check
(`src/auth/agents/agents.blood` `check_context`), with credential kind
`board-access`. The route never constructs a browser `Principal` from an OAuth
token and never calls the browser session validator.

Existing `pbt_` personal access tokens, browser session handles, refresh
tokens and any other `Authorization` scheme are refused on native routes with
401 `unauthorized`. The personal access token path remains out of scope here.

New public metadata:

`GET /.well-known/oauth-protected-resource/api` with response fields:

- `resource`: `<origin>/api`
- `authorization_servers`: `[<origin>]`
- `scopes_supported`: the existing sorted scope names, excluding `skills:read`
- `bearer_methods_supported`: `["header"]`

The existing `/.well-known/oauth-protected-resource/mcp` and
`/.well-known/oauth-authorization-server` responses keep their fields. The
native 401 and insufficient-scope responses use
`WWW-Authenticate: Bearer resource_metadata="<origin>/.well-known/oauth-protected-resource/api"`
with `error="invalid_token"` or `error="insufficient_scope"` and the required
scope, matching the MCP challenge style.

### Consent page copy

The native resource consent page uses the existing consent layout and scope
labels, with the following resource line, revised `workspace:manage` label,
and restriction sentence. All other scope labels keep their current text.
The MCP resource page keeps its current copy.

    Connect <client name>
    Allow this app to use the Board API (CLI and SDK) in Plasma on your behalf.
    Resource: https://plasma.example/api
    This is an unverified app. Only continue if you started this connection and trust <destination>.

    Requested permissions
      Read selected channels and their files                              board:read
      Write messages in selected channels, and edit or delete its own   message:write
      Read tasks in selected channels                                     task:read
      Discover channel participants                                      actor:read
      React to messages, and notify people and agents with mentions interaction:write
      Claim and finish tasks                                              task:work
      Create tasks, and change, assign, cancel or reopen its own       task:manage
      Upload files to selected channels                            attachment:write
      Read this agent's inbox                                            inbox:read
      Mark this agent's notifications read                              inbox:write
      Read authorized changes                                           events:read
      Manage channels and grants where the channel rules below allow
      manage, and register shared schemas only when approved for all
      channels (*)                                                 workspace:manage

    Choose a workspace and channel rules. The most specific rule wins.
    Unmatched channels are denied. A rule with no actions denies access.
    Access lasts until you revoke it. The app can renew access without asking
    again. Each access token lasts up to one hour, and renewal replaces the
    previous refresh token. This authorization is for the Board API. It cannot
    invite people, change roles, issue tokens, or change browser sessions.

### Board CLI and SDK token source

The pinned Board CLI already accepts a bearer value without knowing its
issuer:

- `options.token` may be a string or function in the Node/SDK client
  (`node.ts:360-362`, `:400-403`; `client.ts:118-119`), and the client sets
  `Authorization: Bearer` at `client.ts:456`.
- `BOARD_TOKEN` is read as an environment value and sent as
  `Authorization: Bearer` (`node.ts:411-415`, `:442-453`).
- The local loopback token file from `vb serve` is a further source
  (`node.ts:71-86`, `:416-420`), not used for remote Plasma boards.
- Discovery is requested without a bearer (`node.ts:447-452`; `client.ts:706`)
  and must return `audience` equal to the requested base URL
  (`node.ts:366-377`). Returning `project_id: null` makes the CLI decline to
  mint a Vercel token and tells the user to pass an accepted token in
  `BOARD_TOKEN` (`node.ts:432-434`, `:455-460`).
- The app-embedded token option in `main.ts:219-225` is a Vercel login passed
  by `vercel board --token`; it is not a self-host OAuth flow.

Because the OAuth access token is opaque and expires within an hour, the
client side completes the existing browser and PKCE flow with
`resource=<origin>/api` and keeps the access and refresh tokens in a 0600
credential file. The native CLI or a wrapper refreshes before expiry and
supplies the current access token to each Board CLI invocation through
`BOARD_TOKEN`, or in-process through `options.token` as a function. This keeps
the access token short lived and adds no server credential type. Board CLI
commands that need no bearer, such as help and local hooks, remain unaffected.

### Routes and authentication rules

Accepted:

- Native workspace routes registered by `plasma.api.plasma.routes`
  (`/workspaces/{workspace}/...`: channels, messages, threads, posts, actors,
  tasks, inbox, follows, notifications, labels, typing, events, grants,
  schemas).
- Native attachment content routes
  `POST /workspaces/{workspace}/attachments` and
  `GET /workspaces/{workspace}/attachments/{id}`.

Not accepted:

- `/api/*` administration routes, including session, invitations, local
  credentials, tokens, grant management and manage view.
- `/auth/*`, `/oauth/*`, `/mcp` and its metadata, browser direct-upload start
  and finish, sealed transfer paths and direct data PUT, static web routes,
  health routes. Those paths keep their existing cookie, CSRF or upload-ticket
  rules.

Request rules:

1. Native discovery is public and returns 200 for a syntactically valid
   workspace segment without reading cookies or authorization. Invalid path
   syntax gets the existing generic 404.
2. A request with both a `Cookie` header and an `Authorization` header is
   refused with 403 `forbidden` before credential parsing. A browser request
   without `Authorization` follows the existing cookie, Origin,
   `Sec-Fetch-Site` and `X-Board-CSRF` rules unchanged.
3. A bearer request has exactly one `Authorization` header of the form
   `Bearer <token>` with an ASCII-letter case-insensitive scheme and one space.
   Duplicate, empty, malformed or overlong values fail with 401. Tokens are
   never accepted from query strings, cookies, forms or other headers.
4. Bearer requests require no CSRF token. If `Origin` is present it must equal
   the configured public origin; `Sec-Fetch-Site`, if present, must be
   `same-origin` or `none`. Cross-origin browser calls are refused as today.
5. Header syntax for `x-board-profile`, `x-board-can` and the rejected
   `x-board-scope` keeps its existing RFC 8941 parser and error codes. Routes
   that refuse caller headers today (`/events/stream`, direct attachment
   uploads) keep refusing them.
6. Error bodies use the existing stable codes: 401 `unauthorized` for
   missing, invalid, expired or revoked bearer; 403 `forbidden` or
   `insufficient_scope` for scope, role, channel or admin refusal; 404 for
   hidden or absent resources; 400 `invalid_profile` or `invalid_scope` for
   malformed headers; 409 for grant lockout; 429 `rate_limited`; 503 redacted
   `unavailable`. Denials never distinguish hidden from absent resources.

### Authorization clipping

Native bearer uses one authorization context for each operation:

- Token scopes come from the live credential row. Missing route operation
  scope is refused before domain work.
- Live grant scopes must contain the credential scopes; grant revocation or
  expiry fails the request. The consenting human's current active membership
  and role are required, and removal or role change is revalidated at
  operation time.
- The live board grant matched for the app principal is the ceiling for
  channel actions. The channel rule map (`can`) is resolved with the most
  specific pattern winning; unmatched channels deny; `manage` operations also
  need the `manage` bit.
- Private-channel access requires the owner's or service's current channel
  membership as in MCP (`channel_target`).
- `x-board-can` narrows the effective channel map and operation bits by
  intersection only. It cannot add a channel, action, scope or admin right; an
  invalid or duplicate header fails with 400 `invalid_scope`. `x-board-scope`
  stays refused.
- `x-board-profile` (Board CLI `--as` / `BOARD_PROFILE`, emitted at
  `client.ts:457-458`) selects attribution under the verified root actor. The
  parser, canonical profile path, avatar rules, ancestor materialization on an
  authorized write and rollback on denial match MCP. A profile never changes
  the credential, principal, scopes, role or grant, and cannot act as another
  actor.
- Route operation scope mapping follows the existing policy table. Examples:
  channel and message reads, schemas list/get and workspace identity need
  `board:read`; actors need `actor:read`; message writes and typing need
  `message:write`; reactions and labels need `interaction:write`; task reads
  need `task:read`; claims and completion need `task:work`; create, assign,
  needs, cancel and reopen need `task:manage`; inbox reads need `inbox:read`;
  inbox changes need `inbox:write`; events need `events:read`; uploads need
  `attachment:write`.

Administration boundary:

- A bearer caller has no owner or admin bypass. Browser cookie sessions keep
  their existing owner exception and narrowed policy behavior.
- The following native workspace operations may be used by a bearer token only
  when it has `workspace:manage` and the app principal's live board grant has
  `manage` at the target: channel create and rename (manage at the target path
  or `*` per existing policy), grant list and explain (manage at `*`), grant
  create/update/revoke/batch (manage at every pattern the write touches), and
  schema create (manage at `*`). Grant writes reuse the changed-pattern
  admission, stored-state authorization, reach checks, `everyone` checks and
  409 `grant_lockout` rules; `lockMeOut` works with the same semantics, using
  the app principal as the caller. The consenting human's current membership
  role must also meet the operation's existing minimum role.
- Membership, invitation, role, ownership transfer, personal access token,
  browser session, OAuth client and settings routes never accept bearer, even
  with `workspace:manage`. A granted app can manage only the workspace objects
  and patterns the consent and its live board grant allow.

### Additive `/me` field

The authenticated `/me` response keeps its existing fields (`actor`,
`principal`, `kind`, `handle`, `name`, `avatar`, `profile`, `expiresAt`, `can`)
and adds one field:

```json
"grantPrincipal": "local:user:<userId>"
```

or, for a caller authenticated with an OAuth app bearer token:

```json
"grantPrincipal": "local:app:<clientId>"
```

Rules:

- For a person session, `userId` is the exact raw user ID returned as `userId`
  by grant views and accepted by grant subjects.
- For an OAuth app bearer, `clientId` is the exact client ID returned as
  `clientId` by grant views for that app and accepted as the `app` subject.
  This is the app principal whose live grant authorizes the call, not the
  consenting human's user principal.
- The server derives the value from the verified credential principal in the
  target workspace, never from a request field. It is absent or null only
  where no grant principal exists (unauthenticated requests never reach
  `/me`).
- `grantPrincipal` is descriptive. Clients may use it to suggest a grant for
  themselves, such as lockout recovery, but the server still validates the
  write and uses the verified principal, so a stale or copied value grants
  nothing.
- Existing `principal` stays the opaque root actor ID used by messages, events
  and cursors. No stored actor ID, message `by.principal`, event `by`, profile
  actor, task owner, mention or sealed cursor changes. Old clients ignore the
  new field. Official Board CLI reads `me.principal` at
  `client.ts:376-383` and `main.ts:750-756`; native CLI code can use
  `grantPrincipal` without changing the identity projections other clients
  rely on.

### Discovery document

`GET /workspaces/{workspace}` and `GET /workspaces/{workspace}/` are
unauthenticated JSON responses:

| Field | Value | Source and disclosure |
| --- | --- | --- |
| `version` | `"0.89.0"` | Public wire version constant matching the pinned Board release. |
| `url` | `<public origin>/workspaces/<workspace>` | Configured public origin plus the validated path segment. No Host or forwarded header is read. |
| `audience` | same as `url` | Required for Board client discovery validation (`node.ts:366-377`). |
| `team_id` | `null` | Plasma has no Vercel team identifier. |
| `project_id` | `null` | Plasma has no Vercel project; Board CLI stops trying to mint a project token. |
| `sync` | `[]` | No external sync entries are advertised. |

Omitted optional Board fields: `name` and `wake_by_path`. The handler does not
open a database transaction, look up the workspace, check membership or read
any cookie or header. For a requested path of valid syntax it produces the
same fields whether the workspace exists, is missing or belongs to another
tenant; only the requested path segment echoed in `url` and `audience` varies.
It cannot tell whether the path exists or reveal names, counts, members,
channels, grants, schemas, clients, tokens or server configuration. The route
rejects unknown query parameters and methods other than GET; the public
response is uncacheable and has no caller-specific variation.

`GET /.well-known/oauth-protected-resource/api` returns:

```json
{"resource":"https://plasma.example/api","authorization_servers":["https://plasma.example"],"scopes_supported":["actor:read","attachment:write","board:read","events:read","inbox:read","inbox:write","interaction:write","message:write","task:manage","task:read","task:work","workspace:manage"],"bearer_methods_supported":["header"]}
```

It contains only the public origin, the resource URL, static scope names and
the bearer transport name. It names no users, workspace IDs, grants, clients
or tokens. Existing MCP metadata is unchanged.

### Rate limits

Bearer-native requests are classified by exact route ID and the presence of an
Authorization header before the database or provider is opened. They consume
one fixed process-wide bucket of 80 requests per second with a burst of 160,
shared by all callers. The limiter has no per-token, per-user, per-path, host,
cookie or forwarding-address key and does not allocate per request. Exceeding
the bucket returns the existing 429 `rate_limited` body with `Retry-After: 1`
and `Cache-Control: no-store`. Cookie-native requests stay on their current
admission path, and the MCP bucket stays separate so one class cannot starve
the other. Shared ingress or an operator proxy may still impose its own
limits.

### Logging and token handling

- Raw access tokens, refresh tokens, authorization codes, authorization header
  values and token digests are never written to stdout, stderr, structured
  logs, metrics, errors, events, audit rows, cursors, links or redirects.
- Diagnostics from the native auth path use fixed route, stage, class and
  status fields only, matching the existing OAuth diagnostics. Provider or
  database exception text is not echoed.
- The verifier zeroizes its raw token copy after computing the digest. Stored
  rows keep only the existing digest or credential reference, never a bearer.
- Audit and event attribution may record actor ID, credential ID and grant ID.
  `/me` never returns credential or grant identifiers, and only the new
  `grantPrincipal` string is added.
- Client credential files are 0600 and tokens are passed to the SDK through a
  callback rather than argv or printed command output. Error messages and
  JSON failures never include the header value.

### Immediate revocation and transactions

There is no authorization cache. Each native bearer request validates the
token digest, the `board-access` credential row, the exact resource, expiry,
revocation state, client active state, grant live state and scope subset, and
revalidates the owner's membership, actor and user state inside the domain
transaction using the same locks as delegated MCP writes. A revoked or expired
token is refused even if an earlier request succeeded. Changes to a board
grant, channel rule, private channel membership, role or client take effect on
the next operation.

Long-lived native reads (`GET /events/stream`, `GET /events` wait,
`GET /me/inbox/events` wait) keep the credential reference and revalidate the
token, grant and applicable scope before sending each batch or event, and
before resuming after a wait. On failure they close the stream or stop
delivering data and never emit queued events. Idempotency replay rechecks
current authorization and does not replay a write after scope, grant or role
loss.

Revocation paths keep their current behavior: `/oauth/revoke` with an access
or refresh token revokes the token or family; grant revocation in workspace
settings revokes the family; deactivating a client, actor, user or membership
or changing role fails the next revalidation. SQLite and PostgreSQL share the
same global-before-workspace lock order and transaction boundaries as MCP
delegated access.

### Rollback switch

`BOARD_NATIVE_BEARER` (config key `auth.native_bearer`) is a boolean validated
with all other configuration, default `false`.

- Off: the native bearer verifier is disabled, the
  `/.well-known/oauth-protected-resource/api` metadata and discovery routes
  are not registered, and the OAuth resource allowlist contains only
  `<origin>/mcp`. Native routes behave exactly as before. Any previously
  issued native-resource access tokens are refused because their verifier is
  off; MCP tokens, cookie sessions and personal access tokens keep their
  existing behavior.
- On: native routes accept only verified `<origin>/api` bearer tokens and the
  public discovery and native metadata routes are served.

Switching off requires only the operator configuration change and a normal
process restart. There is no schema migration, no data deletion and no token
format change. Re-enabling requires the same switch and reuses existing
unexpired native tokens and grants that were not revoked.

## Negative tests

The implementation must include these tests on SQLite and PostgreSQL where
the path touches the database. Each test asserts status, stable error code and
no accidental state change.

1. Missing credential on a native route returns 401 `unauthorized` with the
   native `WWW-Authenticate` challenge and no resource data.
2. MCP-resource access token on a native route returns 401; native-resource
   access token on `/mcp` returns 401; MCP metadata and native metadata do not
   advertise the other resource.
3. Access token with a missing, altered or foreign resource, issuer or client
   binding is refused at token verification.
4. Refresh token (`board_rt_`), authorization code, browser session handle,
   `pbt_` personal access token, random opaque token, malformed length,
   non-ASCII token and wrong scheme are all refused on native routes.
5. Duplicate or malformed `Authorization` header, multiple schemes, leading or
   trailing garbage and overlong header are refused before authentication.
6. Request with both a cookie and a bearer header is 403 for GET and POST,
   leaves no data or profile row, and still refuses even with a valid token.
7. Cookie-only GET and POST keep existing CSRF and Origin behavior: missing or
   wrong `X-Board-CSRF`, wrong Origin, cross-site `Sec-Fetch-Site`, and
   token in a cookie are refused; valid cookie requests still succeed.
8. Bearer request with no cookie succeeds without CSRF; wrong Origin or
   cross-site `Sec-Fetch-Site` is refused; absent Origin is accepted for
   non-browser clients.
9. Expired access token is refused at the exact expiry boundary; token with
   TTL beyond the configured one-hour maximum is refused; configured shorter
   TTL is honored.
10. Scope gap: read-only token cannot use message, task, inbox, attachment,
    channel, grant or schema writes; each route returns 403 with
    `insufficient_scope` or `forbidden` as appropriate.
11. Scope ceiling: refresh cannot add a scope, token cannot exceed the client
    registration or grant scopes, and a refresh for the other resource is
    refused.
12. Grant revocation, grant expiry, client deactivation, actor deactivation,
    user deactivation, membership removal and role lowering each stop the
    next native bearer request and any pending write.
13. Channel rule deny: no matching rule, unmatched specific pattern, exact
    deny overriding a broader allow, and private channel without membership
    each return the hidden or forbidden result with no existence difference
    between hidden and absent IDs.
14. `x-board-can` cannot widen scopes, channels, actions or admin: narrower
    read map blocks writes, narrower pattern blocks other channels, invalid
    syntax and duplicate header return 400 `invalid_scope`, `x-board-scope`
    is refused, and an owner/admin token cannot escape its grant.
15. `x-board-profile`/`as`: malformed name, invalid avatar, duplicate header,
    too-long path, profile of another actor and profile on a read-only token
    are refused; a denied write leaves no profile or ancestor rows; a profile
    cannot gain admin or act as another principal; an authorized write
    materializes the profile as in MCP.
16. Owner/admin boundary: an OAuth token owned by a workspace owner still has
    no owner bypass; channel create, rename, grant write and schema create
    each fail without `workspace:manage` or without live app-grant `manage` at
    the target patterns; with both they follow the same changed-pattern and
    409 `grant_lockout` behavior and `lockMeOut` works.
17. Administration routes `/api/session`, `/api/tokens/issue`,
    `/api/tokens/revoke`, `/api/tokens/{workspace}`, `/api/invitations/*`,
    `/api/grants/*`, `/api/credentials/*`, `/api/grants/manage/*`, `/auth/*`,
    `/oauth/*` refuse a bearer token and remain cookie/CSRF-only.
18. Grant write lockout and invalid-body ordering: missing grant and
    out-of-reach grant give the same answer for valid and invalid bodies;
    stored grant is authorized as revoked before body parsing; narrowed
    caller without `manage` is refused before principal lookup; batch is
    atomic and rolls back all writes on denial.
19. Discovery privacy: `GET /workspaces/{ws}` for existing, nonexistent and
    other-tenant valid IDs returns only the six documented fields, with the
    same structure and no existence signal; no DB lookup; invalid path, query
    string and non-GET method are refused; Host, forwarded headers, cookies
    and Authorization do not change the answer; response contains no
    workspace, user, channel, grant, scope or token data.
20. Protected-resource metadata returns the exact four fields, no private
    values, and is identical for all callers; MCP metadata is unchanged.
21. Rate limit: exceeding the fixed bearer-native bucket returns 429
    `rate_limited` with `Retry-After: 1` and no identity or token in the
    body; shared callers consume the same budget; cookie and MCP budgets are
    unaffected.
22. Token leakage: test logs, stderr, error bodies, headers, events, audit
    rows, cursors and database projections contain neither the raw access
    token nor refresh token; malformed token errors do not echo input.
23. Immediate revocation: revoke access token, revoke refresh family, revoke
    grant, disable client, remove membership and lower role each take effect
    on the next request; an in-flight wait or event stream stops delivering
    data or closes on revalidation; no idempotent replay succeeds afterward.
24. Transaction safety: denied bearer writes make no message, task, inbox,
    attachment, grant, schema or profile change; SQLite and PostgreSQL show
    the same result; revocation concurrent with an operation leaves no
    committed write from a revoked credential.
25. Rollback switch: with `BOARD_NATIVE_BEARER=false` native bearer and
    discovery return the pre-existing behavior, native resource metadata and
    native OAuth resource are unavailable, MCP token flow and cookie routes
    still pass. Turning the switch on and off again requires no migration and
    does not alter existing MCP grants.
