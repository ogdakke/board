# Q6 independent fix2 retest: Plasma
Exact ogdakke/plasma swarm2/ui-fix2 82ee7e31cd950ab56105e8e77cf739de21d3c9a1. Production static browser bundle against disposable local synthetic fixture, NOT real authenticated H1/H2 product acceptance. No deployment.

Fresh npm ci, typecheck, build passed. Existing 37 independent functional and 11 adversarial checks all passed (branding selector updated). New independent ProseMirror editor and mutation lookup tests 17/17 passed: real autofocus, embedded @ no trigger, caret-anchored menu, mention Enter no mutation, mention node undo/redo, IME Ctrl+Enter guard, hostile HTML/SVG/image/javascript link paste sanitized, code-block @ doesn't open mentions, wire includes actor ID and formatted code/bold, committed-but-disconnected POST reconciles via 1 exact lookup and no duplicate mutation, mobile touch selection, Escape closes, unknown mention Enter no submission, missing actor capability issues no actor lookup or suggestions, no external requests or errors. Previous P1 channel refresh pending/failure gating and claim unknown no second mutation both pass. Touch claim-renew-release and claim-renew-complete pass. Existing actor-scoped lookup synthetic only.

Residual P2: axe link-name violation at 195 CSS px, header-mobile brand workspaces link. Brand text hides at <=240 and img alt empty; assign explicit descriptive aria-label to Brand. 390 and 1280 axe with editor and open mention popup both zero violations. Editor widths match viewport 195/390/1280, keyboard cancel restores opener all widths. Existing baseline axe normal channel/thread 320/390/768/1280 and signed-out zero; baseline normal and long-content overflow pass. No P1 residual observed in covered fixture flows. Source note: editing an existing message still uses plain textarea, not ProseMirror; new thread/task and reply use new editor. Real screen reader, actual IME keyboard, real mobile device, producer authorization not established by emulation.

## Measured performance
Same Chromium script, five fresh contexts desktop and mobile emulated, localhost synthetic fixture, no throttling. Median ms (min,max).
| metric | fix1 desktop | fix2 desktop | fix1 mobile | fix2 mobile |
|---|---:|---:|---:|---:|
| Channel data visible | 108 (87,142) | 153 (100,318) | 95 (77,201) | 100 (97,142) |
| Open composer | 46 (33,52) | 68 (39,82) | 37 (30,66) | 59 (52,66) |
| Thread header | 81 (73,82) | 81 (71,97) | 76 (63,77) | 78 (72,219) |
| Lazy syntax + diff attached | 876 (388,1122) | 120 (104,139) | 869 (852,873) | 165 (123,260) |
| FCP | 48 (44,60) | 72 (56,104) | 44 (32,56) | 60 (56,68) |

CDP used JS heap median fix2 desktop 8,196,472 B/mobile 8,207,648 B vs fix1 ~7.58 MB; this is JS heap NOT browser RSS. 393 document elements vs366; broader CDP node counter 1522/1521. Long task observations one desktop 58ms vs fix1 218ms, zero mobile on both. Local uncompressed resource transfer median 2,069,052 B vs1,601,154 B after thread technical route. Entry JS 371477 raw/116752 gzip, CSS 48358 raw/9943 gzip (gzipSync default compression); total gzip 126695 B vs fix1 120197 B. Larger editor-loaded resources and slight FCP/composer cost, much faster lazy technical rendering in these runs; timing includes click/wait overhead, not field Web Vitals. Real device, network, server, workloads may differ.

## Repro
After build, CHROMIUM_PATH=/path/to/chromium node tests/q6-ui/{functional,adversarial,editor-independent,editor-accessibility,performance}.mjs (run individually). QA_SCREENSHOTS optional absolute output dir, editor-accessibility intentionally nonzero while 195 brand violation remains. Screens visually inspected 390 editor/mention, clean dark mobile layout without horizontal scroll. No actual user data tested.

