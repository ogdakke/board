# Native comparator challenge handoff

## Native comparator mutant — prepared only, NOT RUN

`native_mutant.py` / `build-native-mutant.sh` prepare a separate native B4
fixture baseline and mutant. The same test-only scope/CAS sample
injector is applied to both. The sole intentional production-code
difference is the exact `finish_claim` predicate
`claim_until_ms>$now` → `claim_until_ms>=$now` in SQLite tasks.blood.
The raw compiler recipe, source patch, two artifact hashes, independent
actual baseline & mutant execution results, and immutable candidate
must be independently recorded by actual producer jobs. These are
**instrumented test artifacts**, not the release binary or fresh
release service capture. No production clock or data modified.

Each run first requires actual successful live completion with DB
sample deadline-1 (auth and actual state/event plumbing exercised).
Then a newly claimed task has its initial scope sample strictly before
the deadline and its immediately before-CAS sample exactly at deadline.
Require the persisted DB clock equal that CAS sample; inspect the
actual response and independently open SQLite read-only to check
proof cleared, epoch unchanged, state and exact event delta.
The nonmutated fixture must deny with CLAIM_LOST, ready state and
exactly one task.expired event. The mutant must falsely accept, with
completed state and exactly one task.completed event. A crash,
authorization failure, missing observation, unrelated failure or
denial in the mutant is not a killed mutant.

Source-transform shape checks and shell syntax passed. Current reset
environment lacks pinned Blood and maintained libpq/auth fixture setup,
so neither baseline nor mutant was built or executed. Do not register
the native challenge handler or report a kill until both actual
runs pass and exact source patch, artifact kind and runtime are verified.
No fake observation/result is emitted. A joined rerun needs pinned
Python fixture dependencies and libpq loader, currently stripped from
the reduced handler environment; F0 must review a safe exact runtime
binding and baseline replay in gate before registration. One planned
option: build/challenge paths explicitly bind the source comparator
patch and both test artifact digests through trusted needs outputs,
then run both in a clean join job with an installed verified compatible
libpq and pinned Python environment. No arbitrary path/env from input.
Existing historical direct adapter comparator mutant is not current
candidate evidence.

## Current candidate follow-up

The portable builder now takes `PRODUCT_CHECKOUT EXACT_SHA EXTERNAL_OUTPUT`.
A distinct, pristine checkout of the product is supported for an independent
capture; the generated challenge input binds its exact Git SHA plus fixture,
contract, compiler lock, build recipe and other source SHA-256 values. On an
integrated CI candidate, use the same path for recipe and checkout. The
instrumented baseline is **not the optimized release artifact**; the latter
must separately pass its normal native root QA and actual service capture.
No exact-boundary claim about its uninstrumented clock.

A CI producer can reuse the existing pinned Blood action, maintained libpq
setup, and pinned Google helper requirements from the existing root workflow.
After setting these explicit variables, use the following disposable command
(no deployment):

```sh
export D2_LIBPQ_INCLUDE="$(pg_config --includedir)"
export D2_LIBPQ_SO="$PWD/vendor/libpq/lib/libpq.so.5"
python3 -m venv "$RUNNER_TEMP/native-mutant-auth"
"$RUNNER_TEMP/native-mutant-auth/bin/pip" install -r src/auth/google/requirements.txt
export A2_PYTHON="$RUNNER_TEMP/native-mutant-auth/bin/python"
export BLOOD_TOOLCHAIN=local BLOOD_JOBS=1
sh verification/Challenge/Fresh/build-native-mutant.sh "$PWD" "$GITHUB_SHA" "$RUNNER_TEMP/native-mutant"
```

This recipe emits no raw tokens or DB contents. Keep only the actual fixture
build artifacts, patch, source-bound control, two result summaries and
hashes, if independently reviewed and all checks pass. Use the same immutable
candidate as release root jobs. The exact current source shape and shell
syntax were checked in an isolated checkout; compiler and libpq setup
succeeded, then cloud disconnection interrupted package fetch. Therefore
the actual baseline and mutant compile/execution remain NOT_RUN. The
challenge is not registered. A fresh CI run must establish actual outcomes,
not treat this preparation as evidence.

## Independent actual fixture result

The exact source-only diagnostic candidate
`ebc3ecf11578356161afd1cfb58661bc32f265b1` passed
[CI run 52546288693](https://github.com/ogdakke/plasma/actions/runs/52546288693).
The actual pinned Blood 0.0.26 and maintained libpq 19 compiled B4 fixtures
both exercised successful live completion. The baseline then denied the
scope-before/CAS-equal completion, durably sealed ready state and exactly
one task.expired event. The comparator mutant falsely completed at that
exact boundary and durably recorded exactly one task.completed event.
This intended semantic counterexample is detected; it is not a crash,
schema error, unsupported operation or fabricated observation. This
historical diagnostic result is instrumented-fixture evidence only.

The independently successful source is now proposed against main
`aa07c5133b4ec15bed35bf55bea9e6a85f77d445`; its only changes since the
producer baseline 20f0516 are verification PostgreSQL HTTP capture/replay,
not affected native product or fixture source. The diagnostic workflow is
now the ordinary main/pull-request CI lane, with no temporary branch
trigger. It will rerun the actual fixture pair on each candidate. The
existing fresh policy remains unregistered for the native mutant; a fresh
same-run build/replay and independently verified fixture baseline,
mutation-patch and runtime binding are still required. Do not equate this
fixture test with the uninstrumented release artifact or formal gate.

## Same-run partial binding diagnostic

The new policy binding fixes exact artifact IDs for the native-expiry
comparator, instrumented baseline and maintained fixture runtime, separately
from the actual optimized native release artifact. Build rows bind all four
distinct digests, the exact mutation ID, comparator patch hash and libpq
version. Native challenge replay receives only paths independently checked by
the gate against the authenticated build manifest. The handler recomputes
the one-line source patch from the exact clean candidate, copies the
verified runtime into a private directory, verifies its version and
requires both native fixture executables resolve exactly that libpq via
ldd, not any ambient fallback. It reruns both fixtures after artifact
verification. A missing baseline, altered patch, alias, failed build,
wrong runtime/loader, unexpected outcome or timeout is blocked.

`native-comparator-bound.yml` is a narrow **partial producer workflow**.
Its `fresh-build` builds an actual optimized native artifact and two
separate instrumented native fixture executables from the same exact S.
`fresh-challenge` independently authenticates the same-run build artifact
ID/archive+manifest digests from direct needs outputs plus actual GitHub
job/artifact metadata, generates fresh synthetic challenge input and
reruns both native fixtures using the registered gate handler. A separate
`fresh-native-challenge-join` authenticates both independent build and
challenge manifests again and reruns the handler with the validated bytes.
The diagnostic branch exception is restricted to this partial CLI, never
the main-only release gate. It emits a categorical verdict explicitly
labelled `fullReleaseGate: not-evaluated`. No raw traces or databases,
credentials, helper logs, or artifact-supplied commands are shared.

The full release gate still requires the other actual build products
(immutable browser archive, OCI image, matching Lean oracles), proof
audit, Q1–Q6/product QA and provider/installation/backup matrices,
F12/F13/F14 captures, current-S replay, all independent model challenge
cases, and final main-only joined coordinator verdict. This partial
workflow must not substitute for any of those obligations. For production
CI, converge its producer steps with the existing root optimized build
fanout rather than unnecessarily rebuild native release twice. Prior
historical diagnostic green does not close this same-run binding.

Source tests: the full synthetic gate now contains six additional
native artifact alias/kind/mutation-ID/runtime-version/patch controls.
They exercise structural fail-closed behavior; they do not prove actual
runtime provenance until the independent Actions diagnostic passes.

### Actual bound diagnostic result

All three actual jobs passed on exact source-only candidate
`4ae0b0422399f11c98fd7681678b36796074b263` in
[CI run 52548928863](https://github.com/ogdakke/plasma/actions/runs/52548928863):
the same-run native release + two instrumented fixtures were compiled;
the first challenge authenticated the independent build artifact and reran
both actual variants; a separate join authenticated both job artifacts and
reran them again. The final categorical verdict was
`rejected / expired-proof-at-equality`, with explicit
`scope=instrumented native fixture` and `fullReleaseGate=not-evaluated`.
Not a proof of the uninstrumented release's exact-clock behavior.

The native binding source is independently verified and proposed against
current main with the existing selected replay handlers preserved. The
temporary diagnostic workflow is not part of this source-only increment:
its tested producer steps will be folded into the shared optimized workflow
without duplicating the release build. Registration does not supply missing
fresh manifests; full gate remains blocked until all independent producer
roles run on the same release revision with complete evidence.

### Optimized workflow convergence and actual provider producer

The bound comparator producer now reuses the already optimized native
release and libpq from the same-run native-root-build artifact (verified
artifact ID/direct needs bundle digest, candidate, run/attempt, member
hashes and loader). No second root optimized compilation. It compiles
only the independent instrumented baseline and mutant, verifies the
fixture libpq bytes equal the root runtime, and retains the existing
native-comparator-fixture mandatory main status as an all-success
aggregate. The old one-job fixture workflow remains on pull requests;
main no longer runs both duplicate fixture-build workflows.

The independently scoped fresh-product producer executes exactly four
actual release-native provider cases in explicit single mode: SQLite
local/S3 and PostgreSQL local/S3. It authenticates the same build artifact
and exact runtime, validates actual disposable PostgreSQL 18.7 and
SeaweedFS 4.59, and runs the existing provider test script with isolated
scratch and synthetic signed Google fixture. The historical default
provider fixture modes are unchanged: the existing PG/S3 shared-mode
single-server smoke remains in the root suite. The new single-mode
cases do not imply the separate two-shared-server, backup/restore,
live Google, Q1–Q6 or other QA cases. Each actual successful marker is
verified and only the four safe categorical summaries are retained.
The independent product join authenticates both producer manifests and
rechecks the exact case IDs, release artifact reference, fixed command,
case count and summary bytes. It never outputs a full release verdict.

### Main-only genuine proof and Lean product convergence

The main workflow can now use the separately implemented F0 producer
instead of recompiling the historical verification suite in a duplicate
job. `fresh-proof` installs the exact pinned Lean toolchain, runs the
existing complete model/historical proof gate with pure named audit,
then packs the actual policy-required Lean oracles from that same
checked-out build. Upload only `manifest.json` and `audit.txt` as proof
artifact; the private regression log is not uploaded. The oracle fragment
is a distinct artifact of the same successful job. The previous
`lean-verification` check remains a mandatory aggregate, and non-main
pushes/pull requests still use its original commands.

On main, `fresh-build` authenticates the oracle fragment directly from
the trusted fresh-proof needs ID, archive digest and fragment digest;
it verifies the successful provider job, same run/S/attempt, exact
contract and compiler/Lean pins, all required oracle IDs, exact file
paths and each binary hash, rejecting duplicates or missing/extra
products. It copies only the verified actual binaries into the partial
build artifact. It still lacks browser-static and container-oci; this
is NOT a complete build manifest for release.

The main challenge producer and its separate join require all four
actual independently authored challenges: three model witnesses against
the same-run current-lease-replay, plus the instrumented native
baseline/mutant/runtime binding. The join also authenticates the
independent proof artifact and checks the named kernel audit. No
caller-asserted or synthetic proof manifest, historical fixture retag,
or local diagnostic Lean fragment is accepted. The narrow temporary
staging workflow deliberately remains native/product-only; the F0
proof producer refuses non-main release manifests. These source-level
main-only proof integration/fragments have been boundary-tested, not
yet rerun in actual exact-S main CI. Ten synthetic fragment controls
cover exact product copy, wrong candidate/attempt, missing/extra/
duplicate products, changed paths, tampered bytes and provider metadata
rejection. Full release gate remains open.

### Explicit formal-release dispatch (strictly fail closed)

The separate `formal_release_gate` manual dispatch input on the main-only
coordinator workflow runs the real available producer jobs and a distinct
`formal-release-gate` job. Ordinary main pushes and pull requests do not
execute that deliberately fail-closed full verdict. The formal join
constructs trusted input solely from successful real direct needs outputs,
downloads each exact artifact ID and checks provider metadata. Missing,
failed or malformed producer outputs remain absent; no placeholder
manifest, fake case or historical replay can satisfy them. The real
`verification/fresh/gate.py` runs unchanged in its strict main-only
candidate context and writes an explicit blocked/pass verdict with
nonzero exit on blocked; it confirms origin/main still equals S. No
deployment or release publication. The current workflow has only actual
build/proof/product/challenge roles, and the formal gate must remain red
until the other required producers, products and cases are independently
implemented and their fresh artifacts pass. No raw evidence is uploaded.

Artifact download may clear executable modes; product-index verification
now restores owner-only execution mode solely after exact bytes and
native mutation/kind bindings have passed. Full gate remains strict.
Five independent synthetic trust-input tests and one additional mode
restoration check pass; actual formal main dispatch is not yet run.

### Rebased tested workflow and browser artifact producer

Exact source-only staging candidate
`a6ca0a4fdf74461146bf510342c553b29f8eb443` passed all seven selected
actual jobs in [CI run 52551677675](https://github.com/ogdakke/plasma/actions/runs/52551677675).
One optimized native root build was restored by fresh-build, instrumented
baseline/mutant were independently authenticated and rerun through
challenge and join, all four actual provider tests passed in single mode,
and a separate product join authenticated both producer manifests and
rechecked all four exact sanitized summaries. The provider verdict was
`requiredCases=4, fullReleaseGate=not-evaluated`. This was a historical
staging revision; current main reruns the newly corrected PostgreSQL
fixture readiness and added limiter TCP test. Current provider wrapper
preserves the previous root provider test default modes.

In addition to proof/Lean artifacts, main fresh-build now independently
authenticates the UI producer's actual browser-static archive via exact
direct needs ID/archive/fragment digest and GitHub same-run metadata.
The fragment verifier checks exact candidate/run/attempt/contracts/pins,
actual pinned browser runtime, deterministic archive SHA/static tree
and counts; the aggregator copies only the verified actual web.tar
product. Local diagnostic browser runtime is explicitly rejected as
release fragment. The existing actual root browser QA remains unchanged:
it is not claimed to exercise the newly aggregated release archive.
Release browser QA and same-run F14 captures must instead consume that
exact archive; converge the historical duplicate static compile only
after actual release browser producer/consumer verification.

This increment includes the tested public admission TCP check in the
existing mcp-sqlite root-binary lane (no extra native compile). Source
fragment/proof/formal dispatch controls pass locally; actual combined
proof/browser producer CI and formal dispatch require the current main
run. No OCI product or missing capture/replay role is invented; full
release remains blocked.
