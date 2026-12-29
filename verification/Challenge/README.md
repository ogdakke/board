# F16 independent challenge gate

Scope: held-out, hand-authored synthetic model evidence. No product files
changed, no provider or implementation execution claimed by this lane.
Inputs encode independently predicted observations, not outputs generated
by the oracle. F12's real lower-layer D1/SQLite experiment (including an
actual compiled expiry comparator mutant) is **separate** evidence; this
suite does not count it as a synthetic mutant or as native service coverage.

## Reproduction and denominators

Pinned Lean 4.19.0 (6caaee842e94). F0 integrated tree
b072741e98b3fb2c4cf02dc48c93a9969ce2780d, published commit
cc22b62befdb22e8eeffea264a48afc8324521ef. F1
2c88ebd15174c29c41a8f57eda2eb01111000bed, F5
a8a25a68ad39efdf5c443b906dd502bae76366c3; baseline plan be92f53.
F10 evaluated executable sha256 is recorded in lease-results.json;
F0 manifest pins the exact checked sources. Synthetic product SHA null.
F11 provenance recorded separately below/in evidence.

From this directory with the integrated F0/F11 build available:

```sh
python3 tests/f16/run.py .lake/build/bin/lease-replay evidence/f16
lake env lean Challenge/F16Commit.lean
lake env lean Challenge/F16ModelMutants.lean
lake env lean Challenge/F16Inventory.lean
python3 tests/f16/history.py /path/to/f11/verification .lake/build/bin/lease-replay evidence/f16 <F0-verification-sha>
python3 tests/f16/amendment.py .lake/build/bin/lease-replay evidence/f16
```

- F10 **32/32** exact hand-authored cases: 18 accepts (3 explicit scope
  controls), 13 rejects (12 single-defect output variants plus wrong final
  readback), 1 contract mismatch. The corpus preserves observations and
  expected vs observed verdicts.
- F5 **18/18** decidable concrete kernel-checked examples: 4 positive,
  12 negative observations, 2 scope controls. All are axiom-free.
- F16 isolated model variants **7/7** killed by concrete kernel-checked
  controls: inclusive expiry equality, generation ignored, token ignored,
  authority ignored, missing expiry, partial durable commit, falsely
  definitive lost response. These executable wrapper variants are not
  mutations of the real native implementation; do not aggregate with F12.
- F11 **17/17** frozen-revision normalized histories: 7 accepted and
  independently exact-F10 replayed, 4 invalid supplied witnesses, 4
  exhaustive rejections, 2 inconclusive. Reran on exact frozen F11 commit
  49b514fa73b22e097bf0f000b14c81aa6e15b798; all 17 pass again.
  Bound six entries, exact time only, no claim of unbounded verification or
  completeness of capture normalization.
- Supplementary audit **10/10** omitted helper theorem axiom reports from
  100 syntactically named declarations in Core, Trace, Leases, Commit,
  Leases/Examples, LeaseReplay vs F0's explicitly selected 90 inventory rows.
  All ten use only propext, Quot.sound or no axioms. No unapproved axioms.
  This declaration count is scoped to these six files, not all code.
- **9/9** new expiry-amendment fixtures receive old checker contract mismatch;
  new oracle has NOT_RUN. These are prospective controls, not passing
  verification of amended behavior.

## Assumptions and limitations independently reviewed

- The F1 relation is independent of the executable branching procedure, but
  shares effect constructors, time, and guard definitions. Soundness and
  completeness are not a proof of contract fidelity. The held-out witnesses
  and single-defect variants independently test concrete externally visible
  outcomes rather than substituting a second proof of the same definition.
- Exclusivity is actor + exact proof, not distinct principal identity.
  Two currently authorized principals with the same actor and known proof
  can execute under this abstraction. C3 must establish exact current grant,
  principal, channel/scope, and actor binding; abstract revocation removes the
  exact caller triple, not every credential/grant of that actor. This is a
  documented abstraction, not a production security exploit demonstrated
  by this synthetic witness.
- F10 initial validity checks only claimed/status/epoch consistency, not
  reachability from genesis, assignment consistency, concrete overflow,
  authentic token generation, or workspace membership. Empty valid but
  assignment-inconsistent history is accepted as a scope control. Require
  trusted canonical initial capture and C2/C3 legality; do not advertise
  genesis reachability. F10 accepts at most 4096 exact sequential steps.
- F5 legal proposals and receipt keys are externally assumed. Its envelope
  correctly enforces all-or-nothing domain/projection/receipt/event/head,
  but does not prove domain correctness, unique idempotency receipts, or
  physical isolation/recovery. Repeated identical legal-looking proposal is
  accepted; this must not be presented as idempotency verification.
  With no durable readback both unknown commit and rollback can pass, as
  required. An optional/omitted readback is not proof of persistence.
- F11 accepts normalized histories only; invocation/response ordering and
  authoritative DB intervals depend on truthful instrumentation. Missing
  final events mean the observer has not checked event completeness; the
  corresponding acceptance cannot certify real emitted events.
- F12 actual D1 captures demonstrate lower-layer implementation behavior,
  not B4/C8 full service behavior. In particular false-CAS committed
  clock-only changes and absent expiry event do not refine a legacy rejected
  operation assuming rollback. Do not silently normalize away this
  discrepancy; record physical disposition and actual clock-only commit.

## Independent expiry counterexample and amendment

Legacy exact witness `scope-denial-rollback-then-clock-regression`:
claim deadline 43000, definitive denial at 43000 leaves committed lastWall
1000, work at sample 42999 then accepts. Likewise F11
`legacy-revival-accepted` replays exactly. This is permitted by legacy
rollback semantics, but not a stronger monotonic *observed* expiry guarantee.
The theorem `committed_expiry_never_resurrects` explicitly assumes
deadline <= persisted lastWall, so neither the theorem nor this run implies
a denied sample advanced the committed floor.

Reported to F0/root/B4, preserved rather than tuned out. B4 separately
proposed 9d70158f598f57651dca40b4d05f8f1651615639, exact contract sha256:
C2 fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232;
C3 d6f8933986d73882b138b9b4d6aecfeaa465a70b00f04403da25d50ada4e004e;
C4 4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb;
C8 e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26.
Independent wording review: current authorized exact proof at equality must
seal expiry state and event in a known commit incl clock floor before
definitive denial; failed write rolls back; unknown commit unavailable;
wrong actor/token/epoch and unauthorized requests cannot seal another
claim. Validate syntax/payload and current authorization before sealing.
Race sweep/reclaim must emit exactly once. New witness corpus uses explicit
new C2 pin; never alter legacy model in place. Implementation and amended
oracle gate require exact producer SHA, native readback and event log,
rollback/unknown ack and backwards sample, and independent rerun.

## Frozen amendment rerun

F1 sealed-expiry producer 77484e36b27c2ef8cf6ec342ad736cad0046972c,
tree da7f78c04fc44c53ed5f2e4002648a4bbf0333f7, exact model source sha256
fe9df811748d8f3d2dcdc0cefeed4fcfc53a28864c77dbdb58318e26167cce4b.
The earlier NOT_RUN entry above is superseded for abstract model evidence:

- Independent exact comparator `F16AmendedReplay.lean`: **9/9** against
  frozen model (prospective version-1 fixture shape, mandatory nonShortening
  and exact amended pin). This comparator is a test harness, not a second
  certified production oracle.
- Frozen F0 v2 executable: **13/13** (same 9 controls converted only by
  version 1 -> 2, four metadata mismatch cases), plus **9/9** historical
  legacy mismatch reproduced. Binary SHA and individual outcomes in
  amended-v2-results.json; Spec/SealedLeaseReplay.lean SHA256
  4b53053033d8314a50c2d3f39545b5d84ccf878e4e16e3d38be2f11620a32c3e,
  SealedLeaseReplayMain.lean SHA256
  53c588ff0d7641a11ded5680fa89d2f5be87f00e026f559e14f3cbbc4ae7998d.
- Separate abstract disposition controls **13/13**, all only propext:
  known commit vs rollback/uncertain commit, distinct hidden durable
  outcomes with same public unknown, backwards sample denied after commit
  but can execute after rollback, malformed/invalid renew, wrong epoch,
  actor, token and revocation. Syntax and exact authorization are assumptions.
  No v2 bounded history search or native uncertainty refinement is claimed.
- B4 independently reported its compiled native isolated fixture **8/8**
  on ac639dc41926e93a6ca7295c808ec12e7a449365, using injected test-only
  initial & immediate pre-CAS wall sample, actual SQLite writer, policy,
  proof CAS, event operations, forced statement rollback and actual COMMIT
  error classified unknown. This was reviewed as separate producer evidence;
  F16 did not execute it or infer a lost-but-committed native case.

Reproduce on combined source with frozen F1 and F10 v2:
```sh
lake env lean --run Challenge/F16AmendedReplay.lean evidence/f16/expiry-amendment-corpus.jsonl
lake env lean Challenge/F16AmendedDisposition.lean
python3 tests/f16/amendment_frozen.py .lake/build/bin/sealed-lease-replay .lake/build/bin/lease-replay evidence/f16
```

F0 integrates these seven exact amended challenge files from published
`7ec1045f0f2fae66d4b6ff893bfdbc574c24f4be`. The final independent
disposition source already incorporates namespace isolation; original corpus
and all expected observations remain unchanged.
