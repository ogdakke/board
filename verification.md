# Plasma verification swarm

Companion to [swarm.md](swarm.md). Live proof and capture evidence, with limitations and exact pins: [verification/ledger.md](verification/ledger.md). The remaining text is the startup design and acceptance plan. Work has begun; current status and exact results are kept in the ledger, not inferred from this plan. Require a working production path before claiming implementation evidence.

## Next swarm — verify the same revision that ships

Follow the [shared revision gate in swarm.md](swarm.md#shared-revision-gate). F0 is responsible for landing verification work on main through the shared queue, checking the landed contents and producing an independent verdict on the exact candidate S. Do not stop at a passing verify/f0 branch. Launch all available lanes alongside the product swarm.

### Review findings

- [Main 505a5ec](https://github.com/ogdakke/plasma/tree/505a5ec/verification) passed [Lean CI](https://github.com/ogdakke/plasma/actions/runs/52524305937) with 90 audited declarations, F1 lease and F5 commit models, sequential replay and bounded exploration of 13 actions through depth four. The quick gate reads stored SQLite evidence. It does not rerun the current product to obtain that evidence.
- [F0 0943414](https://github.com/ogdakke/plasma/tree/0943414/verification) reports 281 audited declarations, dependency proofs, bounded concurrent history checks, stronger expiry semantics and independent challenges. Reproduce these on main. Check individual statements, assumptions and counterexamples rather than targeting a declaration count.
- Historical lower-level SQLite traces include clock advancement on a failed compare-and-set and reclaim without an explicit expiry event. Preserve these as observations. Require domain-level evidence before claiming contract compliance. Distinguish actor from principal, valid initial states from reachable states and a legal commit envelope from the legality of its proposed mutation.
- New PostgreSQL captures and F3 authorization proofs appeared on separate branches. Neither establishes service-level authorization or dual-engine conformance. All release scenarios remain open at kickoff.

### Immediate parallel assignments

Each ID has a separate owner and worktree. The full work orders below still apply. Branch names here are relative to verify/. First compare actual contents against f0 and main, including cherry-picked or rewritten work. Do not apply overlapping patches twice.

| Owners | First independent output | Required convergence |
|---|---|---|
| F0 | Reconcile f0, proof inventory, imports, pins, ledgers and contract versions. Submit verification-only increments immediately. | Verify clean build and audit on landed main. Register fresh replay inputs with the CI owner. |
| F1, F2, F5 | Review f1-sealed-expiry, f2 and commit disposition assumptions respectively. Prove fencing, readiness, and atomicity under the selected contracts. | Connect persisted expiry, dependency transitions and known versus uncertain outcomes to B4/E1 observations. |
| F3, F4 | Review [f3 at 81c0d9b](https://github.com/ogdakke/plasma/commit/81c0d9b). In parallel derive messaging outcomes from C2, including denied retries and same-key conflicts. | Exercise membership removal, changed visibility, stale revisions and duplicate submissions through A3/B2/H1. |
| F6, F7 | Independently model filtered replay safety and conditional progress. | Exercise E2/M6 disconnect, scope change, revocation and retention overrun with explicit fairness limits. |
| F8, F9 | Start protocol discovery and attachment lifecycle models now. | Compare M1–M8 capability bundles and packaged bytes, then S1–S3 cleanup and private access against the corresponding models. |
| F10, F11, F15 | Separate oracle decoding, f11 history checking and exploration bounds. | Run exact trace schemas against both engines. Reject malformed or incomplete evidence. Report unknown when search is incomplete. |
| F12, F13, F14 | Reconcile f12 and f12-sealed, [f13 at a9c4c23](https://github.com/ogdakke/plasma/commit/a9c4c23), and the actual browser/API flow respectively. | Recapture on S, with separate adapter and service evidence. Start browser messaging now, then add task, CLI and MCP paths as wired. |
| F16 | Reconcile f16 and f16-disposition-independent. Freeze held-out controls independently of oracle authors. | Confirm which defects each proof or runtime check detects. Test omitted obligations explicitly and preserve unexpected acceptances. |

### Fresh evidence gate

1. Keep the fast model audit and historical regression replay. Add a separate capture → replay → witness check in CI. F0 owns scripts under verification/. The product coordinator registers their jobs and supplies immutable artifacts. No writes to the production checkout during capture.
2. Reject a manifest unless product, verification and checkout SHAs all equal S. Verify contract hashes, compiler and Lean pins, binary or image digest, adapter identity and version, scenario, run ID and trace digest against the producer job. Authenticate the artifact provenance through the same CI run. A trace cannot attest to its own origin. Exclude secrets.
3. Start F12 and F13 on isolated SQLite and PostgreSQL instances. Run F14 against the same built service artifacts using separate data. Collect authoritative time observations, invocation and return order, uncertain responses, final readback and committed events. A separate instrumented binary needs a separate evidence label. Never transfer its verdict to a release binary.
4. Check a race, exact expiry, backward sample after committed expiry, same-actor reclaim, stale completion, response loss, rollback and restart. Include independent invalid witnesses and a deliberately broken test variant. Require the mutant to fail for its intended reason. Fail the evidence gate on empty traces, missing mandatory scenarios or unsupported adapters.
5. F0 returns a per-property verdict to the joined CI job with contract, model, proof inventory, assumptions, explored bounds, witness, counterexample and reproducible command as applicable. Preserve inconclusive results. Both coordinators sign off on the same S and artifact hashes using the shared gate. A fix requires new captures on the replacement revision.

## Independent startup and handoff

F0 coordinates this swarm in a separate worktree from the implementation coordinator. Pin the starting contract commit and launch F1–F16 without waiting for a running server. Proof owners start with statements and reachable examples. Harness owners prepare parsers, known-good and deliberately invalid histories, and schedule generators. F16 derives challenge cases independently. Label synthetic histories as model evidence only.

- F0 owns verification.md and verification/ including its Lean package, local CI entry point and verification/ledger.md. Use verify/<id> branches. The implementation coordinator alone edits root workflows, docs/integration.md, shared contracts and product files. Send workflow registration and instrumentation requests to that coordinator. Run verification independently in the meantime.
- Consume immutable producer revisions in disposable checkouts with isolated databases, buckets, ports and credentials. F12 can begin at the SQLite adapter before service startup. F13 and F14 begin live checks per available backend or client. A missing target blocks only its own evidence. Never substitute fixtures for missing production paths.
- Record the product SHA, verification SHA, contract hashes, toolchain pins and replay command together. Send each minimized failure to the product owner with expected and observed behavior. Keep the failing case, rerun against the fix and report results to the implementation coordinator. Resolve disputed semantics jointly before changing the oracle.
- F0 submits tested changes to the single main merge queue and checks the resulting tree. Recheck affected proofs and captures when contracts or producers change. For release, rerun both suites on one agreed main SHA and cross-link the ledgers. Keep proof results separate from implementation coverage.

## What we can certify

Use Lean 4 for a small, executable specification of Plasma's externally observable behavior. Keep the model independent of Blood, SQL, transport code and existing Python fixtures. Link every claim to a versioned contract and have an independent reviewer check that its assumptions match the actual product.

| Evidence | Claim | Limit |
|---|---|---|
| Kernel-checked theorem | Every reachable abstract state or trace satisfies the named property under stated assumptions | A wrong specification can still have a valid proof |
| Bounded exhaustive exploration | All schedules in the published finite domain were checked | No claim beyond those bounds |
| Checked trace refinement | A particular recorded run admits a legal sequential explanation | Other schedules and unobserved internals remain unverified |
| Deployment experiment | A named build passed a particular real-provider, crash or recovery test | No general proof about the provider or platform |

The trusted base includes Lean's kernel and disclosed axioms for proofs, plus the recorder, abstraction map and observation completeness for implementation claims. Assume a validated identity, abstract opaque credentials, functioning database primitives and a trusted time sample at defined boundaries. Test those assumptions independently. Exclude compiler, cryptographic internals, Google, physical storage and network correctness from the theorem claim. Make machine limits explicit. Abstract natural-number counters require separate checks that concrete counters reject overflow.

## Small shared model

F0 publishes the smallest shared types first. Each owner extends a separate module. Start with one workspace, two actors, one task and a logical clock. Generalize the safety theorems over arbitrary valid states and inputs. Use small finite populations only for exploration.

- Model committed state separately from pending operations, returned responses and emitted frames. Distinguish actor from principal. Include membership and authorization epochs, task generations, message revisions, idempotency records, per-workspace committed log positions and retention floors.
- Define an independent relational specification of legal outcomes, including errors and observables. Separately implement a deterministic Lean step function with explicit inputs for time, fresh identifiers and failure choices. Prove soundness against the relation and coverage of required outcomes. Use the same function in the executable oracle.
- Prove initial validity and preservation per operation, then induct over traces. Require reachable examples of both accepted and denied outcomes. A reject-everything model must fail. Include progress obligations for enabled operations. Document any fairness assumptions separately.
- A failed operation may still return observable errors. Compare response status, visible data and effects. Model an ambiguous connection loss as missing knowledge of the outcome. It is never proof of rollback.
- Use [C2](src/contracts/domain/v1.md), [C3](src/contracts/auth/v1.md), [C4](src/contracts/db/CONTRACT.md), [C8](src/contracts/events/v1.md) and [C6](src/contracts/mcp/v1.md) as normative inputs. Resolve disagreements with a recorded decision and a new spec version before adjusting expected behavior.

## Parallel work orders

Use one agent per row, isolated worktrees and branches verify/<id>. Ownership below is relative to verification/. Each agent owns its tests and evidence under its ID. Only F0 edits shared imports, package pins and integration configuration. Start every row immediately with property statements, negative examples, replay design or instrumentation mapping. The dependencies below govern integration, not dispatch.

| ID | Owner | Inputs | Required result |
|---|---|---|---|
| F0 | Core, Lake package, CI | C1–C8 | Pin Lean and dependencies. Define type signatures, event alphabet, legal observations, proof inventory and JSONL interchange. Compose proofs and continuously run the merged candidate. |
| F1 | Spec/Leases | C2, C4 | Prove exclusive effective authority, exact expiry, epoch fencing after reclaim, revocation and root deletion. Include a same-actor reclaim with a stale proof. |
| F2 | Spec/Dependencies | C2 | Prove acyclicity preservation, readiness prerequisites, terminal-state behavior and one ready event per actual transition. Include concurrent opposing dependency edits. |
| F3 | Spec/Identity | C3 | Prove delegated actions require current authority. Compare two runs differing only in inaccessible data for selected reads. Require identical permitted observations under explicitly equal public inputs, modulo opaque identifiers. List excluded timing and traffic channels. |
| F4 | Spec/Messages | C2 | Prove one effect per authorized keyed retry, conflicting key rejection, revision guards, tombstones and one winner for competing distinct replies with the same after value. |
| F5 | Spec/Commit | C4, C8 | Model pending write, commit, rollback, crash and reopen. Prove atomic domain, projection, receipt and event effects, no uncommitted visibility and ordered committed prefixes. Do not assume the concrete transaction wrapper enforces this. |
| F6 | Spec/Delivery | C3, C8 | Prove an acknowledged cursor cannot pass an eligible unsent event. Model filtering, expired cursors, scope changes, bounded queues, disconnect and final current-policy check before each frame. |
| F7 | Spec/Progress | F1, F5, F6 | Establish conditional progress for a retained visible event under stable grants, available service, positive capacity, fair polling and successful acknowledgments. Give a counterexample when retention overtakes the reader. |
| F8 | Spec/Protocol | C6, M1–M8 | Prove discovery only advertises complete authorized bundles. Check skills resolve to the packaged files. Verify manifest bytes and client interoperability separately. |
| F9 | Spec/Blobs | C5, S1–S3 | Model stage, link, delete and cleanup. Prove private unlinked objects cannot be read through Plasma and cleanup cannot remove a live reference. State the lifetime of any previously issued download capability. |
| F10 | Oracle | F0 plus each ready domain | Compile Lean model to a replay executable. Validate inputs and trace version. Reject unsupported commands explicitly. Cross-check existing C8 fixtures and record disagreements. |
| F11 | History | F0, F10 | Build bounded linearizability search and a Lean witness checker. Prove accepted witnesses respect real-time order, recorded outcomes and model transitions. Check negative witnesses too. |
| F12 | Capture/SQLite | D1, D3, Q2 | Exercise the actual native repository first, then the release service. Capture two-process races, migration, crash, reopen and readback. Label layers separately. |
| F13 | Capture/Postgres | D2, D3, Q2 | Repeat against the real adapter with two independent server processes. Exercise rollback, serialization retry, lost commit acknowledgment and reconnect. SQL-only fixtures stay separate. |
| F14 | Capture/Clients | H1/H2, M2–M8, U1–U4 | Compare semantically equivalent authenticated HTTP, CLI and MCP actions. Record actual observed frames and browser retry behavior. Require successful authoritative refresh before retrying uncertain claims. |
| F15 | Explore | F0, F10 | Generate schedules, enumerate bounded cases and shrink failing traces while preserving causal dependencies. Save seed, bounds, explored counts and excluded cases. |
| F16 | Challenge | All active lanes | Independently author contract examples, intentionally wrong traces and single-defect test mutants. Audit assumptions, vacuity and coverage. Keep a rotating evaluation corpus separate from tuning. |

F0 owns the verification integration queue. For each handoff record producer commit, merged SHA, exact theorem and assumptions, reachable examples, oracle version, target adapter, trace artifact, CI URL and unresolved gaps. Rebuild consumers after each contract change. Integrate with the Plasma coordinator's main ledger. A branch-only proof or fixture-only pass never closes the service gate.

## First experiment — stale lease after reclaim

1. Create a live ready task. A claims it at database time 100 for 30 seconds, epoch 1. Observe the committed event and deadline 130. Use seconds for this example and the contract's native units in capture.
2. At 129 a competitor cannot claim it. At 130 A's old proof can no longer renew or complete it. Race B's reclaim against A's stale completion. With no other failures and continuing authorization, B wins epoch 2. Require the expiry transition exactly once.
3. Drop B's response after commit, restart, read back state and replay events. Exercise contract-authorized proof recovery separately. Reject A's old proof without mutating B's claim. Repeat with A reclaiming as the same actor to expose missing generation checks.
4. Force a rollback between state update and event append. Verify neither effect persists. Repeat after successful commit but before response and require both effects. Compare exact ordered logical effects, allowing transport redelivery by stable event ID.
5. Seed challenge cases that accept an expired proof at equality, reuse an epoch, authorize by actor alone or commit state without its event. Require the corresponding checks to fail. Keep the historical reset rule as a versioned regression. Check the approved non-shortening rule against the exact landed contract and reject mixed versions. A committed expiry denial must remain fenced after a backward clock sample. Treat unknown commit separately.

The exact-boundary proof uses symbolic time. Real runs must record an authoritative decision time or a justified time interval. If the interval straddles the deadline, mark the exact-boundary experiment inconclusive. Never set production clocks or invent a timestamp to force agreement.

## Connecting proofs to the implementation

Record invocation and response as separate records with run, binary SHA, backend, contract and model hashes, operation ID, symbolic caller, arguments, causal order and observed result. Include durable readback and authorized event observations after quiescence. Replace real secrets with stable run-local opaque handles before writing evidence. Keep client observations separate from privileged test observations.

For each history construct a partial order. If A returns before B starts, A precedes B. Use a single harness clock or explicit barriers across processes. Overlapping operations may linearize in either order. Model pending writes as committed once or absent subject to all later observations. Use compare-and-set decision times for lease validity. Model event delivery and replay separately from linearizable mutations.

Search legal orders with prefix pruning. A positive result includes a concrete witness replayed by Lean. A negative result requires exhaustive rejection within the stated history bounds or a separate impossibility proof. Timeout, unsupported behavior, ambiguous evidence and incomplete search are inconclusive. Minimize counterexamples, rerun against both engines, then classify as contract, model, observation or implementation defects. Pin each confirmed failure as a permanent regression.

## Hillclimbing without weakening the goal

Start with two actors, one workspace, one task, one expiry boundary and up to four operations. Publish the exact action alphabet and finite domains. Increase one dimension at a time: same-actor reclaim, two tasks and dependencies, two tenants, three actors, longer histories, disconnects, failpoints, multiple servers. Report separate results by backend, layer, bound and seed. Never describe sampling as exhaustive.

1. Freeze a baseline of property IDs, semantics, assumptions, negative controls, traces and per-job budgets. Each iteration chooses one unresolved obligation or smallest counterexample. Predict what should fail before changing anything.
2. Competing agents submit independent proof, implementation or exploration changes. An independent reviewer adjudicates specification changes. Never tune the oracle and implementation to excuse the same failing case in one approval.
3. Reject regressions first. Require clean builds, no admitted proofs, no new unapproved axioms, unchanged or stronger reviewed assumptions, reachable success and failure witnesses, all previous regression traces and detection of known non-equivalent mutants. Inspect theorem dependencies with Lean's axiom report and prohibit unchecked proof shortcuts.
4. Among passing candidates prefer closure of critical safety gaps, then more production paths with checked histories, then larger fully explored bounds and higher held-out mutant detection at equal budget. Optimize run time last. Publish denominators, skipped cases and timeouts. Do not rank by theorem count or a single blended score.
5. Run quick proofs and minimized regressions per merge, broader schedule exploration nightly and the full real-service matrix at release. Version counterexamples and replay commands. A missing adapter remains explicitly unverified.

### First acceptance gate

F0, F1, F5, F10–F12, F15 and F16 deliver the lease experiment first. Require kernel-checked safety and executable-step soundness, independently rejected bad histories, at least one actual SQLite adapter history with a replayable witness, and a deliberately broken implementation variant detected by the harness. Report the separate service and PostgreSQL gates as open until F13/F14 exercise the production build. Extend the same method to events, permissions, messaging, storage and MCP. A release claim names each covered property and artifact, never blanket verification of Plasma.
