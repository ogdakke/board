# Owner-scoped OAuth grant management v1 (C3 additive browser projection)

Existing C3/A4 grant creation, owner binding, current policy revalidation,
audit events and revocation semantics are unchanged. This introduces no
schema migration, client registration, token issuance, or grant expansion.
The registered OAuth client remains operator-provisioned separately; the
owner must explicitly select a channel, the existing reviewed scope and TTL,
and approve each grant and OAuth consent separately.

## Exact read-only authority

`GET /api/grants/manage/{workspace}` lists at most 100 current owner-bound
registered agent clients and 100 own OAuth-related grants, active first.
`GET /api/grants/manage/{workspace}/{actor}` additionally recognizes only
that exact opaque registered active unbound agent locator; global unbound
clients are never enumerated. Unknown and foreign-bound actor locators have
the same empty-match behavior without foreign identity, grant or counts.
No query params or body; no caller-provided identity. Routes are signed-in
browser session only, current active workspace **owner** required (not admin,
member or viewer). Exact `workspace.read` policy and current session,
membership and role are checked within the same scoped database snapshot
before executing scoped metadata projections. Workspace mismatches and hidden
workspaces are denied by C3. Responses are no-store, bounded, and contain no
credential rows, token/digest, session identifiers, owner user ID, redirect
URI, private channel ID or message data.

Registered clients are scoped before ordering/LIMIT via historical exclusive
actor binding (all grants, including revoked/expired). An unbound client can
be recognized by exact locator only if active agent/client and no foreign
historical binding. No unbound listing, no anonymous or non-owner discovery.
Client display name and scopes come from verified durable server metadata,
never a URL label. Own grants include actor/grant ID, original scopes, expiry,
state (active/expired/revoked), and count of restricted channels, or null
for an existing unrestricted grant. This metadata never asserts independent
channel permission or live OAuth access; C3 and A5 enforce current auth.
Boolean `moreClients`/`moreGrants` indicate truncation only of authorized rows; an exact eligible locator is prioritized before the bound-client limit.

## Explicit write and UI

Settings checks owner management before rendering; no actor or grant metadata
is shown to a denied non-owner; an explicit denial after refresh clears retained grant details. The user may select a known owner-bound client
or explicitly verify the operator's exact locator. Create remains the existing
`POST /api/grants/create`, signed cookie, exact Origin, synchronizer CSRF,
explicit selected channel IDs, fixed `board:read`, 30-day deadline, confirmation.
Server C3 first-binding and grant constraints remain authoritative; no client
identity silently attached from link. A grant does not issue a token. Existing
`POST /api/grants/revoke` authority/auditing and immediately enforced live
revocation are reused, including owner confirmation. Existing self-revocation
semantics for C3 non-owner principals are not changed by the owner-only list.
Ambiguous mutation results are never automatically retried; refresh the safe
management projection to see current durable state. Retained grants are
visible after reload including revoked history. No private API response is
logged or stored in browser local/session storage.

The actual native TCP diagnostic extends `tests/coordinator/mcp_oauth_root.py`
with signed owner's exact locator, missing/unknown/foreign locator privacy,
no global unbound list, active non-owner denial, stale revoked identity,
foreign workspace binding via actual signed grant issuance, own list/revoke
retention, and existing full OAuth token/refresh/revoke checks. Both actual
SQLite and PostgreSQL18.7 TLS/SCRAM disposable fixtures are required; do not
claim production deployment or user-data evidence from these tests.
