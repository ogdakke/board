# F2 dependency projection — checked formal model

Baseline F0 cc22b62; independent normative basis C2 src/contracts/domain/v1.md,
C4 transaction rules, and B4 service commit 6018469421838febca0e2d9e462df0759a6ddefe.
This is a formal dependency projection, **not** a proof of B4 Blood, SQLite,
PostgreSQL, C3 identity, or a full service linearizability result.

## Model / scope

* Arbitrary finite number n of existing symbolic task roots, indexed by
  Fin n within one workspace. Fixed population; new task creation, root
  deletion and other lease operations are distinct lanes. A deleted root is
  invalid as a newly proposed prerequisite. All vertices are typed to the
  same workspace. Current readability/manageability are trusted decisions
  sampled under the same writer. Complete consumes the F1/C3 validated-claim
  predicate. A claimed task is not editable in this projection; actual
  expiration is a prerequisite F1 transaction before the edit for C2's
  expired-claim case. Policy changes, DB locking, path-limit denials,
  actual IDs, error codes, idempotency, labels and wire events are excluded.
* Dependencies are a directed Boolean graph. Proposed dependencies are a
  duplicate-free list of at most 20 targets, readable and neither canceled
  nor deleted. Edge direction is dependent → prerequisite. The normative
  acyclicity predicate quantifies over inductively defined nonempty paths;
  it does not call the executable checker. All existing graph sizes are
  quantified in safety theorems. The checker enumerates all 2^n Boolean
  subsets, checks a closed separator for each edge, and thus has exponential
  worst-case running time; it is a small-model oracle, not the native graph
  traversal or a performance claim. Completeness is constructive: expanding a
  reachable set strictly increases the count of true entries if it is not
  closed, so saturation within n steps proves a separator when there is no
  path back. No excluded-middle oracle is needed in the executable or proof.
* Only existing waiting/ready vertices are normalized based on every
  prerequisite being completed. Blocked remain blocked unless separately
  canceled; completed/canceled/deleted cannot be changed by this projection.
  Failed task cancellation is allowed; reopening failed is out of scope.
  Denials have no dependency or ready-event effect. One ready event exactly
  when a task actually transitions from other status to ready; no duplicate
  no-op event. Readiness events are per-task finite lists, not an ordered
  event stream; other operation events and transactional atomicity are
  separate F5/C4/C8 boundaries.
* Relation independently specifies legal guards, per-vertex raw effects,
  readiness equivalence based on completed prerequisites, admitted raw
  event counts, and denied no-change. step_sound and step_complete
  establish equivalence with executable step. Validity is preserved
  by every step and arbitrary finite runs. For opposing edits, first
  admitted edit leaves its edge, second cannot accept under either
  legal serial order, by instantiating the general theorem with reversed
  vertices. Actual concurrent enforcement relies on C4 serialization.
  Accepting both based on stale initial reads is the explicit negative
  witness (each succeeds individually against base, but not sequentially).

## Evidence

F2/Examples.lean: two valid initial states, both orders of the
opposing edit, transitive cycle, self-cycle, duplicate, hidden/canceled
target, completion wakeup, blocked task preservation, unchanged edit,
terminal operation, unauthenticated claim, and cancellation no-unlock.
All examples are kernel-checked. Independent short-cycle algorithm checks
**512/512** labeled directed graphs on exactly three vertices (loops allowed):
0 mismatches, no sampling or pruning. The admitted model proof applies to
all n; the exhaustive comparison is only n=3. Example traces have ≤3
modeled operations; no claim that all multi-step operation histories are
exhausted.

F2/Audit.lean audits all 61 named theorems including examples; observed
axiom dependencies are subsets of propext, Quot.sound only.
F2/proof-inventory.tsv and evidence/f2/axioms.txt provide exact reports.
F2/check.sh builds directly with the F0 Lean 4.19.0 pin and checks audit
and source policy without touching shared Lake files. Run:

    cd verification
    LEAN=/absolute/path/to/lean-4.19.0-linux/bin/lean sh F2/check.sh

Actual product witness (native B4 dependency cycle + atomic rollback tests,
opposing edits under a real writer) must be captured separately and replayed
against the model with explicit projection and implementation commit.
