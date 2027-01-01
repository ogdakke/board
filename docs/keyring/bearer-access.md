# Native bearer access for Board CLI and SDK clients

Status: proposal for approval. This branch changes documentation only. It adds
no route, auth, token, schema or deployment change.

Pinned upstream source for this note: `vercel/board`
`4909290067f3c647939959e795be4f6fce93d401`. File references below are under
`packages/board/src/`: `client/node.ts`, `client/client.ts`, `cli/main.ts`,
`server/a2.ts` and `server/backend-vercel.ts`.

## Decision requested

This asks for two separate approvals so the first can ship without the second.

**What changes.** A command line tool gets access to the Board API by using
the same OAuth access token the MCP connection already issues. There is no new
token type. Access still lasts at most one hour, follows the same grant and
channel rules, and is revoked the same way. A token issued for the MCP server
keeps working only there. Native API access uses its own exact resource
(`<origin>/api`), shown on the consent page, so nobody gets native API access
from an MCP-only consent. A small public discovery document tells the Board
CLI where the board is; it contains only the protocol version, the public
address and audience, null team and project IDs, and an empty sync list, with
no workspace or user data. `/me` gains one additive field,
`grantPrincipal`, for the caller's grant identity.

**Approval A: everyday work.** With a bearer token the caller can read
channels, messages, tasks and files; create a channel at a destination path
where it has read and post; post, reply and edit or delete its own messages;
react and label; upload and download files; use tasks and inbox; read actors,
typing and events; and follow or unfollow. Channel create uses the exact Board
rule: it needs `board:read` and `message:write` scopes plus live `read` and
`post` on the destination path from the OAuth grant's channel rules, the app's
live board grant and `x-board-can`. It never needs `workspace:manage`, and it
does not reveal hidden channels or whether an existing path the caller cannot
read exists. Other actions need the same scopes and channel rules as MCP.
Approval A requires no `workspace:manage` consent and is usable on its own.

**Approval B: workspace management.** Separately, with an additional
`workspace:manage` scope and live `manage` permission from the caller's own
app grant, a bearer token may rename channels, list, explain, create, update,
revoke or batch grants, and register schemas. Channel create is not part of
this approval; it belongs to Approval A. There is no owner or admin bypass.
This capability has its own switch and can be left off while Approval A works.

**Who can do what.** A bearer token acts as an app or agent under the
consent-giver's current workspace membership. Token scopes, the live OAuth
grant's channel rules and scopes, and the app's live board grant all cap the
call. Private channel membership still applies. `x-board-can` can narrow the
call and never widen it. `--as` / `x-board-profile` changes attribution only,
never identity or authority. Bearer tokens never reach membership, invitation,
role, ownership transfer, token, session, account or browser settings routes,
and never get browser owner or admin rights.

**What can go wrong.** A stolen token is short lived and can be revoked at
once: the next request, and the next poll of a running event stream, fails.
Tokens are not written to logs, errors, events or cursors. A request carrying
both a cookie and a bearer is refused, and browser cookie and CSRF rules do not
change. The native CLI sends a token only to the exact origin that issued it
and refuses redirects or a changed URL. A token for the MCP resource is refused
on native routes. On a shared machine, a file lock and one atomic write stop
parallel CLI processes from rotating the same refresh token and logging
everyone out. If a process dies between the server rotating a refresh token and
the file write, the next run refuses to replay the old token and asks for one
new sign-in instead of revoking the whole family.

**How to turn it off.** `BOARD_NATIVE_BEARER` (config key
`auth.native_bearer`) is one switch and defaults to off. Turning it off stops
all native bearer access, stops native-resource OAuth issuance, removes the
public discovery route and leaves MCP and browser cookie access working. No
migration is required. `BOARD_NATIVE_BEARER_ADMIN` is a second switch,
default off, that controls only Approval B. Turning it off leaves Approval A
working. Public discovery has its own rate limit, and unauthenticated requests
cannot spend a signed-in caller's request budget.

**What is inside.** Details after this page cover the exact token audience and
consent text, the CLI client registration and headless sign-in, credential file
locking and crash handling, destination checks, authorization rules, the
additive `/me` field, discovery fields and privacy, rate limits and memory
bounds, revocation, the switches and the negative test list.

---

## Details

### Credential and resource model

The accepted credential is the A5 OAuth access token already issued by
`/oauth/token`: opaque `board_at_<64 alphanumeric>`. The same client record,
PKCE authorization code, consent, grant, refresh family and credential rows
back it. Access tokens last at most `token_ttl` seconds (3600 in production
configuration). Refresh tokens rotate on every use and replay revokes the
family. Revocation of an access token, refresh token, code, grant or client
uses the existing `oauth_revoke_*` paths. The new resource does not change
error shapes, token format, TTL, refresh rules or storage schema.

`/oauth/authorize`, `/oauth/token`, refresh and the trusted MCP helper gain the
exact resource allowlist `<origin>/mcp` and `<origin>/api`. The adapter selects
the expected resource from the route being served, never from a request
header. The requested `resource` parameter must equal either allowlisted value.
Codes, consents, access tokens and refresh families store that exact value.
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

### Shared invariants

These hold together across the whole design:

- The native resource audience is `<origin>/api`, exact and separate from the
  MCP resource `<origin>/mcp`; neither token is accepted for the other.
- Authorization uses PKCE S256 with a public loopback client and no client
  secret.
- There is no schema migration; existing tables, token format, actor IDs and
  cursors are unchanged.
- Revocation takes effect immediately on the next request and on the next
  poll of a long-running wait or event stream.
- A bearer caller has no owner or admin bypass; every operation is bounded by
  the live scope and grant intersection, with Approval B manage operations
  requiring both the scope and the grant's `manage` bit.

### Two approvals and two switches

Approval A covers all native bearer routes that do not require
`workspace:manage`, including channel create under Board's read and post rule.
It is controlled by `BOARD_NATIVE_BEARER` and works with
`BOARD_NATIVE_BEARER_ADMIN` off. When the admin switch is off, the native
resource does not accept `workspace:manage` in an authorization request and
the native consent page does not offer workspace management scopes.

Approval B adds the fixed workspace-management operation allowlist described
under [Authorization clipping](#authorization-clipping): channel rename, grant
operations and schema registration. It requires both `BOARD_NATIVE_BEARER`
and `BOARD_NATIVE_BEARER_ADMIN` to be on. Turning the admin switch off removes
only those operations from bearer access. Existing native-resource tokens that
carry `workspace:manage` lose the admin operations but keep their Approval A
scope rules. MCP `workspace:manage` behavior for schema registration is
unchanged in all cases.

### CLI client identity

The native CLI reuses the existing public client registration flow in
`src/cli/oauth.blood`: `POST /oauth/register`
(`src/auth/mcp/registration.blood`) with a loopback redirect callback,
`token_endpoint_auth_method: "none"`, PKCE `S256`, and a requested scope list
containing only the scopes the user asks for (`--scope`). There is no fixed
client and no client secret. The registered client display name is
`Plasma CLI`.

The callback is `http://127.0.0.1:<port>/<path>`, default path `/callback`.
The server already treats loopback ports as interchangeable for a registered
native app (RFC 8252; `authorization.py:89-99,170-172`), so the CLI can bind a
short-lived local listener on port 0 and register the callback it actually
bound. The credential file stores the returned `client_id`, origin, resource,
client scope, access token, refresh token and expiry. Later refreshes use the
stored `client_id`; they do not register again.

Headless hosts have no browser on the same machine. The CLI prints the
authorization URL. The person opens it in a browser elsewhere, approves the
request, and then either tunnels the loopback port with
`ssh -L <port>:127.0.0.1:<port> ...` or copies the full redirect URL (or its
`code`) from the browser's address bar back to the CLI prompt. The PKCE verifier
never leaves the host, and the CLI still exchanges the code with the exact
registered loopback redirect URI. No device-code flow or new client type is
introduced.

The person sees the client name and requested permissions on the consent page
before approving. In workspace Settings, the owner management view lists the
client display name, client ID, scopes and grants
(`GET /api/grants/manage/{workspace}`; `owner_grant_management`). The owner
revokes the grant there through the authenticated same-origin CSRF-protected
route, and can also use `/oauth/revoke`. Revocation ends the client's access
on the next request. Each fresh browser sign-in registers a new public client,
so revoking one old client does not affect a newer sign-in.

### Native CLI and upstream token source compatibility

Plasma's CLI is native Blood. It performs the OAuth registration, browser and
PKCE sign-in, headless callback handling, credential file locking, refresh,
origin binding and redirect refusal itself. It uses the access token directly
in its own HTTP requests to the Board API. It does not invoke `vercel`, the
upstream Board CLI or any other CLI as a subprocess, and needs no `BOARD_TOKEN`
environment variable or external process. Commands that need no bearer, such
as help and local hooks, remain unaffected.

The pinned upstream Board CLI and SDK token sources remain a compatibility
reference and test surface only:

- `options.token` may be a string or function in the Node/SDK client
  (`node.ts:360-362`, `:400-403`; `client.ts:118-119`), and the client sets
  `Authorization: Bearer` at `client.ts:456`.
- `BOARD_TOKEN` is read as an environment value and sent as
  `Authorization: Bearer` (`node.ts:411-415`, `:442-453`).
- The local loopback token file from `vb serve` is a further source
  (`node.ts:71-86`, `:416-420`), not used for remote Plasma boards.
- Discovery is requested without a bearer (`node.ts:447-452`; `client.ts:706`)
  and must return `audience` equal to the requested base URL
  (`node.ts:366-377`). Returning `project_id: null` makes the Board client
  decline to mint a Vercel token and tells the user to pass an accepted token
  in `BOARD_TOKEN` (`node.ts:432-434`, `:455-460`).
- The app-embedded token option in `main.ts:219-225` is a Vercel login passed
  by `vercel board --token`; it is not a self-host OAuth flow.

A compatibility test compares native CLI command behavior with the pinned
Board CLI/SDK wire inputs where relevant. The upstream client is not used by
the native CLI at runtime. The native CLI never uses `VERCEL_TOKEN`.

### Token destination

A credential file is bound to exactly one canonical origin (scheme, host and
explicit port; no userinfo, query, fragment or path). Before every request the
native CLI resolves the board base URL from the explicit `--url` or
`BOARD_URL`, rejects it if invalid, and compares its origin byte-for-byte with
the credential's origin. A different origin, scheme, host, port or a changed
`BOARD_URL` is refused with a clear error before reading, refreshing or sending
any token. The stored origin is never taken from `Host` or a redirect.

The native CLI itself enforces redirects in its HTTP transport. It never
follows a 3xx, never retries a redirected request with the Authorization
header and treats any 3xx as a failure, matching the native CLI's existing
redirect-refusing requests. It does not pass the token to child processes or
other origins. The token is sent only in the `Authorization` header, never in
a URL, query, cookie, log or error. A board that answers with a different
`audience` or a redirect is refused before the next request. The pinned Board
client's discovery audience check (`node.ts:366-377`) and redirect handling
(`node.ts:652-680`) are retained as a compatibility reference for tests, not
as a runtime component of the native CLI.

### Credential file, concurrent refresh and crash handling

The credential file is owner-only 0600 in an owner-only 0700 directory. It
contains a version, canonical origin, resource, `client_id`, client scope,
access token, refresh token, expiry instant, family marker and a
`refreshPending` boolean. Native bearer access builds on the existing MCP CLI
credential shape, pending marker and atomic publication in
`src/cli/oauth.blood` and `src/cli/common.blood`, with
`resource=<origin>/api`.

Every read or refresh takes an exclusive OS advisory lock on a stable sibling
lock file (`<credential>.lock`, mode 0600), not on the file being renamed. The
lock is released by process exit even on a crash. The lock file is never
unlinked while contenders may hold it. The holder reads the credential file,
and if the access token is valid for more than the 60-second refresh margin,
releases the lock and uses it without calling the token endpoint. If refresh
is needed, the holder re-reads after acquiring the exclusive lock. If another
process refreshed while it waited and the stored token is now fresh, it uses
the fresh token and makes no network call. Only the lock holder may call
`/oauth/token` with the refresh token.

The file is replaced atomically: write a temporary sibling with mode 0600,
flush and fsync it, rename it over the credential path, then fsync the
directory. A crash leaves either the old complete file or the new complete
file, never a truncated JSON file. A leftover temporary file is ignored and
removed by the next successful writer.

Before sending a refresh request, the holder writes and fsyncs the file with
`refreshPending: true` under the lock, preserving the old tokens. After the
token endpoint returns the rotated pair, it validates that the new refresh
token differs, the scope is unchanged, the expiry is sane and the response is
for the same origin/resource/client, then atomically writes the new file with
`refreshPending: false`. A process started while `refreshPending` is true
refuses to replay the old refresh token. It reports `refresh_unknown` /
`refresh outcome unknown; revoke the grant and log in again` and requires a
new browser sign-in. It does not call `/oauth/token` with the possibly
consumed refresh token, because that replay would revoke the family. If a
crash happens after the new file is renamed, `refreshPending` is false and the
next process uses the new token normally. If a crash happens before the
server rotation or between rotation and rename, recovery is the same
conservative fresh sign-in, never a replay. A new sign-in creates a fresh
client and grant state.

Parallel processes are covered by one test with at least 10 processes
started together against one credential file and a disposable local OAuth
server. Exactly one refresh request reaches `/oauth/token`, all 10 end with a
valid token, the family is not revoked, the file stays valid JSON at mode
0600, and a second parallel batch after expiry refreshes once more. Separate
tests cover a kill after the pending marker is written and before rename, and
a kill before the server receives the refresh, with no replay call and no
family revocation.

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
  scope is refused before domain work. Approval A never requires
  `workspace:manage`.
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
- Channel create is Approval A and follows Board's exact read and post rule at
  the destination path. It requires the exact token scopes `board:read` and
  `message:write`; live `read` and `post` at that path from the OAuth grant's
  channel rules; live `read` and `post` at that path from the app principal's
  board grant; and any `x-board-can` narrowing to allow both. It never
  requires `workspace:manage`. Missing and inaccessible destinations return
  the same generic not-found result, so hidden channels and existing channels
  the caller cannot read are not revealed; a path already visible to the
  caller keeps the ordinary existing-channel response. It uses the same
  open-channel check as first post and gives the creator no extra permission.

Administration boundary, Approval B only:

- A bearer caller has no owner or admin bypass. Browser cookie sessions keep
  their existing owner exception and narrowed policy behavior. When
  `BOARD_NATIVE_BEARER_ADMIN` is off, the operations below are not available
  to bearer even if a token was issued earlier with `workspace:manage`.
- With both switches on, the following native workspace operations may be used
  by a bearer token only when it has `workspace:manage` and the app
  principal's live board grant has `manage` at the target: channel rename
  (manage at the target path or `*` per existing policy), grant list and
  explain (manage at `*`), grant create/update/revoke/batch (manage at every
  pattern the write touches), and schema create (manage at `*`). Grant writes
  reuse the changed-pattern admission, stored-state authorization, reach
  checks, `everyone` checks and 409 `grant_lockout` rules; `lockMeOut` works
  with the same semantics, using the app principal as the caller. The
  consenting human's current membership role must also meet the operation's
  existing minimum role.
- Membership, invitation, role, ownership transfer, personal access token,
  browser session, OAuth client and settings routes never accept bearer, even
  with `workspace:manage`. A granted app can manage only the workspace objects
  and patterns the consent and its live board grant allow.

### Consent page copy

The native resource consent page uses the existing consent layout and scope
labels, with the following resource line, revised `workspace:manage` label
when Approval B is enabled, and restriction sentence. All other scope labels
keep their current text. The MCP resource page keeps its current copy. When
Approval B is off, `workspace:manage` is not offered on the native resource
and an authorization request asking for it is refused as invalid scope.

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
      Rename channels and manage grants where the channel rules below allow
      manage, and register shared schemas only when approved for all
      channels (*)                                                 workspace:manage

    Choose a workspace and channel rules. The most specific rule wins.
    Unmatched channels are denied. A rule with no actions denies access.
    Access lasts until you revoke it. The app can renew access without asking
    again. Each access token lasts up to one hour, and renewal replaces the
    previous refresh token. This authorization is for the Board API. It cannot
    invite people, change roles, issue tokens, or change browser sessions.

### Additive `/me` field

The authenticated `/me` response keeps its existing fields (`actor`,
`principal`, `kind`, `handle`, `name`, `avatar`, `profile`, `expiresAt`, `can`)
and adds one field, an object matching the exact grant-principal input accepted
by `POST /workspaces/{workspace}/grants`:

```json
"grantPrincipal": {"kind": "user", "userId": "<userId>"}
```

or, for a caller authenticated with an OAuth app bearer token:

```json
"grantPrincipal": {"kind": "app", "app": "<clientId>"}
```

This is confirmed with Atlas: the addendum on `swarm/candidate-atlas-3` uses
the same object shape for `/me.grantPrincipal`. The source confirms it is what
grant create accepts today:

- `src/api/plasma/governance.blood:11`: `"user"` requires `{"kind","userId"}`
  and stores `required(row,"userId")`.
- `src/api/plasma/governance.blood:12`: `"app"` requires `{"kind","app"}` and
  resolves it with `board_app_key(s, required(row,"app"))`.
- `src/api/plasma/governance.blood:58`: grant views emit `clientId` from
  `board_client_id(s, p.principal_key)`.
- `src/db/sqlite/board_matched.blood:17-22`: `board_app_key` accepts a DCR
  `client_id` (or an enrolled agent/service actor ID) for the workspace.
- `src/db/sqlite/board_matched.blood:24-27`: `board_client_id` returns the DCR
  `client_id` for an OAuth client, otherwise the actor ID. Thus the emitted
  `clientId` is accepted unchanged as `app`.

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
response is uncacheable and has no caller-specific variation. It never reads a
token, cookie or Authorization header.

`GET /.well-known/oauth-protected-resource/api` returns:

```json
{"resource":"https://plasma.example/api","authorization_servers":["https://plasma.example"],"scopes_supported":["actor:read","attachment:write","board:read","events:read","inbox:read","inbox:write","interaction:write","message:write","task:manage","task:read","task:work","workspace:manage"],"bearer_methods_supported":["header"]}
```

It contains only the public origin, the resource URL, static scope names and
the bearer transport name. It names no users, workspace IDs, grants, clients
or tokens. When `BOARD_NATIVE_BEARER_ADMIN` is off, `workspace:manage` is
omitted from the native `scopes_supported` list as well as from native
authorization requests. Existing MCP metadata is unchanged.

### Rate limits

Rate limits bound unauthenticated work without adding a fixed per-agent or
per-credential cap to verified callers. Verified native bearer traffic uses
the same process-wide admission as MCP and cookie traffic in
`src/runtime/http/admission.blood`: it goes through the existing route-class
`Limiter` with no bearer-only class and no per-credential bucket.

1. **Public discovery and metadata.** A fixed process-wide bucket of 60
   requests per second with burst 120 covers unauthenticated discovery,
   protected-resource metadata and OAuth authorization-server metadata. It
   reads no database and holds no identity. Exhausting it returns 429
   `rate_limited` with `Retry-After: 1` and affects only those public reads,
   never bearer authentication, verified admission, MCP or cookie routes.
2. **Unverified and failed requests.** A small fixed process-wide bucket of 10
   requests per second with burst 20 charges requests with no token, malformed
   or wrong-scheme tokens, and failed verification. It is not charged to a
   verified request. Missing or malformed credentials fail in memory and never
   reach the database. Requests refused by the empty bucket get 429 with
   `Retry-After: 1` before parsing the body or touching a database.
3. **Verified traffic.** After token verification, the request passes through
   the same existing admission as MCP and cookie traffic today: the route's
   class in `admission.blood` (for `/mcp` the existing MCP bucket; for auth,
   registration and metadata their existing classes; for native workspace
   route IDs the same class used for browser cookie requests to that route).
   There is no per-token or per-credential bucket, quota or counter, and no
   fixed 80 requests/s per-agent cap. A busy verified client is bounded only
   by those shared process-wide route buckets and existing runtime limits:
   worker and operation concurrency, body and header limits, request deadline,
   per-workspace database locking and transaction deadlines, and per-principal
   stream limits. Its traffic shares those limits with all callers; it has no
   private budget to exhaust or reserve.

Bounded work for first-time lookups:

- A presented token must pass the strict `board_at_<64>` shape check before
  any lookup. Tokens are 64 random characters, so guessing a valid token is not
  a realistic risk; the goal here is only to bound database work from a flood
  of well-shaped random values.
- A fixed 4096-entry least-recently-used table records the digest of recently
  verified tokens as a hint, never an authorization decision. Every request
  whose digest appears there still runs the full live verification against the
  database and then uses the existing admission above. A digest absent from
  the table is a first-time lookup and passes through a fixed rate and
  concurrency gate before its one database lookup. Successful first-time
  verification adds the digest hint to the table; failed lookup charges the
  small failed bucket. No separate negative-attempt table is kept.
- A flood of random tokens can fill the unknown-lookup rate and concurrency
  gate. While that gate is full, a brand new valid token whose digest is not
  yet in the table receives 429 `rate_limited` with `Retry-After: 1` for a
  short interval. It succeeds once the gate has room. A token whose digest is
  already in the table (a caller that has used it recently) skips the
  unknown-lookup gate, is fully verified, and is governed only by the same
  shared admission as MCP and cookie traffic. Random guesses never enter the
  table on failure.
- All structures are allocated once per process with fixed bounds: public
  discovery, failed/unverified and the 4096-entry digest hint table do not
  grow with request count, token count, user count or hostnames.

Authentication limits are evaluated in-process; the existing shared ingress
limiter and any operator proxy may also apply their own limits. No limit uses
forwarding addresses, Host, query strings or request bodies as a key.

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
  `grantPrincipal` object is added.
- Client credential files are 0600. The native CLI reads tokens from its
  credential file and sends them only in the Authorization header, never
  through argv, environment for another process, printed output, errors or
  URLs. Error messages and JSON failures never include the header value.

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

### Rollback switches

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
  public discovery and native metadata routes are served. Approval A works
  with the admin switch off.

`BOARD_NATIVE_BEARER_ADMIN` (config key `auth.native_bearer_admin`) is a
boolean default `false` and has no effect when `BOARD_NATIVE_BEARER` is off.
Off: native workspace-management operations and native `workspace:manage`
consent are unavailable; Approval A stays usable. On: Approval B operations
are allowed subject to the live grant and scope checks above.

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
    no owner bypass; channel rename, grant write and schema create each fail
    without `workspace:manage` or without live app-grant `manage` at the
    target patterns; with both they follow the same changed-pattern and 409
    `grant_lockout` behavior and `lockMeOut` works.
17. Channel create (Approval A): succeeds with `board:read` and
    `message:write` scopes and live `read` plus `post` at the destination path
    from the OAuth grant channel rules, the app's live board grant and any
    `x-board-can` narrowing, with no `workspace:manage` and with
    `BOARD_NATIVE_BEARER_ADMIN=false`; missing either scope, either live
    permission or narrow permission is refused; a hidden channel or an
    existing channel the caller cannot read returns the same generic
    not-found as an absent path; a visible existing path keeps the ordinary
    existing response; creation grants no extra permission.
18. Two approvals: with `BOARD_NATIVE_BEARER=true` and
    `BOARD_NATIVE_BEARER_ADMIN=false`, Approval A routes including channel
    create succeed with ordinary scopes, native resource issuance rejects
    `workspace:manage`, and native channel rename, grant and schema admin
    operations refuse bearer even for a previously issued token carrying that
    scope. With the admin switch on, Approval B requires both the scope and
    live `manage` grant; turning the admin switch back off leaves Approval A
    working.
19. Administration routes `/api/session`, `/api/tokens/issue`,
    `/api/tokens/revoke`, `/api/tokens/{workspace}`, `/api/invitations/*`,
    `/api/grants/*`, `/api/credentials/*`, `/api/grants/manage/*`, `/auth/*`,
    `/oauth/*` refuse a bearer token and remain cookie/CSRF-only.
20. Grant write lockout and invalid-body ordering: missing grant and
    out-of-reach grant give the same answer for valid and invalid bodies;
    stored grant is authorized as revoked before body parsing; narrowed
    caller without `manage` is refused before principal lookup; batch is
    atomic and rolls back all writes on denial.
21. Discovery privacy: `GET /workspaces/{ws}` for existing, nonexistent and
    other-tenant valid IDs returns only the six documented fields, with the
    same structure and no existence signal; no DB lookup; invalid path, query
    string and non-GET method are refused; Host, forwarded headers, cookies
    and Authorization do not change the answer; response contains no
    workspace, user, channel, grant, scope or token data.
22. Protected-resource metadata returns the exact four fields, no private
    values, and is identical for all callers; MCP metadata is unchanged.
23. Rate limits and admission: verified native bearer traffic uses the same
    existing route-class admission in `admission.blood` as MCP and cookie
    traffic, with no per-credential bucket or fixed per-agent cap; a burst
    from one verified client is admitted or refused 429 by the same shared
    route-class bucket as the matching cookie/MCP traffic, while another route
    class is unaffected; one busy verified client is bounded by shared
    process-wide admission plus runtime worker/operation concurrency, body and
    header limits, request deadline, transaction locks and stream limits;
    public discovery is capped by its own bucket and cannot reduce bearer or
    verified admission; missing, malformed and failed tokens consume only the
    small failed/unverified bucket; the 4096-entry digest hint table stays
    bounded under more than 4096 entries; a sustained flood of well-shaped
    random tokens is limited by the unknown-lookup rate and concurrency gate so
    database work stays bounded; a recently used token still verifies and
    goes through existing admission, while a brand new valid token gets a
    short 429 with `Retry-After: 1` and succeeds once the gate has room; failed
    random digests are not inserted into the hint table; no identity, token or
    guessed value appears in the 429 body; MCP and cookie limits are
    unaffected.
24. Token leakage: test logs, stderr, error bodies, headers, events, audit
    rows, cursors and database projections contain neither the raw access
    token nor refresh token; malformed token errors do not echo input.
25. Immediate revocation: revoke access token, revoke refresh family, revoke
    grant, disable client, remove membership and lower role each take effect
    on the next request; an in-flight wait or event stream stops delivering
    data or closes on revalidation; no idempotent replay succeeds afterward.
26. Transaction safety: denied bearer writes make no message, task, inbox,
    attachment, grant, schema or profile change; SQLite and PostgreSQL show
    the same result; revocation concurrent with an operation leaves no
    committed write from a revoked credential.
27. Native CLI identity and consent: `/oauth/register` issues a public PKCE
    client with a loopback callback and no secret; a loopback callback on
    another port is accepted for the same registered native client while a
    different host or path is refused; the consent page shows `Plasma CLI`,
    resource and requested scopes; workspace Settings shows the client and
    grant and revoking it stops the next request; `/oauth/revoke` from native
    CLI logout stops the token and refresh family; a headless copied-code
    login exchanges with the exact registered loopback URI and PKCE verifier;
    the native CLI does not spawn `vercel`, Board CLI or another CLI
    subprocess.
28. Concurrent refresh: at least 10 native CLI processes launched together
    against one 0600 credential file and a disposable OAuth server cause
    exactly one `/oauth/token` refresh request; all processes obtain a valid
    access token; no refresh-token replay or family revocation occurs; the
    file remains valid JSON at mode 0600 and the lock is released. A second
    parallel batch after expiry refreshes exactly once. Killing the writer
    after the pending marker and before the atomic rename makes the next
    process report `refresh_unknown` and requires a new sign-in without
    sending the old refresh token and without revoking the family; a crash
    before the request leaves the same safe pending state. A leftover
    temporary file never replaces a good credential file.
29. Token destination: a credential for one origin is refused before any
    request or refresh when `--url` or `BOARD_URL` has another scheme, host or
    port; changing `BOARD_URL` between invocations is refused for the old
    credential; the native CLI never follows a 3xx and no redirected request
    carries an Authorization header, including cross-origin; discovery is
    still fetched without authorization; no token appears in errors or logs
    for any destination failure.
30. Additive `/me`: person `/me` returns `grantPrincipal` as
    `{"kind":"user","userId":...}` accepted unchanged by grant create; OAuth
    app bearer `/me` returns `{"kind":"app","app":...}` with the `clientId`
    grant create accepts unchanged; the field is independent of profile
    attribution, cannot be supplied by request, and existing `/me`, message
    `by`, event `by`, actor IDs and cursors are unchanged.
31. Rollback switches: with `BOARD_NATIVE_BEARER=false` native bearer and
    discovery return the pre-existing behavior, native resource metadata and
    native OAuth resource are unavailable, MCP token flow and cookie routes
    still pass. Turning the admin switch off leaves Approval A working,
    including channel create, and stops only Approval B. Turning the main
    switch on and off again requires no migration and does not alter existing
    MCP grants.
