# Verification startup queue: independent property statements

This is a work-order sheet, not proof evidence. The first release-blocking
experiment is actively assigned; other lanes have concrete starting
obligations/negative controls and can commence independently when a worker
slot is available. The runtime has a finite worker limit. No queued lane is
marked proved or run merely because this document exists. Shared types,
contract pins and proof inventories remain F0-owned.

| Lane | Start from these statements and counterexamples |
|---|---|
| F2 dependencies | Represent finite task graph with live same-workspace vertices. Define reachability inductively and acyclic invariant; legal change replaces edges only if every target live/readable, no self-edge/path back and none canceled. Prove cycle preservation for serialized writes and ready iff prerequisites completed for eligible waiting tasks; blocked remains blocked, terminal edit denied, ready event exactly once per actual transition. Negative: opposing A→B/B→A both accepted after overlapping reads; canceled prerequisite unlocks waiting; no-op emits second ready. Concrete concurrency/C3 visibility separate premises. |
| F3 identity | Current auth is intersection of active membership/service role, grant/credential state/scope, channel visibility and optional exact allowlist; never grant by union. Permit bound to workspace/operation/actor/transaction. Successful delegated mutation implies current grant + active membership + permitted target at commit under authoritative lock. For selected reads define two-run equivalence given same public inputs and equal authorized projections (explicit opaque-ID renaming). Identical observation/count/cursor/error, excluding timing/traffic. Negative: stale permit after revoke/demotion; empty allowlist unrestricted; hidden/foreign row count before auth; hidden/missing distinguished. A4/A5 actual captures separate. |
| F4 messages | Scoped receipt key = workspace/verified actor/creation namespace/user key; normalized semantic digest not raw JSON. Authorized same-key retry returns original result with unchanged events/receipt, conflicting key denied, hidden old result denied, wrong revision & tombstone no mutation. After-fence replies: first distinct accepted reply updates latest; second distinct reply with stale after rejected (serialized exact thread check). Negative: foreign-thread after, duplicate key creates task+post, actor spoofed idempotency, hidden result replay. Compose with F5. |
| F6 delivery | State includes retained prefix floor/head, scan fence, eligible events under current verified policy/filter, bounded queue and sent/acknowledged progress. Cursor advancement to actual scanned-through position, never past eligible unsent row, final policy revalidation right before each frame. Disconnect retains last acknowledged position; retention expiry explicit; scope epoch/filter/audience mismatch fails without payload. Negative: zero-capacity queue advances cursor; filter changed silently resumes; revoke queued frame leaks; retention overtakes silently jumps head; acknowledgment of unsent frame. No timing/cardinality of inaccessible rows exposed. |
| F7 progress | Under stable authorized grant/filter, retained eligible event, functioning service, positive capacity, fair polling and eventually successful acknowledgments, eventual delivery. State all fairness/retention assumptions; explicit counterexample floor advancing beyond reader requires resync. Depends F5/F6; don't assume persisted client ack unless observed. |
| F8 protocol | Registry exact methods, authorization predicates, feature bundles; discover only if all required methods registered and authorized. Events list/poll/stream; skills list/get/resources-read and each advertised immutable file authorized/readable with exact packaged bytes/digest/size. Advertised implies complete and authorized; unknown unsupported explicit, stale catalog after revoke invalid. Negative: skills without resources-read; events without stream; stale catalog union hidden resource; wrong file digest. Actual MCP HTTP/CLI interoperability and filesystem digest testing separate. |
| F9 blobs | Model private staged upload, committed immutable object, authorized link/reference, protected backup/read lease and deletion. No unlinked key becomes readable through Plasma; attachment lookup needs authorized same workspace and verified linked metadata; GC cannot delete live link or protected snapshot/lease. Already-open reads have explicit lifetime: deletion prevents a new open, cannot undo existing reader. Negative: staged part visible; link finalized after revocation; cross-tenant same digest dedup; stale cleanup races live link/backup; raw opaque key treated as authority. Concrete SHA/provider checks separate. |
| F10 | Existing sequential lease witness checker accepts only canonical version/rule/hash, valid initial, full step observations, final state and bounded list; extend explicit schemas to F5/F4/F2/F6/etc once ready. Unsupported/missing observations inconclusive, never fake legal. Preserve actual F12 adapter witness and expiry-mutant rejection; legacy F1 semantics and stronger proposed expiry-denial version remain separate. |
| F11 | History partial order by real-time return-before-start and explicit barrier/causality, exactly one explanation of each operation ID in accepted order, compare observable outcomes/final durable readback; unknown commit branches once or absent subject to later observations via F5, not a second retry. Proof accepted witness respects order/replay, bounded search enumerates all orders for stated bound or inconclusive. Negative: duplicate/missing ID, reverse real-time, wrong before/after state, invented authoritative sample, omitted effect, accepted expired/stale proof. |
| F12 | Actual D1+D3 lower-level capture published; reread stored six histories and check one exact accepted claim witness/actual comparator mutant. Extend to B4 real signed native service with explicit authoritative decision clock and complete C8 observations: expiry, same-actor reclaim, lost response after committed state, stale completion and rollback injection; report clock-only lower-layer denial separately. |
| F13 PG | Use D2/D3 actual native libpq TLS, two independent processes and disposable dedicated DB. Record transactional lock, invocation/response/decision time, crash/rollback/readback/event sequence, serialized same-workspace and concurrent distinct-workspace effects. Lost commit acknowledgment and reconnect, auth revocation race. SQL-only fixture or copied SQLite trace is not actual PG evidence. Require exact native and then service binary hashes; no shared user DB. |
| F14 clients | Compare actual authenticated HTTP, CLI and MCP equivalents with same normalized commands, stable run-local symbolic caller/credentials, independent client responses, current policy check and observed frames. Browser unknown creation checks exact idempotency key and successful authoritative refresh; unknown claim cannot retry as success. Record actual production route capability and revision; missing target explicit notRun. Negative: capability advertised without handler; phantom mutation from fixture-only UI; stale claim replay; authorization differing across transport. Signed disposable fixture separate from real OAuth. |
| F15 | Initial finite alphabet exhausted 30,940 transitions; next unknown acknowledgment branch and concurrent claim permutations with F5/F11, then second task/dependency and second workspace. Publish exact alphabet, depth, bound, generated/pruned counts, excluded choices, seed only when sampling. Never call random sampling exhaustive; preserve failing histories with minimized causal order, expected/observed distinction. |
| F16 | Retain held-out independent expiry at equality, same actor/new epoch stale proof, revoked caller, rollback state without event, and wrong history witness. Audit reachability and proof premises, actual comparator mutant, legacy clock-only denied-vs-rollback backward sample gap; review proposed stronger semantics and exact native evidence independently before a new oracle version. Do not tune challenge and implementation in same approval. |

## Expiry-denial strengthening decision pending exact implementation commit

The existing F1 proofs and F12 captured adapter evidence remain immutable.
Independent F16 found a sequence where rejected expiry work rolls back the
clock floor, then a later backward sample revives authority. This is
consistent with the limited current C4 guarantee (once the committed
floor reached expiry), but not the stronger observed-expiry guarantee.

Implementation coordinator approved a separate stronger contract proposal:
an exact current verified proof at trusted decision time at/after expiry must
commit the monotonic floor and exact-once expiration transition/event before
returning a definitive expired claim denial; uncertain commit must remain
uncertain. Stale/unauthorized proof must not mutate a newer/other claim. B4
owner is implementing and testing this with an explicit C2/C3/C4/C8 amendment.
F0 independently reviewed wording in B4 source-local commit
9d70158f598f57651dca40b4d05f8f1651615639. This has not been applied to the
legacy oracle. The exact proposed SHA-256 contract hashes:

- C2: fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232
- C3: d6f8933986d73882b138b9b4d6aecfeaa465a70b00f04403da25d50ada4e004e
- C4: 4ada0dcb6535f8b39359d616e35f3a750c9f9ee2d28bb166b212c17afe44ffeb
- C8: e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26

Do not replace either historical renewal rule or recorded witness in-place.
A new model/replay version needs exact reviewed contract hashes, independent
legal relation and proof, actual backward-sample test, expiry-event once,
rollback and uncertain commit outcomes, and independent F16 challenge.
