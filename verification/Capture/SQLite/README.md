# F12 — native SQLite repository histories

**Evidence layer: nativeRepository, SQLite. Not nativeService, H1, B4, E1,
or C3 proof.** The product producer is exact commit
`5f94f840567eaa707cb8a77bafe9c2dd691086bb` (CI-verified implementation
stage `5a7e927333768f7f90f09f9208645cc39d779912`, [CI 52518013589](https://github.com/ogdakke/plasma/actions/runs/52518013589)).
F0 interchange is `d30973cacf739a988a46752901c72ffba738fb76`. The selected
contracts are hashed in every JSONL record. No product files modified.

`probe.blood` is a test-only caller derived from the exact Q2 native
caller. The build copies the producer's actual D1 and D3 source (not its
Python/SQL simulations), invokes production `apply_sqlite`, then calls the
actual repository functions. Each invocation is a separate native process.
Bindings/digests are fixture-only, not real browser/MCP credentials. For
privileged durable readback Python uses independent readonly SQLite snapshots
(including actual FTS lookup, not just projected row count); it never modifies
the DB. Q2 test clock is injected through `std.sys.Clock.Test` only; no
production clock changes. Actual decision-time sample is confirmed by
committed `stream_heads.last_wall_ms` in the relevant quiescent snapshots;
fixed samples and prior committed floor give exact interval `[t,t]` at CAS.
Independent process overlap is recorded as invocation/response with barriers,
not incorrectly imposed total order.

## Reproduction

From a disposable checkout containing F12 and a distinct immutable checkout of
the producer commit, with pinned Blood 0.0.26 and native Clang:

```sh
export BLOOD_TOOLCHAIN=local BLOOD_JOBS=1
# set TMPDIR/XDG_CACHE_HOME to private disk directories; do not share databases
verification/Capture/SQLite/build.sh /abs/producer /abs/tmp/probe-actual actual
verification/Capture/SQLite/build.sh /abs/producer /abs/tmp/probe-mutant mutant
python3 verification/Capture/SQLite/capture.py --repo /abs/producer \
 --actual /abs/tmp/probe-actual --mutant /abs/tmp/probe-mutant \
 --scratch /abs/private-scratch --out /abs/results \
 --oracle /abs/verification/.lake/build/bin/lease-replay
# From the pinned verification package with Spec.Trace available:
lake env lean --run /abs/f12/verification/tests/f12/validate.lean /abs/results/*.jsonl
```

The mutant build applies exactly one local copy change in
`finish_claim`: `claim_until_ms>$now` → `claim_until_ms>=$now`.
It is intentionally unsafe fixture-only code and never applied to producer
checkout or deployed. Same native compiler/lockfile, different binary hash.
Raw output is captured as structured non-secret observations, not stdout
dumps. `validate.lean` checks F0 v1 envelope validity, sequence, same header,
invocation/response matching. It is not a legal-history checker.

## Actual tests and recorded results

Five actual histories and one intentionally invalid compiled variant, 97
records, all v1 envelope checks passed.

| History | Observed adapter evidence |
|---|---|
| expiry-loss | A wins epoch 1; B denied at t=129s (relative to conceptual example); old finish denied at **exact** deadline; B reclaim commits epoch 2 then real SIGKILL before caller response; unknownCommit until privileged readback confirms one committed epoch; A stale finish denied; B completes; migrate check/reopen preserves state. |
| same-actor-reclaim | At expiry, overlapping processes A reclaim with new digest and A stale finish with epoch 1; reclaim wins epoch 2, stale finish denied; repeated old proof fails; new proof completes. |
| claim-race | Two distinct processes invoke claim before either response; exactly one winner, one event and epoch 1. |
| crash-rollback | Actual domain update, projection via D1 FTS, idempotency row and event staged in writer; readonly snapshot sees none; second native writer blocked; SIGKILL first writer before commit; second commits domain/FTS/receipt/log atomically, sequence remains contiguous, migrate-check/reopen preserves. |
| commit-order | Actual first native writer held pending, second independent writer waits; first released and completes, second commits; reader transaction retains the previous snapshot, fresh read sees both ordered log entries and receipts, latest document/index. |
| mutant-expiry-bad | Same actual native build with only inclusive-finish comparator mutation; caller actually gets WON at expiry and persisted task becomes completed. This violates C2 and F1. |

Separate `actual-single-claim.witness.json` is an abstraction of the actual
first accepted claim and its independently read durable claim/event. The
positive witness uses fixed authorized fixture callers, opaque equality
classes for proof digests, one task/workspace, and maps the one actual
`task.claimed` row to F1's logical event. C3's authorization is an assumption
here, not a measured native proof; token symbols represent test digests
passed to adapter, not observed raw claim proofs from service. The model
accepts the real positive witness. The *actual observed* accepted-expired
mutant completion plus its durable state and event is mapped to
`mutant-expiry.witness.json`; F10 rejects semantically (not parse error,
unsupported operation, or timeout). Oracle exact binary/source hashes and
verdicts in `manifest.json` and `oracle-results.json`.

**Known abstraction gaps explicitly retained:** A failed D1 CAS returns
`false`; this test caller returns normally from the transaction. The
repository commits only the advanced `last_wall_ms` clock floor, no task
or event effect. F1 denied step currently preserves its previous state
including lastWall; mapping the entire native history into F1 without a
reviewed clock-abstraction decision would give a mismatch. Also Q2-style
expired claim directly appends only `task.claimed`; it does not mint the
separate B4 `task.expired` logical transition. The caller deliberately
uses Q2 fixture event payloads, not E1/C8 producer schema, and does not
assert B4's exact event schema, authorization, lease recovery semantics or
nonshortening amendment (producer here is pre-amendment C2 reset).
The adapter-only claim/finish command cannot establish HTTP status or
authorized event observation. Claim-loss denial is raw LOST, not inferred
HTTP error code. Raw evidence is preserved for F0/F11 review.

F5 capture contains all four independently observed durable components
(domain, document+actual FTS query, receipts, committed event list/head),
but no complete F5 executable-witness claim until shared oracle's event
mapping is reviewed. No real-clock exact-boundary service experiment,
live Google, MCP, PostgreSQL, S3, or product UI acceptance. Full
linearizability search and F11 witness checker are distinct future gates.
