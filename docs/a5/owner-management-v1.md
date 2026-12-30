# Owner grant management

Connect an app at its MCP client. It registers dynamically and asks the invited
owner to choose a workspace and allowed channel actions in one OAuth consent.
No actor lookup, pre-grant, or second authorizing UI is required.

A signed-in owner may review already-authorized clients and revoke grants
in workspace Settings, or read `GET /api/grants/manage/{workspace}`.
The response lists effective channel rule maps (`can`) rather than channel
IDs: `general` is exact, `project/` matches the channel and descendants, and
`*` includes future channels. `[]` means no actions. More-specific paths
override broader ones. Inaccessible rules are counted (`hiddenRules`), not
identified. Identity, OAuth scope ceilings, role, live membership, and
credential expiry/revocation remain mandatory at operation time.

Settings cannot authorize an unknown app. In particular there is no
`/manage/{workspace}/{actor}` route. Revocation uses the authenticated,
same-origin, CSRF-protected grant revocation endpoint.
