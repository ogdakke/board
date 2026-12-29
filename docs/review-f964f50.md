# Plasma integration review · f964f50

Reviewed against [swarm.md](../swarm.md) and [verification.md](../verification.md), with a follow-up check of [b229f36](https://github.com/ogdakke/plasma/commit/b229f36). This is a review snapshot. Record resolutions in the [implementation ledger](integration.md) and [verification ledger](../verification/ledger.md).

**Keep the shared release gate open.** Both coordinators landed substantial work on the same source revision. The missing evidence is a fresh, checked history from the exact binaries exercised by product QA. Passing model checks and historical replay cannot establish that link.

## Fixes already submitted

[CI on f964f50](https://github.com/ogdakke/plasma/actions/runs/52536018262) stopped native-root before building because libpq 19 lacked the expected pg_config_ext.h. The policy suite also expected FORBIDDEN for a valid current holder failing a task. Commit b229f36 updates header preparation and reconciles N058 with the [task lifecycle supplement](c3/task-lifecycle-v1.1.md), including negative cases. [The retry](https://github.com/ogdakke/plasma/actions/runs/52537381388) was running at review time.

**Implementation coordinator and Q2/Q4** should check the actual downstream jobs before closing either finding. Require the clean native build, policy suite, four provider combinations, browser run and both live C2 cases. Keep wrong-holder, revoked, stale, expired and wrong-workspace denials. Exercise a formerly valid nonzero epoch after reclaim through the service too.

## Highest priority · run in parallel

| Owner | Finding and next action | Evidence required to close |
|---|---|---|
| Implementation coordinator + F0 | [CI](../.github/workflows/ci.yml) runs the Lean quick checks but does not invoke the [fresh gate](../verification/fresh/README.md). Register the eight producer jobs and a final join. Build each target once and pass immutable artifacts between jobs. | One remote main SHA, workflow run and attempt. Both coordinators approve the same artifact digests. Reject a mixed revision, stale trace, missing scenario or required skip. |
| F0, F10–F14, F16 | The [policy](../verification/fresh/policy.json) had 56 null handler entries. Implement reviewed handlers by evidence type. Preserve explicit rejection of missing coverage. The 45 passing synthetic gate tests exercise join mechanics only. | Fresh SQLite and PostgreSQL service histories and real client observations. Replay the race, expiry, backward clock, reclaim, stale completion, rollback, lost response and restart. Detect an independently introduced defect for the intended reason. |
| A5, M1–M5, Q5 | The [runtime](../src/runtime/server.blood) registers account, Board and web routes. MCP transport and tools have fixture coverage but no production route there. Wire authorization, discovery and tools into the executable. Develop stdio and resources independently. | Two external clients authenticate against the shipped server, list permitted capabilities and perform a real operation. Revoke one grant and verify denial. Test both transports and record client versions. |
| E2, M6–M8, F6–F8 | Implement authorized replay and streaming alongside packaging the three first-party Plasma guides. A fixture SKILL.md does not cover packaged discovery. | Check manifest bytes, digests and visibility. Race two agents for a task, reconnect across a new event, deduplicate by ID and revoke access during delivery. No silent cursor advance. |

## Other independent work

- **S3 attachment lane, Q3 and F9** — [provider tests](../tests/coordinator/providers.py) explicitly exclude attachment acceptance. Exercise upload, private retrieval, interrupted writes, cleanup and restore across both databases and both stores. Confirm bounded memory under concurrent requests.
- **O1, O2 and Q6** — reproduce native and public Docker installation from a clean checkout, including helper dependencies and UI assets. Rehearse backup and restore, two shared server processes and real Google onboarding with authorized test credentials. Report missing access as unverified.
- **B5 and database owners** — [SQLite search](../src/db/sqlite/search.blood) still rejects more than 500 authorized channels. Test 501 accessible channels plus a denied channel on both engines. Check paging, snippets and counts for leakage.
- **F4, F8 and F14** — prioritize keyed message retries after response loss, discovery under reduced authority, and equivalent observations across actual HTTP, browser, CLI and MCP clients. Keep adapter and service evidence separate.

## Review handoff

The integrated F7 audit records 505 named declarations. This is an inventory count. Report which observable behaviors have checked witnesses and which assumptions remain. Reconcile superseded branch tips by patch content, correct stale local-only statuses and link the exact joined run from the review packet. If main advances, repeat the joined check on the new candidate.
