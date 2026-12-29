# Plasma visual reset and native wire fixes

Base: main 505a5ec10e7b107bdec6e32f15860e8551de3fb8. Reference:
Linear's published UI refresh (https://linear.app/changelog/2026-03-12-ui-refresh)
and its application layout observed by independent QA. Original Plasma
branding and Pierre icons retained; no proprietary visual assets imported.
No additional dependency, network font, or simulated capability.

* Windowed, inset content surface, quiet neutral light/dark palette,
  compact sidebar and list rows, normal-case section labels, contextual
  channel highlight in thread, unified account popover, compact composer
  with contextual nested reply selection. Existing mobile drawer now
  functions at narrow widths; touch targets and keyboard behavior retained.
* B2 emits the C2 optional verified=true for the server-derived exact
  persisted actor attribution (not new authorization or active membership).
  The browser still refuses an unverified author rather than trusting a
  handle or display name; edit/delete authority remains server-side.
* Channel-summary pagination omits an older cursor for a short page or a
  full but exhausted page, using an exact-channel lookahead in the existing
  authorized read transaction. Forward message tail semantics unchanged.
* Real disposable native browser harness adds actual signed-in owner wire
  identity, single/multiple/exact-limit cursor pages, native post/reply,
  nested parent selection, channel-scoped mention lookup, reaction and reload,
  responsive 320/390/1280 layout, dark/light axe and outside-request checks.
  Meaningful preview workspaces, channels and posts are created by
  authenticated native requests in the disposable fixture, never shipped
  in product code or introduced into a real workspace.

## Reproduction

Run UI check and build, then a native build from this source:

    cd web && npm run check && npm run build
    cd .. && blood --frozen check --all-errors
    BLOOD_JOBS=1 blood --frozen build --dev --opt 0 --lto off -o /tmp/plasma-ui-patched

Run the native browser against a disposable A1 synthetic provider, its
pinned Python venv and actual built listener; no Google service or real
user data. Use an owned scratch directory and exact pinned toolchain.

    CHROMIUM_PATH=/path/to/chromium PLASMA_UI_SCREENSHOTS=/owned/screens \
      python3 tests/coordinator/live_ui_wire.py /tmp/plasma-ui-patched /path/to/venv 505a5ec1 /owned/scratch

The native fixture's generated credential and setup token are private,
short-lived, passed by stdin and not recorded. Browser checks do not prove
production OAuth, PostgreSQL, actual user permissions or unsupported
capabilities. Existing fixture UI suites additionally passed:

    CHROMIUM_PATH=/path/to/chromium node tests/ui/browser.mjs
    CHROMIUM_PATH=/path/to/chromium node tests/q6-ui/functional.mjs
    CHROMIUM_PATH=/path/to/chromium node tests/ui/editor.mjs

Patched native debug binary SHA-256:
f8e482235fbe351271ec56708966dc54b0f8f1e026ff6d7dad77d7fd59a2cfd9.
