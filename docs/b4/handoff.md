# B4 native task domain handoff

The implementation uses real D1 workspace read/write transactions and the A2/A3
browser principal. HTTP must run its existing unsafe authentication (origin
and CSRF) and pass a fresh trusted request id. There is no client-created
principal, permit, state, task owner or epoch override.

## API

- `create(p,rid,ws,CreateTarget.New{channel,text}|.Existing(id),needs_ids,assigned,key)`
  -> `CreateResult{task,replayed}`. Existing-root conversion additionally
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
  return claim_lost, without mutating. Successful finish clears proof.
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
  `board.tasks.Error` to B2 effect row. No raw proof persisted/returned.
  Delete cancels and fences open task before tombstone; non-owner task root
  edit sets blocked/edited and fences current claim.

Map task domain errors to C2 (invalid_request/invalid_needs 400,
not_found 404, already_a_task/task_claimed/task_waiting/task_blocked/
task_finished/task_assigned/claim_lost 409, corruption redacted 500).
Do not conflate hidden/absent. Preserve A2/A3/DB/unknown commit mapping.

## Boundaries still to integrate

Only actual browser principal implemented in this slice. Agent assignment /
delegated work must use A4 current scoped actor authority rather than treating
a registered global actor as valid. Current assignment deliberately accepts
active member/admin/owner **human** actors only, exact channel visibility.
Delegated extension can reuse transaction-internal helpers with A4 trusted
context + channel policy. H1 worker registrations and existing browser
wire adapter must be verified before session capabilities advertise.
No batch creation, label/needs/latest filter, assignedBy/needsBy historical
attribution storage, task inbox producer or delegated HTTP/MCP exposure
claimed (v1 table does not store explicit assignedBy/needsBy). Existing
B3 mention resolution/inbox integration for task-root creation is a separate
cross-lane hook, not fabricated in this slice. No deploy. All SQL changes
preserve the immutable D1 v1 schema.

## Tests

`A2_PYTHON=/absolute/a1/venv/bin/python BLOOD_JOBS=1 sh tests/b4/run.sh`
builds actual module sources with pinned Blood 0.0.26 and native SQLite,
signed A2 synthetic Google transport. Python subprocesses run real native
processes; SQL is only fixture setup/negative race/failure assertions. No
mocked authorization or simulated database state.
