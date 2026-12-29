# C9 handoff — experience contract v1.0.0

Owner boundary: `design/`, `tests/c9/`, `docs/c9/`. No edits to
root manifests, compiler pin, lockfiles, runtime routing, shared UI,
CI or release. No deploy/publish.

## Files and integration

- [Experience contract](../../design/v1.md): routes/ownership, responsive
  style and accessibility, U1 account/workspace/admin, U2 channels/threads/
  files/inbox/search, U3 task state and claim safety, U4 native CLI, error/
  loading/disconnect and event catch-up.
- [Machine contract](../../design/contract.v1.json): candidate C2 route IDs,
  explicitly pending H2/C3 operations, state/ownership, design tokens,
  responsive breakpoints and CLI conventions.
- [Visual concept](../../design/board-wireframes.svg): invented fixture data,
  wide reading panel and dark mobile queue; self-contained vector document.
- [Tooling proposal](frontend.md): Preact 11.3.0, Vite 8.4.6, TypeScript
  7.1.2 static build, Node build/test only. Coordinator chooses and pins
  production dependencies. No framework-specific production files.
- Tests: `scenarios.json` contains 28 design/QA cases for U1–U4, Q6 and
  shared context/event handling. Each `productionVerified:false`.
  `contract.test.mjs` validates exact C2 candidate route IDs, no deferred
  API claims, permission and proof gates, theme contrasts, CLI semantics,
  accessible states, explicit not-verified status and self-contained SVG.
  `frontend-probe/` independently locked synthetic compile/browser probe.

Consumed C2/C8 main `ed193c1bbbc2b2f19496defc60e6a5e6f106599a`, C3
`812687913a99ac17c005970a1d4b0deb7ddd3091` (swarm/c3), C7 early
`28fadd685dea076b2f1f3013e3c11afa9ad3cf14` (swarm/c7), C1 Blood
5e39bf1df33b6f948a10ad29dc8060682bf0233d v0.0.26.
C2 upstream pin b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478.
Contract references pending producers rather than inventing HTTP endpoints.

## Verification (fixture only)

```sh
node --test tests/c9/contract.test.mjs  # 8/8 pass
# Reproduce separate compiler/build/browser fixture from docs/c9/frontend.md.
# npm ci --ignore-scripts; npm run check; npm run build
# CHROMIUM_PATH=/path/to/validated/chromium node verify.mjs
```

Actual Linux Node 24.24.0/npm 11.21.3 Preact/TSX typecheck passed,
Vite production build passed. 13.91 kB JS raw, 5.92 kB gzip. Browser
fallback Chrome headless via isolated @sparticuz/chromium 158.0.1 and
Playwright 1.66.1 / axe-core adapter 4.14.1: 320, 390, 1280px
keyboard activation, status update, no horizontal overflow, zero axe
violations in fixture. SVG rendered and visually inspected. These are
toolchain/fixture results, not feature verification. Playwright CDN
download unavailable HTTP 403 and system chromium wrapper broken;
explicit binary workaround documented, not a production dependency.

## Producer/interface prerequisites

- **Coordinator:** static `/board` UI route mount and shell distinct from
  H1/H2 workspace API base; choose Preact/Vite or other justified
  toolchain, own shared build/route/context/component interfaces and
  register C9 static test in CI if desired.
- **U1:** H2 exact session/CSRF, OIDC, bootstrap, invitations, workspace,
  membership/admin/delegation and logout operation schemas, typed
  permission and actual capability data; no implicit owner or email linking.
- **U2:** C2/H1 real channel and threads shapes/pagination, S3/H2 upload
  limits and private streaming, B3/B5 authorized inbox/search, C8 replay/
  cursor invalidation. Retain draft only within same context.
- **U3:** B4/H1 claim proof transport and authoritative state/time,
  C3 task.fail/task.block_claimed/task.block/unblock/reopen approval.
  Conditional controls absent until verified; disabled stale proof,
  no recovery via GET/browser storage.
- **U4:** C1/C3/C7 maintained secure external TLS and CLI credential/
  proof channel; explicit unknown or unsupported outputs, no insecure
  fallback, exact H1/H2 producer operations.
- **Q6:** implement and run black-box scenarios against clean native and
  Docker artifacts, real Google test credentials, private upload and
  two real authenticated task claim workers, actual live reconnect and
  revocation. Test browser keyboard/mobile/zoom/dark/light/forced colors,
  focus, manual accessibility + axe; CLI stderr/stdout, exit codes and
  persistence. None of these product behaviors verified yet.
