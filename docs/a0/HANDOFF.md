# A0 shared trust boundary (Swarm 2)

## Registration / API

Only `src/auth/trust`, `tests/a0`, `docs/a0` changed. Coordinator adds
`src/auth/trust/native.c` to common C sources, and the eight names in
`tests/a0/package.blood` to allowed FFI symbols. Linux links `crypto`
(already required by S1). Provide `plasma.auth.trust.Native` only inside
trusted runtime wiring. No public digest, encryption or signing endpoint.

- `new_token()`: 32 bytes OpenSSL CSPRNG, canonical 43-char unpadded
  base64url. `token_digest` uses SHA256 of ASCII token, **not decoded
  bytes**, matching A1 existing helper. A5 new C3 credential lookup uses
  `namespaced_token_digest(.McpAccess, token)` exactly SHA256 of
  `board-mcp:access\0` plus ASCII; `.McpCode` similarly for A5 code.
  Do not migrate existing stored credentials silently.
- `same_digest`: fixed lowercase hex shape then OpenSSL CRYPTO_memcmp.
  Invalid or unequal => false. `sha256` for bounded binary checksums
  (4 MiB), not passwords.
- `seal_cursor/open_cursor`: AES-256-GCM, independent 32-byte C7 cursor
  key in canonical token format. Wire canonical base64url of version 1,
  random 96-bit nonce, ciphertext, 128-bit tag. Fixed AAD
  `board/events/cursor/v1\0`. Payload 1..4096 bytes; authenticate before
  exposing plaintext. E2 owns trusted canonical payload semantics:
  deployment ID, principal, epoch, filters, expiration, committed scan
  position; reauthorize each use, never treat cursor as authentication.
  Rotate/expire keys under C7 policy; bounded current/previous key lookup,
  never a request-selected key. Avoid reusing key elsewhere.
- `verify_installation(python, helper, mode)` and
  `verify_package_tree(root, mode)`: absolute canonical paths, no links
  or traversals, only trusted owners, no group/world-writable or set-ID
  components, regular file/dir only, bounded tree. Production requires
  nonroot runtime and root-owned ancestors/tool bundle. Local development
  permits root or effective user ownership; only enable through explicit
  validated loopback configuration, never request Host. This is a startup
  preflight, not a package signature or replacement for immutable storage.

## A1/A5/O1 review and integration blockers

A1's actual adapter uses isolated `python -I`, no shell or inherited
environment, stderr discarded, bounded private stdin/stdout, and 20 s
process timeout. Google transport restricts destinations to known HTTPS
discovery/JWKS/token endpoints, TLS >=1.2 with hostname and CA verification,
no redirects or environment proxy. JOSE restricts algorithms to RS256 and
Google JWKS, rejects token-provided key URLs, issuer/audience/azp, stale
tokens, nonce mismatch and unverified email. No live credentials used in
this review. A5 reports analogous framing/deadline/isolation and a
fixed named-DB effect boundary, no public RPC.

The adapter currently checks only leading "/" on paths; absolute path does
not imply safe installation. Coordinator must call both preflights before
constructing A1/A5 and before readiness. Test a writable ancestor, symlink
helper, executable without execute permission, special file, and attempted
production use by runtime-owned install; the A0 tests reproduce these
cases. Dev fixture in this cloud executor is user-owned (even "/"), so
production accepting a real immutable root-owned bundle must be exercised
in O1's nonroot image. Do not waive checks or mark production ready.

O1 installs a **dedicated** immutable provider bundle and audited Python
stdlib/system libraries. Use absolute paths; Python venv `--copies`,
remove unneeded default lib64 symlink at package build if present. Place
providers and dependency trees under root-owned read-only-to-runtime
directories; ensure script, Python executable, CA bundle, dependency
imports, native extension and shared library paths cannot be replaced by
runtime. A0 tree verification rejects symlinks, special files, and
>8192 entries / >32 directory depth; package accordingly. The tree check
does not authenticate contents or inspect system loader, mounts, ACLs,
capabilities, base interpreter or system libraries. O1 must secure these
via read-only production image, mode/ownership, drop capabilities, artifact
integrity, dependency review and patched base image. No runtime pip install,
no writable bundle, no production sandbox bypass.

Actual dependencies: OpenSSL 3 `libcrypto` and headers for A0, maintained
system C runtime / POSIX APIs. Linux native builds verified; macOS needs
explicit OpenSSL 3 headers/library discovery and link configuration, not
tested here. A1 private helper pinned `src/auth/google/requirements.txt`
(Authlib, joserfc, cryptography, requests, certifi and pinned transitives),
trusted Python 3 interpreter and native shared dependencies; A5 owns its
own requirements. Version pins are not hashes; O1 must lock verified
wheel hashes and immutable artifacts and independently validate offline
install+import+preflight in production packaging. A5 must keep trusted
sibling import explicit within immutable package. R2 owns global request
and child-process concurrency admission (hard 20 s individual deadline is
not aggregate worker/resource admission). Q4 owns real Google OAuth
readiness / login proofs; no claim of external production login here.

## Test evidence

With pinned Blood 0.0.26, OpenSSL 3, C compiler, Python and test-only
cryptography installed:

    TMPDIR=/path/to/private/scratch A0_FIXTURE_ROOT=/path/to/trusted/owned/dir tests/a0/run.sh

Real production Blood FFI code compiled in both dev/release; check, lint
(0 findings), five test groups per build passed. Cross-check AESGCM in
both directions with Python cryptography (not merely round-trip), tampered
version/nonce/ciphertext/tag/wrong key, max payload and malformed encoding,
SHA256 compared independently to hashlib, exact domain separation, fixed
digest matching, generated token encoding/uniqueness, symlink/writable
ancestor/file/FIFO/invalid path/executable and production ownership
rejection. This does not claim statistical entropy certification, timing
measurement, complete FIPS certification or deployment verification.
