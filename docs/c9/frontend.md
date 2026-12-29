# C9 frontend tooling decision proposal

**Coordinator decision required; C9 did not create production web manifests,
runtime routes, or a frontend implementation.** Recommend Preact + TypeScript
with Vite static build, native HTML/CSS and a small shared route/context layer.
The preserved product backend/authorization stays Blood with the separately
approved maintained TLS/crypto adapters. Node/build tooling is build/test-only;
the native server can serve versioned assets and an authenticated shell without
Node in the runtime image. No external CDN, Vercel platform dependency, SSR
Node service, or client framework that forces shared mutation logic.

## Why this option

| Option | Strength | Tradeoff |
| --- | --- | --- |
| Native HTML/vanilla TypeScript, Vite | fewest dependencies, native a11y | more lifecycle/cleanup and component consistency work across U1/U2/U3 |
| **Preact, TypeScript, Vite** | typed components, small static bundle, hooks for cleanup, native HTML; independently owned lane components | shared component/context contract and routing needed; pin packages and build assets |
| React/full SSR framework | rich production ecosystem | larger runtime/tooling, server duplication and auth/caching risk for this small self-hosted application |
| server-rendered Blood HTML only | one language/server, minimal front-end JS | rich thread/task/claim state, reconnect, focus/scroll and mobile composer would require significant JS anyway; Blood HTML capabilities not established for complete UI |

Proposal:
- Use current verified build-compatible candidate versions **Preact 11.3.0,
  Vite 8.4.6, TypeScript 7.1.2**, Node 24.24.0 test baseline. Exact lockfile
  pinned by coordinator; no version ranges. Vite compiles Preact JSX with
  `jsx: react-jsx`, `jsxImportSource: preact`; TS 7 requires
  `types: ["vite/client"]` for CSS side-effect imports. Vite build is not
  automatically a type check; run `tsc --noEmit` separately. No JSX plugin
  needed for fixture production build. If HMR later needs plugin, evaluate
  maintained Preact preset separately; no guessed dependency.
- Keep shared shell, auth/context generation state and typed request adapter
  under coordinator-owned `web/`, lanes own exact existing `web/account`,
  `web/threads`, `web/tasks` paths. Port names and serialization from C9
  and real H1/H2 producers; config mounts assets and UI route base explicitly.
  Each lane exports narrow typed view entry, not global router or global CSS.
  Use CSS custom properties from C9 JSON and local styles scoped by lane.
- Shared dependency-free components for button, field, notice/banner,
  panel/empty view, dialog, paginated list, loading and actor/status badges.
  Native form, HTML landmarks, headings, focus management; no heavy design
  system or CSS runtime unless justified. Use DOM text for messages, escaped
  user content, no unsafe HTML. Router can be a small typed route adapter
  using History/URLSearchParams and link navigation, native form semantics
  for auth. No synthetic API or local authority. No global mutable
  tenant-crossing store; generation-keyed context, explicit abort and purge.
- Production static assets content-hashed build outputs, no inline secrets,
  source maps not public by default; immutable cache only hashed public
  static assets, authenticated responses and HTML appropriate no-store
  under coordinator/H2 decisions. Strict CSP and same-origin requests;
  no service worker or analytics by default. Import JS/CSS locally,
  use no runtime third-party script or fonts. Google OIDC remains server
  navigation and trusted OIDC redirect, not browser token storage.
- Recommended Q6 harness @playwright/test 1.66.1, @axe-core/playwright
  4.14.1 (registry checked). Headless browser and axe for keyboard,
  role/label, contrast and overflow checks; manual screen reader/keyboard,
  device zoom, touch targets, theme, reduced movement still required.
  CI installs browser once with pinned test runner or validated explicit
  browser binary (coordinator). Do not count synthetic fixture tests as
  end-to-end product tests. Browser tests against private test credentials,
  not real user accounts.
- Native CLI selection/proof/secure transport remains U4/C3/C7 decision.
  Frontend package is not its implementation or fallback.

## Probe and commands

A minimal isolated Preact/TSX stateful component fixture is in
`tests/c9/frontend-probe/`. It is not a Board service, not in production
`web/`, and does not contain real auth/data/capabilities. Reproduce in a
temporary copy:

```sh
tmp=$(mktemp -d)
cp -R tests/c9/frontend-probe/. "$tmp/"
(
  cd "$tmp"
  npm ci --ignore-scripts --no-audit --no-fund
  npm run check
  npm run build
  CHROMIUM_PATH=/path/to/validated/chromium node verify.mjs
)
# run only the static contract tests (no browser dependency):
node --test tests/c9/contract.test.mjs
```

Actual build probe on Linux Node v24.24.0, npm 11.21.3:
registry lookup returned exact versions above (2026-12-29); npm install
succeeded; first typecheck detected CSS module declarations absent, fixed
with vite/client; typecheck passed and Vite production build passed.
Fixture outputs 13,915 raw bytes JS (gzip 5.92 kB per Vite), 223 bytes CSS
(gzip 0.18 kB) and .35 kB HTML. This is a feasibility number for one
component, **not** a Board size budget/result. Suggested initial performance
budget for shell + first route <=120 kB actual gzip JS/CSS combined, excluding
file contents; measure before claiming. Route splitting only if it helps,
avoid loading admin UI on ordinary client. Real code/server CSP/browser
support, multi-workspace cache safety, production visual/a11y, live events,
Google, API/CLI and Docker remain Q6 acceptance.

For release evidence, run browser checks on clean native and Docker
integrated artifacts using real producer data, not the C9 fixture. Review
pin and transitive lock security before merging production dependency changes.

Browser harness probe: the pinned Playwright CDN chromium-headless-shell
download returned HTTP 403 in this environment and the system chromium
wrapper pointed to a missing executable. An isolated npm
`@sparticuz/chromium@158.0.1` browser binary successfully ran the same
fixture via CHROMIUM_PATH (not a production dependency; no credentials,
network service data or live app). Chromium launched in browser test,
three widths 320/390/1280: keyboard Tab+Enter activated the button,
screen-reader status text changed, document scrollWidth matched viewport,
axe returned zero violations for this **single fixture**. Explicit
`browser.newContext()` required by AxeBuilder for its auxiliary page.
The SVG concept rendered and was visually inspected in the same browser.
Teams should use Playwright's pinned browser install or their validated
binary in CI; this alternative local binary is not a Q6 browser matrix pass.
