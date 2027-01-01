# Outer formal release gate: root cause of the red result

The hourly `Plasma outer checks` workflow keeps the full native,
differential, provider, product and comparator matrix and evaluates the
fail-closed formal gate on `main`. The gate is **not allowed to turn green by
skipping evidence, synthesizing artifacts or downgrading checks**. When
mandatory evidence is absent it fails red and triage updates the known-missing
tracking issue in place; it never blocks fast `Plasma checks` pushes or the
deployer.

## Observed result

Manual high-risk dispatch
[53160293791](https://github.com/ogdakke/plasma/actions/runs/53160293791) on
`3105f762c361` passed every matrix/build/proof/product/challenge job and
failed only `formal-release-gate`. Its verdict
(`plasma-formal-release-verdict-53160293791-1`, 58 blockers, 0 of 52
required properties passed) consists of:

| Blocker group | Count | Meaning |
|---|---:|---|
| Missing producer artifacts | 4 | No `f12`, `f13`, `f14` or `replay` artifact exists in the run |
| Product QA coverage | 1 | `fresh-product` passes only its reduced 5-case subset, not all 21 policy `requiredQa` keys |
| Missing required capture properties | 52 | Every F12/F13/F14 capture case is missing and therefore has no replay verdict |
| Candidate moved during run | 1 | `origin/main` advanced from `3105f76` to `dcc463f` before the final check; this is a fail-closed rerun condition, not a code regression |

`formal-release-gate` currently declares `needs: [fresh-build, fresh-proof,
fresh-product, fresh-challenge]`. The policy names eight producer jobs
(`fresh-build`, `fresh-proof`, `fresh-product`, `fresh-f12`, `fresh-f13`,
`fresh-f14`, `fresh-replay`, `fresh-challenge`). The four missing jobs are
deliberately not faked in `outer.yml`; `formal_trust.py` records them as
omitted and `gate.py` loads them as missing artifacts. `gate.py` was checked
against `verification/fresh/policy.json`: every required capture, replay
handler, product QA key and challenge key is mandatory.

## Slot-by-slot analysis

### `f12` (SQLite release-service native capture)

- **Policy job / artifact:** `fresh-f12`; public v1 artifact
  `plasma-fresh-f12-<runId>-<attempt>`, or private v2
  `plasma-private-fresh-f12-<S>-<runId>-<attempt>`.
- **Required evidence:** 8 cases on `sqlite-release-service` adapter version
  `1`, backend `sqlite`, client `native`, layer `nativeService`, storage
  `local`, artifact `native-release`:
  `race`, `exact-expiry`, `backward-after-seal`, `same-actor-reclaim`,
  `stale-completion`, `response-loss`, `rollback`, `restart`. Each case needs
  a raw F0 v1 trace JSONL bound to exact candidate S, native release binary
  SHA-256, contract pins and toolchain, with durable readback/decision-time
  evidence; each also needs a reviewed raw-to-witness replay handler.
- **What verification already implements:** historical
  `verification/Capture/SQLite/capture.py` (producer commit `5f94f84`,
  verification commit `d30973c`) and `verification/Capture/B4SQLite/` contain
  actual native SQLite repository observations and stored checks under
  `verification/evidence/f12` and `f12-sealed`. They are pinned to older
  revisions, use the old `nativeRepository`/B4 fixture layer and older
  scenarios (`expiry-loss`, `same-actor-reclaim`, `claim-race`,
  `crash-rollback`, `commit-order`, plus a compiled mutant). Historical
  `verification/tests/f12/replay.py` replays stored witnesses against a
  supplied binary, not a reviewed same-S capture handler. The Lean oracle
  products (`lease-replay`, `sealed-lease-replay`, `disposition-replay`,
  `current-lease-replay`, `current-disposition-replay`) are built by
  `fresh-build`.
- **Workflow status:** no `fresh-f12` job exists in `outer.yml`, the private
  workflow, or any other workflow; no workflow runs those historical capture
  scripts as release evidence.
- **What is missing:** a same-S actual native SQLite **service** capture
  adapter for all 8 policy scenarios using the verified `native-release`
  artifact (not a fixture binary built from old source), and reviewed
  `f12.*` raw-to-witness handlers registered in `policy.json` (all 8
  `handler` entries are `null`) with independent oracle reruns. Historical
  stored evidence cannot be relabeled as fresh evidence.

### `f13` (PostgreSQL release-service native capture)

- **Policy job / artifact:** `fresh-f13`; public v1
  `plasma-fresh-f13-<runId>-<attempt>` or private v2 name.
- **Required evidence:** the same 8 scenarios on adapter
  `postgres-release-service` version `1`, backend `postgres`, client `native`,
  layer `nativeService`, artifact `native-release`, including real
  TLS/SCRAM PostgreSQL 18.7, independent processes and durable readbacks.
- **What verification already implements:** historical
  `verification/Capture/Postgres/capture.py` (pinned product `e556e766`) and
  stored evidence `verification/evidence/f13` cover three older histories
  (`sealed-expiry`, `cas-crossing`, `real-race-and-loss`) with actual
  PostgreSQL B4/D2 observations. `verification/tests/f13-replay.py` checks
  stored projections against the existing Lean oracles; it is not a
  policy-registered live raw-to-witness handler. The capture script requires
  the old pinned product checkout and old scenario set.
- **Workflow status:** no `fresh-f13` job exists in any workflow; the
  historical capture/replay scripts are not run as release evidence.
- **What is missing:** the same-S PostgreSQL release-service capture adapter
  for the 8 policy scenarios against the verified `native-release` artifact
  and reviewed `f13.*` handlers in `policy.json` (all 8 are `null`), plus a
  producer workflow job.

### `f14` (release-artifact client captures on both engines)

- **Policy job / artifact:** `fresh-f14`; public v1
  `plasma-fresh-f14-<runId>-<attempt>` or private v2 name.
- **Required evidence:** 36 cases across SQLite/PostgreSQL and clients:
  browser (`message-roundtrip`, `restart-readback`, `task-lifecycle`,
  `uncertain-refresh`), HTTP (3), CLI (3), MCP HTTP (message-roundtrip,
  task-lifecycle, restart-readback, event-replay) and MCP stdio (same four).
  24 cases have registered replay handlers (`message_roundtrip.py`,
  `browser_message_roundtrip.py`, `browser_uncertain_refresh.py`,
  `task_lifecycle.py`, `mcp_message_roundtrip.py`,
  `stdio_message_roundtrip.py`, `cli_message_roundtrip.py`,
  `cli_task_lifecycle.py`). 12 cases have `handler: null`: the
  `task-lifecycle`, `restart-readback` and `event-replay` cases for both
  MCP HTTP and MCP stdio on both SQLite and PostgreSQL.
- **What verification already implements:** actual client capture adapters
  exist under `verification/Capture/Clients/` and `private_f14.py`
  orchestrates the 24 handler-registered cases in private v2 mode. Authored
  negative controls live in `verification/tests/f14-message/`. The private
  `verification/fresh/private_workflow.example.yml` (and the installed
  `ogdakke/plasma-verification` workflow) define `fresh-f14` and
  `fresh-replay` jobs. The private default-dispatch run `52566034653`
  skipped both because `capture_synthetic` was false; the installed private
  workflow file is older than the checked-in example in several setup paths.
- **Public outer status:** no `fresh-f14`/`fresh-replay` jobs exist in
  `outer.yml`. Raw capture traces and witnesses are synthetic only but are
  explicitly restricted by `verification/fresh/PRIVATE.md` to the approved
  private repository after preflight; uploading raw traces to a public
  Actions artifact is prohibited. The public v1 gate and private v2 gate are
  separate trust domains and cannot join each other's artifacts.
- **What is missing:** reviewed capture adapters and raw-to-witness handlers
  for the 12 MCP HTTP/stdio `task-lifecycle`, `restart-readback` and
  `event-replay` cases; an actual private `fresh-f14` run with
  `capture_synthetic` enabled on current main S (and private workflow synced
  to the reviewed example), or an explicit architecture decision if a
  non-public producer is intended; plus the private `fresh-replay` job
  producing verdicts for its captures.

### `replay`

- **Policy job / artifact:** `fresh-replay`; public v1
  `plasma-fresh-replay-<runId>-<attempt>` or private v2 name. The manifest
  must provide one replay case per required capture (52 total) with
  `captureManifestSha256`, trace/artifact/handler/model/oracle/witness/
  assumptions digests, bounds, verdict and accepted rerun.
- **What verification already implements:** `gate.py` reruns only reviewed
  policy handlers from the clean candidate checkout with a reduced
  environment and compares their exact JSON result. All 24 registered F14
  handlers are implemented, and `private_f14.py replay` can replay only
  those 24 F14 cases in private v2 mode. Historical
  `verification/tests/f12/replay.py` and `verification/tests/f13-replay.py`
  replay stored evidence with old pinned artifacts and are not policy
  handlers; there are no `verification/Replay` handlers for F12/F13 or the
  12 unsupported F14 cases. The private workflow has a `fresh-replay` job
  but no F12/F13 captures to replay.
- **What is missing:** reviewed raw-to-witness handlers for all 16 F12/F13
  cases and the 12 unsupported F14 cases, and a same-run replay producer
  consuming authenticated capture artifacts and emitting all 52 replay
  cases. Until handlers exist, no genuine replay artifact can satisfy the
  gate for those cases.

## Product QA gap (also currently blocking)

`fresh-product` is green, but `product_producer.py` deliberately limits its
manifest to a reduced `qa_policy()` subset: four single-mode provider cases
(`provider-sqlite-local`, `provider-sqlite-s3`, `provider-postgres-local`,
`provider-postgres-s3`) plus `docker-clean-install` on main. The policy
`requiredQa` list has 21 keys, so `gate.py` blocks with `mandatory product QA
missing`. The 16 missing QA cases are `Q1`–`Q6`,
`provider-postgres-s3-shared-two-servers`, `native-clean-install`,
`upgrade`, `backup-restore`, `cross-tenant-denial`, `live-google`,
`mcp-http-real-client`, `mcp-stdio-real-client`, `browser-cli-agent-restart`
and `invalid-provider-no-fallback`. They need actual same-release-artifact
scenarios (and for `live-google`, separately authorized test credentials);
they must not be replaced by provider single-mode results or synthetic mocks.

### First real producer started: `invalid-provider-no-fallback`

In its own candidate (`swarm/candidate-qa-invalid-provider`),
`fresh-product` now runs `invalid-provider-no-fallback` against the exact
verified `native-release` binary and maintained libpq: six disposable
`check-config`/`migrate` cases with missing PostgreSQL URL, invalid PostgreSQL
scheme plus SQLite fallback path, invalid storage driver plus local blob
fallback path, S3 missing credentials, and the corresponding migration-only
cases. Every case must exit 78, create no fallback SQLite/local/data state,
leak no fixture secret, and produce a hash-pinned sanitized log in the
`fresh-product` manifest. This is one real QA case (bringing the emitted
subset to 6 of 21 on main); the gate remains red until the remaining 15 real
QA cases and the four missing producer slots exist.

## Where a real producer could be wired

- No fake `fresh-f12`/`fresh-f13`/`fresh-f14`/`fresh-replay` jobs are added
  to `outer.yml`: there is no current same-S implementation that can emit
  the required evidence, and public raw traces are prohibited.
- The private workflow already has the F14/replay job definitions, but it
  remains dispatch-only, skipped by default and incomplete (12 F14 cases +
  all 16 F12/F13 cases have no handler). It does not satisfy the public
  `outer.yml` gate and cannot substitute private artifacts into public v1
  trust.
- The public formal gate is still evaluated hourly on `main` and remains
  visibly red. Triage reads the same-run verdict and classifies an unchanged
  known-missing set as non-regression, updating the existing tracking issue
  in place; any other failed job, changed missing-slot set or unexpected
  blocker opens a separate regression signal.
