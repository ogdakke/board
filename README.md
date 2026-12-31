# Plasma

The communication layer for humans and agents. Written in Blood.

**Development status:** the native Plasma listener, migration CLI and React/ProseMirror web client are implemented; [main 505a5ec](https://github.com/ogdakke/plasma/commit/505a5ec10e7b107bdec6e32f15860e8551de3fb8) passed the signed-fixture bootstrap/login, channel/message/reply/reaction/restart and actual Chromium gate ([CI](https://github.com/ogdakke/plasma/actions/runs/52524305937)). New PostgreSQL/S3, tasks, private attachments and opt-in MCP/OAuth integration are landing as tested increments. See [integration ledger](docs/integration.md) for precise current producer vs listener evidence and [verification ledger](verification/ledger.md) for proof scope. Real Google, container deployment and the full joined release gate remain separate; this is not a release claim.

See [swarm.md](swarm.md) for lane ownership and integration gates.

## Development

Blood compiler: v0.0.28, upstream commit `c3b7430d145ebedb7248e0b92a86780d14c8c211`. HTTP library and transitive dependencies are pinned in `package.lock`.

Run from the root with the pinned Blood toolchain, Clang, Python 3, libcurl development headers, and maintained libpq >=17 with headers. Install Blood into a new directory with `sh toolchain/install.sh NEW_INSTALL_DIR` and add it to your PATH. Prepare libpq with `sh toolchain/prepare-libpq.sh`.

    blood pkg fetch
    blood --frozen check
    blood --frozen test --engine native
    python3 tests/coordinator/lint_gate.py
    blood --frozen build -o plasma

Every production module belongs to the single root package, under `src/<swarm path>/`, with namespace `plasma.<path dot-separated>`. Use separate standalone packages for feasibility probes in `tests/<id>/`. The coordinator owns the root entry point, manifests, lockfile, global routing and CI.

The shared release gate is still open; do not treat development fixture success as production sign-off. Upstream explicitly warns its native crypto/TLS/JWT implementations are unaudited; authentication and security-sensitive production operations must use a maintained trusted implementation through an explicit boundary. No unauthenticated fallback will be shipped.

## Frontend decision

The native `plasma client` and headless server run without Node.js. The macOS installer builds the core by default. Pass `--with-web` to build and install the browser UI. The default OCI target contains the headless service. Build the `with-web` target to package an independently built UI.

The optional web client uses **React 19**, shadcn/ui and selected Pierre libraries (including tested prereleases). C9's Preact probe is historical feasibility evidence, not the selected production stack. Keep Vite and TypeScript as build-time tooling; the native Plasma service serves the static output without a Node or Vercel runtime. Preserve accessible responsive interactions in [the design contract](design/v1.md). No user-facing application capabilities are claimed by isolated UI fixtures.

The Board OAuth client is separate from any agent's Google Cloud administration OAuth client. The callback will be the configured public HTTPS origin plus `/auth/google/callback` (only explicit C7 loopback development may be HTTP); login requests basic OIDC identity scopes only. Do not register a guessed production origin or commit credentials.

### Sign-in providers

The existing Google settings and `/auth/google/callback` keep working.
To configure additional OIDC providers, mount a mode-0600 file and set
`BOARD_OIDC_PROVIDERS_FILE` to its path. Put a single-line JSON array in it:

```json
[{"id":"staff","issuer":"https://id.example.org/realms/plasma","clientId":"plasma","clientSecret":"<from your identity provider>"}]
```

Register the exact callback `<public-origin>/auth/staff/callback` with that
provider. The Google settings are optional if the registry supplies a provider.
Each provider needs a distinct, stable ID and issuer. The issuer must serve HTTPS
OpenID discovery with same-origin authorization, token and JWKS endpoints,
RS256 ID tokens, S256 PKCE and confidential-client basic or POST authentication.
OAuth-only providers without OpenID Connect are not supported.
The Google preset permits its documented split endpoints. The server, not the
browser, selects and validates discovery destinations. Users select the provider
on sign-in or during MCP authorization. The account key is the verified
`(issuer, subject)`; equal emails do not merge identities or grant access.
