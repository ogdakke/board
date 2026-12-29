# F1: lease authority model and checked specification

**Model evidence only.** No claim is made about native Plasma, SQL engines,
the storage/restart process, real concurrent requests, cryptography, Google,
or wire-level HTTP/MCP behavior. F12/F13/F14 capture and F10/F11 replay are
separate. F5 models atomic commit and lost response; a call to `step` here
describes one legal sequential *committed* outcome (or denial), not a commit
implementation.

## Contract selection

Baseline product/spec commit:
`be92f53b30857519d9de415345e25e149340851f`. Baseline C2 renewal resets the
deadline to decision time plus requested lease. F0 Core commit:
`d30973cacf739a988a46752901c72ffba738fb76`.

The implementation coordinator approved the explicit B4 non-shortening
amendment (source-local commit
`22a014b4096ade79c1f16cbe55a39211f1c71495`; remote integration of these exact
contract bytes was pending at model startup). It changes C2 renewal to
`max(oldDeadline, decisionTime + lease)` and omits the event when unchanged.
C3 and C8 also gain narrow task operations/events, as recorded by F0 in
`contracts.json`. Both versions are explicit `RenewRule.reset` and
`RenewRule.nonShortening`; do not replay one version's traces against the
other. A reachable example *proves* that the old rule can shorten a live
lease. No product behavior is inferred from that example.

## Specification

`Spec/Leases.lean` defines:

- `State`: fixed workspace and task, status, single optional claim, epoch,
  assignment, current work/manage/delete authority snapshots, committed
  logical wall clock. `valid` says a claimed row has one positive matching
  epoch and all other statuses have no claim.
- `Good`: an inductive relation for legal accepted operations. It defines
  preconditions and explicitly named result builders (acquire, recover,
  renew, clear, revoke); the executable `decideGood` does not use this
  relation. Theorem `decideGood_sound` verifies every returned accepted
  outcome satisfies it; `decideGood_complete` verifies every legal accepted
  outcome is returned. Both guard order and pure state-update equations
  must be reviewed against C2/C3/C4.
- `DenialLegal`: separate relational guard clauses, including precedence
  when several guards fail. `denialReason_sound` and
  `denialReason_complete` prove equivalence of the executable classifier
  with these clauses; no equality to the classifier is part of the relation.
- `Relation`: accepted or observable denied outcome; rejection legal only
  if no accepted constructor applies, and returns identical state with no
  events. `step_sound` and `step_complete` establish executable refinement
  and coverage of the defined relation, not the full product contract.
- `effectiveAuthority`: exact actor, epoch, symbolic token, current caller
  authority and decision time strictly less than deadline. Claim possession
  alone is insufficient. Claim recovery by current actor+same caller token
  is separate from fresh acquisition; assignment is required for fresh claim
  but does not transfer an existing live claim.

Claim/renew durations are integer milliseconds 30,000 through 3,600,000.
Logical decision time is `max(committedLastWall, authoritativeSample)`.
A denial does not commit a new task/event/clock. Accepted recovery advances
only logical clock, no claim or event. For evidence where no-op transaction
clock persistence differs, refine the abstraction under reviewed C4 rules.
An exact expiry assertion requires a trusted sample or justified time
interval entirely on the claimed side; straddling a deadline is inconclusive.

`Operation.revoke` is a trusted external policy-snapshot update, **not** a
client privilege or exposed operation. Delete/cancel require distinct
explicit current authority snapshots. Claim recovery and work enforce
current work authority even after a grant was revoked. No authorization
snapshot can be constructed from an arbitrary client request in production.

## Checked claims

The module proves exclusive effective actor+epoch+token authority (not
uniqueness of principals authorized as that same actor), exact expiry
(including equality), monotone logical time and generation, no resurrection
after a committed clock passes expiry, generation freshness, immediate
expiration once, stale expiry messages fenced, current revocation, deleted
root fencing, no effect on rejection, nonshortening renewal following the
amendment, unchanged renewal no event, and enabled acquire/recover/work
outcomes. It proves initial validity and preservation per operation; trace
induction over arbitrary finite lists gives validity and monotonic counters.
The stale-epoch theorem holds after *every* finite legal history following
acquisition, even when actor and symbolic token are reused.

The 19 kernel-decided reachable examples in
`Spec/Leases/Examples.lean` exercise ready acquisition, blocked competitor
before expiry, live same-token recovery, equality-boundary work denials,
reclaim including same-actor/same-token reuse, stale generation and expiry,
post-reclaim completion, revocation, deletion, authorization, non-shortening
amendment and old-reset counterexample, changed/unchanged renewal,
duration bound, assignment and release. A separate F16 challenge corpus
can test non-equivalent executable mutants; F1 examples are not independently
held-out implementation tests.

Actual proof dependencies are recorded in `axioms.txt` and
`proof-inventory.tsv`. They consist only of Lean foundational `propext`
and `Quot.sound` (some declarations have no axioms). No newly declared
axioms, unchecked proof shortcuts or admitted proof steps.

## Exact oracle interface

Lean namespace `Plasma.Leases`:

```lean
step : RenewRule → LogicalTime → State → Operation → Result
Relation : RenewRule → LogicalTime → State → Operation → Result → Prop
```

All inputs/outcomes derive Lean JSON codecs. Example symbolic caller:
`{"principal":1,"actor":11,"authEpoch":1}`. Operation encodings:

- claim: `{"claim":{"caller":{"principal":1,"actor":11,"authEpoch":1},"token":501,"lease":30000}}`
- complete: `{"work":{"caller":{"principal":1,"actor":11,"authEpoch":1},"proof":{"epoch":1,"token":501},"action":"complete"}}`
- renew uses `"action":{"renew":{"lease":30000}}`;
- expire: `{"expire":{"expectedEpoch":1}}`.
- result: `{"after":...,"observation":{"accepted":{"value":{"acquired":{"claim":{"actor":11,"epoch":1,"token":501,"until":130000}}}}},"events":["taskClaimed"]}`.
- rejected: `"observation":{"denied":{"reason":"claimLost"}}`, no events, unchanged state.

All token IDs are run-local symbolic equality classes. Never populate the
JSON with real tokens, digest bytes, cookies or credentials. These are
privileged abstract outcomes, not public read/event wire shapes. Public claim
projection excludes token. Logical events include reclaim
`["taskExpired","taskClaimed"]`; actual C8 delivery is not asserted here.

## Reproduce

From verification root with pinned official Lean 4.19.0 (commit
`6caaee842e94`, Linux x86_64), no extra Lean dependencies:

```sh
python3 check-source.py
lake build Spec.Leases.Examples
lake env lean -DwarningAsError=true F1/Audit.lean
```

F0 integrates these declarations into the shared proof inventory/audit.
F1's local exact output is checked against its own inventory before handoff.

## Limits / open questions

The model accepts a *single* live/root task initialized ready and does not
create tasks, compute dependency graph readiness, assign during a claim,
unblock/reopen, handle arbitrary message edits or reason/result payload
validation. Those are F2/F4 and B4. It does model successful work-failure,
block, cancel and root deletion as claim-clearing transitions. It disallows
non-integer/overbound duration input at the modeled boundary; concrete finite
counter overflow and wall-clock skew must be tested separately. The state
has one task/workspace: no cross-tenant noninterference claim. Auth sets
abstract an independently verified current C3 policy; stale/forged grant or
caller objects on a concrete path require F3 and integration tests.
A denial classification fixes precedence in this lease model, not the
hidden-resource C3 error parity or all malformed HTTP-input combinations.
The clock, proof equality, CAS exclusivity, commit atomicity, SQL visibility,
crash durability and physical counter bounds are assumptions/other lanes,
not concrete proof results. Actual adapter histories may be unsupported,
ambiguous or reveal discrepancies and must be minimized and classified.
