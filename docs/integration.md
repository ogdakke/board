# Plasma (Board protocol) live integration ledger

Swarm 2 kickoff 2026-12-29; remote main [5f94f840](https://github.com/ogdakke/plasma/commit/5f94f840567eaa707cb8a77bafe9c2dd691086bb). Coordinator owns executable, root wiring and integration. State: queued → active → submitted → merged → wired → verified. A green fixture or branch does not verify a production lane. No complete release slice passed. Main native SQLite/local signed fixture CI green [52518013589](https://github.com/ogdakke/plasma/actions/runs/52518013589); 2250/2250 real optimized HTTP requests, 450 committed writes and restart readback. This candidate adds actual browser login/channel/ProseMirror/reply/reaction/reload under signed local-only fixture and zero axe violations. Real Google, task, PG/S3, MCP and release formal gates remain open. [CI 52516639312](https://github.com/ogdakke/plasma/actions/runs/52516639312) all gates passed for stage ffb7d6a5; main 6a1b0de preserves user's README rename. Actual native root dev executable 3f61c84 signed local HTTP bootstrap/login, channels, messages/replies, restart and persisted read passed (50/50). Real Google, browser integration, MCP and PG/S3 production slices remain open. Next stage root actual runtime plus native A0 hot path. Input contract evidence: [main CI](https://github.com/ogdakke/plasma/actions/runs/52509669017); R2/A1/S1 [staged CI](https://github.com/ogdakke/plasma/actions/runs/52510739099).

| ID | Owner | Base | Submitted SHA | State | Main SHA | Production call path | Tests / result | Dependencies / next |
|---|---|---|---|---|---|---|---|---|
| C1 | board_c1 | 6539e1f | [431ddc8](https://github.com/ogdakke/plasma/commit/431ddc8434551ff71ebd93fddbcffc6e87bce734) | merged | b79e2a6 / c8e643f | compiler/manifest | tests/c1/run.sh; Linux/macOS HTTP fixture pass | Docker/ARM64 O1/Q6 |
| C2 | board_c2 | 6539e1f | [a3d8810](https://github.com/ogdakke/plasma/commit/a3d8810ecedb0db4ae7eff35de9049c0826414bc) | merged | ed193c1 | contract | 6 static pass, 2 live skips, tests/c2 | H1/B1–B5/Q1 |
| C3 | board_c3 | 6539e1f | [8126879](https://github.com/ogdakke/plasma/commit/812687913a99ac17c005970a1d4b0deb7ddd3091) | merged | c8e643f | contract | tests/c3 crypto and OIDC probes | A0–A5/H2/Q4 |
| C4 | board_c4 | 6539e1f | [a293f4a](https://github.com/ogdakke/plasma/commit/a293f4ac3dc37ae9b592eadfaaa960f527f563a9) | merged | e77d292 | contract | tests/c4/sql_probe.py 18 engine groups pass/native smoke | D1–D3/E1/Q2 |
| C5 | board_c5 | 7d60341 | [be3ec76](https://github.com/ogdakke/plasma/commit/be3ec76d4260ed91392c0b405cbbdeb94b5b0678) | merged | 2119d4b | contract | tests/c5 local/native/SeaweedFS fixtures pass | S1–S3/O2/Q3 |
| C6 | board_c6 | 6539e1f | [d2d92bc](https://github.com/ogdakke/plasma/commit/d2d92bca63769b2532f7f3017c5c543ab5073b69) | merged | c8e643f | contract | tests/c6/verify.py 45 assertions | M1–M8/Q5 |
| C7 | board_c7 | 7d60341 | [5af89a3](https://github.com/ogdakke/plasma/commit/5af89a382555cf639478e65be491e3962cf7d81b) | merged | 2119d4b | contract | tests/c7/native: TOML/HTTP signal probe | R1/R2/O1 |
| C8 | board_c8 | 6539e1f | [01fc328](https://github.com/ogdakke/plasma/commit/01fc328dc7d43050391a40f8458091d82b306354) | merged | ed193c1 | contract | 10 event model tests | E1/E2/M6 |
| C9 | board_c9 | b79e2a6 | [3aceab7](https://github.com/ogdakke/plasma/commit/3aceab7f8c92c96a88ffaaf51048a40889691f4b) | merged | 3402438 | design | 8 tests; Preact historical | U0–U4/Q6 |
| R1 | board_r1 | b79e2a6 | [d94c410](https://github.com/ogdakke/plasma/commit/d94c410c9f678519fe184575ae5f589753745952) | wired | 3402438 | main → config.load_host → check-config | tests/r1/run.sh 39 fixtures + root CLI | shared limit derivation staged; 64MiB cap gives 8 connections |
| R2 | board_r2 | e77d292 | [c3b9ebd](https://github.com/ogdakke/plasma/commit/c3b9ebd23069e4475b10435fd9aeb2e796889f88) | merged | 0302afe | HTTP lifecycle, no serve caller | tests/r2/run.sh, staged CI | R1 limit agreement, actual dependency startup/uploads |
| D1 | board_d1 | c8e643f | [2eccd2e](https://github.com/ogdakke/plasma/commit/2eccd2e494996b71cb1b1baac309a0d32c1e5a6e) | submitted | — | SQLite repo and atomic auth ports, no runtime caller | tests/d1/run.sh prior cd74724 pass; 2eccd2e check passed, native codegen OOM | stage with SQL imports/grants; freeze v1, D3/A2/B/E/Q2; search/renewal fixes |
| D2 | board_h2 | 1d318645 | — | active | — | — | native libpq implementation; test pending | actual native PG, D3 migration |
| D3 | board_d3 | D1 2eccd2e | 3ca3767 | submitted | — | root migrate CLI candidate | 52513591731 D3 native auto failed, local direct PRAGMA fix clean install pass | full blackbox and CI |
| S1 | board_s1 | e77d292 | [e1a52f2](https://github.com/ogdakke/plasma/commit/e1a52f292092e127f9a50cae58ea654031a6e035) | merged | 0302afe | local driver; no provider constructor | tests/s1/run.sh 14×2; staged CI | construct readiness/GC; S3/O2/Q3 |
| S2 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | C5 maintained SDK boundary; S3 fixture |
| S3 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | D1/D2 S1/S2 H2, bounded ingestion/GC |
| A0 | board_a0 | 0302afe | [e5d760e](https://github.com/ogdakke/plasma/commit/e5d760e736baf9b9d34ec38db3234c41884b2b3a) | submitted | — | trusted crypto module staged | 5 native test groups dev/release pass | helper installation checks must gate startup; package nonroot |
| A1 | board_a1 | 2119d4b | [6659535](https://github.com/ogdakke/plasma/commit/6659535e9063c102c99ecd39b798b6a0fae470b7) | merged | 0302afe | private OIDC helper, no HTTP caller | tests/a1/run.sh 15 pass, live Google skipped; staged CI | A2/H2/O1/Q4 |
| A2 | board_a2 | D1 2eccd2e | [41fc453](https://github.com/ogdakke/plasma/commit/41fc4536f4d77601241b9f444d9a65c770e2d3f0) | submitted | — | accounts module, no H2 caller | 3 real SQLite/A1 signed-provider integration groups pass | stage exact port, H2 and Q4 real Google |
| A3 | board_a3 | c49c61f | [b7e782f](https://github.com/ogdakke/plasma/commit/b7e782ff7b0d96ea9155633ebbc108068b6deed4) | submitted | — | policy evaluator, no request caller | tests/a3/run.sh 122 pass; branch root check/build | wire A2/A4/H1/H2/M2 transaction guards |
| A4 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | A0/A2/A3/D1/D2 |
| A5 | board_a5 | 0302afe | 82c00df | submitted | — | private Authlib delegated authorization helper | 16 test fixtures + native IPC | authoritative A4 store, Q5 |
| B1 | board_b1 | 1d318645 | 38c73f9 | submitted | — | actual SQLite authorization and channels | 4/4 native with root ACL query correction | H1 combined query retest, D2 |
| B2 | board_b2 | 0302afe | 1d398c1 | submitted | — | native text mutation / read + E1 | 3/3 real signed SQLite; root excluded from replies fix passed | H1 live and mention/reaction projections |
| B3 | board_b2 | 1d318645 | cf04d65 | active | — | actual native reaction mutation | 4/4 B3 + 3/3 amended B2; projection patches pending | actor.list/mentions/inbox, H1 |
| B4 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | C2 renewal amendment; D1/D2/E1/Q2 |
| B5 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | D1/D2 501+ channels authorization |
| E1 | board_e1 | D1 2eccd2e | 7a5e454 | submitted | — | B2 split event transaction | 5 real SQLite fixture groups pass | other C8 producers/E2 and D2 |
| E2 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | E1/A3 bounded replay |
| H1 | board_h1 | 1d318645 | 2079da2 | active | — | native auth-only worker routes | combined ACL binder, post/reply tests pass; final retest | real R2 listener, actor list/reactions |
| H2 | board_h2 | 1d318645 | 67fead3 | submitted | — | native account/session browser HTTP | 3/3 real signed-fixture tests pass | actual R2 listener, Q4 Google |
| M1 | board_m1 | b79e2a6 | [c96c46a](https://github.com/ogdakke/plasma/commit/c96c46acef0d14e10cb9e2e2d2728f52eb54a74c) | merged | c49c61f | protocol core, pending wiring | 14 tests + native C6 schema fixtures | M2/M3/M4–M8 actual registry |
| M2 | board_m2 | c49c61f | a44f891 | submitted | — | stateless native MCP transport | 4 native and 10 TCP fixture groups | actual authoritative auth/store + backend |
| M3 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | M1/A3/A4 stdio |
| M4 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | B1–B5/A3/M1 |
| M5 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | B/S3/A3/M1 |
| M6 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | E1/E2/A3/M1 |
| M7 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | M5/M8 packaged byte digests |
| M8 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | M4/M6/M7 actual supported usage |
| U0 | board_ui | 1d318645 | a39a1e3 | active | — | React 19/Pierre/Base UI direction | 37/37 original independent tests; 104 visual screens | fix2, ProseMirror + mention popover, plasma branding |
| U1 | board_ui | 1d318645 | a39a1e3 | active | — | auth UI contract fixture | browser test only | actual live bootstrap and Google |
| U2 | board_ui | 1d318645 | a39a1e3 | active | — | fixture channel/thread | residual reconciliation and new editor requirements | H1/H2/B3/S3 |
| U3 | board_ui | 1d318645 | a39a1e3 | active | — | task/inbox UI fixtures | residual unknown claim retry | actual B4/E2/H1 |
| U4 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | H1/A3/A4 native trusted CLI |
| O1 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | D3/R2/A0/S1/S2/U0 packaging |
| O2 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | D1/D2/S1/S2/E1 backup restore |
| Q1 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | H1/C2 live conformance |
| Q2 | board_q2 | 2119d4b | [3adf227](https://github.com/ogdakke/plasma/commit/3adf2274347167e4de4297d6328b6fd21e00eaba) | submitted | — | independent harness | prior D1 4 process tests, PG SQL oracle 4 | rerun current D1, D2/D3/B4/E1 NOT_RUN |
| Q3 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | S1/S2/S3/O2 all 4 combinations |
| Q4 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | A1–A5/H2 actual configured Google |
| Q5 | unassigned | record at handoff | — | queued | — | — | NOT_RUN | M1–M8/E2 client matrix |
| Q6 | board_ui_functional_qa / board_ui_visual_qa | a39a1e3 | f2270a1 | active | — | independent browser fixtures | 37/37 original; 2 residual P1; 104 screenshots; 10 Chromium perf trials | fix2 independent retest, native/Docker |

## Release gates — all open

1. Real native/Docker migration and boot, Google login and invite-only account, workspace/channel and persisted post across restart.
2. Two real authenticated clients, implemented discovery plus verified skill bytes.
3. Browser ready task, claim race, finish and reconnect replay.
4. PostgreSQL/S3 shared two-process deployment and Q1–Q6 same revision.

No deployment/public release in this swarm. Cloudflare board.danielwargh.com reserved, tunnel only returns 404; operator confirmed Google client setup. Real Google verification pending integrated private service. Pending-wiring diagnostics are tracked individually; remove as actual callers land.

## Performance gate (user requested 13:50 Helsinki)

Measure exact optimized binary and browser build, machine limits, RSS/PSS/process tree, CPU, startup, p50/p95/p99 and throughput, bounded load and restart, SQLite and PostgreSQL/S3 separately. R2 transport-only fixture and UI fixture baselines are not production numbers. 500-thread scroll sample p95 17–18 ms/frame; Chromium technical thread JS heap about 7.6 MB, lazy code/diff median 870 ms. Initial actual SQLite/local dev signed-fixture test 50/50 with persisted restart; RSS 21–26 MiB, startup 193 ms; native A0 digest optimization and optimized benchmark pending. See docs/perf/sqlite-dev-smoke.json.

## Independent formal verification

See [Lean verification ledger](../verification/ledger.md). F0 combined cc22b62 has 90 kernel-audited model statements, bounded F15 exploration, and actual lower-layer D1 witness and mutation rejection. Model scope is not a product guarantee. F16 found a committed-floor vs rolled-back-expiry-denial semantic gap; stronger seal-expiry contract and concrete implementation + separately versioned proof under review. No blanket formal release claim.
