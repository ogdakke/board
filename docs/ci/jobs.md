# CI fast path, outer verification and job mapping

## Fast path (`ci.yml`, workflow `Plasma checks`)

Triggers: push to `main`/`swarm/integration`, pull request and
`workflow_dispatch` on any branch. Docs-only commits are excluded at the
trigger by an explicit markdown `paths-ignore` list (`docs/*.md`,
`docs/**/*.md`, and named root docs). Every triggered run builds and uploads
the exact candidate artifact, so a green run without an image is impossible.

Jobs:

1. `plan`: cumulative impact from the newest successful main `ci.yml` run that
   is an ancestor of the candidate (GitHub API); missing history falls back to
   all risks. Selects behavior suites from `.github/ci/suites.json`; any
   unmapped non-docs path selects all suites and all risks. Runs
   `schema_gate.py`: target SQLite/PostgreSQL schema must match production
   baseline 10 or have exact `deploy/schema-approval.json` approval. Publishes
   plan summary and artifact.
2. `native-root-build` (parallel): pinned Blood type/lint/provenance, exact
   optimized binary, same-run root bundle artifact with binary SHA-256.
3. `native-unit-tests` (parallel): `blood --frozen test --engine native`.
4. `fresh-browser-build` / `fresh-oci-build`: on `main` only, formal browser
   fragment and exact same-run OCI artifact `plasma-oci-products-<runId>-<attempt>`
   required by plasmactl. Non-main worker dispatch builds the exact native root
   artifact and targeted tests without main-only formal OCI/browser fragments.
5. `fast-smoke`: exact artifact restore, native CLI/config/migrate readiness,
   and actual native listener persistence/authorization smoke.
6. `fixture-queue` / `fixture-intake` (parallel with the native build): when
   the plan's selected suites need a native test fixture, each active fixture
   is built once (with `BLOOD_JOBS=4`), packed with its binary/helper/provider
   and SHA-256 manifest, and uploaded as a same-run immutable artifact. Risk
   shard jobs download the exact artifact ID with `digest-mismatch: error` and
   verify the manifest candidate and file hashes. Fixtures are skipped when not
   selected.
7. Risk shards (parallel reusable-workflow jobs in `risk-shard.yml`): the plan
   computes active `shard:backend` jobs from each selected suite's `"shard"`
   field and backend commands. Current jobs are `fast-risk-live-web-sqlite`,
   `fast-risk-live-web-postgres`, `fast-risk-core-domain-sqlite` and
   `fast-risk-core-domain-postgres`. `core-domain` contains the core-domain
   suite; `live-web` merges the remaining small/browser/auth/coordinator/CLI
   suites so every shard's test time exceeds its setup time, and includes both
   SQLite and PostgreSQL live-web entries (plus Node, Playwright and the web
   build whenever `live-web` is selected). The SQLite shard runs SQLite
   classes only; the PostgreSQL shard runs PostgreSQL classes only and a
   disposable native PostgreSQL 18 fixture. `ci_run_suites.py --shard <id>`
   filters suites and writes skipped optional `if_file` steps plus dedupe lines
   and totals into the job step summary. Skipped optional steps remain visible
   in green shards. Queue runs seven SQLite and seven PG IDs; Intake runs five
   SQLite and five PG IDs; H1 runs seven SQLite IDs and seven added PG IDs.
8. `fast-result`: verifies that every planned shard job is present and
   `success`, and every unplanned shard is `skipped`. A missing, skipped,
   failed or cancelled planned shard (or an unplanned shard that ran) blocks
   the run. It writes metrics/artifact summary (target schema, suites, shard
   jobs, cache hit/miss, artifact hashes) and on `main` publishes an assigned
   `[ci-triage]` issue on failure. Non-main failures are summary-only.

Concurrency: main fast runs keep the running job and only newest pending run
(`cancel-in-progress: false` on main); PR/branch fast runs cancel superseded
runs. Outer hourly, outer high-risk/on-demand and recovered hourly use separate
groups.

Hosted Blood parallelism probe (ubuntu-24.04 4 CPU / 15.7 GiB, exact same
source/release flags, peak RSS from child rusage): default RAM/cgroup workers
82.48s / 2.53 GiB, `BLOOD_JOBS=4` 95.46s / 2.47 GiB, `BLOOD_JOBS=1` 276.7s;
all three produced byte-identical binary SHA-256
`0c97a73eb5b257824fbda37281f0f39cd69add5f22c765ee85ec39ad302292a5`.
The fast build job therefore uses the compiler default with >8 GiB headroom;
unit tests now also use the default (probe run 53160357944: 56s job / 56 tests
passed vs 71-102s with one worker). Risk fixture scripts default to one worker
when unset, so fixture builds pass `BLOOD_JOBS=4` explicitly: probe run
53160357944 cut SQLite Queue fixture+suite 111.3s -> 60.4s and PostgreSQL job
296-313s -> 207s with identical coverage. Release flags unchanged; outer jobs
retain one worker until separately measured.

Before the fixture split, main `dcc463f` run 53161408455 ran both fixtures in
both risk jobs; after fixture reuse, main `dcc463f`/candidate runs measured the
Risk queue/Intake suite in seconds instead of rebuilding in each lane. Test
IDs were preserved across the split: Queue SQLite/PG
`test_task_lifecycle_event_snapshots_and_hold_kind`,
`test_batch_key_limit_and_all_or_none`,
`test_profile_claim_isolation_assignment_and_list_subtree`,
`test_swarm_profile_targets_implicit_channel_and_plan`,
`test_needs_input_block_lease_fence_reclaim_and_crash_expiry`,
`test_profile_materialization_denied_atomic_and_preserves_metadata`,
`test_profile_manage_ownership`; Intake SQLite/PG
`test_follow_provenance_post_mention_and_paths`,
`test_legacy_channel_id_follows_convert_and_unfollow`,
`test_rename_with_legacy_and_path_follow_rows`,
`test_follows_page_channels_first_then_threads`,
`test_filters_combinations_and_event_coalescing`; H1 SQLite/PG
`test_native_first_post_and_replay`,
`test_membership_visibility_and_actor_bound_cursor`,
`test_actor_autocomplete_reactions_and_mentions`,
`test_native_task_routes_projection_and_fencing`,
`test_inbox_follow_and_snooze_routes`, `test_label_and_batch_routes`,
`test_strict_scope_and_cursor`. Main's later Intake status test is also run on
both backends. Providers `sqlite-local` and `pg-local` run on their matching
backend shards.

Sharded full-matrix measurement on candidate `d8a4d6e` (now includes Window's
`live-web` SQLite+PostgreSQL entries and main's attachment connection suite),
run [53169711341](https://github.com/ogdakke/plasma/actions/runs/53169711341),
green in **407s** (16:59:23Z -> 17:06:10Z). The previous unsharded full-suite
baseline [53163675224](https://github.com/ogdakke/plasma/actions/runs/53163675224)
took **633s** (16:09:16Z -> 16:19:49Z), a 226s (35.7%) wall reduction. Total
non-skipped runner time was 1069s (17.82 min) old versus 1047s (17.45 min)
sharded: risk time dropped 865s -> 686s but parallel fixture jobs (134s) and a
slower root build (151s vs 87s) offset most of it. Per-shard final timings:
`live-web-sqlite` 217s total (101s setup / 111s tests),
`live-web-postgres` 232s (60s / 171s), `core-domain-sqlite` 106s (~35s / 69s),
`core-domain-postgres` 131s (~30s / 93s). Every shard has tests longer than
setup, so no further merge was made; skipped optional `if_file` tests and totals
appear in each job summary.

Caches are dependency/content-addressed: pinned Blood archive, Blood fetched
packages keyed by `package.lock`, `package.blood`, `toolchain/blood.lock`;
npm cache from lockfile; pinned Playwright/Chromium; pip wheels from
requirement hashes. Binary/browser/OCI bytes are rebuilt for the exact
candidate and verified by same-run artifact ID/digest/attempt checks.

## Suite table (`.github/ci/suites.json`)

One small JSON table maps path patterns to flags, high-risk classification and
backend commands (`sqlite`, `postgres`) with placeholders. Every suite must
also set `"shard"` to a shard implemented by the risk jobs. A missing/invalid
shard fails the plan with `suite <id> missing valid shard`; an unknown suite id
fails with `unknown selected suite id: <id>`; a shard without a matching
workflow job blocks in `fast-result` because the planned shard is missing.
Lanes add suites by editing the table, not the workflow; the shard coverage
test in `tests/gauge/test_ci_plan.py` currently expects `core-domain:sqlite`,
`core-domain:postgres`, `live-web:sqlite` and `live-web:postgres`. Current
coverage includes:

- auth/keyring (signed MCP/root OAuth + Keyring HTTP/MCP profiles);
- protocol/MCP (signed MCP OAuth + C2/C8 contracts);
- events/Beacon (SSE, backpressure, C8);
- migration/db (real local SQLite and PostgreSQL provider/restart, migrate CLI);
- catalog/uploads (Catalog native parity, providers, attachment-connection
  stress, SQLite/PostgreSQL);
- core domain (tasks/messages/workspaces/runtime servers; providers plus Queue
  and Intake native scripts and H1 SQLite/PostgreSQL tests; task path changes
  also select `cli-u4`);
- live web (built UI/Playwright plus Window native-human SQLite/PostgreSQL; no
  optional `if_file` guard on the PostgreSQL entry, so missing browser fails);
- CLI U4 (real native CLI, SQLite/PostgreSQL);
- bridge sync (model and native probe when present);
- CI workflow and build/provenance checks.

M4 task suite (`tests/m4/run.sh`) remains in the hourly outer matrix via
`recovered-native.yml` `delegated-tools` lane (measured job wall 381s on
2027-01-01 12:29:18Z–12:35:39Z including fixture compile and dependencies;
too heavy for fast risk tests), not duplicated in `.github/ci/suites.json`
fast commands.

`tests/gauge/test_ci_plan.py` walks every tracked `src/` file/directory and
fails if any path is unmapped. Any unmapped non-docs path in a diff turns on all
suites and all risk flags. For auth, migration/db, tasks, messages, events and
data-safety changes both SQLite and PostgreSQL jobs run in parallel.

## Candidate runs: preflight and mail-safe dispatch

Candidate hosted runs start only through the two local helpers; do not run
`gh workflow run ci.yml` directly on a candidate branch.

1. Run `scripts/ci-preflight --priority 5` from a clean checkout. Priority 5
   is the default for all lanes; use `--priority 10` only for the single
   release lane named for promotion (currently Keyring `mcp-as`, then Bridge
   `batch-1`, then Queue `batch-2`). Jobs that only run an existing binary
   reserve `2048m` for SQLite suites and `1536m` for PostgreSQL suites, never
   `4096m`. Full preflight reserves `3584m` for both the heavy job and the
   pinned build container; if an OOM kill occurs, report it clearly as OOM and
   return preflight to the `4096m` reservation. `scripts/ci-preflight` runs
   through the shared heavy admission wrapper, requires a clean tree, checks
   docker/pinned Blood/node/Python venv
   before any build or suite, and evaluates `ci_plan.py` for the exact `HEAD`.
   It runs the pinned toolchain/typecheck/lint/build in the heavy build image,
   then native unit tests and selected suites on each applicable backend
   (SQLite and, when selected, PostgreSQL with a local PG fixture). The native
   build is reused only when its input hash and `plasma-agent-build` image ID
   match; passing suites are cached by suite inputs and host environment, so
   test-only changes rerun only affected suites while product source changes
   invalidate all selected suites. Use `--from-suite <suite-id>` to resume a
   same-commit/same-binary run after an environment failure; suites that failed
   on the product always rerun in full. It writes a small record with commit,
   tree, plan, build digest, per-stage results and suite ran/cached details
   under `$HEAVY_ROOT/out/<lane>/preflight/records/<commit>.json` (default lane
   is derived from `swarm/candidate-<name>`). A failed stage records a red
   record and exits non-zero; fix the failure before dispatching.
   When a selected suite compiles on the host (for example the keyring
   profile fixture), preflight extracts the pinned `clang` and `libcurl`
   headers from the same `plasma-agent-build` image into a shared cache and
   prepends its wrapper to the suite `PATH`; lanes do not need their own path
   changes. It checks that `clang` is runnable and the libcurl header compiles
   before any build or suite starts, and a missing tool fails visibly before
   the slow stages. Before any build it also derives the third-party Python
   imports from the test files selected suites actually invoke (directly, via
   shell scripts, unittest discover directories, or local imports) and imports
   them with the same preflight venv; a missing module fails immediately with
   the module and importing file named. Compile or environment failures during
   a suite still write a red record; after fixing the environment, re-run the
   same commit and binary with `--from-suite <suite-id>` to reuse the cached
   passing suites. The `fast-smoke` stage runs `ci.yml`'s fast-smoke commands
   from the shared `.github/scripts/ci_fast_smoke.py` list (`native_cli`,
   `config_cli`, `migrate_cli`, `test_harness`, and `bench.py board` with its
   JSON assertion) using an owner-only 0700 scratch under the heavy root,
   outside `/tmp`.
   Deterministic cheap hosted gates also run from a shared command list in
   `.github/scripts/ci_cheap_gates.py`, which `ci.yml` and preflight both call.
   Preflight runs `schema-gate` (`schema_gate.py`) and `root-gates`
   (`tests/coordinator/test_root_artifact.py` plus
   `toolchain/gen-consent-assets.py --check`) before the build, then
   `root-artifact-pack` and `root-artifact-restore` after the build and before
   native unit tests, fast-smoke, fixtures, or suites. The restore command also
   runs the host `ldd` check that the restored `plasma` links `libpq.so.5` from
   the restored artifact and has no unresolved libraries.
   The suite runner uses two independent workers by default. Each command gets
   its own owner-only 0700 scratch and `TMPDIR` under the heavy root, and takes
   loopback ports from a shared reservation directory without bind-retry
   fallback. Command evidence and suite totals match the single-worker serial
   run. Each command writes its output live to its own `output.log` under its
   task scratch, prints `RUN` immediately at start and `FINISH ... exit=<rc>
   seconds=<duration>` when it ends, then prints the full output. On SIGINT,
   SIGTERM or SIGHUP the runner terminates active process groups, prints
   `INTERRUPTED` with the last 80 lines of each unfinished command, and writes
   evidence with `status: "interrupted"`, the signal and the interrupted
   command tails. Suite accounting is fail-closed: `planned = ran + skipped +
   failed + not-run-after-failure`; a planned command with no result and no
   earlier command failure in its suite fails with `planned command never ran`
   (dropped-task red test), and later commands in a failed suite are recorded
   as `not-run-after-failure`.
   Command ordering is not guaranteed inside a non-serial suite: parallel
   workers may start commands from the same suite concurrently and in any
   order, so commands in a suite must be independent and each runs in its own
   scratch. Audited every non-serial suite in `.github/ci/suites.json` on
   2027-01-02 for inter-command dependencies; none depend on earlier command
   output or shared scratch: `ci-workflow` (single command),
   `build-provenance` (four independent static/unit checks),
   `auth-keyring` (OAuth root check, HTTP/MCP profile scripts and grants check
   each use distinct scratch and immutable manifests), `protocol-mcp` (OAuth
   root check plus independent C2/C8 unittest discovery), `migration-db`
   (local SQLite provider check plus standalone `migrate_cli.py` in its own
   temp dir), `core-domain` (SQLite/PG provider check plus queue and intake
   suites using prebuilt fixtures and distinct scratch), `cli-u4` (single
   command), and `atlas-cli` (three independent CLI checks with distinct
   scratch). Suites marked `serial` in `.github/ci/suites.json` run
   exclusively and in command order with no other worker active: `live-web`
   (browser/Chromium), `events-beacon` (stream/connection timing limits),
   `catalog-uploads` (attachment connection/body-budget timing), and
   `bridge-sync` (host Blood compile in the model suite). The preflight heavy
   reservation covers the 4g build container plus the two suite workers;
   standalone two-worker suite runs must reserve for both workers rather than
   reusing the single-worker budget.

   Hosted wall-clock estimate for the two extra fixture jobs
   (`fixture-keyring_http`, `fixture-keyring_mcp`): each is an independent
   hosted runner, so they add no serial job time themselves and run in
   parallel with the existing build/queue/intake fixture jobs. Local preflight
   fixture stages measured `keyring_http` 176.1s and `keyring_mcp` 171.8s
   versus queue 112.5s / intake 100.6s; hosted fixture jobs pass
   `BLOOD_JOBS=4`, and the earlier hosted sharded run recorded
   parallel queue/intake fixture jobs at 134s and native build at 151s. Using
   the hosted/local ratio for queue/intake (~1.2x), estimate each keyring
   fixture job at roughly 175-215s wall including setup/upload. Because risk
   shards declare both jobs in `needs`, a run selecting `auth-keyring` may
   wait ~25-65s longer before risk shards start (new longest gate vs 151s
   native build/134s fixture jobs), while both `live-web` SQLite and PG risk
   jobs save the inline keyring fixture compile and instead download the
   verified artifact. The two jobs are skipped entirely when `auth-keyring` is
   not selected. Net hosted wall time is expected to be neutral-to-faster for
   full/auth runs and unchanged for runs without keyring; this is an estimate
   from local and prior hosted timings, not a hosted measurement of the split.
   Hosted-only steps not run by local preflight remain:
   - `ci_reuse.py` exact-SHA candidate reuse verification and reason reporting.
   - Plan artifact/summary publication and job outputs.
   - `pinned-blood` archive cache plus `toolchain/install.sh` SHA256 host
     verification.
   - Artifact upload/download digest verification and retention for plan, root
     bundle, fixtures/manifests, suite evidence, browser, OCI, and metrics.
   - Blood archive/package, pip, npm, and Playwright cache keys, restores,
     saves, and cache-hit metrics.
   - Hosted fixture artifact publication/download and manifest upload.
   - Fresh disposable `service-auth` venv creation and pip installs.
   - Disposable PostgreSQL fixture download, pinned SHA512 check, extraction,
     and `tests/d2/hydrate.py`.
   - Main browser artifact provenance verification, branch web/npm build path,
     Playwright Chromium install, and `actions/setup-node` Node 24 setup/cache.
   - Main-only `fresh-browser-build` browser-static archive/receipt.
   - Main-only `fresh-oci-build` Lean bootstrap, OCI input authentication, and
     OCI package/export/load.
   - `ci_fast_result.py` metrics publication, `ci_failure_signal.py`
     triage/issues, and the final blocker gate.
   - Hosted trigger/concurrency behavior, docs-only trigger skip, and
     main-only versus branch-only job rules.
2. `scripts/ci-dispatch --branch swarm/candidate-<name>` refuses a dirty tree,
   a missing/red/stale-structure record (including a record not produced via
   heavy admission), a remote branch head that differs from local `HEAD`, or a
   branch that already has any `ci.yml` run for the same SHA. It cancels the
   branch's older unfinished `ci.yml` runs, then calls `candidate-ci.yml` on
   `main` and waits for the new `ci.yml` run. On success it prints the green run
   URL. On failure it exits non-zero and prints the failed job, failed step,
   first error line and run URL; the worker who started the run owns the fix.
3. `.github/workflows/candidate-ci.yml` is a tiny `workflow_dispatch` workflow
   on `main` with only `actions: write` and `contents: read`. It validates the
   input branch against `^swarm/candidate-[a-z0-9-]+$` and full SHA, checks the
   branch head equals that SHA, and dispatches `ci.yml` on that ref with the
   built-in `GITHUB_TOKEN`. Inputs are passed through environment variables,
   never interpolated into shell. The resulting `ci.yml` run is triggered by
   `github-actions[bot]`, remains visibly red on failure, and GitHub's workflow
   run notifications follow the triggering actor rather than a human account.

This path only adds dispatch plumbing; main's push-triggered `ci.yml` and
automatic deploy inputs/behavior are unchanged.

## Outer matrix and old job coverage

Old `ci.yml` jobs that leave the push/PR fast path remain in `outer.yml`
(workflow `Plasma outer checks`; hourly `17 * * * *` is dispatched by the tiny
`outer-schedule.yml` workflow using the built-in `GITHUB_TOKEN`, with only
`actions: write`; `outer.yml` stays red when red and still publishes the
`[ci-triage]` issue; deliberate dispatch remains available):

| Old job(s) | Where it runs now |
|---|---|
| `native-root-build` | Minimal exact build in fast `ci.yml`; full root checks in `outer.yml` |
| `native-root-checks`, `native-root`, all `native-contracts*`, `native-providers`, `native-trust` | `outer.yml` only |
| `native-repository-d1`, `native-repository-q2`, `native-repository` | `outer.yml` only |
| `domain-native` (all lanes) | `outer.yml` only |
| `lean-verification-legacy`, `lean-verification`, `fresh-proof` | `outer.yml` only |
| `fresh-build`, `fresh-challenge`, `fresh-native-challenge-join`, `fresh-product`, `fresh-product-join` | `outer.yml` only |
| `frontend-feasibility`, `s3-feasibility` | `outer.yml` only |
| `fresh-browser-build`, `fresh-oci-build` | Fast exact products on main in `ci.yml`; full outer fragments in `outer.yml` |
| `native-comparator-fixture` | `outer.yml` aggregate; `native-comparator-fixture.yml` dispatch-only |
| `formal-release-gate` | `outer.yml` hourly on `main` and explicit dispatch, fail-closed, currently visibly red with missing F12/F13/F14/replay, partial product QA and unsupported capture-handler evidence; see [formal-gate.md](formal-gate.md). Triage updates the known-missing issue in place and opens a separate signal for any other failure or changed missing-slot set. |
| `recovered-native.yml` matrix | Hourly `43 * * * *` + dispatch only |

## Formal gate status (2027-01-01)

`formal-release-gate` on `main` is expected to stay red until required
same-revision evidence exists. The complete slot-by-slot cause, the 58
blockers seen on run `53160293791`, what `verification/Replay` already
implements, what runs in which workflow, the product QA coverage gap and what
would supply the missing evidence are documented in
[formal-gate.md](formal-gate.md). The gate never lowers its requirements; the
outer workflow stays hourly and separate from fast CI/deploys. Outer triage
distinguishes the known-missing baseline from regressions and updates the open
known-missing issue instead of opening an hourly duplicate.

## Measurement

Baseline old path (most recent 30 main/push runs through 2027-01-01
12:27:50Z): 10 success, 13 failure, 7 cancelled. Successful created→updated
p50 738s, nearest-rank p95 2583s (includes retries); successful first-attempt
n=9 p50 738s, p95 842s (min 626s). Separate baseline formal run `53151759680`
completed in 925s and remained red (52 required properties, 57 blockers).
Push→prod readiness has one matched historical point (3631s) and is not yet a
percentile. Fast-path p50/p95, cache hit rate, failures and push→ready will be
reported from hosted runs using the same definitions as samples accumulate;
the first branch-dispatch fast attempt exposed and fixed a missing smoke
scratch directory and missing checkout in the result job.
