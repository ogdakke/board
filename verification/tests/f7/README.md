# F7 conditional progress; model evidence only

Pinned F6 delivery source and C3/C8 contract hashes recorded in manifest.json.
F7 keeps the existing ordered replay semantics: scan progress, transport
acceptance, issued checkpoint and durably persisted client acknowledgement are
separate. F5 ordered committed snapshot is an explicit trusted premise; F1's
lease/clock behavior does not prove event scheduling. This is a fixed finite
committed prefix suffix, not an append-under-load or distributed fairness proof.

`Productive` is a selected scheduling class of actual F6 steps: scan an empty
queue with positive capacity and pending row; emit oldest currently eligible
row with successful transport; issue a fresh checkpoint after draining and
scanning the prefix; persist the known checkpoint after successful processing.
`LegalSchedule` permits productive steps and exact-state stutter. It excludes
arbitrary disconnected, revoked, prune, or changed-snapshot transitions from
the suffix. `productive_enabled` separately proves an enabled choice under
F6 Valid/Ready, positive capacity, fresh token supply and remembered
checkpoint. `Fair` requires a successful productive operation eventually
while unpersisted work remains. It is not the weaker claim that polling alone
recurs. It neither presumes nor proves runtime scheduler fairness. Stable
authorized grant/filter/policy, retained horizon, functioning service,
sufficient capacity, accepted writes and client persistence are explicit.

The strictly decreasing natural potential is twice unscanned lag plus queued
count plus checkpoint lag plus persisted lag. `eventually_persisted` uses
strong induction and weak fairness, allowing arbitrarily many stutters.
`eventually_delivered` composes F6's acknowledged-no-skip theorem with policy
and prefix preservation to establish actual sent ghost membership. It is not
exactly-once application processing. `BoundedFair` optionally gives a discrete
tick bound from the potential; no wall-clock deadline is inferred.

Reachable controls include a fair schedule with an idle tick, a legal infinite
idle counterexample, zero capacity, refused transport, scope change, revocation,
unsuccessful persistence and disconnect/reconnect. Retention overtaking the
unprocessed visible row terminates with cursor_expired, prevents continued
progress and rejects the old authentic cursor; a fresh resync is required.
No claim that client ack was observed in actual E2/M6 operations. Reconnection
may produce duplicates and must establish a new stable suffix; repeated
unbounded failures are expressly excluded.

Pinned Lean 4.19.0 kernel verifies 12 general theorems and 25 named reachable
controls (37 reports), only `propext` and `Quot.sound` as listed in the exact
inventory. `Explore.lean` generates F6 transition projections for all 648 cases
(length-3 logs from visible/hidden/filtered, capacities 0/1/2, eight repeated
three-tick stutter masks, 30 ticks each). Separately authored Python reference
compares all 19,440 steps, 434 completed and 214 expected stalls, rejecting six
injected trace mutations. This is F7-owned cross-checking, not F16 independent
signoff; independent F16 review and actual E2/M6 capture remain open.

Run `bash verification/tests/f7/check.sh` with the pinned toolchain from the
repo root. This is historical/model regression, not the fresh release gate.
