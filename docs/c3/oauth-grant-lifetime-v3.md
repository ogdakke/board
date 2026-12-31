# OAuth grant lifetime (schema V10)

New human-approved MCP agent enrollments have no calendar expiry. Existing
grants (including their refresh families) remain bounded by their originally
approved expiry. An explicit new approval is required to change this authority;
a migration or token exchange must never reinterpret older consent as indefinite.

The grant discriminator is explicit and persisted. V10 adds a boolean
`persistent` column, default false, to both delegations and OAuth refresh
families. For persistent delegations the former required expiry column has a
canonical zero physical value and the effective expiry is SQL NULL. Historical
V3 family constraints bind the physical activation anchor to the exchange time
plus at most thirty days. That anchor remains an integrity field in persistent
families, not an effective expiry. No artificial maximum date is used. Every
effective expiry query must respect the discriminator. A persistent grant can
only be human-owned and agent-bound, never service-owned. Manual finite grants
retain their original validated TTL.

Authorization codes expire within five minutes and access tokens within one
hour; finite grants can shorten those lifetimes. Refresh tokens rotate on
every successful exchange, and replay revokes the family. Tokens remain subject
to the exact client, resource, audience, scopes, grant, actor, current workspace
membership and channel permissions. Revocation of the grant or refresh family,
loss of membership, and applicable actor/permission changes prevent continuing
access. No refresh flow expands previously approved authority.

V1–V9 migration scripts and fingerprints remain unchanged. V10 is additive;
historical rows default to finite without a data rewrite. V9 binaries must reject
a V10 database rather than reinterpret the new discriminator.
