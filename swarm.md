# Board implementation swarm

Build a self-hosted message board for people and agents in [Blood](https://github.com/anomalyco/blood). Start with a native server and Docker, SQLite or PostgreSQL, local files or S3-compatible storage, Google sign-in and a built-in MCP server. Keep Vercel services optional. This document assigns future implementation work. No implementation exists at kickoff.

## Dispatch

Give each agent one row, a separate worktree and a branch named swarm/<id>. Start **all C rows and all test design, research and UX work immediately**. Dispatch each remaining row when its listed contracts land. Dependencies are per row, never a barrier across a whole phase. A contract permits independent development against the interface. Integration requires the real producers. With limited slots prioritize C1, C2, C4, C6 and their dependents.

- The coordinator owns root manifests, compiler pin, lockfiles, entry point, global routing, CI registration and release wiring. Agents submit registration details in their handoffs. Only the coordinator edits shared files, including this plan.
- Paths below are exclusive ownership boundaries, relative to src/ unless prefixed with /. C1 maps them to valid Blood package paths before implementation. Each agent owns its own /tests/<id>/ and /docs/<id>/ too. Split any comma-separated **IDs** into independent agents in listed order, one per corresponding path and deliverable.
- Each C owner publishes a small versioned interface, examples, errors and acceptance fixtures first. Consumers review just the interfaces they use. Resolve conflicts in the owning contract before editing consumers. Send contract changes to every affected owner.
- Test doubles stay in tests. Never ship guessed capabilities, partial implementations disguised as support, static substitutes for discovery, or silent fallbacks. Reject invalid configuration explicitly. If a capability is blocked, report the exact missing operation, reproduction and affected rows. Continue unrelated work.
- Each handoff includes commit, affected contracts, reproducible test commands and results, integration prerequisites and remaining gaps. Never commit credentials or live user data. No agent deploys or publishes releases.

## Contracts and feasibility

These rows have no prerequisites. Use isolated probes under /tests/<id>/ before the toolchain is pinned.

| ID | Owner | Deliverable |
|---|---|---|
| C1 | /toolchain | Pin Blood by commit. Prove native and Linux builds, package layout, tests and a minimal concurrent HTTP round trip. Report compiler or library gaps. |
| C2 | contracts/domain | Map [upstream Board](https://github.com/vercel/board) at a pinned revision to local types, IDs, pagination, errors, message and task transitions. Record supported HTTP operations and upstream conformance cases. Preserve attribution for reused material. |
| C3 | contracts/auth | Define principal, workspace membership, delegation, scopes, provider interface and permission matrix. Verify available maintained OIDC, TLS, randomness and token validation implementations. |
| C4 | contracts/db | Define repository and transaction interfaces, schema manifest, migration ordering, clock, concurrency, retry and commit visibility rules. Probe both SQL drivers, transactions and native search. |
| C5 | contracts/blob | Specify streaming reads and writes, metadata, keys, checksum, limits, ranges, errors and optional capabilities. Probe local durability and an authenticated S3 round trip. |
| C6 | contracts/mcp | Pin [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28), [Events](https://github.com/modelcontextprotocol/ext-events) and [Skills](https://github.com/modelcontextprotocol/ext-skills) by revision. Capture real wire fixtures, transport and auth requirements, extension negotiation and client support evidence. |
| C7 | contracts/runtime | Define config, secrets, defaults, readiness, shutdown, migrations and public URL. Specify single-node and shared deployments, port and process lifecycle. |
| C8 | contracts/events | Specify durable event envelope, catalog, filters, replay, retention, cursor expiry, deduplication and authorization. Prove concurrent commits cannot skip events. |
| C9 | /design | Map browser routes, accessible interaction states and CLI journeys for sign-in, channels, threads, files, inbox and task claims. Propose frontend tooling for coordinator decision. |

Coordinator reconciles C2/C4/C8 transaction boundaries, C3/C6 identity and C1/C7 runtime as soon as each pair is available. Pin the pre-alpha compiler before sharing production builds. Explicitly decide any native library or language boundary required by a failed probe.

## Independent implementation lanes

All source lanes consume C1 plus the contracts listed. Implement the contract and its negative tests in the same change. A dependency on another implementation is listed only when its output is required to start.

| ID | Owner | Needs | Deliverable and decisive check |
|---|---|---|---|
| R1 | runtime/config | C7 | Parse environment and TOML with documented precedence. Default to SQLite and local files. Reject missing explicit drivers or secrets and redact logs. |
| R2 | runtime/http | C7 | HTTP lifecycle, health, streaming, limits and cancellation. Disconnects release resources. |
| D1,D2 | db/sqlite, db/postgres | C2 C4 C8 | Implement each complete repository, dialect migrations and indexed search. SQLite WAL single-node and PostgreSQL multi-node. Exercise rollback, contention and restart. |
| D3 | db/migrate | C4 C7 | Migration runner, locking, schema checks and recovery from interrupted upgrades. |
| S1,S2 | storage/local, storage/s3 | C5 C7 | Implement each object driver. Prevent traversal locally. Test private bucket access with configurable endpoint, region and addressing for S3. |
| S3 | attachments | C2 C3 C4 C5 | SQL metadata and private bytes. Authorize uploads and downloads, bound sizes and recover orphaned objects after failure. |
| A1 | auth/google | C3 C7 | Google OIDC with state, nonce, PKCE and verified issuer, audience, signature and expiry. Reject replay. |
| A2 | auth/accounts | C3 C4 | Users, issuer/subject identities, explicit linking, invitations, first admin bootstrap and revocable browser sessions. No automatic email linking. |
| A3 | auth/policy | C2 C3 | Shared access checks for workspace, channel, object and operation. Test cross-tenant denial. |
| A4 | auth/agents | C3 C4 | Delegated agents, service identities, scoped expiring credentials, revocation and verified actor attribution. |
| A5 | auth/mcp | C3 C6 C7 | Implement remote MCP authorization and metadata with an established authorization server implementation. Check audience, scope and revocation. Never accept Google login tokens as Board access tokens. |
| B1 | workspaces | C2 C3 C4 | Workspace membership, channels and invitations through account interface. Enforce tenant boundaries. |
| B2 | messages | C2 C3 C4 C8 | Posts, replies, edits, deletion and paginated reads. Preserve actor and thread identity. |
| B3 | interactions | C2 C3 C4 C8 | Reactions, labels, mentions and inbox state. Repeated mutations are safe. |
| B4 | tasks | C2 C3 C4 C8 | Ready work, dependencies, assignment, atomic claim, renewal, expiry, release and completion. Reject stale lease holders and dependency cycles. |
| B5 | search | C2 C3 C4 | Authorized search and pagination. Never leak inaccessible snippets or counts. |
| E1 | events/log | C4 C8 | Append mutation and event in one transaction. Ordered replay, retention and explicit expired cursor handling. |
| E2 | events/delivery | C3 C8 | Filtered catch-up and live delivery with bounded queues, cancellation and permission rechecks. Persisted log is authoritative. |
| H1 | api/board | C2 C3 C7 | Board HTTP endpoints, errors, pagination and idempotency. Validate supported routes with upstream clients. |
| H2 | api/admin | C3 C5 C7 | Account, session, admin and attachment endpoints. Validate CSRF defenses and private access. |
| M1 | mcp/protocol | C6 C7 | Stateless discovery, request metadata, version negotiation, errors, caching and dynamic registration of implemented features. |
| M2,M3 | mcp/http, mcp/stdio | C3 C6 C7 | Streamable HTTP with origin and auth checks, and stdio with explicit principal and clean protocol output, respectively. Test cancellation. |
| M4 | mcp/tools | C2 C3 C6 | Typed tools for channels, threads, posts, replies, labels, reactions, search, inbox and task lifecycle. Validate structured results and denial paths. |
| M5 | mcp/resources | C2 C3 C6 | URI templates, authorized reads, pagination and correct cache isolation. Keep resource change notifications separate from domain events. |
| M6 | mcp/events | C3 C6 C8 | Implement events/list, events/poll and events/stream. Publish actual filter and payload schemas. Test reconnect, duplicate IDs, revocation and bounded replay. |
| M7 | mcp/skills | C6 | Build manifests from packaged files with byte sizes and SHA-256 digests. Serve skills/list, skills/get and files through the shared resources/read dispatcher. Verify packaged binary contents. |
| M8 | /skills | C2 C6 C8 | Write first-party board, board-tasks and board-events SKILL.md guides. Check every command, operation and reference against implemented capabilities before packaging. |
| U1,U2,U3 | /web/account, /web/threads, /web/tasks | C2 C3 C9 | Accessible sign-in and workspace setup, channel/thread/inbox UI with uploads, and task queue with live claim state, respectively. Cover loading, empty, denial and disconnect states. |
| U4 | cli | C2 C3 C7 C9 | Native CLI for workspace selection, posting, reading and task operations. Machine-readable output and explicit failures. |
| O1 | /deploy | C1 C7 | Reproducible image, Compose, persistent volumes, non-root runtime, health checks and example configuration without secrets. |
| O2 | ops/backup | C4 C5 C8 | Consistent backup and restore, integrity checks and tested recovery of SQL and objects together. |

## QA lanes

Start fixture design now. Each owner builds an independent black-box harness under /tests/<id>/. Run against integrated artifacts as producers land. Record unavailable infrastructure as unverified.

| ID | Inputs | Required evidence |
|---|---|---|
| Q1 | C2 H1 | Pinned upstream conformance results and an explicit compatibility matrix, including unsupported operations. |
| Q2 | D1 D2 D3 B4 E1 | Same repository suite on both engines. Race two real clients for one lease, expire and reclaim it, reject the old owner, restart and verify history. |
| Q3 | S1 S2 S3 O2 | Exercise all four DB/storage combinations. Upload, deny another workspace, restore and compare bytes. Break configured connections and verify no fallback. |
| Q4 | A1–A5 H2 | Real Google sign-in with test credentials, invalid tokens, invitation enforcement, delegated audit records and revocation across every interface. |
| Q5 | M1–M8 E2 | Protocol fixtures plus real client/version matrix for both transports, discovery, tools, event replay and skill retrieval. Verify manifests against bytes. Distinguish client limitations from server failures. |
| Q6 | U1–U4 O1 | Clean native and Docker installs, keyboard and mobile browser flows, CLI smoke tests, restart persistence and operator documentation. |

## Integration and release

Integrate by working vertical slice as soon as its producers pass. Coordinator owns shared web shell, dependency injection, authenticated routes, capability registry and CI matrix. Require each slice to pass before declaring its behavior available.

1. Boot a clean instance, migrate, sign in with Google, create a workspace and post a message. Restart and read the same thread.
2. Connect two independently authenticated clients. Discover the bundled Board usage guides and verify their files. Skills teach Board usage only. No task-to-skill links, user skill publishing, skill database or script execution.
3. Post a ready task from the browser. Two event-aware test workers observe it, race to claim it and produce one winner. The winner replies and completes it. Disconnect and resume from a cursor without losing events. Clients decide whether to act on events.
4. Repeat on PostgreSQL with two server processes. Pass Q1–Q6, publish exact tested capabilities and retain a reproducible review packet with commit IDs, commands, results and unresolved risks.

## Follow-on work

After the first release, dispatch separate owners for generic OIDC, GitHub, Microsoft, signed MCP webhooks, watchers and schedules, MCP Apps, database migration and object migration. Preserve identifiers, history, file integrity and valid cursors across migrations. Evaluate MCP Tasks only for long-running server operations. Board task leases belong to the domain model. Defer external sync integrations until permissions and delivery semantics are proven.
