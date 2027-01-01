# Plasma engineering principles

Keep product/security evidence exact-revision, fail-closed and independently
verifiable. Never weaken a gate, skip a control, fake evidence, print secrets
or change production state without explicit authorization.

- **Fast path (`ci.yml`, workflow `Plasma checks`)** is the routine exact
  candidate build, targeted-risk tests, readiness smoke and artifact path.
  On `main` it always uploads `plasma-oci-products-<runId>-<attempt>` for the
  exact commit; non-main worker dispatches get the exact native artifact and
  targeted tests. Main concurrency lets the running check finish and keeps
  only the newest waiting run; PR/branch work may cancel superseded runs.
- **Outer path (`outer.yml`, `Plasma outer checks`)** runs hourly on newest
  main via the tiny `outer-schedule.yml` dispatcher (`17 * * * *`, off `:00`
  because schedules may delay/drop and the scheduler holds only
  `actions: write`; the real run is bot-triggered) and on deliberate dispatch.
  `outer.yml` itself keeps the full native/differential/provider/product/
  comparator matrix and the fail-closed formal gate (visibly red while F12/
  F13/F14/replay are absent), and still publishes the `[ci-triage]` issue. Hourly outer triage separates the documented
  known-missing evidence set from regressions: it updates the one open
  known-missing issue in place and opens a separate regression signal when
  another job fails or the missing-slot set changes; root cause and required
  evidence are in `docs/ci/formal-gate.md`. `recovered-native.yml` runs hourly
  at `43 * * * *`; `native-comparator-fixture.yml` is dispatch-only. Separate
  concurrency groups isolate fast main, hourly outer and high-risk on-demand
  work.
- **Impact selection is cumulative and conservative.** `ci_plan.py` diffs the
  candidate from the newest successful main fast run that is an ancestor.
  Missing API/history falls back to all risks. Docs-only commits are skipped
  at the trigger by an explicit markdown allowlist; every triggered run builds
  and uploads an image. Any non-docs path matching no suite turns on all risks.
- **Suite selection is data, not workflow code.** `.github/ci/suites.json`
  maps paths to behavior commands (SQLite and, where affected, PostgreSQL) and
  a required `"shard"` field. Lanes add suites there; missing/invalid shards
  fail the plan. Unmapped `src/**` is a test failure. Active shard:backend jobs
  run in parallel from `risk-shard.yml` (currently core-domain and live-web
  shards, SQLite and PostgreSQL); SQLite shards keep SQLite classes and PG
  shards run only PG classes, with `fast-result` requiring every planned shard
  to succeed and every unplanned one to skip. Active fixtures are built once in
  parallel fixture jobs and reused as same-run artifacts; never rebuild a
  fixture per lane or repeat SQLite classes in the PG lane. Blood unit tests
  run in a job parallel to the build.
- **Schema gate.** Print the target SQLite/PostgreSQL schema version (baseline
  10). Any different target fails unless `deploy/schema-approval.json` names
  the exact `targetSchemaVersion`, `approvedBy` and `reason`.
- **Provenance and caches.** Rebuild exact candidate binaries/browser bytes.
  Dependency caches are content/addressed only (Blood archive/packages keyed by
  lockfiles, pinned Playwright/Chromium, npm/pip lock/requirement hashes);
  cache hits never replace same-run artifact ID/digest/candidate/attempt
  checks. Partial failed-job reruns are a provenance failure, not a flake:
  use a coherent full rerun. Deploy only a verified exact revision, rollback
  ready, never an unreviewed migration; Sol is sole production writer.
- **Candidate runs go through local preflight and the bot dispatcher.** Never
  start a hosted candidate `ci.yml` run directly (no `gh workflow run ci.yml`
  on a candidate branch). Run `scripts/ci-preflight` on a clean commit; it
  runs through the shared heavy admission wrapper, reuses existing
  exact-commit build output, runs type/lint/build, native unit tests and every
  selected suite on each applicable backend, and writes the commit/tree result
  record. Then run `scripts/ci-dispatch --branch swarm/candidate-...`: it
  refuses dirty trees, missing/red/stale records, branch-head mismatches and a
  branch that already has a run for the same SHA; it cancels older unfinished
  runs, dispatches `candidate-ci.yml` on `main`, waits, and returns non-zero
  with the failed job, step, first error line and run URL. The worker who
  started the run owns the fix. `candidate-ci.yml` validates the branch regex
  and head SHA, then dispatches `ci.yml` with the built-in `GITHUB_TOKEN`, so
  the real run is bot-triggered, visibly red on failure, and does not mail a
  human account. Main push-triggered CI stays unchanged.
- **Failures and flakes.** Fix confirmed flakes at root; quarantine only with
  owner, expiry and visible status. Fast failure issues are published only for
  main; outer workflows publish assigned `[ci-triage]` issues. On unsafe
  release symptoms stop deploys and coordinate rollback with Sol.
- **Measure.** Record wall time, cache hit/miss, failures and outcome
  percentiles with the same definitions before/after; never hide failures
  behind success-only percentiles. Local heavy builds/tests use bounded
  adaptive host slots (shared limit 3; a fourth only with measurements and at
  least 8 GiB free), separate build state per job, no duplicate builds, and
  one Git integration/deploy writer at a time. Until the shared slot tool is
  available use `/home/dw/plasma-build/locks/swarm-heavy.lock`; record peak
  RSS and memory/IO PSI before, during and after.

Detailed workflow/job mapping and rollout notes: `docs/ci/jobs.md`.
