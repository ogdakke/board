# B4 D2 native PostgreSQL task route handoff

The actual combined native executable (pinned Blood 0.0.26, maintained
libpq 17.12, pinned PostgreSQL 18.7 TLS/SCRAM fixture) was built and run
against both SQLite and PostgreSQL. Exact combined local source:
`36967cc`. D2 source was the coordinator checkpoint b57311d family,
with B4/A4/expiry branches and explicit port commit f102b14. No service
mock, no live deployment; H1 handlers and signed synthetic A1 OAuth
transport ran in independent processes. Observer verified disposable
PostgreSQL data_directory.

- SQLite H1 5/5 PASS, 10.792 s.
- PostgreSQL H1 9/9 PASS, 36.877 s, including all previous actual H1 route,
  visibility, invitation, reaction and mention locking regressions, plus
  task projection, idempotency, exact proof and nonshortening renew,
  dependency-readiness event and root deletion fencing. Four simultaneous
  native PG task claims produced exactly one winner/event; a deferred FK
  constraint failed actual COMMIT for expiry sealing, mapped to 503 and
  left prior state/no expiry event. Subsequent known-committed definitive
  denial sealed ready state and exactly one expiry event; re-claim
  incremented epoch and stale old proof was denied.
- Existing isolated SQLite fixture separately verified the two decision
  clock samples, backwards-sample nonrevival, native statement rollback
  and uncertain COMMIT, 8/8 PASS (ac639dc). No formal/model or full
  cross-dialect equivalence claim from these tests alone.

## Lock ordering and scope

Browser task writes take global identity read barrier before credential,
actor, user FOR SHARE and workspace stream_heads FOR UPDATE. The
conservative identity barrier is necessary for assignment validation and
inbox recipients whose identities are not known before workspace lookup.
B2 root-delete hook uses the same barrier because it may clear another
actor's inbox badge. No inverse workspace-to-global write lock. Trusted
A4 delegated writes take `plasma.auth.agents.auth_locks(v)` (private
verified credential/actor/owner identity) before workspace revalidation and
the same task operation permit. Runtime-only expiry housekeeping uses a
distinct maintenance writer (global identity read barrier -> workspace
mutex), no public credential-less route and no global identity mutation.

D1 task SQL uses dialect-native boolean values and null-safe CAS, including
the immediate-before-CAS clock sample. No v1 schema/migration edits.

## Boundaries

Browser PostgreSQL task routes above verified. Direct delegated B4
read/claim/work on PostgreSQL not exercised by this H1-only fixture;
direct A4/B4 actual native SQLite tests pass, A4 PostgreSQL grant/lifecycle
gate separately owned. Runtime registration/capabilities and real
merged-root listener/provider verification must happen before production
exposure. No MCP task route or browser bearer transport claim. Existing
B4 unsupported route/filter/metadata limits in handoff remain unchanged.
