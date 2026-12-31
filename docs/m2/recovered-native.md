# M2 actual native worker adapter recovery

The executor reset erased the original local-only integrated source/tree and log.
The original adapter was recovered byte-for-byte from the coordinator's prior
source read: `src/mcp/http/worker_adapter.blood` Git blob
`821dc4207c49eadec964f5c5582c6c9122337a51`, SHA-256
`6a076b9ffded9aee42ca09532e8a85b72cb4dd1e7a0d2b61edf07ed1c65703db`.
The recovered native test fixture is reconstructed, not a byte-identical copy
of the lost test source. Its actual run results are recorded independently.

## Real runtime API

`plasma.mcp.http.WorkerConfig.new` validates trusted transport/auth audience and
loopback flag plus the independent cursor key format. Root wires
`worker_routes` into its actual router; every accepted MCP request uses a bounded
Worker body plan. `worker_head` is optional pure ingress validation and performs
no provider I/O. Root invokes `handle_worker` only from actual bounded workers
with a freshly opened authoritative SQL connection (SQLite or isolated libpq
physical connection), configured A5 helper and shared TransportState for active
streams; no calls on ingress reactor. No backend when absent -> fail closed.

Authentication is actual A5 opaque bearer validation (Authlib, maintained
helper), not a browser cookie or fabricated principal. Registry is M4's real
complete methods only. Auth projection uses opaque server-side reference +
workspace/actor key; each authoritative revalidation and domain invocation
rehydrates durable credential/client/code/resource/grant scope. M4 invokes A4
proof against actual same-transaction C3 authorization. No event stream,
resource, skills, prompt or subscription producer advertised by this adapter.
A current method descriptor is necessary but never a substitute for object and
channel authorization. No raw bearer, internal ref or lease secret in diagnostics.
Request budget needs >=20 seconds remaining for bounded maintained helper.

## Native test

`tests/m2/native/run.sh` builds with pinned Blood 0.0.26 and the actual A2/A4/A5
fixture plus D1/D2/B1/B2/B4/M4 and M2 runtime adapter. `D2_PG_NATIVE` enables
identical independent PG18.7 TLS/SCRAM groups with no SQLite fallback. This is
actual loopback TCP `http.WorkerPool` with signed OAuth and disposable DB, no
fake provider or seeded access token. It checks private scoped discovery and
actual domain post, idempotency, hidden channel rejection, durable provenance,
task fencing and token revocation, malformed transport and denied/unknown
operations. Fixture listener never binds externally and drains on SIGTERM.
Actual deployed root route and live provider deployment still need their own
acceptance, even after this isolated native adapter suite passes.

Recovery gate 5: exact adapter check/build passed; actual SQLite signed
TCP discovery/post/provenance group passed. Remaining two test assertions
were incorrect reconstructed expectations (hidden task assignment to agent
without channel grant must be rejected; absent Bearer credentials challenge
omits RFC6750 invalid_token). Fixture corrected independently; no production
adapter change. PG was not reached on that run. Full rerun pending; do not claim
all tests passed from prior source or partial gate.

### Final recovered gate 6 — PASS

Actual native `blood --frozen check --all-errors` and dev codegen completed.
Exact recovered tested source/test tree `daedd0fb4fe4710854ee7c48baa90f1ff3bce3dd`
(on restored shared provider base `2505abf`; docs only later). Same retained
binary ran both suites, with actual loopback TCP and independently signed OAuth:

| Engine | Groups | Runtime |
| --- | ---: | ---: |
| SQLite | 3/3 PASS | 8.937 s |
| PostgreSQL 18.7 TLS/SCRAM, no fallback | 3/3 PASS | 10.379 s |

Binary SHA-256 `ddacc3ffd9d41adfa3edf1beed171db5c0732822399850adcf3c3650287c6f2c`.
Raw gate log SHA-256 `0a74511735187a3af7cd25cda8791d20a567eb38da5bdc1da22ca787c583010b`.
The six actual groups passed after fixture corrections only; production adapter
blob unchanged. Bound worker native TCP discovery, scoped read/write, hidden
channel/task suppression, idempotency, exact durable attribution, task lease
renewal/nonshortening, OAuth token/actor-grant revocation, absent/malformed
authentication, unknown tool and malformed transport were exercised. Tests
verify no lease proof in task read and no credential ID in public thread view.
No live Google identity, externally published MCP endpoint, production data,
C6 event streaming, M6 subscription or hosted root configuration claim.
