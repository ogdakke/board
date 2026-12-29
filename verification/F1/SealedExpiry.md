# F1 sealed-expiry amendment (v2, model evidence)

The historical lease oracle and the historical clock-regression challenge
remain unchanged. This **separate** model checks a reviewed contract
amendment; it is not evidence that a concrete adapter or release binary
implements the amendment.

## Revision and immutable inputs

Verification parent `cc22b62befdb22e8eeffea264a48afc8324521ef`.
Reviewed proposed B4 contract change
`9d70158f598f57651dca40b4d05f8f1651615639`. F0/F16 review accepted the
semantics; record the actual merged product SHA separately when available.
The exact reviewed source contract hashes are:

| Contract | SHA256 |
|---|---|
| C2 | fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232 |
| C3 | d6f8933986d73882b138b9b4d6aecfeaa465a70b00f04403da25d50ada4e004e |
| C4 | 4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb |
| C8 | e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26 |

Module source SHA256:
`fe9df811748d8f3d2dcdc0cefeed4fcfc53a28864c77dbdb58318e26167cce4b`.
Model name `sealed-expiry-v2`. New contract retains C2 non-shortening
renewal; v2 witness checker must use `RenewRule.nonShortening`. General
theorems allow either renewal rule because the expiry transition is
independent of renewal arithmetic; that fact does not authorize replaying
new-contract evidence with the historical reset rule.

## Correction

The historical model correctly fenced a generation after the **committed**
clock reached its deadline, but a rejected expired operation previously
rolled back; if the logical floor stayed below the deadline, a backwards
sample could make the same old proof usable. The kernel-checked reachable
`Examples.legacy_denial_then_backward_revival` preserves this counterexample
to the historical abstract model.

The amended behavior, with exact current authorization, actor/epoch/token,
syntactically valid request and authoritative decision time at or past the
deadline: **commit** the ready state, cleared claim, preserved epoch, clock
floor, exactly one logical `taskExpired` event before a definitive
`claimLost` response. Do not execute requested work. A wrong/stale proof,
revoked/foreign authorization, and invalid syntax/action cannot seal
another claim. Reclaim-first and seal-first serializations fence the old
generation and produce no duplicate expiry for it.

## Versioned API and independent specification

`Plasma.Leases.SealedExpiry.knownStep` takes the same arguments and returns
the same `Leases.Result` JSON shape as the old oracle:
```lean
knownStep : RenewRule → LogicalTime → State → Operation → Leases.Result
KnownRelation : RenewRule → LogicalTime → State → Operation → Leases.Result → Prop
```
Only use for syntactically valid definite-outcome traces. Legacy
`Leases.step` and `Leases.Relation` are NOT modified.

The generalized model separates the actual expiry transaction's disposition
from what the caller can observe:
```lean
step : RenewRule → LogicalTime → State → Request → ExpiryDisposition → Outcome
Relation : RenewRule → LogicalTime → State → Request → ExpiryDisposition → Outcome → Prop
```

- `Request` has `operation` (legacy symbolic Operation) and
  `syntaxValid : Bool`. Invalid rich payloads are rejected before this
  authority transition; concrete validation of reasons/kinds/results etc.
  is outside F1. `actionValid` checks modeled lease duration.
- `ExpiryDisposition`: `committed`, `rolledBack`, `unknownCommitted`,
  `unknownRolledBack`. These are abstract *actual* outcomes/failure choices
  for the eligible expiry transaction, never client-supplied privileges.
  Non-eligible ordinary operations use the existing definite legacy model;
  general transaction failure and lost-response handling of ordinary
  operations belong to F5, not a second inconsistent model here.
- `Outcome` separates actual privileged `after` state and logical
  `events` from caller `observation`: `definite` (legacy observation),
  `invalidRequest`, `unavailable`, `commitUnknown`.
  `unknownCommitted` and `unknownRolledBack` have **equal public
  observations**, but different actual hidden state/event outcomes.
  A rollback cannot return the new definitive expiry denial. It is
  incorrect to guess either hidden result solely from an unknown response.

The independent inductive `Eligible` relation names guards and exact
current proof. The executable `eligible` predicate (finite persisted slot
inspection) is proved sound and complete. `KnownRelation` and `Relation`
enumerate legal outcomes with explicit record updates or their unchanged
legacy relation. They do not invoke the decision procedure. The known and
general executable steps each have soundness and completeness against
these relations. `committed_step_matches_known` connects the general model
to the restricted replay codec.

For a new-contract v2 witness, pin new C2 hash, set version 2 and explicit
nonShortening rule. The known-step result shape is compatible with the
older symbolic JSON decoder, but do not change the pinned v1 oracle or
rewrite the original held-out witness corpus as if it were historical
evidence. F0 owns separate v2 replay integration.

## Checked safety claims

46 named general theorem declarations and 19 kernel-decided reachable
controls (65 audited declarations). Important properties:

- Eligibility entails the exact current actor/epoch/token and work
  authorization, expiry and valid action. Eligible expired proof is not
  effective live work authority.
- Exact known-commit denial commits floor ≥ old deadline, ready/empty claim,
  same epoch and one expiry event. A denied observation with that expiry
  event **iff** eligible. Ordinary failed requests remain side-effect-free.
- Malformed/invalid-duration, unauthorized/stale/wrong binding never seal;
  rollback yields unavailable, unknown outcomes both return commitUnknown,
  not a fabricated definitive expiry.
- Validity and monotone committed generation/clock per step and induction
  over arbitrary finite traces; exclusive effective actor+epoch+proof
  remains inherited, current auth remains explicit.
- A cleared generation is fenced regardless of future sample order.
  `known_expiry_no_revival` proves that *any* finite legal continuation
  (even backward samples or same actor/token reuse) cannot restore
  authority of the known-expired generation. Fenced generation cannot
  append another expiry via its stale due-sweep or work proof.
- Reclaim-first emits old expiry + new claim (epoch increments); old proof
  is fenced. Seal-first produces expiry before denial; later reclaim emits
  only the fresh claim, even with backward wall sample.

Reachable examples exercise historical wrong behavior, amended exact
equality, backward denial, duplicate due-sweep rejection, both reclaim
orders, predeadline legitimate work, actor/token/epoch/principal/revocation
denials, malformed payload and invalid duration, exact deadline renew,
known rollback, both hidden unknown outcomes and later backward work only
after actual rollback. These are authored model controls, not F16's
independent held-out corpus.

## Reproduce

Lean 4.19.0 official release kernel commit `6caaee842e94`, no added
dependencies, from verification root:
```sh
python3 check-source.py
lake build Spec.Leases.SealedExpiryExamples
lake env lean -DwarningAsError=true F1/SealedExpiryAudit.lean
```
Exact audit output in `sealed-expiry-axioms.txt`; allowlisted declaration
set in `sealed-expiry-proof-inventory.tsv`. Only foundational Lean
`propext`, `Quot.sound` occur. No admitted or unchecked proofs.

## Limits

This is a one-task abstract committed-state model, not verification of the
database, transaction implementation, HTTP adapter, policy, CSPRNG, hash,
clock sample, root version/recipient inbox/projection/event append or native
fault behavior. The root version and inbox projection required by C8 are
not explicit lease-model state fields; prove/test those in F5 and concrete
producer capture. Raw tokens/credentials must never be serialized into
trace artifacts; token IDs here are symbolic equivalence classes only.
Provider transaction rollback/unknown classification is an explicit choice,
not inferred from an exception. Native backward-clock injection must remain
test-only. Unknown actual commit is unresolved until later readback/trace
evidence, not a definitive expiry fact. F16 held-out challenge and B4
native backward/unknown/rollback/reclaim tests must be reported separately;
actual production path remains an open release gate until verified.
