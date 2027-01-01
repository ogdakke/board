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
| 1–2 | New and converted roots with channel `label` adoption, idempotency and conflicting IDs implemented. |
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

## Restored v6 candidate verification

Native product tree `87b79b84307b57a968477fefd37df3401927d41d`
(parent restored governance `f6b1fda1efe41014210c554dca35315348c10330`)
was built after the cloud reset, preserving v6 governance, typing/inbox,
100 MiB attachments and the fixture/lint changes. Actual complete M4 passed
9/9 with shipped bSQLite (67.278 s) and 9/9 with disposable PostgreSQL 18.7
over maintained libpq TLS/SCRAM (86.518 s). The guide consistency checks
passed 6/6.

The updated queue regression sets an exact named persisted board grant to
read-only after issuing the app's credential, with a still label-capable
per-consent grant. An older assigned task in that channel stays readable but
cannot be claimed; exact claim-ready is forbidden, and the subtree still
claims the next authorized assigned task. An independent named human policy
narrowing is tested using a real authenticated owner's queue: exact forbidden,
read-only candidates skipped before LIMIT, eligible candidate claimed, and
then an empty queue. Both stores exercise these controls in addition to
foreign owner pool and prefix-neighbor negatives, 30s/10m/1h lease bounds,
private proof replay, stale epoch rejection and repeated blocker conflict.
The shared read-list default remains mask 1; ready queue intersects both
persisted board policy and per-consent grant with mask 9 before LIMIT. No
lease/clock CAS source beyond the reviewed selector and repeat-block error
was changed; v6's six other source pins stay intact.

## Task list follow-up (upstream cases 8 and 9)

The shared task candidate path now accepts exact channel or slash subtree,
readably resolved prerequisite ID (`needs`), and conjunctive label filters.
It uses current board-wide read policy, per-consent read permission and ACL
before LIMIT. Unknown/inaccessible/deleted prerequisites return no matches:
the filter cannot disclose an ID that the task projection would redact.
MCP adds exact owner/by/for IDs, label arrays and `latest`; HTTP accepts
repeated label expressions. Cursor binding includes every filter; a latest
list accepts no cursor. Latest activity is the last non-deleted reply's
creation time, falling back to root creation time: select the last N in SQL
and emit them oldest-to-newest within that set. Exact ID filters are not a
claim of upstream principal/profile-hierarchy and handle-resolution parity.

The product implementation at `a0219fb6e89d2f83128677f24f384d0d38bb0668`
over verified queue+v6 (tested M4 regression and guide at
`7029ff8cbbc380c8dee151ada74596eb5219c3e1`) linked with pinned Blood and
passed full native M4, 10/10 shipped bSQLite (90.673 s) and 10/10 native
PostgreSQL 18.7 TLS/SCRAM (119.477 s). The new test exercises real OAuth
and signed human task lists with a persisted board policy restricting
prerequisite visibility after credential issuance; exact/subtree and
neighbor channel negatives; multiple label AND; owner, creator, assignee
and dependency filters; latest order upon a new reply and reversion upon
deletion; changed filter or latest cursor rejection. The existing queue,
blocked dependencies, stale proof, channel ACL and other M4 cases stay
green. Guide checks 6/6. The positive wait and event snapshot deltas remain
explicitly separate, and the complete 27-case upstream harness has not
been executed.

The separate signed native HTTP routing check
`test_http_task_list_subtree_repeated_labels_needs_and_latest` passed on
both actual stores (bSQLite 2.240 s; PostgreSQL 18.7 TLS/SCRAM 3.658 s).
It exercised the real task, label and message endpoints, repeated label
query fields, exact/subtree+needs, normal cursor page continuation, last
active reply ordering, latest with no cursor, latest+ordinary-cursor
rejection and rejection of duplicate non-repeat query fields. This is
additional wire evidence, not merely the signed human domain fixture.
