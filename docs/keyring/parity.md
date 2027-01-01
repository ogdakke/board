# Keyring narrowing parity

Notes for `swarm/candidate-keyring-2` and `swarm/candidate-keyring-3`.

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

## Grant writes at the changed patterns (implemented in candidate-keyring-3)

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

### Implemented shape in Plasma

1. `Target.grant_write: Option<GrantWrite>` carries the `changed`, `revoked`
   and stored `spots` lists, computed inside the same authoritative transaction
   from the stored grant and the validated proposal. Board-grant writes now use
   explicit `grant.board_create`, `grant.board_update` and `grant.board_revoke`
   operations; `workspace.update` stays `.Everywhere`. A missing grant target
   refuses even without narrowing. Agent `grant.create`/`grant.revoke` carry the
   same metadata, with empty pattern sets keeping the conservative
   manage-everywhere refusal.
2. `Needs.GrantWrite` requires `manage` at every changed/revoked pattern and at
   every more-specific stored or narrowing rule under one, for both the caller's
   `x-board-can` and the caller's stored `caller`/`own` access (owner keeps the
   existing Board owner bypass; restricted principals still need stored reach).
   Empty pattern sets keep the strict `can_everywhere(c, "manage")` gate.
3. Existing grant authority, membership, `everyone` admission and lockout checks
   are unchanged; `grant.list` still requires `manage` at `*`, `credential.issue`
   and `workspace.update` stay `.Everywhere`, and grant principals still reject
   OIDC issuer kinds (no such issuer grant is admitted).

### Tests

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
