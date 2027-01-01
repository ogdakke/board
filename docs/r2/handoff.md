# R2 — native HTTP lifecycle (C7 v1.0.1)

Owned module: `src/runtime/http/lifecycle.blood`, namespace
`plasma.runtime.http`. Coordinator owns entry point, global routing and
provider registration; this lane does not start a public service or claim
unimplemented providers. C7 contract revision 5af89a382555cf639478e65be491e3962cf7d81b.

## Integration API and obligations

- Translate R1 immutable validated server configuration into `Limits` (IPv4
  host-order bits; milliseconds; explicit port). `Limits.native()` rejects
  invalid inputs and returns pinned HTTP `ServerConfig`; no reuseport.
  The default listener cap is 40 connections: 16 ordinary browser-usable
  request connections + 16 bounded browser event streams + 8 overload headroom
  (maximum 256; at most `max_connections` concurrent application operations;
  default 8 operations), fitting the 768 MiB container beside the 512 MiB body
  budget. The 512 MiB aggregate decoded-body budget is enforced before body
  read by `Control.try_reserve_body` on matched route body plans: reserve
  `min(Content-Length, route limit)` when a non-chunked request declares a
  valid length, otherwise the route cap. Holds release in `on_close`, or
  expire at that request's deadline when a peer closes mid-body (the native
  exchange omits close callbacks there); idle keep-alive, long-poll and SSE
  connections do not consume body budget. Excess connections wait in the
  kernel accept queue (`queue_at_cap: true`) instead of being reset; health
  probes queue behind held slots and answer once a slot frees. Over stream
  caps get 429 with `Retry-After: 1`; over-budget body requests get clean 503
  with `Retry-After: 1`. This is a decoded-wire reservation ceiling, not an
  exact RSS guarantee;
  chunk framing, headers, response/worker pools and native buffers also use
  memory. Configure container memory independently. The native parser bounds
  request header bytes/lines, decoded body, chunked framing, arrival and
  write stall; keep-alive maximum 100 requests, no indefinitely lingering
  peer bytes.
- `Control.new(limits)` starts with **no** ready flag. After real selected DB,
  migration/schema, blob, auth and feature-route checks succeed, call
  `c.report(true)` (never use listener readiness alone) and
  `c.start_serving()`; if false, remain unavailable. A real bounded
  dependency monitor rechecks at <=10s and publishes both successful and
  failed checks. `c.ready()` fails closed after max 20s; stale/missing checks
  cannot produce 200 and a previous failure cannot be hidden by elapsed time.
  Do not perform slow dependency checks synchronously on the reactor.
- `http.BoundServer.bind(limits.native()?)` owns the native HTTP/1.1
  listener. Use **cleartext only on trusted private boundary**. Public
  origin/TLS and identity rules remain C3/C6/C7; do not enable native TLS.
  Reserve R2 IDs 4294967293 and 4294967294, and do not duplicate
  `/health/live`, `/health/ready`. Native router checks duplicates. Mount
  `plasma.runtime.http.Gate(c, handle, request_timeout_ns)` **outside**
  the actual producer `http.Exchange` layer. Health JSON is fixed,
  minimal, and no-store; other requests before readiness receive 503 and
  Retry-After 1. Gate checks both head and completed-body stages; application
  leases are acquired only after completed-body dispatch, preventing leaks
  on partial-body disconnect. Native unmatched routes remain producer
  responsibility when ready.
- Nonblocking handlers only on reactor. For DB/storage/other blocking
  handlers, use native `BodyPlan.Worker` and bounded `http.WorkerPool`
  with `http.WorkerLane.FromPool(pool)` while serving, and provide
  `WorkerGate(c, handle, request_timeout_ns)` **around WorkerPool.run**
  above actual `http.WorkerHandler`. A missing pool cannot fall back to
  the reactor: Gate returns 503 for Worker routes that dispatch inline.
  Both gates count actual active producer-handler invocations in Control.
  Worker pool independently tracks queued/running and detached jobs;
  never infer DB success from a socket close. Route-specific asynchronous
  work must own and account its complete lifecycle separately.
- `remaining_ns(meta, timeout_ns)` gives the remaining absolute monotonic
  request budget; opt-out is not allowed. Handler/DB/storage producers must
  bound every actual operation by this budget, revalidate auth, and handle
  cancellation. Gate rejects expired/cancelled work before beginning, but
  it does not forcibly kill a transaction after it started or fabricate
  its result. C4 uncertain-commit semantics apply. This is not a proof of
  forcibly preempting arbitrary producer code on ordinary per-request
  timeout. Forced process stop on a **shutdown** deadline is separate.
- Managed streaming: native Pull runs under bounded write/backpressure.
  Gate checks readiness per pull and aborts over-64KiB chunks; producers
  must avoid allocating oversized chunks in the first place. SSE config
  normalized to at most 256 KiB queued/client, a nonzero heartbeat no
  later than half configured stream-idle, and write-stall timeout no
  greater than configured idle. Native stream closure dispatches producer
  `on_close` including disconnect; producer must implement idempotent
  cleanup and tolerate close callbacks for a rejected head. Producers own
  authenticated cursor, event revocation checks, unsubscribe and bounded
  live queues; R2 does not invent a resumable cursor or SSE event. No
  detached WebSocket/upgrade or reverse-proxy pipe: outcomes return
  501 rather than ceding descriptors outside managed lifetime.
- Shutdown: pre-open a `std.sys.Signals.open([.Term,.Int])` mask-keeper
  on main thread **before** creating any task/worker threads (Linux masks
  inherit). The watcher type is linear and cannot cross a fork even by
  read-only borrow. Start supervisor in a dedicated task that provides
  `std.sys.Signals.Live, std.sys.SystemProcess, std.sys.Clock.Live` and
  opens/owns a separate watcher for these signals; only this task reads
  signals. Close each watcher on its owning task after joining.
  Use `BoundServer.run()`, not `run_on_signals`; pinned latter ignores
  subsequent signals during the native reactor drain and cannot police
  hung application workers. See compiling `tests/r2/probe.blood`.
  Supervisor waits in <=25ms intervals. First signal atomically begins
  terminal drain and calls native handle.shutdown() (clears readiness,
  disarms listener). Distinct second signal or expiry of the first drain
  deadline calls `std.sys.Process.exit(75)` (process-wide exit on Linux,
  verified). Standard POSIX identical pending signals may coalesce;
  the second-signal test sends SIGTERM then SIGINT. No reset of deadline
  and no false success on forced stop.
- If server run returns, keep supervisor alive while closing queued worker
  pool/jobs, streams, providers and locks in C7's order. Call
  `c.finish_shutdown(handle.is_stopping() && handle.is_done(), pool.in_flight())`
  **only after all provider and worker cleanup**; it returns 0 for clean
  terminal drain, 75 if forced or admitted work remains, 70 for unexpected
  listener failure. For programmatic shutdown `c.request_stop(handle)`
  also marks terminal drain. Release handle and Control share references
  after supervisor joins. Forced shutdown relies on durable DB recovery
  and cannot claim application operations finished.
- Dependencies: existing root `http` and pinned transitive packages;
  no new manifest dependency or FFI declaration necessary for this module
  and fixture. D3/O1 may separately need local file lock FFI.
  Keep all blocking producers off the reactor and provision task pool
  enough to schedule supervisor independently of worker handlers. Fixture
  tests one hung worker and dedicated supervisor; full pool exhaustion
  is not verified. Do not publish production capability yet.

## Reproduction and evidence

Use checksum-verified Blood v0.0.26 pin from C1 + suitable native Clang:

```sh
sh tests/r2/run.sh
```

Script builds production R2 source with standalone synthetic fixture using the
exact pinned dependency lock (copies to disposable private directory). The
fixture's dependency is a real removable local temp file, not any live
service or credential. Native blackbox loopback uses independent HTTP clients
and actual process signals. Linux x86_64 + Clang 19.1.7 results:

- compiler `check --all-errors`, two native unit tests, zero lint findings,
  optimized native build all pass;
- fail-closed startup and stale readiness, dependency loss/recovery, distinct
  live/ready fixed JSON, media type/cache header and Retry-After verified;
- 413 oversized body, 431 oversized header, normal bounded binary body, 24
  concurrent health requests while partial body is stalled, partial
  disconnect and request arrival timeout do not leak an application lease;
- actual Pull response, backpressured pending Pull disconnect invokes
  producer close callback, and offloaded handler counts stay live while
  liveness remains available (completion releases count);
- real SIGTERM and SIGINT clean exits with status 0;
- real SIGTERM while offloaded 5s handler holds operation: 1s drain deadline
  terminates the **process** status 75 within 1.8s; a separate run with SIGTERM
  then SIGINT at 150ms returns 75 within 0.8s, before configured drain expiry.

Native SSE option normalization tested; actual authenticated event streaming,
DB final transaction and cleanup, real adapter probes, upload staging, auth,
proxied public origin and bounded long-request producer behavior require peer
integration/QA. Docker/macOS runtime not tested by R2. Native HTTP upstream
reports BodyPlan.Spool reserved rather than actual disk spooling; do not
claim streaming request uploads until a real implementation passes C5/Q3.
No deploy, live service, production identity, schema or release claim.
