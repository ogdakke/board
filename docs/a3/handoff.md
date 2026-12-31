# A3 — native shared authorization policy

**Status:** real pure native Blood implementation, independently tested without
a real login, database, HTTP transport or integrated mutation/stream. No
capability is registered or advertised by this lane. Source:
[src/auth/policy/policy.blood](../../src/auth/policy/policy.blood). Consumes
C1 Blood v0.0.26, C3 v1 in main (swarm/c3
`812687913a99ac17c005970a1d4b0deb7ddd3091`), C2 v1 (swarm/c2
`a3d8810ecedb0db4ae7eff35de9049c0826414bc`), C4 and C8 policy references.
No root manifest/package changes or new dependencies.

## API and trusted boundary

`plasma.auth.policy` is a pure policy module. All inputs are internal
typed, authoritative values; **never deserialize a request into AuthContext,
Principal, Credential, Target, Channel, Lease or DelegationRequest**.
AuthContext must be assembled by the trusted verifier and C4 repository on
the actual authorized transaction with trusted configured audience, current
DB clock, a unique transaction/request identifier, and current authoritative
rows. Unavailable verifier/database/snapshot is AUTH_UNAVAILABLE; missing
credentials AUTH_REQUIRED; never downgrade to anonymous. Credential,
principal and actual transport must agree (browser human session only,
MCP HTTP Board bearer only, stdio/CLI explicit local/Board credential).
Exact expected audience, IDs/kinds, current trusted user/credential/grant/
membership/service binding, expiry at equality, revocation and known scopes
are revalidated before target authorization. For Human the current user is
mandatory but a global action need not have an existing membership. An
inactive or missing human workspace membership hides tenant data; inactive
delegating membership revokes the agent credential. Service identities
must have exact same workspace/actor grant and viewer/member role.

- `revalidate(ctx) -> Option<AuthError>`: preliminary auth revalidation
  ONLY, no target decision. Callers still need authorize on actual target.
- `authorize(ctx, operation, target) -> Decision` with `.Allowed(Permit)`
  or `.Denied(AuthError)`: conservative explicit C3 matrix, literal
  scope/role intersection, channel visibility and delegation allowlist,
  exact actor self, and additional operation-specific trusted predicates.
- `authorize_event(ctx, operation, target, underlying_operation) -> Decision`:
  **delivery** authorization for events/list/replay/stream with an actual
  known C8 event-to-read mapping. Stream admission via ordinary authorize
  cannot produce delivery proof; denied events must be suppressed without
  payload/type/count. No unregistered event/read operation.
- `request_binding(ctx,operation,target) -> Option<PermitBinding>`: named
  transaction/request/actor/operation/workspace/channel/object and ordered
  reference IDs for consuming an already authorized decision. The binding
  itself has no authority.
- `consume_permit(move permit,binding) -> Option<ActorAttribution>`:
  consumes the opaque internal permit and checks its exact binding.
  Attribution is derived from verified actor/credential/grant and never
  caller-provided identity. Treat it as audit metadata, not a credential.
- `consume_event_permit(move permit,binding,read_operation)`: accepts only
  a fresh event-delivery permit with exact underlying read. It refuses stream
  admission permits; ordinary consume refuses delivery permits.
- `error_code/http_status`: redacted logical errors. Map through H1/C6
  to external redacted responses; hidden/foreign/missing always NOT_FOUND.
  Internal credential reasons share generic external 401 handling.

Example (inside actual transaction after resolving all records):

```blood
let context = /* C3 verifier + current C4 transaction facts */
let target = /* C4 scoped resolved target, refs, role/claim facts */
let .Allowed(permit) = plasma.auth.policy.authorize(context,"message.reply",target) else {
    // rollback/deny; no data/event publication
    return
}
let .Some(binding) = plasma.auth.policy.request_binding(context,"message.reply",target) else { return }
let .Some(attribution) = plasma.auth.policy.consume_permit(move permit,binding) else { return }
// Actual C2 mutation using the same scope, request refs and transaction.
// C4/E1 commit and event append atomically with that mutation.
```

Permits have private fields and exact binding; do not cache, serialize,
clone or accept them from a caller. The application must recompute policy
inside each actual authorization/mutation transaction; the policy module
does not acquire locks, verify SQL projections or enforce the caller's
transaction lifecycle. Every fresh event delivery must establish current
auth state and linearize at final pre-write check. A3 cannot revoke bytes
already sent. Reads/ranges/search/inbox and pagination must filter
at the authoritative storage query **before** calculating counts,
snippets, sort/pagination/cursors; do not rely on filtering a paginated
result afterwards.

## Target facts and scope requirements

Target.workspace_id is the explicit request scope and
resolved_workspace_id is the same actual DB row's scope. Target.channel_id
and channel are checked against each other and workspace. Channel policy
checks the *current* human/agent owner user membership or explicit service
actor access for restricted channels. Owners/admins never silently bypass
restricted access. All additional referenced object IDs are separately
resolved and current visibility checked (including real channel when
channel-bound). Cross-workspace, hidden or missing references deny with
NOT_FOUND. The repository must resolve every actual parent/reference; do
not omit a channel just to satisfy the optional field.
Target.exists and visible are trusted resolved facts (e.g. deleted object,
hidden attachment parent); never accept client flags.

Workspace listing evaluates each candidate workspace independently;
workspace-level metadata/admission is not permission to reveal channel
data. For channel/thread/message/task lists or search, authorize the
workspace/channel admission and policy-filter the actual rows, applying
individual target read decisions as appropriate. Actual content operations
require a resolved channel; object operations require the actual object ID.
Create workspace, session revoke-self and installed-guide skills.read are
global operations, reject tenant target fields, and cannot authorize
arbitrary resources. Skills read requires actual installed guide visibility
and authorization, not a private file URI. A3 does not read manifests/files.
For creation, target scope is the actual authorized parent channel/workspace,
not a fictitious newly created row.

- Self edit/delete/inbox/attachment actions require exact verified actor
  ID, never on-behalf ancestry or display handle. Upload uses the verified
  prospective pending-owner binding. Browser revoke-self is conservative:
  current own session credential only.
- Membership change/remove requires actual target role, proposed role and
  active owner count in the same transaction. Admin cannot alter another
  admin/owner or promote to admin/owner; owner role transfer is explicit
  dedicated operation; last-owner removal/demotion conflicts. Actual
  owner transfer/invitation/account bootstrap invariants and CAS belong
  to A2/C4/B1. C2 task management requires task owner (resolved user) or
  authorized admin/owner; C3's human-only cap still applies.
- Claim assignment exact actor. Renew/release/complete require current
  claimed state, actual matching lease actor, positive epoch, verified
  current proof, and transaction now strictly before expiry. Stale proof
  is conflict, other actor forbidden. Claim-ready and expired claims
  still need C2 atomic claim/reclaim checks and digest CAS by D1/B4.
  Lease.proof_verified is set only by trusted current transaction after
  actual proof comparison; NEVER a client flag or stale lease snapshot.
- LabelWriteKind mandatory for label writes: never system-owned writes;
  author-only needs actual edit-self/message scope or moderate role/scope.
  C2 owns canonical validation of requested label keys and mapping of
  mixed label operations; never classify author/system labels as ordinary.
- Grant create and credential issue require DelegationRequest with current
  target human membership or explicit active service identity, requested
  actor/scopes/expiry, resolved explicit channel rows. Grantor credential
  scopes, role and recipient role jointly cap every scope (no wildcard,
  no delegated human-management scopes). An admin may create/manage
  another user's grants or a viewer/member service grant; ordinary members
  own only their grants. Explicit channels must be accessible to both
  issuer and actual recipient policy. Absent allowlist permits only
  otherwise-accessible channels on every subsequent action.
  Credential issue additionally binds current stored grant ID/workspace/
  actor/owner, active/expiry and scope/channel subset and may not extend
  grant expiry. Revoke binds current stored grant ID/workspace/owner
  or service authority. A4 must enforce durable grant/credential writes,
  configured TTL maxima, identity/actor mint uniqueness, one-time token
  return, digest and revocation atomically; policy permit is not token.
- Historical A3 baseline denied proposed lifecycle operations until a reviewed
  extension. The B4 task lifecycle operation set is now documented in the
  [C3 v1.1 lifecycle supplement](../c3/task-lifecycle-v1.1.md); valid live
  holder proof is required for fail/block_claimed, and task management
  remains human owner/admin policy. The original N058 denial was only an
  unknown-operation assertion before B4. This note does not authorize other
  unknown operations, scopes or roles.

## Verification

Run the exact checked-in native implementation against C3 acceptance
fixtures and independent edge cases as a separate temporary package:

```sh
sh tests/a3/run.sh
```

Generator reads tests/c3/fixtures.json, emits actual Blood tests, compiles
and runs production policy.blood byte-for-byte, then builds native binary.
No Python policy simulator or fake domain backend. C3 fixture defaults omit
some logical IDs; generator supplies synthetic resolved object IDs and
a ready task for P023, and removes tenant target fields for global P030
skills. P002 verifies full delegated attribution. None of the synthetic
actors/credentials are user's real values. Tests also cover denied
foreign references, visibility before scope errors, owner restricted access,
service access separation, exact audience/transport, grant expiry and
binding, owner demotion/removal, stale claims, role and scope issuance
bounds, explicit channel checks, and permit/event binding mismatch.
C3's 28 other cross-lane scenarios are **not** claimed as integrated.
The policy portions of A016–A019/A021–A024/A025/A028 are independently
exercised; real provider verification, CAS race, ACL revocation delivery,
search query count filtering, API/CLI/stdio, and integrated Q4 remain
next-stage work.

CI registration: run `sh tests/a3/run.sh` after C3 is in main. C1 native
compiler is sufficient; no network, pkg dependencies, provider credentials
or persistent state. Root check/test/build pass after source merge. Root
lint currently includes existing M1 unwired ports; A3 adds no correctness
warnings. Keep all actual integration warnings tracked, not silenced.
