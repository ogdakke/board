# Verification ledger (F0–F16)

**Scope:** independent verification in progress; release acceptance remains
open. Pinned normative input:
[be92f53b](https://github.com/ogdakke/plasma/commit/be92f53b30857519d9de415345e25e149340851f),
[contract hashes](contracts.json), [Lean pin/provenance](toolchain.json).
Implementation coordinator's ledger: [docs/integration.md](../docs/integration.md).
The Git revision containing this ledger is the integrated verification snapshot
(which must not be confused with the product SHA). Exact component commits,
source/binary hashes and local gate results are in
[evidence/f0/combined-manifest.json](evidence/f0/combined-manifest.json) and
[evidence/f0/combined-check.txt](evidence/f0/combined-check.txt).
No deployment evidence claimed.

| ID | Owner | State | Exact evidence / next gate |
|---|---|---|---|
| F0 | F0 | core + combined gate passed; integration active | [d30973c](https://github.com/ogdakke/plasma/commit/d30973cacf739a988a46752901c72ffba738fb76); shared core/trace, 4 named kernel reports; combined `verification/check.sh` 90 exact reports accepted, full stored-evidence replay. |
| F1 | F1 | integrated model proofs verified | [2c88ebd](https://github.com/ogdakke/plasma/commit/2c88ebd15174c29c41a8f57eda2eb01111000bed), `Spec/Leases.lean`, independent legal acceptance/denial guards, executable soundness/coverage, 36 general proofs + 19 named reachable controls. [F1 assumptions](F1/README.md); reviewed exact C2 rule. Product behavior not proved. |
| F2 | unassigned | queued | Acyclic dependencies, readiness transition, opposing edits. Required producer B4; property/model can start independently. |
| F3 | unassigned | queued | Current delegated authority and selected observational-equivalence proofs; A4/A5 actual implementation evidence remains separate. |
| F4 | unassigned | queued | Authorized keyed retry, conflicting key, revision/tombstone, competing replies. H1/B2 real native fixtures exist but no replay witness yet. |
| F5 | F5 | integrated model proofs verified | [a8a25a6](https://github.com/ogdakke/plasma/commit/a8a25a68ad39efdf5c443b906dd502bae76366c3), `Spec/Commit.lean`, 27 named proofs + accepted six/rejected sixteen independently authored model examples. [F5 assumptions](evidence/f5/README.md); actual commit/readback capture replay still open. |
| F6 | unassigned | queued | Delivery cursor/eligible filtering/revocation/disconnect/retention. |
| F7 | unassigned | queued | Conditional progress under fairness, counterexample when retention overtakes. |
| F8 | unassigned | queued | Discovery authorization bundle, packaged skill bytes; wire interop separate. |
| F9 | unassigned | queued | Blob staging/link/delete/cleanup; no previously issued read lifetime assumed. |
| F10 | F0, starter | actual sequential checker built | `Spec/LeaseReplay.lean`, `lease-replay`, four named theorem reports (legal initial, replay sound/complete, accepted witness legality), 10/10 independent expected inputs accepted/rejected as intended. Actual F12 claim witness accepted/mutant rejected against final merged F1. Complete cross-domain raw-history parser not yet implemented. |
| F11 | F11 | active | Bounded causal-order linearization search and checked witness; one sequential witness is not complete history refinement. |
| F12 | F12 | native repository capture complete; partial replay | [f4c95a7](https://github.com/ogdakke/plasma/commit/f4c95a791b65db4c1c712e8e6a41313920a56402), not full service; actual D1+D3 native five scenarios plus isolated compiled comparator mutant, 6 traces/97 records valid envelope, actual single-claim derived witness accepted and expired-completion mutant rejected. Exact original [capture manifest](evidence/f12/manifest.json), [replay limitations/reproduction](Capture/SQLite/README.md). Causal/F5/full-domain replay open. |
| F13 | unassigned | queued | Actual D2/D3 native PG capture, later two independent service processes; SQL fixture not substitute. |
| F14 | unassigned | queued | Equivalent actual HTTP/MCP/CLI/browser observations; authoritative refresh before retry. |
| F15 | F0, starter | initial model domain exhausted | `Spec/LeaseExplore.lean` actual deterministic executable, 13 timed actions × all lengths 1–4, 30,940 transitions/28,561 leaves, 10,252 accepted/20,688 denied, no checked local-property failure. [Bounds/report](tests/f15/README.md); broader schedules, minimization, implementation captures and independent owner still open. |
| F16 | F16 | active | Independent challenge/mutants; reject vacuous or circular proofs. F12 native mutant already detected but separate from F16 challenge. |

## Baseline reviewed assumptions

- Lean 4.19.0 kernel commit 6caaee842e94. Successful Lake build, no external deps.
  Combined audit has 90 exact named declaration reports (4 core, 55 F1, 27 F5,
  4 F10), only standard `propext` and `Quot.sound` as specifically reviewed
  per named declaration in [proof-inventory.tsv](proof-inventory.tsv). Some
  declarations depend on no axioms. No custom axioms, admitted proofs,
  unchecked shortcuts. Names are not a quality score; the proof statements,
  assumptions and independently challenged examples matter.
- General Nat symbolic model; concrete integer overflow, real clock sampling,
  database behavior, physical durability, Google and crypto are outside these
  theorem claims. Actual trace refinement additionally trusts capture and
  observation completeness, which F12/F13/F14 must exercise and disclose.
- Baseline C2 renewal resets; B4 explicitly approved and implementing
  non-shortening renewal using max(currentUntil, dbNow+lease), unchanged deadline
  no event, expiry clear/CAS/reclaim generation. Amendment exact current local
  source `22a014b4096ade79c1f16cbe55a39211f1c71495`, hashes in contracts.json;
  matching product integration must be checked before release. Both F1 rules
  remain separate. C8 original catalog lacked named expiry wire event;
  abstract `taskExpired` is not a wire assertion.
- F1 defines rejected domain operation as no committed state/event/clock
  mutation. Actual D1 lower-layer Q2 false-CAS transaction committed only
  clock advancement and reclaimed without explicit expiry event. These are
  **preserved observations**, not hidden by changing the model; D1 is lower
  layer, not a fully compliant B4/domain event service. Full C2/C8 replay
  requires actual B4/E1 service and a reviewed C4 abstraction for clock-only
  commits. F5 unknown-commit model allows actual commit or absent in
  observations when response loss leaves knowledge unknown; F11 searches
  legal histories separately.

## Producer handoff (coverage narrowly labeled)

| Producer commit | Actual evidence reported by implementation | Verification gate |
|---|---|---|
| main [6a1b0de](https://github.com/ogdakke/plasma/commit/6a1b0dec4475cc30f43c251c80b9c36b24b462f9) | D1/D3/Q2 native SQLite adapter, migration clean/reopen/corruption/race | predecessor evidence (not replayed on this SHA) |
| exact [5f94f84](https://github.com/ogdakke/plasma/commit/5f94f840567eaa707cb8a77bafe9c2dd691086bb) | native D1+D3 captured by F12; actual process races, crash/reopen, readback; test-only caller clock, no production auth | one actual accepted sequential claim witness and exact native comparator mutant rejection; all six trace envelopes validated, not full causal replay |
| stage [5a7e927](https://github.com/ogdakke/plasma/commit/5a7e927333768f7f90f09f9208645cc39d779912) | native signed local HTTP dev service root (50/50 smoke, restart), native A0 debug source hot-path (600/600) | F14 actual API history capture/check NOT RUN |
| [b191f495](https://github.com/ogdakke/plasma/commit/b191f4950f435f3495734d186e3a493b994a339f), [f1f6338](https://github.com/ogdakke/plasma/commit/f1f6338682ff97caf492ee89a3019290fc9c92b5) | native libpq TLS PG adapter and advisory-lock migration tests | F13 capture/witness NOT RUN; live PG runtime not wired |
| B4 active | actual lease domain workflow being implemented | full B4/C8 first experiment open |

## First acceptance gate

Partial, **not satisfied**: F1/F5 relational soundness and preservation,
reachable accepted/denied examples, F10 executable sequential replay,
F12 actual adapter first witness + deliberately broken native comparator
rejected, F15 starter finite exploration passed. F11 full causal witness
and F16 independent challenge in progress; actual B4/C8 service, PG, broader
model domains and release matrix remain open. Record exact product and
verification revisions of subsequent replay and never convert these bounded
results into a blanket statement that Plasma is formally verified.
