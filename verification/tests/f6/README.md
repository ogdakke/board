# F6 bounded event-delivery model

Normative source: baseline C8 contract 505a5ec10e7b107bdec6e32f15860e8551de3fb8,
SHA256 3bb275222fac36a08f69fa1261c219969bab6a42554b056a3cc5efe16d66d963.
Reviewed B4 sealed expiry C8 amendment SHA256
e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26
adds event semantics without changing replay/checkpoint rules modeled here.
Relevant C3 current-authorization trust is pinned by F3 separately.

The immutable committed log is a finite list ordered by position; positions
are assigned by list index+1. Retention floor is a separate monotonically
advanced bound. Rows below floor remain ghost proof input and are not read by
reachable active scans. F5/C4 prove abstract append/commit atomicity
separately. This model does not certify actual log construction, PG/SQLite
snapshot freshness, cross-snapshot append refinement, concurrent transport,
opaque ID uniqueness, actual authorization or cryptographic cursor minting.

## Scope and guarantees

- Cursor validation checks trusted authenticity, exact namespace/workspace,
  principal/scope/filter binding and epoch, current workspace authorization,
  expiry at equality, ahead-of-head and floor (equality valid). Filter
  normalization, allowed catalog keys, byte limits, token authenticity,
  configured version and actual scope lookup are provided by the trusted
  boundary; symbolic numbers are not wire IDs or a proof of integer bounds.
- Current Ready requires online session, authenticated current context,
  exact bound core/epoch and current policy snapshot, workspace access, and
  retained last acknowledged checkpoint. A changed visibility snapshot is
  conservatively treated as scope change even if epoch did not change.
- A scan examines one raw row and uses only eligible/current intersected
  workspace/channel/kind/recipient/subject filters. It emits no event or raw
  progress frame, stops at fence, and cannot pass an eligible next row when
  queue is full. scanPage takes a finite raw scan budget; the product's
  explicit maximum, byte caps, malformed persisted row handling and DB
  observation correspondence are separate implementation tests.
- A separate final current authorization check precedes each accepted
  transport event. Failed write, lost authorization/changed scope or
  disconnect discards buffer and resets private progress to the last client
  persisted checkpoint. No event or opaque cursor sent after failed check.
  Termination is a logical outcome; transport may already be gone.
- Only a queue drained to transport can issue a fresh token for scanned
  position. Client persistence requires the issued token and explicit
  fully-processed input, not a server processing acknowledgment. An old valid
  cursor can independently open a new session. Resume models the last
  client-persisted cursor, and duplicates are legal on reconnect. Stable
  event IDs are independent of replay. A heartbeat changes no cursor.
- Invariant Valid means start ≤ acknowledged ≤ issued ≤ scanned ≤ head,
  bounded queue, queue positions strictly after issued, and every eligible
  examined row either sent to transport or still queued. It is proved
  preserved over arbitrary finite runs. trace_acknowledged_no_skip
  and checkpoint_no_skip prove no eligible examined-but-unsent position
  can be crossed. QueueOrdered preserved under all steps; FIFO head is
  before every remaining member. Reconnect may replay a prior position.
  Abstract proof starts from a valid authenticated initial cursor state;
  it does not establish concrete server/client side effects.
- Wire frame shape exposes only approved public event projection (no stored
  position/recipient policy) or symbolic opaque token, heartbeat or terminal
  status. No raw count is returned by scan. This is a structural payload
  property, not complete timing/cardinality/traffic noninterference; actual
  checkpoint scheduling, queue sizes and client pacing are not proved.
- F7 progress is separate and needs fairness, retention, positive capacity,
  available service and transport/client success assumptions.

Spec/Delivery.lean defines independent ScanLegal and EmitLegal
relations, sound/complete executable decisions, validity and order
preservation. Spec/Delivery/Examples.lean: 35 deliberately authored
reachable/negative named model controls. No native service frames or
implementation capture are manufactured here. F13 actual adapter captures
are evidence for B4/D2 lease transitions and PG transaction/replay, not F6
delivery transport/current-auth proof. Full E1/E2/M6/F14 capture open.

Run from verification/ with pinned Lean:

    lake build Spec.Delivery.Examples
    lake env lean -DwarningAsError=true tests/f6/Audit.lean

49 general and 35 example theorem reports (84 total); exact approved
foundational axiom dependencies recorded in tests/f6/proof-inventory.tsv.
