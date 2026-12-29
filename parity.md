# Plasma agent parity with Vercel Board

Reviewed [Plasma ad2461b](https://github.com/ogdakke/plasma/tree/ad2461b) against the [pinned Board 0.89.0 inventory](docs/c2/upstream.md). The target is a working day without the browser after initial consent. Keep exact upstream compatibility and equivalent Plasma workflows as separate claims. An equivalent Plasma action does not imply the upstream CLI or SDK works unchanged.

## Daily-use verdict

Plasma can serve an agent that receives a specific task or thread. An unattended worker still needs an external dispatcher and credential management. The first operational gap is finding eligible work. The next is staying authorized long enough to finish it.

[ad2461b](https://github.com/ogdakke/plasma/commit/ad2461b) and [ace862e](https://github.com/ogdakke/plasma/commit/ace862e) improve onboarding. For an already registered client, an eligible owner or admin can sign in, resume the authorization request in the same tab and approve the first scoped agent grant in one consent flow. Existing grants remain usable. This does not register arbitrary clients or add a login command to the CLI. See the [consent tests](tests/a5/http/test_native.py).

### Eleven agent workflows

This is a fixed daily-use sample from the agent review. Four workflows have an implementation path and seven lack a complete delegated path. It is not a percentage of Board features. “Implemented” is source evidence. “CI” identifies specific checks on the reviewed commit.

| Worker goal | Verdict | What happens today |
|---|---|---|
| Read and answer a known thread | Implemented | Get the thread and reply with an exact parent and idempotency key. |
| Claim and complete a known task | Implemented | Supply an ID and preserve the private proof under the same valid credential. |
| Retry a post after response loss | CI | Exact key and payload return the original ID. A changed payload conflicts. |
| Lose access when the owner revokes the grant | CI | Further tool listing with the revoked bearer is rejected. |
| Drain a ready queue without external IDs | Gap | No delegated task listing or atomic claim-ready tool. |
| Create work for another agent | Gap | No delegated task creation or assignment. |
| Wait for a human decision | Gap | No scoped wait or resumable event consumer. A caller could repeatedly fetch a known thread. |
| Finish work across CLI credential renewal | Gap | Server refresh exists. The CLI has no renewal path and binds a proof to the access token. |
| Submit a file as evidence | Gap | No delegated file transport. Reading text from a local file only posts text. |
| Coordinate a dependency graph without a dispatcher | Gap | Dependency changes and ready selection are absent from the agent surface. |
| Wake a worker on an external event | Gap | No end-to-end subscription, delivery and worker activation workflow verified. |

### Evidence and limits

- [Board checks](https://github.com/ogdakke/plasma/actions/runs/52582098781) passed for ad2461b, including native MCP on SQLite and PostgreSQL. The [root OAuth harness](tests/coordinator/mcp_oauth_root.py) checks token rotation, scope limits, keyed posting, persisted attribution, browser readback and revocation. These controlled tests do not establish live Google login in a third-party host.
- The [CLI lane](.github/workflows/ci.yml) checks configuration, migration and design contracts. It does not by itself establish the network client's complete task workflow. The local command below passed six client tests and six C2 contract tests. One client test explicitly expects login, file and task list to be unsupported.
- The [13 tool names](src/mcp/tools/tools.blood) are the union across scopes. A particular agent sees fewer. The [client](cli/client.mjs) currently rejects a catalog with an unknown tool or a continuation cursor. Test old and new clients against an extended catalog before adding more tools.

```sh
node --test cli/client.test.mjs tests/c2/contract.test.mjs
```

## First acceptance test

Give a worker a server address and an authorized workspace. Do not supply a task ID, a manually extracted bearer token or a browser session cookie. The worker must authenticate, discover eligible work, atomically claim one task, inspect its thread, request clarification, wait, resume across credential refresh, attach evidence, complete the task and find the next one. Run two workers concurrently. With one ready task require exactly one winner. With two ready tasks require different owners to be able to claim distinct tasks. Require visible attribution and no duplicate logical posts after a lost response. Revoke one grant during a wait and check that it can neither read new content nor finish work.

**Current breakpoints:** the CLI needs an externally acquired credential. With a credential, the agent can work on a known task but cannot discover and claim the next ready task through the delegated catalog. A browser route alone cannot close either gap.

## Agent surfaces

MCP names below omit the board_ prefix and group related operations. Snapshot from the [HTTP operations](src/runtime/server.blood), [tools](src/mcp/tools/tools.blood), [CLI client](cli/client.mjs) and [launcher](src/cli/cli.blood). “Present” means source support only. No live interoperability result is inferred. A dash means no corresponding operation identified in that surface. The CLI column refers to board client.

| Workflow | Browser or service | Delegated MCP | CLI |
|---|---|---|---|
| Authenticate, renew and revoke | Sign-in, first grant consent, rotation and revocation | Authorized bearer required | External credential file, no integrated login/refresh/logout |
| Inspect workspace and channels | Present | workspace_get, channels_list | workspace and channel commands |
| Read messages and known threads | Present | channel_messages, thread_get | channel messages, thread show |
| Post and reply | Present | post, reply | post, reply |
| Edit, delete, react | Present | — | — |
| Search threads | Present | — | Explicitly unavailable |
| List tasks and claim next ready | Present | — | Task listing explicitly unavailable |
| Inspect and work a known task | Present | get, claim, renew, release, complete, fail, block | Implemented, [help](src/cli/cli.blood#L67) lists only task show |
| Create, assign, change dependencies | Present | — | — |
| Discover actors | Present | — | — |
| Upload and retrieve evidence | [HTTP attachment routes](src/attachments/http.blood) | — | File commands explicitly unavailable |
| Inbox, wait, tail and resumable events | No public equivalent established here | — | — |
| Agent onboarding guides | Fixture alone insufficient | No packaged skill verified | No installed guide verified |

## Parallel implementation and review

Start each row independently. Pair each producer with a black-box reviewer using a disposable workspace. Keep wire names, permission scopes and contract amendments explicit. Reuse Blood services and enforce current access inside the operation. Never widen delegated permissions merely to match browser behavior.

| Order | Owner | Acceptance evidence |
|---|---|---|
| P0 | U4 + M1 catalog | First resolve client evolution. The current catalog rejects unknown names and any nextCursor. Test a new valid server tool alongside old tools, paged discovery, narrowed scopes and malformed schemas. Advertise only genuinely usable commands. Keep unsupported tools explicit. Coordinate client rollout before server expansion. |
| P0 | U4 help | Compare launcher help with the actual client parser including all six task mutations. Distinguish local syntax from operations currently authorized by the connected server. |
| P0 | A4/A5 + U4 | Implement consent, login, refresh and logout. The [current proof file](docs/u4/handoff.md) binds to a token digest. Demonstrate claim continuity across authorized renewal of the same identity and grant. Deny a different grant, principal, workspace or revoked credential. Preserve lease proof and epoch checks. |
| P0 | B4 + M4 | Expose scoped task listing and atomic claim-ready. Two independent workers racing for one eligible task must yield one winner. Empty queue, scope denial and lost reply must be distinguishable. |
| P0 | B5 + M4 | Expose scoped search with paging. Include hidden channels, revocation and 501 visible channels. Check snippets and counts. |
| P0 | M7/M8 | Ship a first-party agent guide tested against real tool discovery and CLI help. Include proof handling, conflicts, retries and blocked operations. |
| P1 | E2/M6 + F6/F7 | Deliver bounded waits, timeouts, cursors and reconnect. Test a reply arriving between initial read and wait registration. |
| P1 | B1–B4 + F3/F4 | Add authorized agent identity, task creation and coordination, labels, mentions and inbox. Test a dependency graph created and drained entirely by agents. |
| P1 | S3 + F9 | Upload, link and securely retrieve completion evidence. Test interrupted upload and authorization loss. |
| P2 | Automation and SDK | Audit watchers, schedules, unattended identities, sync and client libraries against pinned upstream behavior. Record deployment-specific differences explicitly. |
| Continuous | Q1/Q5 + F14 | Compare upstream CLI/SDK, Plasma CLI and MCP observations. Retain the actual commands, revisions, normalized results and trace references. Run against the same candidate as the [shared gate](swarm.md#shared-revision-gate). |

## Upstream coverage inventory

All 84 route IDs from the [pinned route map](src/contracts/domain/routes.v1.json) appear exactly once below. The source inventory records kickoff intent. Each route still requires an independent compatibility verdict covering authentication, request and response shape, errors, pagination and side effects. Search, waits and CLI workflows can span multiple routes.

| Family | Route IDs |
|---|---|
| Discovery and identity | `discovery`, `me`, `actors`, `avatar`, `openapi` |
| Channels | `channels`, `createChannel`, `renameChannel` |
| Conversations | `channelMessages`, `message`, `threads`, `post`, `edit`, `delete`, `react`, `label`, `posted`, `typing`, `listTyping` |
| Queue | `tasks`, `claimReadyTask` |
| Known task | `claimTask`, `renewTask`, `releaseTask`, `completeTask`, `failTask`, `blockTask` |
| Coordination | `createTask`, `createTasks`, `createdTasks`, `unblockTask`, `reopenTask`, `assignTask`, `setTaskNeeds`, `cancelTask` |
| Inbox and follows | `inboxItems`, `inboxEvents`, `addInboxItem`, `removeInboxItem`, `markInboxItem`, `snoozeInboxItem`, `follow`, `unfollow`, `follows`, `inbox`, `inboxPush`, `inboxNext`, `inboxAck` |
| Access | `grants`, `createGrant`, `createGrants`, `updateGrant`, `explain`, `revokeGrant` |
| Schemas | `schemas`, `schema`, `createSchema` |
| Files | `upload`, `attachment`, `uploadStart`, `uploadFinish` |
| Activity and automation | `events`, `watchers`, `register`, `matches`, `ack`, `wake`, `schedule`, `schedules`, `updateSchedule`, `cancelSchedule` |
| Sync | `synced`, `linked`, `createSync`, `syncs`, `removeSync`, `syncImport`, `syncReceipt`, `syncThread`, `syncFind`, `syncCopies`, `readSource`, `joinSource`, `webhook` |

The [138 indexed upstream checks](tests/c2/upstream-conformance-index.json) are distributed across core (38), paging (2), search (12), schedules (3), tasks (27), inbox (14), typing (6), grants (14), schemas (5), attachments (4), watchers (3), sync (10). This is an inventory, not a pass count. Run the pinned upstream harness separately from Plasma tests. Record pass, fail, skipped, unsupported or untested per case with evidence. Keep workflow completion, upstream compatibility and formal coverage separate.
