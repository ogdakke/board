# Operator enrollment (reconstructed)

The local operator commands require the same verified schema/provider guard as other maintenance operations. Pipe one bounded JSON document on stdin (maximum 32 KiB). Do not provide Google or S3 credentials as part of these commands. No operator endpoint is exposed on HTTP.

`mcp-client-provision`:

```json
{"clientId":"executor-personal","displayName":"Executor personal","redirectUris":["https://client.example/oauth/callback"],"scopes":["board:read"]}
```

The example redirect is a placeholder, not a verified Executor redirect. Use the actual registered client callback verbatim; no wildcard/dynamic registration. Exact HTTPS callback or explicit http://127.0.0.1:PORT/path development callback only. URI queries, credential userinfo, fragments, percent-encoded paths, whitespace, and duplicate redirects are rejected. Client and fresh unbound agent are created atomically. Output contains the clientId and fresh actorId only; no token, grant, human, membership, or automatic workspace access.

A signed-in human may use POST `/api/grants/create` with exact origin/cookie/CSRF and JSON `{workspaceId, actorId, scopes, channelIds?, ttlMs}`. The on-behalf-of user is derived from the verified session, never supplied by the requester. A4/C3 revalidate the viewer/member/owner roles, scope ceiling, historical binding and channel access inside the actual write transaction. Initial binding requires current admin/owner; later self-grant authority is bounded by the existing policy. POST `/api/grants/revoke` with `{workspaceId, grantId}` performs A4 same-transaction revocation. A4 returns grant snapshot metadata but no token. The OAuth flow separately requires explicit consent and PKCE S256 against the exact registered redirect, grant, resource and scope ceiling.

`mcp-client-disable`: `{"clientId":"executor-personal"}`. This disables the exact client and revokes its associated durable Board OAuth credentials atomically; revoked/disabled are never silently re-enabled. No browser route exposes the operator command. On a failure or unknown commit do not retry blindly; inspect the database through the trusted operator workflow first.

This recovery is a new reconstruction, not the bitwise original lost F2 commit. Synthetic signed provider and actual DB fixture only; no production enrollment or live OAuth provider is used.
