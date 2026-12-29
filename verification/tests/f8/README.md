# F8 C6 protocol discovery and skill resources (model evidence)

Exact C6 contract digest `28413700ede39da08e2c146e793a80309fdadc812b7db8384e69bed9209dc6bc`,
unchanged on product ref bdb8810. Model pins in `evidence/f8/manifest.json`.
The current verified C3 principal, authentication, permission snapshots,
registry handler-working flags, path resolution observations and independent
SHA-256 observations are inputs; this proof does not establish concrete
transport, registration or cryptographic/OS correctness.

`Complete` is an independent proposition: each required method of a feature
has exactly one working handler and current permission. `supported_correct`
proves equivalence to executable discovery; `ready_exact_handler` connects
that result to a registered exact handler. Discovery private/ttl-zero/
complete/single-version metadata is proved. `dispatch_bundle` and
`accepted_call_current` recheck current authority and complete bundles for
exact C6 method names and version. The extension projection contains only
exact events/skills IDs. No legacy initialize fallback, event webhook, MCP
Tasks, listChanged or directoryRead capability is modeled as supported.
The core resources/read handler is shared: it need not require the unrelated
resources/list or templates/list bundle to service an authorized skill read.
Empty catalogs are valid if a feature is otherwise complete. `Current` is a
fresh snapshot, not an old discovery token; prior catalog cannot grant rights.

Only three first-party skill names are admitted, exact canonical URI and safe
normalized path segments, no alias/traversal, duplicate method/entry/file
rejection. Invalid or unauthorized entries never appear partially. For every
listed entry, `listed_roundtrip` proves exact same get entry and successful
read of every manifested file returning immutable package bytes. `ExactFile`
checks independent measured digest matches declared lowercase SHA-256 string,
byte count and actual bytes equality (digest equality alone is insufficient).
`read_exact`, `visible_file_exact` and revocation theorems prove access and
metadata checks for any successful read, and current URI grants. Arbitrary
frontmatter metadata is outside this selected model; name/description are
trusted parsed fields validated here. YAML parsing, full frontmatter object
preservation, manifest generation, symlink/alias resolution, byte acquisition
and authorization freshness remain trusted boundaries for native refinement.
Malformed global catalog duplication is treated as integrity failure rather
than an arbitrary first-match policy, not a proof of hidden-data noninterference.
No runtime method registry, client compatibility or actual skill package is
claimed tested by these theorems.

The pinned kernel checks 35 general statements and 44 named reachable model
controls (79 reports), exact approved dependencies only. The finite executable
model cross-check enumerates all 3,200 cases across each feature's required
method absence/working/disabled/duplicate states, each current permission
mask and both auth outcomes. A separately authored Python truth table agrees
with every model result and rejects five injected mismatches. This is F8-owned
cross-checking, not independent F16 signoff. General theorems are not bounded
by the exploration. Actual preexisting C6 *illustrative fixture* bytes are
checked separately: its 123-byte `SKILL.md` and 9-byte `example.bin` are equal
to the text/base64 wire payloads, with exact manifest size and actual SHA-256.
That fixture is explicitly **not** an implemented first-party Board guide.
Actual M1–M8 registry, M5/M7/M8 built package, authenticated HTTP/stdio clients,
notification framing and schema/error interoperability remain separate gates.

Run `bash verification/tests/f8/check.sh` with the pinned Lean toolchain.
No actual release artifact, fresh-S capture or formal implementation proof.
