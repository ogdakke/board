# M2 — native stateless Streamable HTTP transport

Ownership: src/mcp/http/transport.blood, tests/m2/, this handoff. Native Blood
v0.0.26 at C1 pinned commit 5e39bf1df33b6f948a10ad29dc8060682bf0233d; HTTP library
lock exactly C1. Consumes M1 and C6 v1 (core 2026-07-28 + Events extension pin).
No framework dependency additions.

This lane contains an actual native HTTP transport, not a simulator. It **does
not** provide production token verification, AS metadata, domain handlers, or
TLS termination. Default Backend fails closed (503 for valid-looking bearer);
the fake fixture provider is compiled only from tests/m2/probe.blood. Do not
register it in the application or advertise any fixture feature.

## Wiring contract

- plasma.mcp.http.Config.new(Settings{public_origin, trusted_origins, ...})
  validates canonical ASCII origin(s), exact HTTPS except explicit loopback development.
  config.resource() is the canonical <origin>/mcp, and
  config.protected_metadata() is <origin>/.well-known/oauth-protected-resource/mcp.
  A5 serves that metadata path separately; its authorization server and scopes are
  **not** guessed here. Never derive resource from untrusted Host or forwarded headers.
- TransportState.new() once per native listener, not per connection/request.
  Coordinator calls state.shutdown() under the actual Backend after closing native
  server (defer inside the Backend provide to cover failures), then state.release().
  Native on_close cancels/releases exactly the originating stream; shutdown closes
  any remaining provider refs. Test verifies producer and transport active
  counts return to zero.
- Provide plasma.mcp.http.ExchangeLayer(config,state) with the actual Backend,
  std.sys.Clock, and wrap it with plasma.runtime.http.Gate (R2).
  Register route IDs **420101 POST, 420102 OPTIONS, 420103 GET, 420104 DELETE**
  for /mcp; GET/DELETE are explicit 405 routes (check Origin there too).
  Standard router handles other methods as 405. A coordinator can dispatch to
  the layer in the globally composed Exchange. Do not mount a different copy
  of MCP state per root route.
- The Backend service defines:
  * registry() -> Option<M1.Registry>: real atomic complete bundles of native
    M1 descriptors, derived from actual registered capabilities. None is 503,
    not an empty success. Use an actual empty registry only if that is the real
    registered feature set. M1 computes discovery for the supplied fresh principal.
  * authenticate(bearer, audience, deadline_ns) -> Auth: authoritative A5/C3
    token verification and current authorization projection. Auth.Valid
    carries Verified{credential_ref,access:M1.AccessView}. Credential reference is
    an opaque **server-owned** handle identifying verifier/DB state, not the
    bearer, browser session, Google token, user-supplied actor, or raw secret.
    A5 must validate issuer/audience/expiry/credential/grant and revocation as C3
    requires. Auth.Invalid, Auth.Insufficient{required_scope},
    Auth.Unavailable map to 401 / 403 / 503.
  * revalidate(principal,audience,deadline_ns) -> Auth consults **current**
    authoritative state (never authorization cache); verified actor + credential
    reference cannot silently change. M2 checks before dispatch and after
    producer invocation, and before and after each stream producer poll.
  * invoke(principal, request, method, deadline_ns) -> Invocation invokes only
    the real handler bound to M1's method.handler_key. Return Result{value}
    (M1 validates/encodes), Failure{reason:M1.HandlerFailure} or
    Stream{producer_ref} only for events/stream. If provider creation fails,
    provider closes its unsuccessful allocation. M2 does not parse a domain
    target or confer authorization; handler must enforce C3 within same durable
    transaction as mutation and event append, including current target,
    credential, grant, role, delegation, channel visibility and lease.
  * next(principal,producer_ref,request,deadline_ns) -> StreamItem.
    Notification{name,params} carries an M6-validated event-specific payload;
    M1 encodes and binds subscription ID. Wait yields to reactor (no cursor
    change), Complete{result} goes through M1, Failure{reason} maps to M1
    error, Abort closes. Producer owns event sequence, payload schema,
    durable cursor/replay, and per-event authorization; transport additionally
    requires initial active and rejects payloads after terminated. A producer
    must use authoritative permissions and not leak a denied event ID/count.
  * close(producer_ref) releases producer resources, workers, and bounded
    queues; no DB transaction may wait for a stream client. Called once on
    transport normal completion, abort, revoked stream, disconnect and shutdown.

Pinned compiler finding: capturing an M1 Registry (includes native function
pointers) as an Exchange layer parameter failed BIR ownership in
http.serve_exchange_uring_core line 907 even in Poll mode. A registry provider
service method avoids this compiler issue; native build then passed with no
upstream patch or changed pin. Do not reintroduce a Registry layer capture.

### Real adapter boundary / integration blocker

Current actual route uses BodyPlan.Buffer and native **Pull** with the correct
SSE media/framing. The tested implementation requires fast, bounded
**nonblocking** Backend operations on the ingress reactor. A5's external
introspection/API/DB checks and M4/M6 transactions may need offload. Do not
directly call blocking network or DB operations from this adapter, and do not
mark production ready until actual provider latency, deadlines, cancellation,
and cross-worker admission are proven. In particular, native WorkerLane may
drop an unharvested outcome after peer disconnect; naively moving this
stream-producing code to a worker could create late undelivered resources.
A future coordinator-managed worker adapter must add atomic in-flight/cancel
registration and late-outcome disposal or arrange producer start on the
accepted stream with bounded offloaded work. This lane does not claim that
unimplemented worker path works. R2's Gate can wrap the current nonblocking
Exchange and supplies outer request/body/header/connection/worker limits.
For synchronous native calls there is no mid-call preemption; the supplied
absolute monotonic deadline and provider compliance are mandatory. Never
retry a possibly committed operation merely because authentication changed or
the client disconnected.

## HTTP behavior

- POST only for RPC. OPTIONS is *only* exact-origin CORS preflight for POST
  with allowlisted Authorization, Content-Type, Accept, MCP-Protocol-Version,
  Mcp-Method, Mcp-Name headers, no access grant and 204/no content. Exact
  configured origin(s) are allowed, absent Origin is permitted for native
  clients. No wildcard or ambient-cookie credentials; Vary: Origin, exact
  ACAO, expose WWW-Authenticate only. Invalid Origin -> 403 before bearer.
- Strict /mcp path (no query), JSON Content-Type with optional UTF-8 charset,
  explicit Accept of both application/json and text/event-stream with positive
  qvalues, duplicate critical headers refused (including repeated Accept,
  not merged). No request Content-Encoding, Mcp-Session-Id or Last-Event-ID.
  Duplicate/invalid UTF-8 raw head values are rejected, no trailer authority.
- Every authenticated modern request uses exactly mirrored Mcp-Method,
  MCP-Protocol-Version and Mcp-Name for tools/call, resources/read, prompts/get,
  events/poll and events/stream. Canonical RFC4648 standard Base64 sentinel
  decoded strictly, invalid UTF-8/padding/noncanonical trailing bits refused.
  Missing/mismatched mirrors -> -32020/400 for valid envelopes; M1 determines
  parse/invalid request/metadata errors, version mismatch -32022 after mirror.
  No v1 x-mcp-header annotations; Mcp-Param-* supplied to these descriptors
  is explicitly rejected, not trusted as routing/auth input.
- HTTP notifications currently return 400/no body, including
  notifications/cancelled (core pinned 2026-07-28 permits the latter only on
  stdio, no HTTP cross-connection cancellation). No initialize fallback,
  sessions, old GET stream, transport IDs, or Last-Event-ID replay.
- Ordinary JSON result, no-store, exact M1 correlation and private ttl=0.
  Missing auth returns 401 Bearer resource_metadata="<exact configured URL>";
  invalid credentials add error="invalid_token"; insufficient scope returns
  403 error="insufficient_scope" and safe required scope if available.
  Auth error body is empty, no raw credential/debug info. Provider unavailable
  503 + Retry-After:1. Even discovery is authenticated. Bearer only RFC6750
  b64token, maximum 8192 bytes; raw temporary copy zeroized after verifier.
- SSE Pull response uses text/event-stream, no-store and X-Accel-Buffering:no.
  Each frame generated by M1; only data: <one compact JSON> LF LF, optional
  comment keepalive when idle, no transport id:. Stream requestId and
  verified principal/credential bind state (only in-flight duplicate IDs for
  same principal rejected, separate principals independent). No client
  notification can cancel another connection. Revalidate each poll and again
  before emitting a frame/result. On revocation suppress payload, send
  sanitized terminated and final forbidden error where safe, close. Request
  lifetime ends at final response. Oversized frame aborts rather than
  fabricating successful completion. Cursor/replay handled by E1/E2/M6.
- Bounded defaults: 256 KiB request (max configurable 1 MiB), lexical nesting
  64 before M1 recursive parsing, JSON response 1 MiB (max 4 MiB), SSE frame
  32 KiB (cap 65,000 bytes), one pull frame per turn except small revocation
  terminal pair; ordinary response over-limit -> correlated internal error.
  Producers must bound constructed values before returning them. Request
  deadline 30s (max 300s), stream deadline 5min (max 1h), keepalive 15s.
  No per-principal request-count quota. The separate simultaneous-stream bounds
  default to 4 active streams per principal / 64 server-wide. R2/global reverse
  proxy must also bound unauthenticated traffic; no IP-as-identity, no
  cross-instance global quota claim. Native Pull backpressure and close
  lifecycle tested; no independent unbounded transport queue.

## Verification

Run after M1 is integrated:

    sh tests/m2/run.sh

Isolated runner copies actual M1 + M2 source into standalone pinned package,
native check/lint for M2 and test fixture, native tests, optimized native build,
real localhost TCP process tests against test-only provider (no live Google,
cloud or real Board data). C6 wire fixture requests match actual headers,
unsupported skills rejected. This is a transport test, not production
domain/schema/Q5 conformance; fixture methods are synthetic validators/handlers.

Observed native Linux x86_64 Blood 0.0.26 / Clang 19.1.7:
- Exact run.sh succeeds: targeted native check, 0 lint findings, optimized build,
  and 4 M2 native unit tests passed (canonical
  origin/metadata, strict sentinel, explicit Accept, nesting bound).
- 10/10 TCP black-box test groups passed: auth challenge/status and default
  no-provider fail closed; denied/duplicate origin and credential headers;
  exact CORS preflight and method restrictions; media/session/size/depth guards;
  standard/sentinel/duplicate header mismatch; C6 request fixtures, private
  capability discovery and reduced-principal denial; final SSE response and
  subscription binding, revoked event never emitted, producer cleanup;
  independent streams same ID/different principal, duplicate active ID denial,
  per-principal quota, socket RST cancels only originating stream; response and
  SSE frame bounds. The historical per-principal request quota exercised in this
  run has since been removed; the current TCP test checks repeated authenticated
  calls above the former quota.
- Initial native build with Registry capture failed as above (fixed).
- M1's existing advisory lint is outside M2 ownership. Cloud shared memory
  pressure occasionally killed full-workspace checks with exit 137; final
  targeted M2 check/lint and exact build/test run passed.
- Real A5 auth, HTTP TLS edge, real M4–M8 registration/handlers, cursor replay
  and persistence, user/agent authorization matrix, offload integration and
  real-client compatibility remain Q4/Q5 and coordinator/integration work.
  No releases, deployments, external API calls or credentials.

CI: register sh tests/m2/run.sh after merging M1 and M2. Root test suite
discovers four M2 native tests; pending wiring of M2 production exports may
trigger unwired_export until coordinator wires the real Backend and R2
routes. Do not suppress unrelated lint findings.
