# M1 — native stateless MCP protocol

Status: compiled and tested native protocol implementation, **not an integrated
MCP server**. No production domain handlers are registered and root runtime
is still fail closed. No auth, transport, external listener, or fake catalog
is included in this lane.

## Registration contract and integration

Module `plasma.mcp.protocol`: `src/mcp/protocol/protocol.blood`. Consumes C6 v1
at d2d92bca63769b2532f7f3017c5c543ab5073b69, MCP 2026-07-28 core
b01915d4bbce59b39f65a36a89282f40e72921a4; Events
537c03d0815f422ce2b347651185164d53abbd32; Skills
1556add740cef9fb4322ee084f6ecaa4574fdece. Runtime C7 and auth C3 are external
prerequisites. No new package dependency.

- `decode(text: str) -> Decoded`: full JSON-RPC decode into owned Request
  (opaque text or integer request ID, exact method, params, protocol version,
  capabilities, optional self-reported implementation info), fixed redacted
  RpcError, cancellation candidate, or silent notification. Duplicate object
  names in the envelope or params are rejected. Numeric IDs are exact signed
  integer **JSON tokens**, no float coercion or integer-size truncation; number
  lexemes with a decimal point or exponent are rejected even if their numerical
  value is integral (known interoperability limitation for Q5). Negative zero
  correlates with zero. Unknown/untrusted client info is never identity.
  No valid notification generates a reply; malformed JSON or invalid request
  envelopes without a valid ID omit the ID rather than emitting null, matching
  the pinned modern JSONRPCErrorResponse schema.
- `registry(methods: Vec<Method>) -> Registry fails InvalidRegistry`: trusted
  native producer entries carry the actual method, handler_key, required scope,
  request/result JSON Schema documents, required client capabilities, and
  mandatory noncapturing native validation functions
  `fn(std.json.Value) -> bool`. Standard library has no general JSON Schema
  evaluator in this module; typed producer validators MUST match the published
  schema. The coordinator must supply a real dispatch binding for every
  handler_key before registering it (native effectful handlers/responder need
  auth and domain contexts owned by other lanes; this module deliberately
  does not invoke them on a guessed context). Do not build descriptors from
  incoming JSON, advertised schemas alone, or synthetic test handlers.
  No duplicate method or handler keys. Bundle registration is all-or-nothing:
  - tools/list + tools/call
  - resources/list + resources/templates/list + resources/read
  - events/list + events/poll + events/stream
  - skills/list + skills/get plus shared resources bundle.
- `route(decoded, registry, access, active_ids) -> Decision`: caller MUST be
  authenticated before invoking; pass a trusted nonempty opaque principal_key
  and freshly authorized method names from C3 policy and real producers in
  AccessView. AccessView is an adapter input, NOT an authentication mechanism.
  Empty principal key fails closed. Keep exact verified Principal in the
  transport/domain context and re-check object/mutation scope within the
  transaction (never use metadata as identity). Discovery includes only
  whole implemented + accessible bundles. No claims of listChanged, directory
  reads, subscriptions/listen, webhooks, prompts, Tasks or other unsupported
  features. Skills implies resources. Registry has no session/global auth cache.
- Decision.Reply provides JSON UTF-8 body plus HTTP status (transport adds
  Content-Type and appropriate HTTP framing); Ignore has no body; Unauthenticated
  must be mapped by M2 to the real 401 challenge or local auth failure, not
  successful anonymous discovery. Invoke carries owned validated request and
  selected descriptor. Invoke handler_key via the coordinator's real typed
  dispatcher with verified principal, deadline, request-bound responder and
  cancellation. C3/Q4 still own actual authorization. Methods unavailable to
  the principal return indistinguishable -32601/404. Producers must filter
  actual catalog entries per principal, not rely on coarse method visibility.
- Dedup is scoped to an active request namespace by transport: call route with
  the active IDs **under the same serialized reservation lock** that adds the
  returned Invoke/reply's ID, before starting work. This immutable active-ID
  snapshot is a validation primitive, not a thread-safe reservation store.
  Transport must remove IDs on completion/disconnect and pass only IDs owned
  by the originating authenticated stream/client, never another principal's
  active IDs. Cancellation only returns Cancel for matching active IDs.
  M2/M3 implement actual concurrent reservation/abort, per-read bounds,
  deadlines, and release; no persistent session.
- M2 owns precise header/body comparisons and malformed/missing HTTP headers,
  raw UTF-8/length bounds, origin and HTTPS, distinguishes OAuth challenge
  errors from RPC. Use `header_mismatch(id)` for the fixed -32020/400 reply.
  M3 owns compact line framing, stdout-only protocol, EOF and stream cancellation.
- `complete(req, method, result)`: handler supplies a validated data object;
  M1 enforces result type complete, required private/TTL 0 on cacheable methods,
  rejects duplicate/malformed objects and wrong method, invokes registered
  result validator, echoes request ID. M4 sends domain execution failures with
  structured tool error `isError:true`; no generic error-as-success. Result
  validators receive the final normalized result including required cache hints.
  M6 events/list is not cacheable. M6 calls `stream_notification(req,name,params)`
  only for a currently active verified events/stream request after its own
  event-specific params validation and authorization recheck. The frame helper
  permits only the five pinned event notification names, forces the actual
  subscription ID into metadata, no direct socket/log use. Stream final result
  must have no meaningful fields and uses same originating ID. If cancelled or
  disconnected, transport owns whether writing a final result is possible.
- `handler_failure(req,reason)` fixed safe errors for invalid params/internal and
  M6 UnknownEvent, ForbiddenEvent, EventQuota { limit,maximum }, UnsupportedDelivery;
  typed safe data.kind/limit/max/feature, no raw DB/provider details. RPC 403
  for denied event is distinct from HTTP OAuth errors (no Bearer challenge here).
  No error allocated for a valid expired cursor: M6 must return truncated:true.
  `internal_error(id)` is redacted. Client-capability errors contain required
  capabilities without inferring them from prior requests.

Implementation accepts C6 pinned metadata and extension identifiers; cosmetic
clientInfo URI fields are structurally checked but never fetched. ServerInfo
metadata is optional (coordinator may add real implementation version later).
No older initialize-based compatibility, sessions, MRTR or domain feature
claims. Stream responder is an encoder, not a live SSE or stdio driver.

## Reproduce

From root, using C1 checksum-verified Blood v0.0.26 and native toolchain:

    export BLOOD_TOOLCHAIN=local
    blood pkg fetch
    blood --frozen check
    blood --frozen test --engine native -k M1
    blood --frozen test --engine native
    blood --frozen lint
    blood --frozen build -o /tmp/board-m1-build

When C6 fixtures are integrated on main, verify real native wire roundtrips:

    sh tests/m1/run.sh
    # optional, schema pinned checks; jsonschema 4.26.0 required
    python3 tests/c6/verify.py --save-schema-dir /tmp/board-m1-schemas
    sh tests/m1/run.sh --schema-dir /tmp/board-m1-schemas

If C6 has not yet been merged into the isolated lane, set M1_C6_WIRE to a
copy of its exact tests/c6/wire.json. tests/m1/run.sh builds a fresh standalone
package with byte-for-byte production M1 source and synthetic descriptors only
in tests/m1/driver.blood. Python feeds C6 fixtures to the **real native program**,
not a substitute model. Its fixture handler outcomes are not claims of domain
operations. Actual M2/M3 HTTP/stdio framing and authentication are not tested
by this driver.

Observed Linux native compiler 0.0.26: 14/14 protocol tests and 15/15 full root
tests (root bootstrap), frozen build/check pass. Native fixture driver built
and accepted 11 C6 request cases (10 valid, 1 invalid), emitted 10 exact result
envelopes and 4 exact event stream frames; validated all emitted wire fixtures
against SHA256-checked pinned core, Events, and Skills JSON schemas using
jsonschema 4.26.0. Native lint has expected unwired_export findings until the
coordinator integrates M1 with real transports/handlers; do not pretend
production wiring already exists.

## Remaining integration gates

M2/M3 connect trusted credentials, HTTP header/body/Origin/limits/UTF-8,
atomic in-flight ID reservation, cancellation and streams. M4–M7 register
only complete real producer-backed bundles, supply native schema-conformant
validators, execute with C3 Principal and request-scoped responder. M8
documentation describes working capabilities only. Q5 real-client version,
auth, discovery, stream, cancellation and skill-byte roundtrip tests remain
unverified. Numeric IDs written in exponent/decimal notation need an explicit
integer normalization enhancement if clients require those lexemes. Protocol
core never fetches external metadata or schemas at runtime.
