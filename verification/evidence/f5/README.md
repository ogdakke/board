# F5 — commit, rollback, crash and replay safety

**Status: kernel-checked abstract model + synthetic sequential witness controls.
Concrete SQLite/Postgres and live HTTP trace refinement are NOT_RUN by F5.**
The whole Plasma system is not certified by these results.

## Reproduce

From the repository root with F0's pinned Lean 4.19.0 toolchain active:

```sh
sh verification/tests/f5/run.sh
```

The script compiles Core and Commit to a disposable directory, checks
examples via kernel reduction, runs 27 explicit `#print axioms` checks, and
rejects unapproved proof dependencies. Actual execution on Linux
x86_64, Lean 4.19.0 Release `6caaee842e94`, completed successfully.
[Raw check output](check.txt) records 6 accepted and 16 rejected histories,
the two assertions true, and every audited theorem's exact dependencies.
All reported axioms are Lean's `propext` and `Quot.sound` only. No
`sorry`, `admit`, unchecked native proof shortcuts, or new axioms.
JSON decoding/encoding of a typed witness record also round-trips by
ordinary kernel reduction. The counts are fixed authored examples, not
an exhaustive exploration, mutation-score estimate, or real-world proof.

Normative input: contract revision
`be92f53b30857519d9de415345e25e149340851f`. C4 SHA-256
`28720fdf226e6e101ac7ae0abf6756b2da0234aed515d538704222b2221f7f02`;
C8 SHA-256
`3bb275222fac36a08f69fa1261c219969bab6a42554b056a3cc5efe16d66d963`.
F0 shared types revision `d30973cacf739a988a46752901c72ffba738fb76`,
Core source SHA-256
`958a1411c4610710e231452e40069905b209cbe2dfde739b1f6629e4aed3e5b6`.
Commit.lean SHA-256
`5381dcc15e107d0f581b9066ef037bd5a013d439c8e143ef6e564a47eb4505be`.
No concrete binary, adapter capture, or service SHA is used by F5's
synthetic model. F12/F13/F14 supply those separately.

## Model / proof inventory

`Plasma.Commit.State D P` separates running/offline state, pending proposal,
durable snapshot, and a ghost committed history. The durable snapshot has
**separate** domain, projection, receipt rows, event rows and head fields.
`Proposal D P` supplies new domain/projection values and zero or more
receipt and event drafts (some legal transactions need no event). The
independent inductive `Consecutive` relation and `Applies` predicate
describe the legal ordered append and durable post-state equalities.
`Legal` covers enabled and denied operations. The deterministic
`step` has explicit prepare/commit/rollback/crash/reopen/read transitions
and response-delivery choices, so a response lost after commit is
not conflated with rollback. Two concurrent prepares cannot overwrite
the already pending proposal. A readback is a privileged test observation,
not the user-visible response projection or authorization decision.

| Obligation | Kernel-checked theorems |
|---|---|
| Allocator consecutive positions and workspace | stamp_sound, consecutive_unique, stamp_length, stamp_index |
| Exact atomic effect and independent outcome relation | apply_sound, applies_unique, step_sound, step_complete |
| Committed effect history (all snapshot components) | initial_coherent, coherent_preserved, trace_coherent |
| Monotonic contiguous log numbers/prefixes | genesis_numbered, apply_numbered, numbering_preserved, trace_numbered, event_prefix, trace_prefix |
| No uncommitted durability/visibility; crash/reopen | noncommit_unchanged, read_durable, crash_reopen_preserves, loss_is_ambiguous |
| Initial/preserved reachable validity | initial_valid, valid_preserved, trace_valid |
| Checked replay equivalence and safety | replay_sound, replay_complete, checkedRun_safe |

The underlying model's one-workspace transaction serialization, explicit
domain/admission choices, event drafts and receipt inputs abstract the
legal operations of F1/F2/F3/F4 and C2/C3/C8. The transaction proof does
**not** prove that arbitrary proposals describe legitimate domain changes,
that a caller's permission holds, that a required event is present in
every proposal, the receipt key is unique, that event payload versions
are correct, or that a native adapter actually performs the modeled
atomic update. Transaction ordering is abstract, not a proof of locks,
DB isolation, distributed transactions, or concrete sequence overflow.
The genesis can have arbitrary domain/projection values. No retention,
cross-workspace mutation, event delivery, physical fsync, provider/TLS,
or database/clock correctness is asserted; those have separate owners.

## Witness interface for F10/F11/F12

Inputs are typed `Record D P` with `command`, `observed` and optional
`durableReadback`. `replay ws initial records` returns the exact final
abstract state for an accepted linear witness, or none. It verifies
all explicit replies and provided privileged readbacks; it does not
enumerate possible linear orders or physical commit/rollback choices.
Accepted witnesses have a `CheckedRun` legal explanation proved by
`replay_sound`; `replay_complete` establishes all legal recorded
linear outcomes pass this checker. With an unknown result, F11 must
search both `.commit false` and `.rollback false` possibilities as
allowed by causal order, state and observations. A durable readback
provided to the checker must reflect actual separately observed
domain/projection/receipt/event rows and head, not reconstructed from
the expected model. Missing observations or unsupported domain/event
mappings must be marked inconclusive by the capture/oracle caller.

For F1, a successful lease transition supplies the post-domain and
projection, explicit legal event drafts (kind/version from the pinned
contract mapping), and any applicable receipts. F5 stamps the drafts
from the durable head. F1 denial is not a commit; no event should be
fabricated for it. F1 synthetic event kinds without reviewed C8 wire
mappings cannot substantiate actual wire equivalence.

The independent examples explicitly write expected snapshots, including
an accepted ambiguous commit and ambiguous rollback. Negative outcomes
reject partial state/projection/receipt/event commits, head gaps,
reordered/wrong-workspace events, old/pending data errors, commit/rollback
knowledge confusion, overwritten or repeated transaction, offline
read. They are **logical negative controls**, not deliberately broken
Blood binaries. F16 and F12 still must verify independent concrete
mutants and actual captured histories. No full release gate is closed.

F0 owns the integration ledger, shared module import, executable replay
dispatch, proof inventory/CI and cross-lane merge. F5 owns only
`Spec/Commit.lean`, `tests/f5/` and `evidence/f5/`.
