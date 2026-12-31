# Native Streamable HTTP protocol compatibility

The public `/mcp` endpoint serves the standard 2026-07-28 stateless
revision and the standard 2025-11-25 handshake-based revision. The
protocol version is not an authentication method. Both use the same OAuth
DCR/PKCE, current credential/grant/tenant checks, native tool registry,
parameter validation, transaction authorization and bounded transport.
There is no vendor-specific OAuth client, adapter, credential or alternate
authorization route.

- **Modern:** strict version, method and (where required) name header/body
  agreement; mandatory per-request metadata. Discovery lists both supported
  HTTP revisions. Malformed or contradictory modern messages are rejected,
  not retried as legacy.
- **Handshake-based:** the initial normal `initialize` exchanges capability
  metadata and negotiates 2025-11-25. Subsequent POSTs explicitly declare
  that version in `MCP-Protocol-Version`. The only advertised capability is
  the currently authorized tools bundle. Valid `notifications/initialized`
  and cancellation notifications are accepted with an empty HTTP 202; they
  never invoke a tool or cancel another connection. We do not mint optional
  MCP session IDs, keep session credentials, offer server-initiated features
  or support GET SSE or DELETE session termination. No stateful session is
  necessary for this request/response-only subset of the 2025 transport.
- **Responses:** internally validate the same modern producer result. Only
  the modern envelope/cache fields are omitted for 2025-11-25; tool
  descriptors, structured content, content list and `isError` are already
  shared by both revisions. HTTP `Cache-Control: no-store` remains in effect.

The standard references are
[2026-07-28 versioning and compatibility](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning),
[2025-11-25 lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
and [2025-11-25 Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).
The existing F8 model concerns the pinned modern C6 registry/authorization
projection; its historical modern-only proofs/fixtures do not establish the
new handshake boundary. Native signed M2 transport tests and the pinned
official TypeScript SDK exercise that boundary independently, including
cross-era confusion attempts, scope/channel rejection, revocation,
and idempotent native writes across SQLite and PostgreSQL.
