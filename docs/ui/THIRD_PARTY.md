# Third-party UI sources

Board adapts official shadcn/ui (MIT, copyright 2023 shadcn; see SHADCN-LICENSE.txt) registry's New York v4 `sidebar-07` structural template and `button`, `badge`, `input`, `textarea`, `separator` primitives. The shell uses the collapsible sidebar/header/inset concept and replaces example projects/user data with real capability-gated Board views. Primitives retain variant structure and accessible Radix Slot/Separator, adapt sizes and imports; `cn` uses clsx only to avoid shipping an unnecessary class-conflict resolver (fixed variants). The upstream registry at `https://ui.shadcn.com/r/styles/new-york-v4/<name>.json` was fetched for these files (SHA-256 of exact input):

- sidebar-07: `54789cc67edf51a0da25a80c4d68910373edb4354142fdc6dcb2c059aed5f11c`
- button: `4b8d7d848742727973c1b088af8d15f0b628272a1316f2d2fa344e73ddff9e9c`
- badge: `0f988b37cf1c56e7ecc83b1dcf24c9af4e73ce4341da5caf2c9d9b07a551319b`
- input: `b1fffa12ba72ce30a291749012b47235eda110648b8106725ced22b5b31c8f1b`
- textarea: `2367d3964326b19ca2355f872d08153c86932abd4b103b5fd02039a3f2cb8ae5`
- separator: `4242a9fe839cae9083acff1280b7cccfda10e97bbc83283aed12d2d12bebdc6a`

Pierre packages are published npm dependencies (Apache-2.0, exact versions and integrity in lock): `@pierre/icons@2.0.0-beta.6` (navigation and actor glyphs), `@pierre/words@0.3.0` (Markdown, no math), `@pierre/highlights@0.7.0` (syntax), `@pierre/theme@2.1.0` and `@pierre/theming@1.0.2` (theme palette/contrast), `@pierre/diffs@1.7.3` and `@pierre/patches@0.0.1` (unified patches), `@pierre/trees@1.5.0` (safe flat attachment labels as tree). All eight actually used; no counterfeit libraries. Upstream package license files installed with npm; include all relevant dependency license notices in coordinator's release packaging. Board logo is original vector artwork and matching square PNG, not a third-party brand.

No Mobbin assets or references have been copied; access to its MCP was not established during this implementation. Visual direction is neutral, dense, quiet and minimal (inspired by the user's Linear/Vercel direction, not an imitation).
