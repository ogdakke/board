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
