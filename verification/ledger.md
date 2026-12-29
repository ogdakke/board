# Verification ledger (F0–F16)

**Scope:** independent startup, not release acceptance. Pinned normative input:
[be92f53b](https://github.com/ogdakke/plasma/commit/be92f53b30857519d9de415345e25e149340851f),
[contract hashes](contracts.json), [Lean pin/provenance](toolchain.json).
Implementation coordinator's ledger: [docs/integration.md](../docs/integration.md).
Exact verification commit is the Git revision containing this ledger; subsequent
integration must record both product and verification SHAs. No live deployment.

| ID | Owner | State | Exact evidence / next gate |
|---|---|---|---|
| F0 | F0 | Core verified; integration active | `Spec/Core.lean`, `Spec/Trace.lean`, `Spec/Audit.lean`, `tests/f0/examples.lean`; Lake + 4 kernel audit reports; `verification/check.sh`. This is only shared model infrastructure. |
| F1 | F1 | active, not merged | Lease relation, executable step, exact expiry/fencing/current authority; approved but not yet remote-integrated B4 amend. Need proof inventory and denial/success examples. |
| F2 | unassigned | queued | Acyclic dependencies, readiness transition, opposing edits. Required producer B4; property/model can start independently. |
| F3 | unassigned | queued | Current delegated authority and selected observational-equivalence proofs; A4/A5 actual implementation evidence remains separate. |
| F4 | unassigned | queued | Authorized keyed retry, conflicting key, revision/tombstone, competing replies. H1/B2 real native fixtures exist but no replay witness yet. |
| F5 | unassigned | queued | Separate committed/pending effects, atomic rollback/crash/reopen/domain/projection/receipt/event and log prefixes. |
| F6 | unassigned | queued | Delivery cursor/eligible filtering/revocation/disconnect/retention. |
| F7 | unassigned | queued | Conditional progress under fairness, counterexample when retention overtakes. |
| F8 | unassigned | queued | Discovery authorization bundle, packaged skill bytes; wire interop separate. |
| F9 | unassigned | queued | Blob staging/link/delete/cleanup; no previously issued read lifetime assumed. |
| F10 | unassigned | queued | Lean replay executable, command schemas, explicit unsupported operations, C8 disagreement log. |
| F11 | unassigned | queued | Bounded linearization search and kernel-checked witness checker. |
| F12 | unassigned | queued | Actual D1/D3/Q2 captures first; exact time-bound histories, minimize, replay, mutants. |
| F13 | unassigned | queued | Actual D2/D3 native PG capture, later two independent service processes; SQL fixture not substitute. |
| F14 | unassigned | queued | Equivalent actual HTTP/MCP/CLI/browser observations; authoritative refresh before retry. |
| F15 | unassigned | queued | Finite exhaustive schedule alphabet/denominators/timeouts/seed, shrink preserving causality. |
| F16 | unassigned | queued | Independent challenge/mutants; reject vacuous or circular proofs. |

## Baseline reviewed assumptions

- Lean 4.19.0 kernel commit 6caaee842e94. Successful Lake build, no external deps.
  Kernel axiom audit: `public_claim_token_independent` no axioms;
  `clock_monotone`, `clock_sample_floor`, `interval_boundary_disjoint` depend only on
  standard `propext`, approved for these proof statements. No custom axioms,
  admitted proofs, unchecked shortcuts. Inventory must be expanded for each
  independently reviewed proof. These are small core statements, **not** claims
  that concrete provider clocks or stored projection implement them.
- General Nat symbolic model; concrete integer overflow, real clock sampling,
  database behavior, physical durability, Google and crypto are outside these
  theorem claims. Actual trace refinement additionally trusts capture and
  observation completeness, which F12/F13/F14 must exercise and disclose.
- Baseline C2 renewal resets; B4 explicitly approved and implementing
  non-shortening renewal using max(currentUntil, dbNow+lease), unchanged deadline
  no event, expiry clear/CAS/reclaim generation. Amendment exact current local
  source `22a014b4096ade79c1f16cbe55a39211f1c71495`, hashes in contracts.json;
  pending remote integration. Keep rules named separately; review and require
  exact contract hashes from any claimed product build. C8 original catalog
  lacked a named expiry event; abstract `taskExpired` is not a wire assertion.

## Producer handoff (not verification coverage)

| Producer commit | Actual evidence reported by implementation | Verification gate |
|---|---|---|
| main [6a1b0de](https://github.com/ogdakke/plasma/commit/6a1b0dec4475cc30f43c251c80b9c36b24b462f9) | D1/D3/Q2 native SQLite adapter, migration clean/reopen/corruption/race | F12 actual capture and witness NOT RUN |
| stage [5a7e927](https://github.com/ogdakke/plasma/commit/5a7e927333768f7f90f09f9208645cc39d779912) | native signed local HTTP dev service root (50/50 smoke, restart), native A0 debug source hot-path (600/600) | F14 actual API history capture/check NOT RUN; root optimized CI pending |
| [b191f495](https://github.com/ogdakke/plasma/commit/b191f4950f435f3495734d186e3a493b994a339f), [f1f6338](https://github.com/ogdakke/plasma/commit/f1f6338682ff97caf492ee89a3019290fc9c92b5) | native libpq TLS PG adapter and advisory-lock migration tests | F13 capture/witness NOT RUN; live PG runtime not wired |
| B4 active | actual lease domain workflow being implemented | first acceptance gate open |

## First acceptance gate

Not satisfied. Require F1 + F5 relational soundness and preservation proof +
reachable examples, F10 executable oracle, F11 accepted replay witness checker,
F12 native SQLite capture and at least one actual witness, F15 bounded
exploration/denominators, F16 independently rejected bad histories and deliberately
broken implementation variant detected by harness. All on reviewed applicable
contract rule, openly list service and PG gates not yet covered. Never rate
theorem count as verification of implementation.
