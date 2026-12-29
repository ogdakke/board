# Verification ledger (F0–F16)

**Scope:** independent verification in progress; release acceptance remains
open. Pinned normative input:
[be92f53b](https://github.com/ogdakke/plasma/commit/be92f53b30857519d9de415345e25e149340851f),
[contract hashes](contracts.json), [Lean pin/provenance](toolchain.json).
Implementation coordinator's ledger: [docs/integration.md](../docs/integration.md). Concrete starting obligations and negative cases for all queued domains: [work-orders.md](work-orders.md).
The Git revision containing this ledger is the integrated verification snapshot
(which must not be confused with the product SHA). Exact component commits,
source/binary hashes and local gate results are in
[evidence/f0/combined-manifest.json](evidence/f0/combined-manifest.json) and
[evidence/f0/combined-check.txt](evidence/f0/combined-check.txt).
The F9 supplementary integration rerun is recorded in
[evidence/f0/f9-integration-manifest.json](evidence/f0/f9-integration-manifest.json) and
[evidence/f0/f9-integration-check.txt](evidence/f0/f9-integration-check.txt).
The F7 supplementary integration rerun is recorded in
[evidence/f0/f7-integration-manifest.json](evidence/f0/f7-integration-manifest.json) and
[evidence/f0/f7-integration-check.txt](evidence/f0/f7-integration-check.txt).
The F8 supplementary integration rerun is recorded in
[evidence/f0/f8-integration-manifest.json](evidence/f0/f8-integration-manifest.json) and
[evidence/f0/f8-integration-check.txt](evidence/f0/f8-integration-check.txt).
No deployment evidence claimed.

| ID | Owner | State | Exact evidence / next gate |
|---|---|---|---|
| F0 | F0 | core + combined gate passed; integration active | [d30973c](https://github.com/ogdakke/plasma/commit/d30973cacf739a988a46752901c72ffba738fb76); shared core/trace, 4 named kernel reports; combined `verification/check.sh` 584 exact model/helper/challenge declaration reports accepted, stored-evidence replay and independent challenge. |
| F1 | F1 | integrated model proofs verified | [2c88ebd](https://github.com/ogdakke/plasma/commit/2c88ebd15174c29c41a8f57eda2eb01111000bed), `Spec/Leases.lean`, independent legal acceptance/denial guards, executable soundness/coverage, 36 general proofs + 19 named reachable controls. [F1 assumptions](F1/README.md); reviewed exact C2 rule. Product behavior not proved. New separate [SealedExpiry](F1/SealedExpiry.md) module ([77484e36](https://github.com/ogdakke/plasma/commit/77484e36b27c2ef8cf6ec342ad736cad0046972c)) has 65 named reports (46 general +19 reachable controls); exact C2 pin and arbitrary finite trace no-revival theorem when expiry commits. |
| F2 | F2 | dependency model passed | [df3f3cf9](https://github.com/ogdakke/plasma/commit/df3f3cf9433f1004f4a8b28ab490c17b019b6616), constructive general finite path/acyclicity equivalence; both opposing-edit serializations reject second edge; readiness and per-task ready-event preservation; 61 named reports and 512/512 three-vertex graphs match independent short-cycle checker. [Assumptions](evidence/f2/README.md); native capture/refinement open. |
| F3 | F12 agent | selected identity model passed | [81c0d9b](https://github.com/ogdakke/plasma/commit/81c0d9b58d221523e6b1fc996eb99b2a0570e4a8): 47 named reports and 47 strict witness controls; exact current delegated authority and selected get/search visible projection noninterference; [limits](tests/f3/README.md). C3 crypto/provider/actual A4/A5 implementation evidence separate. |
| F4 | F0 | selected message model and strict replay checker | `Spec/Messages.lean`: serial current-owner text-only post, direct reply, keyed retry/conflict, material revision edit/stale denial, exact durable restart read. Six named kernel reports; unsupported tombstone, competing replies, uncertain commit, mention and attachment cases remain open. |
| F5 | F5 | integrated model proofs verified | [a8a25a6](https://github.com/ogdakke/plasma/commit/a8a25a68ad39efdf5c443b906dd502bae76366c3), `Spec/Commit.lean`, 27 named proofs + accepted six/rejected sixteen independently authored model examples. [F5 assumptions](evidence/f5/README.md); actual commit/readback capture replay still open. |
| F6 | F0 | bounded delivery model passed | Spec/Delivery.lean, 49 general +35 reachable named reports; independent scan/emit guards sound/complete, arbitrary finite no eligible unsent event crossed by acknowledged/issued cursor, FIFO queue order, capacity, current authorization, explicit cursor scope/floor boundaries, disconnect and duplicate replay; [scope](tests/f6/README.md). Fixed authoritative log snapshot; actual E1/E2/M6/F14 capture open. |
| F7 | F0 | standalone model proof, finite reference and integrated historical rerun passed | `Spec/Progress.lean`: productive enabledness, natural potential decrease, arbitrary stable suffix eventual persistence/delivery theorem under explicit weak fairness, optional bounded ticks; 37 reports and 648 finite cases/19,440 steps incl 214 expected stalls, six projected trace mutations rejected. [Limits](tests/f7/README.md); native E2/M6 and independent F16 review pending. |
| F8 | F0 | standalone model, finite reference and integrated historical rerun passed | `Spec/Protocol.lean`: independent complete bundle equivalence, fresh method authority, a listed skill has exact get and read of every packaged file, no alias/duplicates/revoked access, 79 reports and 3,200 finite registry cases, five projection mutations rejected; actual C6 illustrative bytes (123+9 bytes) verified, native M1–M8 package/interop remains open. [Scope](tests/f8/README.md); F16 held-out review pending. |
| F9 | F12 agent | independent blob model, checker and integrated historical rerun passed | [d7bc011](https://github.com/ogdakke/plasma/commit/d7bc011fee237cd21de5dfb6107f95914212817b): 56 named reports, 58 strict oracle controls. One tracked immutable reservation and durable global reserved inventory, current C3/C4 supplied, stage/link atomic, verified ownership/unknown PUT/collision, unknown SQL/delete dispositions, no reassign/foreign read, retired reader IDs/lease and backup grace barrier. [Scope and assumptions](tests/f9/README.md); native O2 GC not implemented. |
| F10 | F0, starter | actual sequential checker built | `Spec/LeaseReplay.lean`, `lease-replay`, four named theorem reports (legal initial, replay sound/complete, accepted witness legality), 10/10 independent expected inputs accepted/rejected as intended. Actual F12 claim witness accepted/mutant rejected against final merged F1. Separate v2 known-commit executable 12/12 controls: 9 independent held-out cases + 3 rule/pin/version; four legality and pin statements kernel checked. Separate exact generalized disposition witness checker seven named reports, 17/17 authored controls; actual F12 known v2 witnesses from two traces accepted; separate five-step actual B4 disposition explanatory candidate accepted (statement rollback and deferred FK COMMIT_UNKNOWN with readback unchanged, known seal/retry). Separate v3 current-C2 exact pin preserves previous v2 semantics and decoder; six named reports. Full cross-domain raw parser and v2/v3 concurrent/interval search remain open. |
| F11 | F11 | bounded checker + actual repository race replay passed | [49b514f](https://github.com/ogdakke/plasma/commit/49b514fa73b22e097bf0f000b14c81aa6e15b798), checked exact-once schedule coverage, real-time/barrier order and observable outcomes/readback, accepted witness legality; 13/13 controls incl actual overlapping two-process D1 CAS projected success/denial with assumed eligible fixture callers. Bound six invocations; algorithmic exhaustive search, not kernel completeness theorem; normalized capture assumptions explicit. [History review](History/README.md). |
| F12 | F12 | native repository and B4 SQLite capture; partial replay | [f4c95a7](https://github.com/ogdakke/plasma/commit/f4c95a791b65db4c1c712e8e6a41313920a56402), not full service; actual D1+D3 native five scenarios plus isolated compiled comparator mutant, 6 traces/97 records valid envelope, actual single-claim derived witness accepted and expired-completion mutant rejected. Exact original [capture manifest](evidence/f12/manifest.json), [replay limitations/reproduction](Capture/SQLite/README.md). F11 actual overlapping CAS capture witness now passes; F5 crash replay/full-domain service event & auth still open. [d51a56f](https://github.com/ogdakke/plasma/commit/d51a56fdf055f9e26af27848eefb36e01218ef0b) actual B4 amended native SQLite 2 traces/52 records, both known-v2 sequential witnesses passed; exact legacy version mismatch and semantic retag rejected. [B4 capture](Capture/B4SQLite/README.md); final [e5752e2](https://github.com/ogdakke/plasma/commit/e5752e2ca81f3fbeba9744fb3a8a254d03b4f5b0) supplies separate actual 5-step disposition witness and unchanged raw traces. |
| F13 | F12 agent | actual PG native adapter capture passed; partial replay | [a9c4c2305](https://github.com/ogdakke/plasma/commit/a9c4c2305160f534fbfb999086e00c5863075d46), actual PostgreSQL 18.7 TLS/SCRAM B4/D2 direct native adapter local producer e556e766, three traces/80 raw records; two exact known-v2 witnesses accepted, legacy mismatch/retag rejected, independent five-step generalized statement rollback/COMMIT_UNKNOWN/readback candidate accepted. Real four-process claim race, SQLSTATE 40001 injection, lost post-commit response and recovery captured but not F11 replayed. [Limits](Capture/Postgres/README.md); integrated H1/MCP/full service and PG migration/startup gates separate. |
| F14 | F0 | selected raw-to-witness mapping registered, fresh same-S still open | `Replay/message_roundtrip.py` reconstructs and checks exact SQLite and PostgreSQL HTTP v2 serial owner message roundtrips and distinct restart-before-key-retry scenarios with independent per-op DB readbacks, attribution/receipt/projection/event order and restart. 22 original, 19 backend-boundary, 18 distinct restart-boundary and 25 task-lifecycle authored synthetic controls; selected current-C2 v3 lease mapping pins eight reviewed CAS/clock/event files, material transitions use observed event/floor time, unchanged renewal uses wholly live/nonshortening bounded interval, proof-mismatch denials use clock-independent representative samples, no expiry-boundary or uncertain-commit claim. Separate `Replay/browser_message_roundtrip.py` reconstructs genuine UI create/reply/edit/reload plus browser-fetch adverse probes; separate `Spec.BrowserMessages` models actual keyed direct-reply receipt and after guard. Both SQLite/PG real local diagnostic histories independently accepted; 36 authored synthetic controls and seven actual diagnostic controls; distinct browser restart-before-key-retry histories also accepted with 21 authored and ten actual diagnostic controls, rejecting cross-scenario substitution; release requires pinned Chromium and actual static tree bound to build archive. Browser task lifecycle v2 reuses current-C2 lease oracle with exact independently pinned default 900-second route parser, keyed task receipt fingerprint, actual UI create/claim/material renew/release/reclaim/complete and reload plus wrong/stale proof browser probes. Both real local diagnostic engines accepted, 23 authored controls and 20 separate actual diagnostic controls; no expiry-boundary or other capability claim. Separate `Replay/mcp_message_roundtrip.py` maps actual official MCP SDK 2.6.0 scoped agent OAuth provision/grant/consent/PKCE, keyed post/retry/conflict/direct reply/read-before+after-restart using current independent grant/credential/owner attribution, receipt/event/projection evidence; 28 authored controls, four actual diagnostic cross-case controls. Separate `Replay/stdio_message_roundtrip.py` maps actual local-cli credential issue through signed owner browser, protected credential file, digest/grant/owner independent SQL and absence of OAuth linkage, actual persistent official SDK stdio child and close/reap then distinct new child, with six selected post/retry/conflict/direct-reply/read operations; 34 authored controls and four private actual diagnostic cross-backend checks, no HTTP substitution. Browser uncertain-refresh v2 uses actual controlled Chromium connection resets before forwarding and after successful forwarding, immutable native server unchanged, both client responses unknownCommit. Independent SQL keyed receipt and exact raw own-key reconciles prove found/missing, frozen editor and same request key/text retry. New Spec.BrowserUncertain kernel six-theorem model distinguishes client knowledge and durable disposition; 29 authored + 23 separate actual diagnostic controls, both engines produced identical witness; no general absent-key rollback or authority/race claim. No MCP edit tool, CLI, active streams or broader authorization/capability proof claimed. Native U4 CLI selected message/restart/task-lifecycle on each SQLite/PG uses actual process stdout/exit, signed local scoped owner-agent OAuth, keyed direct reply SQL fingerprint and actual native CLI protected proof task lifecycle after explicitly separate signed owner HTTP task preseed. All six local exact current product captures and existing Lean keyed-reply/current-C2 lease witnesses accepted (34+22 authored, 30+22 actual controls). No CLI task create/edit, keyed reply replay, broader authority/expiry/race proof. Private release uses reviewed exact installed helper package/lock/Node pin, immutable bundle digest and same-run native release/runtime. Other case handlers remain unsupported. Actual local diagnostic replay is not a same-run release gate. |
| F15 | F0, starter | initial model domain exhausted | `Spec/LeaseExplore.lean` actual deterministic executable, 13 timed actions × all lengths 1–4, 30,940 transitions/28,561 leaves, 10,252 accepted/20,688 denied, no checked local-property failure. [Bounds/report](tests/f15/README.md); broader schedules, minimization, implementation captures and independent owner still open. |
| F16 | F16 | independent historical-rule gate passed; strengthened separate model challenge passed | [6e95e59](https://github.com/ogdakke/plasma/commit/6e95e599c385f789e3528454acf71585653e49cd): 32/32 held-out lease observations, 18/18 kernel F5 concrete cases, 7/7 isolated executable MODEL mutant kills (separate F12 native mutant), 17/17 normalized F11 histories. Ten omitted helper reports found and audited. Independent scope findings preserved; nine new-expiry corpus cases old contract pin mismatch/new oracle 9/9 pass; final independent [7ec1045](https://github.com/ogdakke/plasma/commit/7ec1045f0f2fae66d4b6ff893bfdbc574c24f4be) comparator 9/9, v2 binary 13/13 plus legacy incompatibility 9/9, and 13 kernel disposition tests passed and rerun by F0. Separate [cc281eff](https://github.com/ogdakke/plasma/commit/cc281eff657c5561bfc8f979433601b76607ad71) independent generalized witness challenge: 48/55 baseline, seven accepted-invalid decoded duplicate keys; strict common parser correction, frozen 55/55 rerun + 12 numeric/depth and 12 cross-version controls = 79/79. [Evidence](evidence/f16-disposition-independent/README.md). [Challenge review](Challenge/README.md). Three exact independent current-C2 v3 semantic negatives registered, with accepted adjacent positive controls; 132 authored model controls. Native comparator mutant remains unsupported for the fresh gate. |

## Baseline reviewed assumptions

- Lean 4.19.0 kernel commit 6caaee842e94. Successful Lake build, no external deps.
  Combined audit has 584 exact named declaration reports (100 identified
  declarations across the original model and example sources, including ten
  independently discovered helpers; six F11, 25 F16, 65 new F1, four new known-commit F10, 13 amended F16 challenge, 61 F2, seven generalized disposition F10, 47 F3, 84 F6, 56 F9, 37 F7 and 79 F8), only standard `propext` and `Quot.sound` as specifically reviewed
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
  commits. F16 independently found a backward sample revives a proof after
  denied rollback when committed floor remains below expiry: consistent with
  the limited legacy committed-floor theorem, not stronger observed-expiry.
  B4 typed rejection rolls back clock too. Implementation coordinator approved
  separate seal-on-definitive-expiry contract (proposed exact hashes in
  [contracts.json](contracts.json), [work-orders](work-orders.md)); F1 new
  version and B4 native backward-sample tests passed 8/8 on exact local product; amended version model proof and known-commit replay checks passed. Actual amended F12 native B4 exact known-commit capture replay now passes both witnesses and five-step generalized expiry-disposition witness (limited projection). Existing model
  and F16 legacy counterexample retained. F5 unknown-commit model allows actual commit or absent in
  observations when response loss leaves knowledge unknown; F11 searches
  legal histories separately.

## Producer handoff (coverage narrowly labeled)

| Producer commit | Actual evidence reported by implementation | Verification gate |
|---|---|---|
| main [6a1b0de](https://github.com/ogdakke/plasma/commit/6a1b0dec4475cc30f43c251c80b9c36b24b462f9) | D1/D3/Q2 native SQLite adapter, migration clean/reopen/corruption/race | predecessor evidence (not replayed on this SHA) |
| exact [5f94f84](https://github.com/ogdakke/plasma/commit/5f94f840567eaa707cb8a77bafe9c2dd691086bb) | native D1+D3 captured by F12; actual process races, crash/reopen, readback; test-only caller clock, no production auth | one actual accepted sequential claim witness and exact native comparator mutant rejection; all six trace envelopes validated, not full causal replay |
| stage [5a7e927](https://github.com/ogdakke/plasma/commit/5a7e927333768f7f90f09f9208645cc39d779912) | native signed local HTTP dev service root (50/50 smoke, restart), native A0 debug source hot-path (600/600) | F14 actual API history capture/check NOT RUN |
| [b191f495](https://github.com/ogdakke/plasma/commit/b191f4950f435f3495734d186e3a493b994a339f), [f1f6338](https://github.com/ogdakke/plasma/commit/f1f6338682ff97caf492ee89a3019290fc9c92b5) | native libpq TLS PG adapter and advisory-lock migration tests | F13 actual later B4/D2 direct adapter PG capture below; D3/root listener still separate |
| PG B4/D2 local e556e7663284e07bf9598735b622b7b4d881d35d | actual native TLS PG 18.7 direct adapter, 80 raw records and actual process race/lost response; exact [F13 capture](Capture/Postgres/README.md) | two known-v2 + separate generalized five-step exact projected witness replay pass; concurrent causal history NOT_RUN; no HTTP/MCP/full PG service claim |
| B4 local ac639dc41926e93a6ca7295c808ec12e7a449365 | compiled SQLite native 8/8, persisted expiry seal + fence, backward sample, event abort rollback, actual deferred FK COMMIT failure mapped unknown; exact [producer evidence](evidence/b4-sealed/README.md) | F12 independently captured 52 raw records, two known-v2 witnesses and a five-step generalized witness replay on pinned model; full service/client and PG open |

## First acceptance gate

**Narrow historical D1 adapter/model subgate passed**: F1/F5 relational
soundness and preservation, reachable accepted/denied examples, F10
executable sequential replay, F12 actual adapter first witness plus
deliberately broken native comparator rejected, F11 actual overlapping CAS
projected history checked, F15 starter fixed finite exploration and F16
independent historical-rule challenge passed. This is not a full service
lease experiment or blanket formal verification. The independently found
backward-sample limitation motivated a new approved contract; strengthened
expiry denial has separate new-version model and native B4 tests. Actual v2 B4 SQLite native capture/replay passes two exact known-commit projected witnesses and a five-step generalized explanatory witness; independent amended model challenge passes. F13 actual PG direct-adapter projected seal/rollback/unknown witnesses also pass; concurrent actual PG capture is preserved without F11 replay. Full live H1/MCP service, PG startup/migration, broader client authorization/delivery refinement and release matrix remain open. F16
found additional explicit abstraction limits: actor+exact proof exclusivity
not a proof of distinct principal binding (C3/F3), valid initial state not
genesis reachability, and F5 proposal legality/idempotency assumed (F4).
Negative examples intentionally accepted under these limited premises are
preserved as scope controls, not security exploits or successes of omitted
proof obligations. Record exact product and verification revisions of
subsequent replay and never convert these bounded results into a blanket
statement that Plasma is formally verified.

## Shared-revision release gate (fresh evidence, separate)

The immutable main revision `1bfee608b5b6cfb2c111c038f51d2dd7d283d068`
contains the historical verification subtree
`44a26430be0526184efb27e689448f27c84aec15` (412 audited theorem reports).
[CI run 52528983728](https://github.com/ogdakke/plasma/actions/runs/52528983728)
passed its Lean verification job, but the overall run failed in the optimized
native browser smoke (a detached reaction target while the message was being
committed). The release gate is **not passed** by that CI run.

The new [fresh gate](fresh/README.md) implements strict same-revision evidence
joining, separate from the historical proof/regression gate: independent
same-run artifact provenance; exact contract, runtime and model pins; raw
capture/response/readback to reconstructed replay witness; independent control
and mutant evidence. Its synthetic seam and 45 fail-closed controls pass.
This is gate infrastructure only: production producer jobs, reviewed live
normalizers and fresh release evidence are not yet registered. Mandatory
unsupported/missing cases remain RED; no full refinement or release claim.
