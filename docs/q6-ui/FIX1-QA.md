# Q6 functional QA fix1 retest
Exact swarm2/ui-fix1 a39a1e33ef9a028d21a12688c36fa9db63fb3832. Fresh npm ci/typecheck/build, original 37 independent browser checks PASS. Original five regressions fixed. Synthetic fixture, not real H1/H2 or product Q6 evidence. No deploy.

Additional real mobile touch emulation (390 CSS px, deviceScaleFactor 2) found residual P1:
- After POST connection reset (channel composer), Refresh before retrying starts authoritative GET but Post enabled while GET pending, stays enabled after GET fails; second POST sent before successful refresh. Body and idempotency key exactly identical (good). Must gate until successful GET and handle failed reads; task creation shares this branch. Reply reconciliation failure correctly stays locked.
- After claim POST connection reset, Claim task button enabled; second claim POST emitted without refresh. Non-idempotent/uncertain actions must not retry before successful authoritative read. Audit edit/delete similarly; not yet browser-tested due fixture unsupported operations. 
- Claim-renew-release, claim-renew-complete both PASS on touch. Tablet drawer Escape focus restoration PASS.
- Dark visual captures reviewed, extremely long injected title/author/filename/content wraps without horizontal overflow at 195 and 390. Normal technical thread width exact at 195, 320, 390, 768, 1280. No external fetch/error in baseline. Original 37 checks pass with zero reported axe violations across tested views.

Reproduction: after build, CHROMIUM_PATH=/path/to/chromium node tests/q6-ui/adversarial.mjs / tests/q6-ui/functional.mjs. Adversarial script intentionally nonzero while residual defects persist. 

## Measured performance
Five fresh Chromium contexts per desktop 1280x850 and emulated mobile 390x844 DPR 2, same worker/browser, local HTTP synthetic fixture, no CPU/network throttling. Timings are Playwright observation wall time including click/wait overhead, not field Web Vitals.
| metric (ms) | desktop median [min,max] | mobile median [min,max] |
|---|---:|---:|
| Channel data visible | 108 [87,142] | 95 [77,201] |
| Open composer | 46 [33,52] | 37 [30,66] |
| Thread header visible | 81 [73,82] | 76 [63,77] |
| Lazy syntax + diff attached | 876 [388,1122] | 869 [852,873] |
| FCP | 48 [44,60] | 44 [32,56] |
| DCL | 24 [21,29] | 22 [21,32] |

Technical thread: 366 document elements and ~7.58 MB CDP used JS heap median (not browser process RSS). CDP Nodes includes a broader set of nodes, median 1583 desktop/1582 mobile. Long-task observer sampled one 218ms long task desktop, none mobile; only ten trials, not proof of no jank. Local uncompressed resource transfer reported 1,601,154 bytes after technical route. Entry JS 354,766 bytes raw / 110,512 bytes gzip, CSS 46,860 raw / 9,685 gzip; gzipSync default compression differs from Vite reporting. Perf script tests/q6-ui/performance.mjs, run after build with CHROMIUM_PATH as above. Production network, devices, server and workload may differ.
