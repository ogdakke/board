# H2 browser account HTTP adapter

## Integration (candidate until actual listener tests pass)
Native namespace `plasma.api.admin`, `src/api/admin/admin.blood`. Only these
seven routes are registered, no attachment or general admin capability is
claimed. Integrate with A1, A2, D1 and coordinator's exact
`plasma.auth.accounts.list_user_workspaces(principal, after_id, limit)` (global
session revalidation in the same snapshot as active membership listing).
Construct `Config { installation, google, operations }` from trusted runtime
configuration; never construct from request, and only pass operations actually
registered and tested (empty otherwise). Operations represent **available
handlers**, not authorization grants. Each domain request still authorizes
against the current membership and resources. No S3 upload/download routes
are exposed absent a real selected S3 producer and an end-to-end authorization
boundary. No browser route seeds bootstrap proof.

Register `plasma.api.admin.routes(mut b)` in global R2 router. Dispatch
`plasma.api.admin.handle(c, req) -> http.Response needs {std.sys.Process,sql.Db}`
only on the bounded Worker pool under WorkerGate; wrap outcome in Reply.
Register no reactor fallback. Block pre-ready calls, validate exact origin
and host in coordinator, use listener request budget at least sufficient for
bounded A1 exchange and DB deadlines. Don't log request targets/query,
headers, bodies or response payloads on these paths. Do not send CORS
allow-origin or public-cache headers. R2/MCP own global registration.

| ID | Method/path | Body |
| -- | -- | -- |
| 21001 | GET /api/session | empty |
| 21002 | POST /auth/google/start | JSON, up to 8192 B |
| 21003 | GET /auth/google/callback | empty; query code/state from Google only |
| 21004 | POST /auth/logout | empty |
| 21005 | POST /auth/google/link | empty |
| 21006 | POST /api/invitations/issue | JSON, up to 8192 B |
| 21007 | POST /api/invitations/revoke | JSON, up to 8192 B |

H1 use `authenticate(c, req, unsafe_verb) -> plasma.auth.accounts.Principal`
for trusted cookie session resolution; unsafe verbs require exact Origin
and X-Board-CSRF. Domain writers must revalidate inside the same domain
transaction using A2's `revalidate_workspace`; browser sessions never MCP
bearer credentials.

## UI contract

Set meta `board-session-endpoint` to `/api/session` ONLY when actually wired.

* Signed out GET /api/session 200:
  `{"state":"signedOut","signInUrl":"/auth/google/start","csrf":"opaque"}`.
  Server sets HttpOnly random preauth cookie, 10min lifetime. UI keeps
  synchronizer in memory, sends as X-Board-CSRF on JSON start POST. Body is
  `{"enrollment":"existing"}`, or
  `{"enrollment":"invite","workspaceId":"opaque","token":"opaque"}`,
  or `{"enrollment":"bootstrap","token":"opaque"}`.
  Bootstrap proof only by explicit local operator A2 seed command and should
  not be written to history/logs. Existing and bootstrap mode reject extra
  workspace/token as appropriate. Start response 200 is
  `{"authorizationUrl":"https://accounts.google.com/..."}`; UI validates
  exact Google HTTPS origin and navigates top-level. Never persist proof.
* Callback consumes state with temporary HttpOnly login binding; A2 verifies
  Google signature and nonce, consumes attempt using authoritative DB CAS,
  optionally links only the exact existing initiating session.
  Success 303 to fixed `/board/workspaces`; failure 303 fixed
  `/board/sign-in?login=failed`; clear binding on both. No provider error,
  code, proof or token in redirect. Generic failure only.
* Signed in GET /api/session 200:
  `{"state":"signedIn","actor":{"id":"opaque","name":"Name","kind":"person"},"workspaces":[{"id":"opaque","name":"Board","apiBase":"/workspaces/opaque","operations":[]}],"csrf":"opaque","signOutUrl":"/auth/logout"}`.
  Raw synchronizer recovered from distinct HttpOnly cookie and **validated
  against current stored digest** via A2 exact session check, never derived
  from digest. Bounded keyset pages, 100 rows/page, fail closed if >=1000
  workspaces because adapter has no partial page UI contract.
* All unsafe routes require exact configured Origin, X-Board-CSRF; if
  Sec-Fetch-Site supplied, same-origin only. Duplicate security headers and
  duplicate recognized cookies rejected. JSON Content-Type exact
  application/json, no Content-Encoding. Send no token in URL or localStorage.
* POST logout 204 after revocation, clears cookies. POST link 200 same
  authorizationUrl as sign-in; A2 enforces recent reauthentication.
* POST invite issue:
  `{"workspaceId":"opaque","role":"member","email":"a@example.test"}`
  or canonical issuer+subject instead of email; A2 enforces authorized
  owner/admin and target binding. 201
  `{"invitationId":"opaque","token":"opaque","expiresMs":123}`.
  Return token once only. POST revoke body
  `{"workspaceId":"opaque","invitationId":"opaque"}` -> 204.
* Production cookies always `__Host-board-*`, Secure, HttpOnly,
  SameSite=Lax, Path=/, no Domain. No session token in response JSON. A1
  validated exact HTTP 127.0.0.1 local-development configuration uses
  separate `board-local-*` names without Secure to permit loopback-only
  browsers. This is not a production feature and never applies to non-loopback.
  C7 must bind local mode loopback only. No cookie data is persisted by H2.

## Evidence and remaining gates

`tests/h2/run.sh`: pinned native router request/response harness using
actual A1 fixture (real signature verification, substituted Google HTTPS),
A2, D1 SQLite and coordinator workspace query. Requires installed Python
requirements, configured Blood 0.0.26 toolchain; use isolated disk TMPDIR,
XDG_CACHE_HOME, BLOOD_JOBS=1, and serialize compiler jobs under cooperative
build lease. Native loopback router tests are not a live socket or public
Google authorization test. Q4 actual Google OAuth, public reverse proxy,
browser UX, Q6 local cookie behavior, live R2/OAuth request budgets and
coordinator end-to-end service check remain separate gates.

Initial native evidence: check/build passed with the exact A1, A2,
coordinator workspace query and base D1; three synthetic end-to-end
router-level fixture tests passed (24.5s), including no uninvited account,
explicit bootstrap, wrong-origin and malformed/duplicate CSRF, fixed
callback cleanup, target-bound invite acceptance and replay rejection,
member admin denial, link session rotation, logout revocation, and
separate production/local cookie attributes. The exact published integration
base 1d318645cebed2bab5643fd2a9d7b4ddfd5d80dd additionally includes unrelated
message ordering and visibility lookup changes. On that exact producer base,
`blood --frozen check --all-errors` and native `blood --frozen build --dev
--opt 0 --lto off` both passed; all three fixture tests passed again (31.2s).
No actual credentials or external live service used.
