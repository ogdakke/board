# B4 native task domain handoff

The implementation uses real D1 workspace read/write transactions and the A2/A3
browser principal. HTTP must run its existing unsafe authentication (origin
and CSRF) and pass a fresh trusted request id. There is no client-created
principal, permit, state, task owner or epoch override.

## API

- `create(p,rid,ws,CreateTarget.New{channel,text}|.Existing(id),needs_ids,assigned,key)`
  -> `CreateResult{task,replayed,claim}`. `create_with_claim(..., InitialClaim)`
  optionally creates and claims within the same transaction. Existing-root conversion additionally
  requires edit-self or moderation. New root emits message.created and
  task.created in one transaction. Task and post share post.create idempotency
  namespace; exact semantic digest, current replay visibility, no cached proof.
- `read(p,rid,ws,id)`, `list(p,rid,ws,Filter{channel,state,owner,by,assigned},after,limit)`.
  Filter channel is exact path, or none for all visible channels; default
  state open. Returned internal `TaskCursor{ms,id}` **must** be sealed and
  bound at H1 to current principal, credential, workspace and normalized
  filter set. List returns oldest first; next_after may be a tail position.
  Projection includes task root text, creation/version/revision, effective
  state, epoch, assigned actor, visible dependency IDs and safe claim
  `{actor,until_ms}` only while live. Use current effective task state when
  synthesizing the system-owned board.task label on ordinary message GET.
- `claim(p,rid,ws,id,lease_ms,caller_token)`, `claim_ready(...,channel,lease_ms,caller_token)`:
  return `ClaimResult{task,token,epoch}` (or null for ready polling). HTTP
  should convert validated finite lease seconds to bounded whole milliseconds,
  default 900 seconds, inclusive 30..3600 seconds. A caller token must be
  canonical A0 random32 base64url (43 chars). Generate one if absent. Do not
  store or log token; UI stores held proof only locally and sends exact epoch
  + token on followup. Exact current owner + token replay returns same
  claim without another event; assignment-first ready selection.
- `work(...,id,epoch,token,Work.Renew(ms)|Release|Complete(result?)|Fail(reason)|Block{reason,kind})`.
  Requires exact live actor/epoch/digest, verified by constant-time A0 before
  fresh A3 permit and exact D1 CAS. Renew uses max(current until, DB now +
  requested lease), no new event/version if unchanged. At now >= until
  an exact authorized current proof seals expiry and returns claim_lost only
  after known commit (state, floor and one task.expired event atomically).
  Wrong actor/epoch/token and invalid request do not mutate; commit unknown
  returns unavailable. Successful finish clears proof.
- `manage(...,id,Manage.Assign(actor?)|Needs(ids)|Cancel(reason)|Block{reason,kind}|Unblock|Reopen)`.
  Requires actual human task owner or current authorized admin, uses
  current scope. Nonterminal assignment does not transfer a live lease.
  Canceled task remains terminal; dependent stays waiting. Completion marks
  every eligible waiting dependent ready and emits one task.ready event in
  the same transaction. Dependency graph walk is bounded and fails closed.
- Trusted runtime-only `expire_due_workspace(ws,limit)`: scope-owned
  housekeeping (not public API). Runtime enumerates actual workspace IDs
  and schedules bounded batches. One exact expiry event with system actor.
  Even without scheduler, read/claim/management respect effective expiration.
- B2 trusted hooks: call `before_root_delete(scope,id,actor)` after actual
  B2 delete permit and revision check, before D1 tombstone, and
  `after_root_edit(scope,id,actor,user_id)` after authorized edit/search/
  mention changes but before E1 finish; both inside same Scope, add
  `plasma.tasks.Error` to B2 effect row. No raw proof persisted/returned.
  Delete cancels and fences open task before tombstone; non-owner task root
  edit sets blocked/edited and fences current claim.

Map task domain errors to C2 (invalid_request/invalid_needs 400,
not_found 404, already_a_task/task_claimed/task_waiting/task_blocked/
task_finished/task_assigned/claim_lost 409, corruption redacted 500).
Do not conflate hidden/absent. Preserve A2/A3/DB/unknown commit mapping.

## Cross-lane integration

- B2 invokes both hooks within its own authorized transaction. Root message
  and thread summary views obtain the optional task projection within the same
  read snapshot. The H1 board.task label is based on effective task state.
- B3 task-root mentions use existing normalized text, visible actors,
  mention replacement and event producers in the create transaction. Task
  inbox items preserve prior mention/thread unread data, carry
  unreadTask=assigned|ready, and emit the recipient-only inbox.changed event.
  Human recipient eligibility is checked again inside the writer.
- A4 verified delegated bearer access can invoke read_delegated,
  claim_delegated and work_delegated. The transaction revalidates the
  trusted verified access and actual scoped grant using A4, then uses the
  same exact B4 fence and policy as browser work. Agent/service assignment
  requires an active delegated grant with task:read and task:work, restricted
  channel visibility and current human/agent/service authority.
- H1 routes 22013–22026: GET /workspaces/{workspace}/tasks; POST /tasks, /tasks/claim,
  /tasks/{id}/claim, /renew, /release, /complete, /fail,
  /block, /unblock, /reopen, /assign, /needs,
  /cancel (relative to workspace and task prefix). Browser-only authorization, origin and CSRF. C2 lease seconds
  currently must be integral (30–3600; default 900). Claim proof is returned
  once for create+claim and on explicit exact claim/recovery only; ordinary
  message/task reads expose safe actor/until, never token/digest. List cursor
  sealed against authenticated actor, credential, workspace and filter.
- Remaining explicit unsupported operations: task batch creation,
  label/needs/latest/subtree filtering, handle-to-actor filter resolution,
  assignedBy/needsBy historical attribution (v1 has no storage for it),
  agent recipient inbox notification, delegated ready polling/list, bearer
  HTTP/MCP dispatch, arbitrary claim-ready filters/wait, new-root attachments
  and noSync/blocks. PostgreSQL authorized lock/dialect port must be validated
  independently against actual D2; this branch is the native SQLite slice.
  No deploy. All SQL changes preserve immutable D1 v1 migration.

## Tests

`A2_PYTHON=/absolute/a1/venv/bin/python BLOOD_JOBS=1 sh tests/b4/run.sh`
builds actual module sources with pinned Blood 0.0.26 and native SQLite,
signed A2 synthetic Google transport. Python subprocesses run real native
processes; SQL is only fixture setup/negative race/failure assertions. No
mocked authorization or simulated database state.

The optional test-only isolated clock fixture (B4_TEST_CLOCK=1 sh tests/b4/run.sh) rewrites only the workspace wall-time sample in a temporary copied repository; the DB transaction, committed monotonic floor, CAS and actual signed authorization remain native. It does not expose a production clock override. It verifies backwards samples, invalid/wrong proof nonmutation, rollback on event failure, deferred-FK COMMIT failure surfaced as uncertainty, exact once expiry and stale old generation.
