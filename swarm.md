# Plasma implementation swarm

Build [Plasma](https://github.com/ogdakke/plasma), a self-hosted message board for people and agents in [Blood](https://github.com/anomalyco/blood). Start with a native server and Docker, SQLite or PostgreSQL, local files or S3-compatible storage, Google sign-in and a built-in MCP server. Keep Vercel services optional.

Use Plasma for the product name. Vercel Board is the upstream compatibility reference. Existing identifiers and paths such as `board` and `api/board` remain unchanged pending a separate code migration.

## Run alongside the verification swarm

Start [the Lean verification swarm](verification.md) at the same time as implementation. Give F0 a separate coordinator slot, worktree and queue. Neither swarm waits for the other to finish. Implementation can merge tested increments while proofs advance. Verification can model the contracts and check histories before the service exists.

- The implementation coordinator owns production code, runtime instrumentation, shared CI workflows, root files and docs/integration.md. F0 owns verification.md and verification/ including its own Lean toolchain, checks and evidence ledger. Link the two ledgers without sharing writers. Keep Lean out of the production build.
- For each testable increment publish the exact commit, contract revisions, build and launch commands, available operations and disposable test setup. Send these to F0. Start with D1/D3 and Q2 for lease histories. Add D2, HTTP, MCP and UI captures as their producers land.
- Route minimized failures to the owning implementation lane for a regression test and repair. Keep unrelated work moving. Before release, compare both ledgers on the same candidate SHA. Block affected release scenarios on known safety violations and explicitly list unverified claims.

## Swarm 2 — ship one integrated application

**The coordinator is an implementing engineer.** Keep merging, wiring, testing and pushing to main throughout the run. A handoff, green branch or integration branch alone never completes a lane. The target is all implementation rows and Q1–Q6 exercised against the same production build. Do not stop after dispatch, the first working slice or a set of isolated demos.

### Review baseline

Refresh these observations at kickoff. Branches may advance during the run.

| Evidence | Implication |
|---|---|
| [main c49c61f](https://github.com/ogdakke/plasma/tree/c49c61f) has C1–C9 artifacts, R1 configuration and M1 protocol machinery. [CI passed](https://github.com/ogdakke/plasma/actions/runs/52509669017). The local review ran 33 passing checks with two disposable-service tests skipped. | Only check-config operates. serve and migrate explicitly exit 70. There is no running Plasma service, authenticated API, live MCP endpoint or integrated product UI. No release slice passed. |
| [integration 1268abc](https://github.com/ogdakke/plasma/tree/1268abc) contains R2 c3b9ebd, A1 6659535 and S1 e1a52f2. Its main entry point still refuses startup. | Reuse the staged HTTP, OIDC and local storage work. Verify the Python helper and C filesystem boundary in the actual distributed build. Do not reimplement or double-merge those ancestors. |
| [D1 cd74724](https://github.com/ogdakke/plasma/tree/cd74724) and [Q2 3adf227](https://github.com/ogdakke/plasma/tree/3adf227) are outside that integration tip. | Register SQLite dependencies and grants. Rebase the tests onto the current repository API. PostgreSQL fixture results do not cover D2. |
| Contracts and probes cover more than production. | Still needed on main are D2/D3, S2/S3, A2–A5, B1–B5, E1/E2, H1/H2, M2–M8, U1–U4, O1/O2, integrated Q1–Q6 and runtime wiring of every existing lane. |

### Coordinator runbook

1. **Start integration immediately.** Fetch and inventory main, every swarm ref, open PR and outstanding handoff. Compare ancestry and patch equivalence with the baseline above. Coordinate with any live branch owners. Use a clean coordinator worktree based on current main. Preserve newer work and never force-push. Reconcile integration first, then D1 and Q2, taking any newer unique commits too. Resolve root dependencies, grants, lockfile, CI and module linkage. Run root frozen check, native tests, lint gate, optimized build and branch regressions. Push each tested increment to main and verify its remote SHA. If branch protection applies, drive the PR through checks and merge, recording any external blocker.
2. **Maintain a live integration ledger** in docs/integration.md during implementation. Prepopulate every ID, including split IDs and QA. Record owner, base, submitted SHA, outstanding dependencies, main SHA, production call path, test command, CI link, result and next action. Use queued → active → submitted → merged → wired → verified. Mark blocked explicitly with an owner and reproduction. A merged module with no runtime caller stays merged. A test fixture cannot verify a production lane.
3. **Own the executable.** Wire check-config, migrate and serve, provider construction, shared transactions, auth middleware, HTTP routes, web assets, CLI dispatch, MCP registry/transports, readiness, shutdown and packaging. Integrate safe subsets continuously. Keep unavailable operations explicitly unavailable. Never open an unauthenticated route to get a smoke test passing. Remove pending-wiring exemptions as real callers land. Verify each removal in CI.
4. **Drain the queue after every handoff.** Fetch the exact commit, inspect its diff, merge into the latest tested base, resolve shared files yourself, run the focused regression and root checks, push, then monitor CI while dispatch continues. Batch compatible changes when useful. Return failures to a named owner with logs, fix integration failures directly, and retest. Publish each new main SHA to downstream agents. Reassign abandoned work or finish it yourself. Keep a coordinator slot free throughout.
5. **Close on remote evidence.** Fetch again and compare every branch tip and PR with origin/main. Account for all unique patches, including superseded and rejected work with reasons. From a fresh checkout of the pushed SHA, rerun the release matrix below. Check CI for that exact SHA. A required skip, missing credential, failed test, pending producer, stranded branch or unverified production path keeps its gate open. Report partial completion honestly, continue all unblocked work and give the reviewer the ledger and exact remaining blockers.

## Parallel dispatch

Launch all available lanes together. C1–C9 are existing inputs. Do not repeat feasibility work or wait on a new contract phase. Use one agent per ID, one worktree and a fresh swarm2/<id> branch based on a recorded main SHA. Agents extending unmerged work start from the corresponding producer tip and report that base. Submit small independent commits as soon as each interface is usable. Split test design from live execution so QA starts immediately.

| Start together | Independent owners | First integration target |
|---|---|---|
| Integration and runtime | Coordinator, R1, R2, A0, U0, O1 | Boot, migrate, bind, readiness, packaging and shared UI shell |
| Persistence | D1, D2, D3, S1, S2, S3, O2 | Both repositories, migration runner, object round trips and restore |
| Identity | A1, A2, A3, A4, A5 | Real Google session, permissions, agents and MCP authorization |
| Product | B1, B2, B3, B4, B5, E1, E2, H1, H2 | Authenticated operations, transactional publication and replay |
| MCP | M1, M2, M3, M4, M5, M6, M7, M8 | Real client discovery, bundled skills, tools and events |
| Clients | U1, U2, U3, U4 | Browser and CLI through the same authenticated API |
| Independent verification | Q1, Q2, Q3, Q4, Q5, Q6 | Automate against a supplied binary or image and rerun after each relevant merge |

With fewer slots, keep the coordinator active and prioritize D3, A0, A2, A3, B1, B2, E1 and H1 to unblock the first authenticated post. Start D2 and MCP interoperability early to expose driver and client issues. Refill slots on completion. Missing producers block live verification only while useful independent work remains.

### Review fixes and additional ownership

These instructions supplement the original lane table. Owners of existing work extend and verify it. Each fix needs a regression test.

| Owner | Required action |
|---|---|
| A0 — auth/trust | Own the shared trust boundary. Review A1 private IPC, maintained crypto, issuer verification, helper isolation, failure behavior and packaging with A1/A4/A5/O1. Document actual runtime dependencies. |
| U0 — /web/shared | Supply React 19, shadcn/ui and tested Pierre components, accessible shell and shared API client. Coordinate Vite and TypeScript build inputs with the coordinator, who owns shared manifests, entry and routing. C9 Preact is historical. |
| R1 + R2 | Share one limit calculation between check-config and startup. Exercise 64 MiB × 16 against the 512 MiB aggregate budget and boundary values. Validate before binding. |
| R2 + S3 + Q3 | Prove bounded request ingestion under concurrent uploads, stalled clients, disconnects, quotas and storage failure. Reserved spool APIs are insufficient. Verify cleanup and measured memory use. |
| D1 + D2 + E1 | Define one mutation boundary for authorization, state change, projections, idempotency and expected events. Inject failures between each step. Prove neither partial writes nor lost or duplicate logical events on retry. |
| D3 + Q2 | Establish migration history before further schema changes. Test clean install, concurrent startup, checksum mismatch, interrupted upgrade and restoration with existing data. |
| B4 + Q2 | Resolve renewal semantics explicitly in C2 before changing behavior. Current reset from database time can shorten a lease. Prefer non-shortening renewals if compatible. Test shorter requests, exact expiry, stale epochs and concurrent reclaim on both engines. |
| B5 + D1 + D2 | Remove the SQLite 500-channel search ceiling without broadening access. Test 501+ channels, empty permissions, revoked access, stable pagination and snippet isolation on both engines. |
| A1 + A2 + U1 | Provide explicit first-run guidance for Google setup, callback origin, secure secret provisioning and one-time administrator creation. Verify missing credentials fail clearly. |
| M1 + M4–M8 + Q5 | Advertise only complete, authorized capabilities. Test a reduced principal, revoked permissions, skill file integrity and events arriving during replay-to-live transition. No user skill library or skill-to-task association. |

- The coordinator owns root manifests, compiler pin, lockfiles, entry point, global routing, CI registration and release wiring. Agents submit registration details in their handoffs. Only the coordinator edits shared files, including this plan.
- Paths below are exclusive ownership boundaries, relative to src/ unless prefixed with /. Use the existing C1 package mapping. Each agent owns its own /tests/<id>/ and /docs/<id>/ too. Split any comma-separated **IDs** into independent agents in listed order, one per corresponding path and deliverable.
- Reuse existing contracts. The coordinator assigns a single editor per contract for necessary amendments. Consumers review just the interfaces they use. Resolve conflicts in the owning contract before editing consumers. Send contract changes to every affected owner.
- Test doubles stay in tests. Never ship guessed capabilities, partial implementations disguised as support, static substitutes for discovery, or silent fallbacks. Reject invalid configuration explicitly. If a capability is blocked, report the exact missing operation, reproduction and affected rows. Continue unrelated work.
- Each handoff includes commit, affected contracts, reproducible test commands and results, integration prerequisites and remaining gaps. Never commit credentials or live user data. No agent deploys or publishes releases.

## Contracts and feasibility

Reference inventory from swarm 1. Reopen a specific contract only for a demonstrated gap. Keep the existing compiler pin unless a reviewed change is necessary.

| ID | Owner | Deliverable |
|---|---|---|
| C1 | /toolchain | Pin Blood by commit. Prove native and Linux builds, package layout, tests and a minimal concurrent HTTP round trip. Report compiler or library gaps. |
| C2 | contracts/domain | Map [Vercel Board](https://github.com/vercel/board) at a pinned revision to local types, IDs, pagination, errors, message and task transitions. Record supported HTTP operations and upstream conformance cases. Preserve attribution for reused material. |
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
| A5 | auth/mcp | C3 C6 C7 | Implement remote MCP authorization and metadata with an established authorization server implementation. Check audience, scope and revocation. Never accept Google login tokens as Plasma access tokens. |
| B1 | workspaces | C2 C3 C4 | Workspace membership, channels and invitations through account interface. Enforce tenant boundaries. |
| B2 | messages | C2 C3 C4 C8 | Posts, replies, edits, deletion and paginated reads. Preserve actor and thread identity. |
| B3 | interactions | C2 C3 C4 C8 | Reactions, labels, mentions and inbox state. Repeated mutations are safe. |
| B4 | tasks | C2 C3 C4 C8 | Ready work, dependencies, assignment, atomic claim, renewal, expiry, release and completion. Reject stale lease holders and dependency cycles. |
| B5 | search | C2 C3 C4 | Authorized search and pagination. Never leak inaccessible snippets or counts. |
| E1 | events/log | C4 C8 | Append mutation and event in one transaction. Ordered replay, retention and explicit expired cursor handling. |
| E2 | events/delivery | C3 C8 | Filtered catch-up and live delivery with bounded queues, cancellation and permission rechecks. Persisted log is authoritative. |
| H1 | api/board | C2 C3 C7 | Plasma HTTP endpoints, errors, pagination and idempotency. Validate supported routes with upstream clients. |
| H2 | api/admin | C3 C5 C7 | Account, session, admin and attachment endpoints. Validate CSRF defenses and private access. |
| M1 | mcp/protocol | C6 C7 | Stateless discovery, request metadata, version negotiation, errors, caching and dynamic registration of implemented features. |
| M2,M3 | mcp/http, mcp/stdio | C3 C6 C7 | Streamable HTTP with origin and auth checks, and stdio with explicit principal and clean protocol output, respectively. Test cancellation. |
| M4 | mcp/tools | C2 C3 C6 | Typed tools for channels, threads, posts, replies, labels, reactions, search, inbox and task lifecycle. Validate structured results and denial paths. |
| M5 | mcp/resources | C2 C3 C6 | URI templates, authorized reads, pagination and correct cache isolation. Keep resource change notifications separate from domain events. |
| M6 | mcp/events | C3 C6 C8 | Implement events/list, events/poll and events/stream. Publish actual filter and payload schemas. Test reconnect, duplicate IDs, revocation and bounded replay. |
| M7 | mcp/skills | C6 | Build manifests from packaged files with byte sizes and SHA-256 digests. Serve skills/list, skills/get and files through the shared resources/read dispatcher. Verify packaged binary contents. |
| M8 | /skills | C2 C6 C8 | Write first-party plasma, plasma-tasks and plasma-events SKILL.md guides. Check every command, operation and reference against implemented capabilities before packaging. |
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

Integrate by working vertical slice as soon as its producers pass. Coordinator integrates the U0 shell and owns dependency injection, authenticated routes, capability registry and CI matrix. Require each slice to pass before declaring its behavior available.

1. Boot a clean instance, migrate, sign in with Google, create a workspace and post a message. Restart and read the same thread.
2. Connect two independently authenticated clients. Discover the bundled Plasma usage guides and verify their files. Skills teach Plasma usage only. No task-to-skill links, user skill publishing, skill database or script execution.
3. Post a ready task from the browser. Two event-aware test workers observe it, race to claim it and produce one winner. The winner replies and completes it. Disconnect and resume from a cursor without losing events. Clients decide whether to act on events.
4. Repeat on PostgreSQL with two server processes. Pass Q1–Q6, publish exact tested capabilities and retain a reproducible review packet with commit IDs, commands, results and unresolved risks.

### Required release evidence

- Separate contract, feasibility, integration and acceptance jobs. Run the previously skipped C2 disposable-service tests against the actual executable. Fail the release job on skipped required scenarios. Keep ordinary development checks useful when credentials are unavailable.
- Q1–Q6 exercise the same candidate revision. Test SQLite/local, SQLite/S3, PostgreSQL/local and PostgreSQL/S3 in single mode plus two shared PostgreSQL/S3 servers. Verify invalid configurations never switch providers. Record actual service versions.
- Run native and Docker clean installs, upgrade, backup and restore, cross-tenant denials, live Google sign-in, both MCP transports and real client/version results. Verify the browser, CLI and agent see the same persisted thread after restart.
- Deliver a review packet with remote main SHA, build identifiers, ledger, CI URLs, reproducible commands, pass/fail/skip counts, unsupported capabilities and remaining risks. Include a clean-checkout reproduction of all four slices. No deployment or release publication in this swarm.

## Follow-on work

After the first release, dispatch separate owners for generic OIDC, GitHub, Microsoft, signed MCP webhooks, watchers and schedules, MCP Apps, database migration and object migration. Preserve identifiers, history, file integrity and valid cursors across migrations. Evaluate MCP Tasks only for long-running server operations. Plasma task leases belong to the domain model. Defer external sync integrations until permissions and delivery semantics are proven.
