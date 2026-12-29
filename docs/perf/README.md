# Plasma performance measurements

Plasma is the renamed Board project; the current native executable and CLI
remain named **board**. Keep transport fixtures, migration and the actual
running product as distinct measurements. A small transport footprint does
not establish the full-service memory footprint or authenticated throughput.

## Measured: R2 optimized native transport only

Exact R2 source: 7ff2ce0bccac4aa58e648056d7fc8ac0ba256e29.
Executable SHA-256:
ad5d935aee071a9319dc5167861b8b194fc6139385f9c200c7cb985a8e470e28.
R2's handoff confirms pinned Blood 0.0.26 optimized native build. The source
blob for runtime/http/lifecycle.blood is identical to integration's R2 source
(b21af89939662485d904d64b797ec6dedfeb76c7). Executable is 1,083,000 bytes.
This is the actual R2 listener, health/admission lifecycle and HTTP transport
with synthetic pong/echo handlers. **It has no SQLite, auth, domain, MCP,
storage or UI execution**, and no process-per-request provider helper.

Linux x86_64 kernel 6.18.64, AMD EPYC 9V45, 9 logical CPUs available to the
environment, ~9.73 GiB visible RAM; cgroup limits not exposed. Initial load
averages ~1.5–1.7. Shared swarm execution host (not a reserved benchmark VM).
Load generator and server share this host; Python client scheduling, per-request
TCP setup and admission limits influence observed throughput at higher
concurrency. Not a server saturation/capacity ceiling or public-network test.

### Sustained baseline

Three independent fresh process trials; fixed closed-loop workloads,
10,000 attempts for each (operation, concurrency) per trial, 180,000 total.
No retries, 2s client timeout, fresh TCP connection per request, 256-byte
echo body, same-loopback client. Warmup outside timed interval.
50ms process sampling, 3s idle before workload, 2s recovery after each phase.

| Operation | Concurrent clients | Median successful req/s | p50 ms | p95 ms | p99 ms | Errors / attempts |
|---|---:|---:|---:|---:|---:|---:|
| ping | 1 | 12,851 | 0.063 | 0.138 | 0.231 | 0 / 30,000 |
| ping | 4 | 6,069 | 0.556 | 1.029 | 1.842 | 0 / 30,000 |
| ping | 8 | 5,701 | 1.212 | 2.434 | 3.504 | 36 / 30,000 |
| echo 256B | 1 | 12,181 | 0.068 | 0.146 | 0.240 | 0 / 30,000 |
| echo 256B | 4 | 5,531 | 0.615 | 1.071 | 2.667 | 0 / 30,000 |
| echo 256B | 8 | 4,295 | 1.565 | 3.171 | 5.045 | 57 / 30,000 |

Each latency shown is the median of the three per-trial success-only
nearest-rank quantiles, **not** a pooled percentile. Error latencies and
all-attempt percentiles also retained in JSON. Errors occurred only at
concurrency 8 (transport errors, no hidden retries). Full per-trial ranges
and all status counts: [r2-loopback-sustained.json](r2-loopback-sustained.json).

- Start-to-ready: 104.18–105.06ms, median 104.56ms, including 20ms readiness
  polling granularity and dependency file already present.
- Idle process RSS 1.54–1.79 MiB (1576–1832 KiB); median PSS by trial
  1421–1439 KiB, ~1.39–1.41 MiB; idle 0–0.344% of one CPU core.
- Load sampled peak process RSS 1832 KiB (1.79 MiB); PSS 1487 KiB (1.45 MiB);
  14–36 samples per load phase. Sampled recovery PSS ~1420–1487 KiB.
  Load CPU observed 15–36% of one core (rounded; see per-trial report).
  All sampled process trees consist of one process, no provider helpers.
- No proof of leak-free long-running service: recovery phases are only 2s,
  samples are lower bounds on transient peaks and do not capture every
  process lifecycle. RSS sums double-count shared pages, PSS divides them.

The earlier, shorter 27,000-attempt run (1500 per phase, 3 trials) is retained
as [r2-loopback.json](r2-loopback.json). It corroborates transport startup,
small memory, latency and errors at max concurrency, but its short load
intervals provide only a few resource samples.

### Reproduce R2

Use pinned Blood 0.0.26 from toolchain, Clang 19, and a private disk scratch
cache; during swarm serialize native builds with the shared build lease.

    root="$PWD"
    work="$(mktemp -d)"
    mkdir -p "$work/src/runtime/http"
    cp src/runtime/http/lifecycle.blood "$work/src/runtime/http/"
    cp tests/r2/probe.blood "$work/src/main.blood"
    cp tests/r2/package.blood tests/r2/package.lock "$work/"
    (cd "$work" && blood pkg fetch && blood --frozen build -o "$work/probe")
    python3 tests/perf/bench.py transport --binary "$work/probe" \
      --revision "$(git rev-parse HEAD)" --trials 3 --requests 10000 \
      --concurrency 1 4 8 --idle-seconds 3 --recovery-seconds 2 \
      --sample-interval .05 --timeout 2 --out /private/new-r2-results.json \
      --build-command 'blood --frozen build'

Use the corresponding R2 revision, and retain actual binary SHA. A changed
executable or source revision is a new benchmark, not an update to historical
evidence.

## Actual Plasma service: harness ready, results pending integrated executable

The harness at [tests/perf/bench.py](../../tests/perf/bench.py) never
benchmarks an existing URL, production instance, bank account or real user.
It launches the supplied executable in its own new process group on a random
loopback port, disposable SQLite/local data, generates synthetic config
secrets, and never records tokens, cookies, bootstrap proof, headers, raw
process arguments, response bodies, or provider logs in result JSON.

Modes:
- migration: actual board migrate (clean install, existing schema check and
  idempotent auto), each fresh DB, persisted synthetic row and actual schema
  history checks. No transport fixture or fake migration substitute.
- board: actual board migrate -> bootstrap-owner -> serve, real H2 login
  and H1 browser-cookie authorization through synthetic signed Google
  transport. Build a private copied owner-controlled symlink-free A1 provider
  installation with A2's existing signed transport fixture from the same
  tracked source SHA. Its only change is a static synthetic public JWK for
  discovery/readiness; actual login uses the existing signed identity
  fixture, no real Google endpoint, no bypassed JWT/nonce/session verifier,
  no production auth override. The unchanged native executable still runs
  its A0 installation checks in explicit loopback development mode.

The Board benchmark creates a clean dataset by actual API calls (default
4 channels, 100 roots, 4 replies each = 500 messages). Then cleanly restarts
and reads the same persisted root/replies with the same verified browser
session, measures authenticated channel list, channel messages page,
channel thread summaries, individual thread read, and root post mutation.
It validates response shapes, inspects only aggregate fixture DB message,
event and idempotency counts, includes every attempted request and counts
timeouts/errors, and never labels uncommitted/ambiguous writes as successful.
No SQL seed shortcut or direct credential injection in the product workload.

Start-to-ready is measured from Popen to first 200 readiness (20ms polling).
Warmup and fixture creation/login/seed explicitly excluded from timed
workloads; startup and separate operator command durations reported.
Idle samples before and after the dataset, during each workload and after
load; Linux /proc process group/descendant tree includes helper processes.
Aggregate CPU uses live process own plus reaped-child CPU ticks and reports
percent of one core, not percent of all CPUs. 50–100ms sampling may miss
short-lived helpers; peaks are sampled lower bounds. Use at least 12s idle
for the actual periodic readiness monitor. All results retain per-trial
measurements instead of reporting only one best run.

    python3 tests/perf/test_harness.py
    python3 tests/perf/bench.py migration --binary /abs/board \
      --revision EXACT_FULL_SHA --out /private/new-migration.json \
      --trials 3 --scratch-dir /private/disk-scratch \
      --build-command 'blood --frozen build'
    python3 tests/perf/bench.py board --binary /abs/board \
      --revision EXACT_FULL_SHA --fixture-repo /abs/plasma-checkout \
      --fixture-venv /abs/a1-verified-deps-venv --scratch-dir /private/disk-scratch \
      --out /private/new-board.json --trials 2 --requests 30 \
      --channels 4 --threads 20 --replies 3 --concurrency 1 4 8 \
      --idle-seconds 12 --recovery-seconds 2 --timeout 30 \
      --build-command 'blood --frozen build'

The exact native executable must have migrate, bootstrap-owner, serve and
H1/H2 routes integrated. If it exits or fails readiness or any required
fixture verification, report incomplete with the blocker; never substitute
R2 fixture measurements. The original signed fixture readiness variant was
checked directly with the copied isolated interpreter (ready true, no
external network). Harness deterministic tests: 2 passed.

PostgreSQL/S3 combinations, two shared server processes, upload/download
and restore workloads remain unverified until the D2/S2/S3 runtime is
actually wired. Do not silently substitute SQLite/local measurements for
those configurations. Real Google live login/Q4 remains a separate release
gate even when this signed-fixture benchmark succeeds.

## Initial integrated debug service smoke (SQLite/local)

Actual root executable `3f61c841e2d973a417a227ed1446bd81ab588b08` with
`blood --frozen build --dev --opt 0 --lto off`, signed local-only fixture.
One tiny trial (2 channels, 2 root threads, 1 reply each, 5 timed requests
per operation/concurrency): 50/50 timed HTTP operations, 10/10 committed
mutations, clean shutdown twice, persisted same session/thread after restart.
Native root CLI also passed migration and fail-closed regression.

Initial startup 193 ms, restart 164 ms; root idle RSS 21.3 MiB empty,
25.8 MiB after persisted dataset. Empty process-tree sampled 61.6 MiB peak
(includes a short-lived readiness helper), idle sample only one second.
Read median ~167–280 ms, write median ~339–463 ms, intentionally **not**
a statistical production benchmark. Source inspection shows each browser
session authentication spawns an OIDC helper for SHA256; unsafe requests
spawn twice for session and CSRF. A0's existing maintained OpenSSL digest
has the same canonical token encoding and is the next optimization.
[Raw smoke report](sqlite-dev-smoke.json). No real Google or production data.
