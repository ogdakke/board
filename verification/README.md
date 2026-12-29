# Plasma executable specifications (Lean 4)

Independent verification package. This must remain outside the Plasma/Blood
production build. Contract plan: [verification.md](../verification.md).
See [ledger.md](ledger.md) for proof status and implementation coverage.
Baseline exact commit and contract hashes in [contracts.json](contracts.json).
Compiler pin and provenance in [toolchain.json](toolchain.json).

## Run

On Linux x86_64, use a dedicated directory and the official release archive:

```sh
verification/bootstrap-lean.sh /absolute/private/lean-toolchain
export PATH=/absolute/private/lean-toolchain/lean-4.19.0-linux/bin:$PATH
verification/check.sh
```

Alternatively use the pinned toolchain through elan. The quick gate checks actual version, builds the dependency-free Lake package and the executable lease replayer/explorer, compiles reachable examples with warnings treated as errors, validates stored F12 trace envelopes and replays its actual single-claim witness and native mutant, and audits each **named** proof using Lean's kernel axiom report. The lexical source guard is defense in depth, not a proof
of absence of arbitrary unchecked metaprogramming. Reviewed inventory must
include all claimed theorem statements. Only the explicitly listed foundational axioms `propext` and `Quot.sound` are approved per named declaration, not indiscriminately for future proofs; no `sorryAx`, custom axioms, or native proof shortcuts are approved. Run independently from product CI. The current [combined report](evidence/f0/combined-manifest.json) identifies what was actually checked.

## Shared types

`Spec.Core` defines symbolic IDs (not actual numeric product IDs), caller
(principal, actor, authorization epoch), claim (actor, epoch, symbolic token,
deadline), state/event alphabet, scoped membership, receipt key/result and
logical monotonic clock. Token symbol and private policy are not observations
of normal user-facing reads; `Claim.publicView` only contains actor/deadline.
Task generation is separate. IDs are symbolic equality witnesses; concrete
opaque string IDs must be mapped run-locally at capture, never parsed as numbers
or used to infer ordering. Counter overflow remains an implementation check.

Owner modules import `Spec.Core`. Domain models own their own state, relation,
deterministic step, preservation and reachability theorems. `Spec.Leases`
will name the reset baseline vs amended non-shortening rule explicitly. F5 owns
a separate committed/pending model and does not assume the concrete transaction
boundary is correct. F10 replays the same executable step, F11 checks the
witness, F12–F14 capture implementation evidence, F15 explores finite schedules,
F16 independently challenges them. No fictional fallback for an absent adapter.

## Trace interchange v1

`Spec.Trace` defines the typed envelope, header and records, serializable via
Lean JSON. One JSON object per line; metadata repeated per record to detect a
mixed run. Fields: header version/runId/layer/backend/productSha/binarySha256/
verificationSha/contractSha256/toolchain, sequence, kind, opId, caller,
operation, args, observation, knowledge, decisionTime, happensAfter.
JSON strings and numbers derive Lean's encoder. Command-specific observation
payloads in `args` and `observation` are owned by the corresponding model;
F10 must validate them and return explicit unsupported/inconclusive for absent
operations, not accept arbitrary JSON as proof. `TraceHeader.valid` and
`TraceRecord.valid` check a basic envelope only. F11 must prove witness
coverage, real-time precedence, completeness of matched invocations/responses,
and actual replay. Capture does not log secrets: stable run-local opaque
handles represent tokens, callers and object IDs, and privileged readback is
separated from user-visible frames. For actual repository/service/client
captures, product commit and binary SHA are mandatory; synthetic examples must
have backend none and no product/binary claim.

Decision intervals use authoritative lower/upper sample bounds. Only intervals
entirely before or entirely at/after the deadline decide the exact boundary.
A straddling interval is inconclusive, never rounded into a proof.
`unknownCommit` indicates missing knowledge, not rollback or success. F5/F11
must permit legal committed-once or absent outcomes subject to all observations.

## Executable starter checks

From the verification root after build:

```sh
.lake/build/bin/lease-replay < tests/f10/witnesses.jsonl
python3 tests/f12/replay.py .lake/build/bin/lease-replay evidence/f12
.lake/build/bin/lease-explore
```

The first executable accepts strictly canonical one-line JSON witnesses,
including the exact rule/contract hash, valid initial, full step observations
and final state. A kernel theorem establishes legality for accepted
sequential witnesses. This is not a causal-history parser: matching every
actual operation, observed outcomes, real-time precedence, and unknown commit
choices is the F11/F5 integration gate. The F12 replay is explicitly only a
stored lower-level native adapter single-claim derived witness and isolated
actual comparator mutation, not full authorization/domain/C8/live service.
The explorer covers a fixed finite synthetic domain ([bounds](tests/f15/README.md)).
F16 independently challenges this oracle; unknown/unsupported/missing
evidence remains inconclusive, never silently accepted.

## Independent challenge and causal history

The quick gate now also checks the F11 actual overlapping D1 CAS normalized
witness (six-invocation bound, exact decision sample, privileged readback),
and the F16 held-out independent synthetic corpus and kernel controls.
Neither a positive normalized witness nor a bounded exhaustive failure
establishes complete raw capture or unbounded product correctness. See
[History/README.md](History/README.md) and [Challenge/README.md](Challenge/README.md)
for exact assumptions, counts and new contract mismatch controls.
[Queued work orders](work-orders.md) cover independent starts for the
remaining model/capture domains. The approved stronger sealed-expiry
contract has a separate proposed pin in contracts.json; legacy witnesses and
old oracle remain intact. Version 2 uses a separate executable:
```sh
python3 tests/f10/sealed.py .lake/build/bin/sealed-lease-replay evidence/f16/expiry-amendment-corpus.jsonl
```
Only the known-commit sequential witness envelope version is changed in
the held-out corpus. Exact C2 hash and non-shortening rule are required;
unknown commit and malformed rich payloads require the separate F1 outcome
model and future v2 causal-history capture. Native B4 producer tests passed on
the exact local product in [evidence/b4-sealed](evidence/b4-sealed/README.md);
F12 independent [B4 native capture](Capture/B4SQLite/README.md) provides
52 records, two exact known-v2 witnesses and a separate five-step generalized
expiry disposition witness, all accepted with limited projection. The full actual
service, client transports and PostgreSQL are separate. See also
[generalized disposition replay](tests/disposition/README.md) and
[dependency model](evidence/f2/README.md). No blanket verification claim.

## Witness parser boundary

All three replay executables now use the same duplicate-key-rejecting JSON
decoder. This correction was motivated by independent F16 challenges against
the prior Lean parser, which silently replaced duplicate fields. See
[disposition parser notes](tests/disposition/README.md) for precise accepted
grammar and regression bounds. Model contracts and valid v1/v2 witness data
are unchanged; previous binary hashes identify historical evidence only. [Independent follow-up](evidence/f16-disposition-independent/README.md) preserved all seven initial failures and passed 79/79 after correction.

## Added domains

[F3 delegated identity](tests/f3/README.md) and [F6 bounded delivery](tests/f6/README.md)
are separate checked models, not implementation proofs. [F13 actual native PostgreSQL B4/D2 capture](Capture/Postgres/README.md) adds two exact known-v2 and one generalized disposition replay; the concurrent race/response-loss raw history remains unreplayed.
