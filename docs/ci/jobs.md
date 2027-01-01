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
6. `fast-risk`: runs SQLite commands selected from `.github/ci/suites.json`;
   prepares web/Playwright only when the `live-web` suite is selected.
7. `fast-risk-postgres` (parallel): runs PostgreSQL commands from selected
   suites on a disposable native PostgreSQL 18 fixture.
8. `fast-result`: verifies required results, writes metrics/artifact summary
   (target schema, suites, cache hit/miss, artifact hashes) and on `main`
   publishes an assigned `[ci-triage]` issue on failure. Non-main failures are
   summary-only.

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
when unset, so fast-risk/fast-risk-postgres pass `BLOOD_JOBS=4` explicitly:
probe run 53160357944 cut SQLite Queue fixture+suite 111.3s -> 60.4s and
PostgreSQL job 296-313s -> 207s with identical coverage. Release flags
unchanged; outer jobs retain one worker until separately measured.

Caches are dependency/content-addressed: pinned Blood archive, Blood fetched
packages keyed by `package.lock`, `package.blood`, `toolchain/blood.lock`;
npm cache from lockfile; pinned Playwright/Chromium; pip wheels from
requirement hashes. Binary/browser/OCI bytes are rebuilt for the exact
candidate and verified by same-run artifact ID/digest/attempt checks.

## Suite table (`.github/ci/suites.json`)

One small JSON table maps path patterns to flags, high-risk classification and
backend commands (`sqlite`, `postgres`) with placeholders. Lanes add suites by
editing the table, not the workflow. Current coverage includes:

- auth/keyring (signed MCP/root OAuth + Keyring HTTP/MCP profiles);
- protocol/MCP (signed MCP OAuth + C2/C8 contracts);
- events/Beacon (SSE, backpressure, C8);
- migration/db (real local SQLite and PostgreSQL provider/restart, migrate CLI);
- catalog/uploads (Catalog native parity, providers, SQLite/PostgreSQL);
- core domain (tasks/messages/workspaces/runtime servers; providers plus Queue
  and Intake native scripts when present; task path changes also select
  `cli-u4`);
- live web (built UI/Playwright, interactions/typing);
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

## Outer matrix and old job coverage

Old `ci.yml` jobs that leave the push/PR fast path remain in `outer.yml`
(workflow `Plasma outer checks`; hourly `17 * * * *` + deliberate dispatch):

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
| `formal-release-gate` | `outer.yml` explicit dispatch, fail-closed, currently visibly red with missing F12/F13/F14/replay evidence |
| `recovered-native.yml` matrix | Hourly `43 * * * *` + dispatch only |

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
