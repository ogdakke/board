# Task queue comparison: pinned upstream

Reference: Vercel Board `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`,
`packages/board/src/server/tasks.ts`, `packages/board/src/api/routes.ts`,
and the 27 task cases in `packages/board/src/conformance/index.ts`.
This is a source comparison and a local native regression, NOT a claim that
the complete upstream conformance harness was run.

Upstream `claimNext` looks for tasks with label permission in an exact channel
or subtree, after applying caller labels. It prioritizes a task assigned to
this exact actor by its principal; otherwise it takes the oldest unassigned
task belonging to its principal or an explicitly named owner. It accepts owner
IDs, not ambiguous handles. Claimed tasks with elapsed leases are ready.
The Plasma queue filters those same candidate properties before LIMIT in one
authoritative writer transaction. The canonical channel grant and independent
`task:read` and `task:work` requirements are preserved. Live proof recovery
is a separate authorized scan rather than a fresh allocation; raw digests
remain private. Owner IDs are the opaque IDs returned by `TaskView.owner`.
In REST, `label` is a map of exact key/value pairs; the existing MCP label
expression remains supported. Local lease range is 30–3600s, default 900;
nonshortening renewal deliberately retains the stronger monotonic safety
contract, whereas upstream renews from the current instant.

| Pinned task-group cases (order) | Source comparison / remaining work |
| --- | --- |
| 1–2 | New and converted roots, idempotency and conflicting IDs implemented. |
| 3–5 | Exclusive claim CAS and bounded lease, exact actor/epoch/token and expiry fencing; preserve nonshortening renewal. |
| 6–7 | Dependency completion required; canceled prerequisites refused; failed prerequisites can reopen. |
| 8–9 | Task list exact channel plus ascending timeline. Subtree, prerequisite and latest-active listing require further work. Queue subtree support does not imply list parity. |
| 10 | Event snapshot discrepancy: upstream creation with already-satisfied nonempty needs emits created/waiting then ready/ready, while Plasma computes readiness first. Upstream unblocking a task without prerequisites emits unblocked/ready only; Plasma emits an additional ready. Separate event-contract review. |
| 11–13 | Dependency changes check visibility, reject cycles, and are forbidden while held or finished. |
| 14–15 | Batch creation and atomic rollback already implemented. |
| 16 | Owner's human proofless block, claimed holder's proof-bound block, unblock and specific repeated-block conflict supported. Delegated proofless owner hold remains an explicit policy restriction. |
| 17–21 | Exact assignee and owner enforced for queue priority; principal/profile hierarchy, assignment/dependency author history and profile-subtree list/ownership cases still need audit. |
| 22–23 | Label authorization before candidate selection; prerequisites read-authorized. Older read-only tasks must not starve writable work. |
| 24 | Earliest eligible owner pool, exact/subtree and label filtering. Positive wait unsupported pending cancellation/deadline-safe server polling. |
| 25 | Safe label projection and filtering present; full matching event feed sequence not asserted. |
| 26–27 | Reserved system labels and edit-triggered hold implemented; exact cross-profile/event parity needs further audit. |

Regression methods in native M4:
`test_claim_ready_owner_subtree_labels_and_eligible_order` and
`test_task_blocker_repeated_hold_and_unblock`. B4 human queue regression
explicitly requires `from` for another member's unassigned pool.

Before the cloud reset, an equivalent product implementation at
`d41379611e7880b1ebe5d820a3ddc2afea8c38f2` (parent `cc24c7be`) linked
with Blood 0.0.26 and passed all nine M4 cases on shipped bSQLite (59.722s)
and native PostgreSQL 18.7 TLS/SCRAM (75.905s). The earlier correlated joined
NOT EXISTS candidate was valid in reference SQLite but returned Usage on
shipped bSQLite; the corrected same-workspace uncorrelated NOT IN blocker
set preserved dependency and authority filtering before LIMIT. No CAS/proof
or event sealer changed. Cloud reset interrupted the v6 integration test.
A recovered candidate on 9227c31 retains source changes, but must be rebuilt
and rerun before claiming that revision is verified.
