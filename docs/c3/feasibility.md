# C3 feasibility and handoff (2026-12-29)

Contract: [v1 authorization contract](../../src/contracts/auth/v1.md).
Acceptance data: [58 scenarios](../../tests/c3/fixtures.json), 30 policy cases
and 28 cross-lane cases. These are acceptance requirements, **not** claimed
passing implementation tests. C3 has no prerequisite; dependent lanes can
start from the contract while C1 establishes the build/package paths.

## Production boundary decision

Blood is pre-alpha. The upstream maintainers explicitly warn that its
cryptography, TLS and JWT packages are not suitable for production use.
Do not use Blood `std.crypto`, `pkg/tls`, `http.tls`, or `pkg/jwt`
for secrets, token signature validation, outbound TLS, or serving TLS.
This is a release blocker, not a feature to implement with guessed primitives.

Coordinator confirms a **small Python auth helper** is a reasonable language
boundary for A1; actual application business logic, persistence and access
policy stay in Blood. Authlib + joserfc and cryptography/stdlib TLS are
maintained dependency candidates with the concrete evidence below, not a claim
that this helper is audited or production-ready. C1/A1 must prove the native
process/IPC integration and pin reviewed dependent versions/hashes.

* Keep Google OAuth Client configuration and verified issuer allowlist in the
  helper, not client-supplied URLs. Expose a minimum typed, length-bounded
  request/response interface over a local Unix socket with private directory
  and restrictive permissions, or a Blood FFI boundary proven safe by C1.
  The helper must never listen on a public interface. Use request timeout,
  process readiness, explicit errors and no logging of secret request/response.
* Proposed calls: `startLogin` (fixed trusted issuer/client/redirect config,
  returns authorization URL and attempt-bound cryptographic values), and
  `exchangeAndVerify` (one verified state/binding/nonce/PKCE exchange),
  `secureRandom`, `digest`/constant-time compare and managed AEAD protection
  where persisted verifier needs encryption. Restrict size/algorithm/operation;
  do not provide arbitrary signing, decoding, fetching or shell operations.
  Never return private Google client secret or upstream access/refresh/ID token
  to agent-facing code. Verified identity alone is an input to Blood account
  mapping and session issuance. The authoritative database consumes attempts
  and verifies grant/membership/session revocation; helper does not decide
  workspace membership, actor attribution, authorization or task permissions.
* Trust boundary is fail closed on invalid socket, crash, TLS error,
  unavailable issuer/JWKS or malformed result. No fallback to unauthenticated,
  unsigned or Blood-native cryptography. Separate service UID/sockets where
  practical, restrict container access to helper, verify local peer and
  canonical configured public URL. Use audited maintained TLS termination
  (e.g. Caddy/nginx or existing configured ingress), trusted proxies only.
* A5 separately needs an **established authorization server implementation**
  conforming to C6. Options include integrating maintained Authlib authorization
  server library in its own boundary or external established AS such as Ory
  Hydra. Hydra documents opaque token introspection and revocation; as an
  external process it adds operational storage requirements, which must be
  reconciled with C4/C7 single-node SQLite default. No AS implementation,
  integration or feature claim made by C3. A5 must prove authorization-code S256
  PKCE, exact MCP resource audience, issuance/introspection, grant revocation,
  metadata/registrations required by C6, and real supported client behavior.
  Never substitute Google ID tokens for Board credentials.

## Reproductions and observed results

### Real primitives and public discovery

On Linux cloud executor, Python 3.12.16; cryptography 50.0.0 (backed by OpenSSL
4.0.1); PyJWT 2.13.0; Python ssl OpenSSL 3.5.10. Ran probe from stdin before
publishing byte-identical script to branch. No signing key persisted or real
user identity involved.

```sh
python3 -m venv /tmp/board-c3-crypto-venv
. /tmp/board-c3-crypto-venv/bin/activate
pip install 'cryptography==50.0.0' 'PyJWT==2.13.0'
python tests/c3/crypto_probe.py --live-google
deactivate
```

**12/12 passed** (4.896 seconds). Certificate chain and hostname verification
were enabled; the cloud image defaulted to TLS1.2 minimum. Ubuntu CI exposed
a different minimum-version setting, so the probe now explicitly sets TLS1.2
as the required floor. The production boundary must configure that floor too.
Live public Google discovery request succeeded
and rejected against empty trust store with certificate verification error.
Live discovery had issuer https://accounts.google.com, authorization endpoint
https://accounts.google.com/o/oauth2/v2/auth, token endpoint
https://oauth2.googleapis.com/token, JWKS endpoint
https://www.googleapis.com/oauth2/v3/certs, RS256 and S256 support.
RS256 synthetic JWT verified; rejected incorrect/unknown key, tampered/wrong
signature, unsigned token, HS256 algorithm confusion, bad/missing nonce,
expired/future time claims, wrong issuer/audience and azp, missing required
claims. Accepted documented Google issuer aliases in the test. Verified
standard RFC7636 S256 vector and generated 256 independent opaque random
256-bit test tokens (uniqueness/length sanity only, not a statistical or
cryptographic proof of RNG). The JWT probe is not an OIDC client or complete
production verifier.

### Maintained OIDC library

Installed dependencies into a temporary isolated directory (cleaned upon exit);
Python 3.12.16, Authlib 1.10.0, joserfc 1.8.0, cryptography 51.0.1,
requests 2.34.2. The Authlib HTTPX import also worked but warns that its
underlying HTTPX integration is moving to HTTPX2; the actual verified client
probe uses Authlib's Requests integration.

```sh
python3 -m venv /tmp/board-c3-oidc-venv
. /tmp/board-c3-oidc-venv/bin/activate
pip install 'Authlib==1.10.0' 'joserfc==1.8.0' \
   'cryptography==51.0.1' 'requests==2.34.2'
python tests/c3/oidc_probe.py
deactivate
```

**3/3 tests passed** (0.035 seconds): real OAuth2Session generated expected
S256 PKCE/state/nonce URL; a synthetic, in-process provider inspected POST and
proved matching verifier, code, client ID and redirect URI; real joserfc
verified RS256 against a fixed public key set, then real Authlib CodeIDToken
validated claims. Invalid state rejected before any token exchange
(0 mock HTTP calls). Seven negative ID-token cases rejected: foreign issuer,
wrong audience, expired token, wrong/missing nonce, untrusted key and
invalid azp. The provider adapter exists **only** in the test. No production
adapter, OAuth callback, credential storage, AS, DB revocation, actual Google
sign-in or native Blood integration exists in C3.

## Integration checklist

- C2: reconcile operation vocabulary, actor IDs and domain ownership/state
  transitions. Extend policies only through explicit contract change.
- C4: add unique (issuer,subject), membership/workspace identity, scoped grant
  + credential reference records, bounded digest at-rest, one-use invitation
  and login attempts; authorization recheck in same serializable write +
  event transaction. Revocation races must pass Q4 and Q2.
- C6: core b01915d4bbce59b39f65a36a89282f40e72921a4; Events
  537c03d0815f422ce2b347651185164d53abbd32; Skills
  1556add740cef9fb4322ee084f6ecaa4574fdece. Protected resource canonical URL
  audience, RFC9728 metadata, appropriate OAuth challenges and no Google bearer.
- C7: configure secrets/enrollment proof, public/trusted proxy URL, helper
  private socket path, TLS roots, initial readiness/fail-closed behavior,
  absolute/idle sessions and delegation expiry, AEAD key ownership/rotation.
- C8: attach authenticated actor+grant IDs (no secret raw handles) to event,
  append only with permitted transaction; re-check permission before delivery.
- A1/A2/A3/A4/A5 and Q4: implement actual interfaces, test negative cases and
  real Google test credentials via secure deployment configuration (no live
  user credentials in git), grant revoked across browser/API/MCP/stdin,
  concurrent login/link/bootstrap/revocation. A5 must provide evidence of
  real AS/clients. Do not mark capabilities available until verified.

## Primary references

- [Blood release warning, TLS alternative](https://github.com/anomalyco/blood/releases)
- [Blood package README warning including JWT](https://github.com/anomalyco/blood/blob/dev/pkg/README.md)
- [Blood std crypto guidance](https://github.com/anomalyco/blood/blob/dev/std/crypto/README.md)
- [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
- [Google ID token claims reference](https://developers.google.com/identity/openid-connect/reference)
- [Google public OIDC discovery](https://accounts.google.com/.well-known/openid-configuration)
- [Authlib 1.10 HTTP OAuth client, PKCE and OpenID Connect](https://docs.authlib.org/en/stable/oauth2/client/http/index.html)
- [Python ssl verification](https://docs.python.org/3/library/ssl.html)
- [RFC 7636 PKCE](https://www.rfc-editor.org/rfc/rfc7636)
- [RFC 9728 Protected Resource Metadata](https://www.rfc-editor.org/rfc/rfc9728)
- [Ory Hydra token introspection](https://www.ory.com/docs/hydra/guides/oauth2-token-introspection)
- [Ory Hydra token revocation](https://www.ory.com/docs/network/hydra/reference/api/revoke-o-auth-2-token)
- [Go OIDC maintained client alternative](https://github.com/coreos/go-oidc) (documentation inspected, actual Go helper not tested).

Source branch `swarm/c3`; commits confined to assigned C3 paths.
No shared manifest, release, production deployment or account changes.
