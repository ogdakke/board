# Plasma engineering principles

These are durable constraints for every agent and contributor. Product and
security evidence remains exact-revision, fail-closed and independently
verifiable. Never weaken a gate, skip a control, fake evidence, print secrets
or change production state unless explicitly authorized.

## CI fast path, outer verification and deploy evidence

- **Fast path (`ci.yml`, workflow name `Plasma checks`)** runs on push to
  `main`/`swarm/integration`, pull requests and `workflow_dispatch` on any
  branch. It is the routine exact-revision build, targeted-risk test,
  provenance artifact and readiness path. On `main` it always produces and
  uploads `plasma-oci-products-<runId>-<attempt>` for the exact commit; on
  non-main worker branches it produces the exact native root artifact,
  targeted tests and readiness evidence without attempting main-only formal
  OCI/browser fragments (the summary prints artifact and binary SHA-256).
- **Outer path (`outer.yml`, workflow name `Plasma outer checks`)** runs hourly
  on the newest default branch (`17 * * * *`, offset from `:00` because GitHub
  may delay/drop schedules near the hour) and on deliberate
  `workflow_dispatch` for high-risk or `hourly-verification` work. It retains
  the complete native matrix, differential/provider/product/comparator checks
  and the fail-closed formal release gate (still visibly red while producers
  such as F12/F13/F14/replay are absent).
- **Recovered provider fixtures** move from push/PR to hourly schedule
  (`43 * * * *`) and `workflow_dispatch` in `recovered-native.yml`.
  `native-comparator-fixture.yml` is deliberate `workflow_dispatch` only.
- **Fast concurrency** uses a dedicated group per main/PR fast run with
  `cancel-in-progress: true`, so newer commits supersede stale work without
  starving newest. Outer hourly, outer high-risk/on-demand and recovered
  hourly use separate concurrency groups; superseded hourly work cancels, a
  deliberate high-risk request is not silently dropped.
- **Impact selection is cumulative and fail-conservative.** `ci_plan.py`
  compares the candidate with the newest successful main `ci.yml` run whose
  SHA is an ancestor of the candidate. This retains earlier unverified changes
  when later pushes cancel their runs. Missing token/API/history or a
  unavailable ancestor falls back to build + all risk flags. Documentation-only
  changes (`docs/*.md`, `docs/**/*.md` and named root docs) are excluded by an
  explicit workflow `paths-ignore` allowlist, so such a commit creates no
  green run without an image; any workflow run that is triggered always builds
  and uploads the exact candidate artifact. Skills, JSON fixtures, source
  pins, workflow/toolchain files, generated assets, tests and comment-only
  source changes are never skipped by suffix heuristics.
- **Schema approval gate.** The plan job prints the target SQLite/PostgreSQL
  schema version and compares it with the production baseline schema 10. A
  different target fails the fast run unless an exact repository approval
  marker `deploy/schema-approval.json` names `targetSchemaVersion`,
  `approvedBy` and `reason`; the target version is printed in the run summary.
  Fast deploy still backs up before any migration and never invents approval.
- **Exact artifact provenance and dependency caches.** Production/native and
  browser bytes are rebuilt for the exact candidate rather than relabeling an
  old binary. Dependency caches are content/dependency-addressed only: pinned
  Blood archive, fetched Blood packages keyed by complete native input hash,
  pinned Playwright/Chromium cache, npm cache keyed by lockfile, and Python
  wheels keyed by requirement hashes. Cache hits never substitute for
  same-run artifact ID/digest verification; `root_artifact.py`, browser
  fragment verification, `oci_inputs.py` and the fresh outer producers keep
  checking candidate, run ID and run attempt.
- **Fast checks** run type/lint/root provenance/build, exact browser static
  build, OCI exact artifact (`plasma-oci-products-<runId>-<attempt>`), native
  CLI/config/migration readiness, actual native service persistence/
  authorization smoke, and targeted changed-risk behavior tests:
  auth/protocol -> signed MCP/root OAuth, C2/C8 contracts; migration/data
  safety -> real local provider storage/attachment/restart; web/data safety ->
  actual browser live UI/attachment test from the verified browser artifact;
  CLI -> native CLI/MCP behavior (`u4_cli.py`). No critical negative test is
  disabled.
- **Full reruns only.** Failed-job partial reruns cannot mix artifacts from
  attempt 1 with consumers expecting attempt 2; `root_artifact.py` correctly
  rejects that as provenance mismatch. Treat that failure as a workflow rerun
  error, not a code flake; run a full rerun to produce one coherent attempt.
- **Flakes and failures.** Fix confirmed flakes at their root. Quarantine a
  flake only with an owner, expiry and visible status. Visible outer/fast
  failures publish a step summary and an assigned `[ci-triage]` issue; if an
  affected commit reached production and safety is in doubt, stop deploys and
  coordinate rollback with Sol (sole deploy writer). Never perform an
  unreviewed migration. The baseline full formal run `53151759680` remains
  recorded red with absent F12/F13/F14/replay evidence.
- **Measure, don't estimate.** Record wall time, cache hit/miss, failures and
  outcome percentiles using the same definitions for baseline and fast path;
  do not quote success-only percentiles without failure counts. Heavy local
  builds/tests/Docker-equivalent runs use bounded adaptive host slots (shared
  limit 3; a fourth only when measurements allow, always keeping at least
  8 GiB free), separate build state per job, no duplicate builds, and one
  integration/deploy writer at a time. Until the shared slot tool lands, use
  `/home/dw/plasma-build/locks/swarm-heavy.lock`; record peak RSS plus
  memory/IO PSI before, during and after.

## Old job coverage mapping

Every job that left the push/PR fast path remains in `outer.yml` (hourly +
dispatch) unless noted:

| Job(s) | Where it runs now |
|---|---|
| `native-root-build` | Fast minimal exact build in `ci.yml`; full `blood --frozen test`/native CLI root checks in `outer.yml` |
| `native-root-checks`, `native-root` | `outer.yml` only |
| `native-contracts-general`, `native-contracts-database`, `native-contracts` | `outer.yml` only |
| `native-providers`, `native-trust` | `outer.yml` only |
| `native-repository-d1`, `native-repository-q2`, `native-repository` | `outer.yml` only |
| `domain-native` (all matrix lanes) | `outer.yml` only |
| `lean-verification-legacy`, `lean-verification` | `outer.yml` only |
| `fresh-proof`, `fresh-build`, `fresh-challenge`, `fresh-native-challenge-join` | `outer.yml` only |
| `frontend-feasibility`, `s3-feasibility` | `outer.yml` only |
| `fresh-browser-build`, `fresh-oci-build` | Fast exact products in `ci.yml`; full same-run outer fragments in `outer.yml` |
| `native-comparator-fixture` | `outer.yml` aggregate; standalone `native-comparator-fixture.yml` dispatch-only |
| `fresh-product`, `fresh-product-join` | `outer.yml` only |
| `formal-release-gate` | `outer.yml` only, explicit `workflow_dispatch` formal gate, fail-closed |
| `recovered-native.yml` matrix | Hourly `43 * * * *` + `workflow_dispatch` only |
| `native-comparator-fixture.yml` | `workflow_dispatch` only |
