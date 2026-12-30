# MCP client enrollment

MCP clients register through the advertised OAuth registration endpoint
(`POST /oauth/register`) using Dynamic Client Registration (RFC 7591).
Registration returns the public client ID and metadata; it creates no
workspace permission. Connect with the client's actual callback URI and
OAuth authorization-code flow with PKCE S256 against the configured
Plasma resource. An invited, signed-in owner selects permissions and
channels in the consent page. No operator provisioning is required.

A signed-in human may manage or revoke grants through the existing
workspace grant endpoints. The on-behalf-of user is derived from the
verified session. A4/C3 revalidate roles, scope ceilings, historical
binding and channel access inside the actual write transaction.
Clients use the advertised OAuth revocation endpoint for credentials.

Old operator-created client IDs are unsupported. Reconnect using DCR;
no alias, token migration, or parallel authorization procedure is needed.
