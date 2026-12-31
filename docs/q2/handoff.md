# Q2 independent database concurrency acceptance – first evidence

Status: **partial**. Q2 has independently exercised real D1 native repository
primitives and real PostgreSQL server semantics. **D2, D3, B4, E1 and full
integrated dual-engine Board QA are NOT_RUN**, not passes. Test-only adapters
are not production code and cannot register any Board capabilities.

## Architecture and pinned evidence

- Actual D1 source at `swarm/d1` commit
  `3a562d29eb18de327ae634803cb2c423c38821b8`, verified checkout. Q2's independent
  `tests/q2/native/main.blood` invokes real `plasma.db.sqlite` APIs: configure,
  initial_schema, create_workspace/read/write, insert, claim, lease_proof,
  finish_claim, append_event, scan_events, update_message. It copies no
  production source or reimplements the native transaction mechanism.
  Test-only caller deliberately composes task CAS + event append inside one
  real D1 write callback until B4/E1 are available. Uses actual driver-backed
  deterministic Clock.Test and 64-character purely synthetic digest fixtures.
- Common black-box Python `test_repository.py` drives separate OS processes
  for each client and operation, independent read-only SQL snapshot observer.
  It does not import production internals or trust producer self-assertions
  as sole outcome evidence. Fresh temporary SQLite DB per test; all
  PostgreSQL schemas created in a disposable local cluster owned by launcher.
- `pg_fixture.py` uses maintained psycopg/libpq against a **real** PostgreSQL
  server, deliberately limited SQL reference semantics. Same acceptance suite
  executes against this test fixture and D1 native process. PostgreSQL fixture
  is not D2, and cannot be deployed. `run_pg.py` does not accept a DSN, creates
  a dedicated unprivileged cluster with loopback-only listener, no Unix socket,
  temporary trust for disposable local test only, checks exact cluster
  data-directory before any SQL write, terminates server and destroys data.
- Real engine: PostgreSQL 18.7 from pinned C4 package
  `@embedded-postgres/linux-x64@18.7.0-beta.19` npm SHA-1
  `9bb4eaa0097ea299c7b92f7bccdfc525aad92d7a` SHA-512
  `AtioykrKVZ5N+LNJWnxt1GW3p7yol7/s5nfcvnIpYR6jlCk+c3hHyHgc2c4tK5yeXC/+0uS1Wt53giu22C2yOA==`.
  Unpacked isolated package lib symlink workaround per C4 docs. Used actual
  psycopg 3.2.13 binary wheel. No external storage, no user DBs, no credentials.

## Reproduce

From repository root, pinned Blood 0.0.26 / Clang environment (C1):

```sh
# When D1 is integrated, no extra env override is needed.
# Otherwise Q2_D1_SOURCE_ROOT points to isolated exact D1 checkout.
export BLOOD_TOOLCHAIN=local
work=$(mktemp -d)
sh tests/q2/native/run.sh "$work/q2"
Q2_REQUIRE_NATIVE=1 Q2_NATIVE="$work/q2" python3 tests/q2/test_repository.py

# Actual PostgreSQL 18.7 release binary directory with bin/ and lib/.
python3 -m venv "$work/venv"
"$work/venv/bin/pip" install -r tests/q2/requirements-pg.txt
Q2_REQUIRE_NATIVE=1 Q2_REQUIRE_PG=1 Q2_NATIVE="$work/q2" \
  "$work/venv/bin/python" tests/q2/run_pg.py --pg-native /path/to/pg/package/native
```

D1 check/build first succeeded using source root from the exact branch (no
uncommitted source). Common suite **4/4 D1 native**, 4 skipped PostgreSQL when
not supplied; then **8/8** (4 D1 + 4 PG SQL fixture) in 3.754s and 5.400s on Linux.
SQLite file independently read via Python SQLite 3.55.0; PostgreSQL 18.7
server was started and destroyed by launcher. Every test creates its own
fresh data. Required-target env flags refuse an absent dependency, rather
than claiming success via a fully skipped suite.

### Acceptance checks

| Test | D1 actual native | PostgreSQL real SQL-only | Next integrated release gate |
|---|---|---|---|
| Two simultaneous independent client processes claim same task | PASS, exactly one winner; epoch 1, one claim event, immutable restart inspection | PASS | D2/B4/E1 real operations and current auth |
| Exact lease expiry boundary, reject old holder before/after reclaim, epoch 2 completes, restart history | PASS | PASS | D2/B4 secure claim proof and auth, dependent readiness |
| SIGKILL process with mutation and event both uncommitted; independent observer sees old head/row; queued next writer commits, no gap | PASS | PASS | D2/D3/E1; actual process restart and migration recovery |
| Held first writer + second client commit order, independent reader snapshot holds original head/rows across commits | PASS | PASS | D2/E1 native reader/writer, real replay cursors |

All read-side snapshots verify contiguous (floor,head] integer event positions,
and ensure synthetic lease digests not carried by event data. Explicitly
assert final state, actor, epoch, sequence, task history, mutation revision
and result. Barrier/marker uses pipes, no long timing wait to infer
transaction start; short bounded wait checks another client does not finish
while the first is known to hold transaction. Event and domain state
commit together in these fixture invocations.

## Remaining Q2 release-blocking checks

- Actual D2 production audited transport and same suite with D2's real
  repository caller adapter, no fixture SQL substitution.
- D3 native applied history checksum mismatch, interrupted migration rollback
  and startup lock/readiness; no implicit downgrade/fallback. Verify both
  backends and multi-instance activation gates.
- B4 actual authorization/current credential, assignment, stale raw proof
  rejection, claim expiry and lease state/version, concurrent inverse
  dependency edges and cycle rejection, blocked/failed/cancel state;
  eligible dependents + corresponding readiness events atomically.
- E1 actual producer registry validation and payload, domain mutation rollback
  if append fails, repeated idempotency, exact ordered replay/retention with
  both engines, no auth-sensitive fields in events.
- Actual independent native reader through Board (Q2 used direct read-only
  engine snapshot as observer, not native simultaneous API-read guarantee).
- Cross-tenant/authorization before indexed limit, unauthorized snippets/count,
  revocation and cursor fences, crash recovery under actual app runtime.
  D1 producer's own native checks cover several of these storage-level
  baselines; Q2 will test integrated operations, not assert full coverage.
- PostgreSQL SQL fixture uses synthetic explicit millisecond clock (test
  clock only). Actual D2 DB server clock sampling and secure TLS/SCRAM/driver
  boundary remain unverified.

See machine-readable `tests/q2/status.json` for current evidence classification.
Coordinator owns CI and wiring; no shared files edited or deployment performed.
