# Keyring narrowing parity

Notes for `swarm/candidate-keyring-2` and the proposed grant-write follow-up.

## Implemented in this slice

- `schema.read` now maps to the `Nothing` narrowing need (`src/auth/policy/narrow.blood`).
  Board `schemas.ts:50-60` lets any admitted caller list and get schemas; only
  `createSchema` requires `manage` at `*` (`schemas.ts:63`), which Plasma keeps
  as the conservative `.Everywhere` arm for `schema.create`.
  Tests cover HTTP with `x-board-can: general=read` (`tests/keyring/test_http_profiles.py`)
  and MCP profile reads over the channel-scoped grant (`tests/keyring/test_mcp_profiles.py`).
- `policy.blood` now has one `OP_RULES` table (65 operations). Both
  `operations()` and `rule()` derive from it, and the native test checks that
  every table operation has an explicit `needs()` arm. This also restores the
  three operations that the previous hand-written list omitted:
  `search`, `channel.access.update` and `task.dependency.edit`.

## Proposed follow-up (design only, not implemented): grant writes at the changed patterns

### Current behavior and gap

`grant.create`, `grant.revoke` and `workspace.update` (used by the board-grant
routes) currently map to `.Everywhere`, so a narrowed caller is allowed only
when it has `manage` in every rule and at `*`. Board instead judges grant writes
against the patterns the write actually changes:

- `packages/board/src/api/routes.ts:1582`: listing grants needs `manage` at
  `*`; changing one needs `manage` at each pattern its `can` names.
- `packages/board/src/server/trust.ts:478-490` and `:510-512` (`createGrant`),
  `:323-368` (`updateGrant`), `:578-591` (`revokeGrant`): constructs the
  changed/revoked grant and calls `judge`/`mayGrant`.
- `packages/board/src/server/access.ts:501-528` (`checkGrantChange`): the
  caller needs `manage` at every touched pattern by both `caller` and `own`,
  and at every more specific spot under it by `own`. A removal/revoke is
  judged against the grant's prior `can` (reach alone). Adding a widened `can`
  also runs the `everyone` admission check; a write that removes the caller's
  own last `manage` is a lockout unless `lockMeOut` is set.
- `packages/board/src/server/trust.ts:315` and `:492`: naming an OIDC issuer
  needs `manage` everywhere, not only at the changed patterns.

### Proposed shape in Plasma

1. Carry the changed and revoked patterns on the policy `Target` for grant
   write operations (for example a `GrantWrite` field with `changed` and
   `revoked` pattern lists, computed inside the same authoritative transaction
   from the stored grant and the proposed `can`). `workspace.update` remains
   `.Everywhere` unless target metadata marks it as a board-grant write; grant
   writes that currently reuse `workspace.update` can either carry that
   metadata or move to explicit grant-write operations.
2. Add a `needs()` variant for patterned grant writes. For every pattern in
   the changed/revoked sets, require `can_gives(c, "manage", pattern)`. For
   additions or `can` changes also require that no more-specific rule under a
   changed pattern is outside the caller's narrowed `manage` reach (mirroring
   `own` in `checkGrantChange`). An OIDC issuer addition keeps the stricter
   `can_everywhere(c, "manage")` requirement.
3. Keep the existing grant authority, membership, admission, `everyone` and
   lockout checks. This change only replaces the blanket `.Everywhere` gate
   for grant writes; it must not let a narrowed caller grant beyond its own
   `x-board-can`, bypass `grant.list`'s `manage` at `*`, or weaken
   `credential.issue` (which stays at its current conservative arm until a
   separate Board/Plasma parity decision).

### Proposed tests before implementation

- HTTP `/api/grants` (agent grants): narrowed `general=manage` can create a
  grant whose `can` is only `general`; creating one that names `hidden` or
  `*` is refused; revoking/updating a grant shaped `general` is allowed, and
  adding `hidden` is refused.
- Board grant routes (`/workspaces/{workspace}/grants` and `/batch`): the same
  pattern-scoped allow/deny cases for create, update, revoke and batch; list
  still requires `manage` at `*`; an OIDC-issuer grant still requires manage
  everywhere.
- Lockout and `everyone` admission parity: removal/revoke is judged by the old
  grant's patterns; widening the `everyone` rule where the caller lacks the
  permission is refused; `lockMeOut` works only where the caller may manage.
- Subtree pattern cases (`general/`, `general/sub`, `*`) and both SQLite and
  PostgreSQL, including a narrowed principal profile as well as the base
  principal.
