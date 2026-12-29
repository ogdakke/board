# E2 internal event replay (recovered native implementation)

This isolated lane implements C8 internal catalog and bounded replay using actual
A2 browser principals / opaque A4 verified delegated access and scoped D1/D2
read transactions. It is not an HTTP or MCP Events endpoint. Do not advertise
MCP Events, polling, streaming, live subscription or scheduled retention merely
because this module exists. Future M6 must supply the actual complete negotiated
bundle, strict wire filter parsing (reject unknown JSON keys before conversion to
Filter), per-frame transport revalidation, and safe checkpoint semantics.

## API

- `Config.new(Settings)` requires deployment namespace and independent A0 cursor
  key, optional previous key, TTL no greater than configured retention, bounded
  raw scan, event count, event bytes and batch-event bytes.
- `catalog(Access, request_id, workspace)` revalidates the workspace and returns
  only implemented producer descriptors with currently permitted scopes. No
  unimplemented label/attachment kind, wildcard or generic extension entry.
- `prepare` selects bounded rows within one authoritative read transaction. It
  validates every examined stored row, normalizes exact filters and advances
  only examined rows; never advance across an unaccepted visible row.
- `deliver` uses a fresh authoritative read and revalidates principal, exact
  workspace/credential/grant, both workspace and global authorization epochs,
  cursor validity and every selected row's current channel/recipient/subject
  visibility before creating a response. On any failure no page or cursor is
  published. The final read is the batch authorization linearization point;
  future live stream frames need their own transport acceptance barrier.
- `replay` is the one-shot composed path and maps unavailable/integrity/auth/
  expired/invalid/scope-changed into stable internal errors. `public_page`
  serializes **only** safe event envelopes and the opaque cursor. Never
  serialize `Page` internals (`internal_scan_pending`, `visible_more`) or raw
  storage rows, count, position, policyRef, auth scope or credential/grant ID.

Cursor protection uses existing A0 AES-GCM with current/previous key and fixed
3072-byte authenticated plaintext (JSON plus whitespace) so decimal sequence/
epoch magnitude is not disclosed through ciphertext length. The token binds
namespace/version/workspace/actor/credential/grant/filter digest + both monotonic
committed auth epochs + position + expiry. No raw bearer, event body, lease
secret, inbox recipient reference, or arbitrary payload is returned. The TTL
uses D1/D2 authoritative scope clock (sampled database wall >= committed floor).
This does not certify irreversible cursor expiry solely from a noncommitted
read clock sample if the wall subsequently moves backward; any strengthened
expiry-clock contract needs independent C4/C8 review. Retention pruning is a
separate trusted maintenance operation, not a feature of this module.

## Verification

The executor restart erased the original uncommitted source and native gate.
Recovered source and tests are a reconstruction, not byte-identical evidence of
an earlier runtime pass. Current tests use actual signed A2/A4/A5 authorization,
actual B2/B3/E1 producers and SQLite or isolated TLS PostgreSQL. Direct fixture
SQL is limited to disposable setup, observation, committed clock-floor advance
and deliberate malformed-row injection. Runtime verification status must be
recorded from the current source, not from previous formal F6 model or the old
lost check. Do not claim production conformance from this document alone.

Gate: `sh tests/e2/run.sh`, with pinned Blood 0.0.26, Authlib fixture, libpq
and optional `D2_PG_NATIVE` isolated PG18.7 TLS/SCRAM test executable.

### F7 conditional progress boundary

The F6/F7 formal progress property is conditional on a stable authorized grant
and normalized filter, an eligible event remaining retained, functioning
service, positive capacity, successful productive operations eventually
(scan, accepted eligible frame, issue fresh checkpoint, durable client
persistence), not merely recurring polls. F7 root model commit `6beb676`
assumes a fixed finite retained suffix and excludes revocation, disconnect,
pruning or changed-snapshot transitions from its productive/stuttering
suffix; no append-under-load or distributed scheduler fairness proof. E2 stores
no client ack or processing state, establishes no
fairness, and claims no eventual-delivery theorem from native fixture success.
An empty bounded page can still advance an opaque cursor across examined
filtered/unauthorized rows; it does not mean end-of-stream. The external client
must retain only the last fully processed checkpoint and retry/replay at least
once. If retention overtakes that checkpoint, `CURSOR_EXPIRED` requires explicit
resynchronization; no silent reset, forward jump, or implicit acknowledged
checkpoint. A new retained start is explicit and separately reauthorized. No
same-snapshot theorem about unobserved transport acceptance is inferred from
this two-read native adapter or any independently checked Lean model.

### Final recovered native gate — PASS 8/8

Base restored integration `eef08a4e4a9409e20b631683ba115dce381d5dde`.
Production `src/events/delivery/delivery.blood` Git blob
`322d2b763fe9de92c7e34a86e4f449523474dee8`, SHA-256
`d089c07d02bd711a835d9b1bb20421887d504d580ce6d0e64d7bfa325725fbb1`.
Native check and dev codegen passed at source `7974b90` (gate 5). Three
actual SQLite groups passed; the remaining group had reached deliberate corrupt
stored-row insertion but its test-only SQL had one missing placeholder. Corrected
fixture SQL only, then reran both engines using the **same retained executable**,
with final test source `7cb8116220f461c39b2b114b78dafa945854b972` (gate 6).
No production code change between successful build and final tests.

| Engine | Actual groups | Test runtime |
| --- | ---: | ---: |
| SQLite | 4/4 PASS | 13.065 s |
| PostgreSQL 18.7 TLS/SCRAM, no fallback | 4/4 PASS | 20.724 s |

Same native binary SHA-256
`cffd30261cde3c0bd8f9229f2aa819154453c06d5745b3b4e2454a5fd07dc772`.
Raw gate-5 native check/build + partial suite log SHA-256
`7c3e7af46da804e7ce6a618b04374678c6b08f36d06cdde74add3c27c905738c`.
Raw gate-6 complete dual-driver suite log SHA-256
`7b017e96cdac7e3c889666b21e6d0c48207d67aa20c779604ca535847760c2fc`.
C8 contract byte SHA-256 on that actual source
`e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26`.
The F7 model manifest uses a different historical contract pin and explicitly
excludes native current-contract refinement; no same-S claim.

Actual checks: signed A2/A4/A5 checkpoint; no disclosure of hidden channel
events or stored body; bounded empty page then eligible events in order;
reconnect stable event IDs; wrong key/namespace/credential/filter; normalized
kind order & duplicates; fixed ciphertext length across decimal position width;
previous-key rotation; byte cap stops before next eligible row; exact floor
valid versus before-floor expired; committed-clock TTL expiry; corrupt
filtered event fails integrity rather than skip; actual owner ACL removal
between prepared page and final current read gives scope-changed without page
or cursor; recipient-only inbox messages; deleted subject safe tombstone;
revoked grant denial before invalid-filter disclosure; actual delegated
B4 event state transitions (create, claim, renew, release, complete, fail,
block), independent durable event ID/kind/actor/subject/data comparison in
commit order, hidden task suppression and no private result/reason/lease proof.

This confirms the internal native adapter tests on the exact recovered test
base, not the current root release or a live M6 endpoint. The strict payload
checks run after the trusted repository materializes its bounded raw row page;
normal E1 producers emit small validated payloads, and malformed rows fail
closed. A deliberately corrupted physical DB with huge TEXT could allocate
before validation; D1/D2 bounded raw-column projection is separate hardening.
No cross-process scheduler fairness, live stream acceptance, client durable
ack, exactly-once processing, F14 generalized actual replay witness or F7
same-source refinement is claimed. Root integration/build/test is independent.
