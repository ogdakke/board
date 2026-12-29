# A5 durable OAuth refresh v3 — implementation handoff

This version extends the pinned [MCP 2026-07-28 authorization profile](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) with
OAuth refresh_token rotation per [RFC 9700 §4.14](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14) and [RFC 8707](https://www.rfc-editor.org/rfc/rfc8707.html), using Authlib 1.10.0's maintained
RefreshTokenGrant and BearerTokenGenerator. Authorization code, mandatory
S256 PKCE, exact registered redirect, RFC 9207 issuer, RFC 8414 and RFC
9728 metadata, and exact RFC 8707 MCP audience are unchanged. No dynamic
registration, token introspection, Google token acceptance, or offline_access
resource scope is advertised. The authorization metadata supports
authorization_code and refresh_token. A public client remains pre-registered
and requires the explicit invited human consent/active A4 grant.

The consent proof purpose is now board-mcp-consent-v2; the browser page
explicitly discloses refresh up to 30 days or earlier grant end. A new
code's native transactional save creates an issuer-bound v3 refresh marker.
A pending v2 code has no marker and may not acquire refresh permission
retroactively. The first successful exchange atomically consumes the code,
writes its access credential, and initializes generation zero plus an
absolute family expiry min(current grant expiry, exchange + 30 days).
Subsequent refreshes never extend that deadline. Each access token is at
most one hour and bounded by the current grant and family expiry.

Only SHA256(board-mcp:refresh NUL || opaque handle) is persisted.
Refresh family inherits immutable code client/grant/workspace/actor/kind/
owner/audience/scopes and stores issuer, fixed expiry, current generation,
revocation. The native global writer checks the exact stored token, client,
live grant, generation, expiry, original scopes, and bindings; CAS consumes
old generation and writes new generation, access credential and linkage in
the same physical transaction. Authlib's revoke_old_credential acknowledges
that CAS; it does not perform an independent mutation. Result only after
the enclosing native durable commit. Unknown commit discards response;
retry of a known consumed handle revokes the family. Unknown handle or
wrong client/resource cannot revoke another family. Revoking a family by
refresh or access token, known reuse, or code replay revokes all linked
credentials and advances auth epoch atomically; client disable revokes all
client families/access. A revoked/expired grant, inactive owner, service
or client, or changed scope ceiling denies renewal. Current channel ACL
and A4 domain policy are still revalidated in every operation; no token
is permission to a channel independently of that current decision.

Refresh accepts form-encoded grant_type, client_id, refresh_token, optional
scope (exact original set only) and optional resource. An omitted resource
is inferred only from the exact stored family and canonical MCP config;
a provided mismatch fails. New refresh handles are not access bearers.
No raw refresh/access/code or approval is stored or logged. Authlib's
authorization-code and refresh grant DEBUG loggers are disabled.

Immutable D3 migration v1 and v2 SQL/catalog/checksums are unchanged. V3
adds three tables only (no rewriting pre-existing records):
* mcp_oauth_refresh_families
* mcp_oauth_refresh_tokens
* mcp_oauth_refresh_access

Independent disposable actual SQLite/PostgreSQL 18.7 TLS/SCRAM fingerprint
calculation (tests/a5/refresh/migration_fingerprints.py) verifies frozen v1/v2
catalog before v3. SQLite checksum
46cce120d69900dc1abc683e7563c0210d4b43219053e86a99d06281a034889f,
catalog 7c2452e7f47be01a3d76bd7e141c6f9a78ea1f982aebb0cf44f1804ef4694d2c
(54 rows). PostgreSQL checksum
289fe41526b20b8a8af292f9b04c904c17e0ba672e2948eaf484681d499bd720,
catalog 54c6b3a0b372eee7bc849c8f55066d4cbbc77c2dfe482e4ec43e2cfbe72ae751
(1,211 rows). Readiness requires exact v3 marker and migration guard.
Older v2 binaries refuse v3; deployment requires a separately approved
maintenance migration, no blind downgrade.

Authlib actual Python disposable wire tests 20/20 passed, including rotation,
replay and concurrent winner/loser, no-resource bound renewal, wrong-client/
resource/scope denial, fixed expiry, revoke and legacy code no-refresh.
Actual native combined candidate CI 52555340339 passed SQLite 10/10 and
PostgreSQL 11/11, including real commit failure with no returned token and
safe retry. Native A5 HTTP tests passed 5/5 on each engine. Both actual
native v1→v2→v3 D3 crash/upgrade gates passed (same run). See
`docs/c4/refresh-migration-v3.md`. Test-only commit-time failure uses deferred
FK violation (SQLite) and deferred trigger terminating own PG backend during
COMMIT; no product failure hook.

Actual optimized joined TCP CI 52557091380 passed PostgreSQL 169/169 and
SQLite 167/167 controls, including rotating MCP bearer authorization,
concurrent reuse and all linked access revocation, exact metadata,
PKCE, explicit human consent, unknown Google subject/same email/bootstrap
replay, invite one-use/wrong subject/revocation, inactive account and stale
session, signed-out valid CSRF denial plus unchanged domain/event counts,
cross-tenant isolation, wrong Host/Origin, safe public static shell, traversal,
and public unauthenticated API controls. Upstream Google transport is
synthetic with actual signature verification and native durable authorization.
Combined admission limiter actual TCP 10/10 and optimized native root
check/test/strict lint/build passed. These runs refer to the product tree
before subsequent independent M3/U4 source integration; final joined
same-revision gates remain distinct. The live preview and ingress are
intentionally unchanged by this source patch; real deployment and official
client interoperability are separate gates.
