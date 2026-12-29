# Q6 functional QA fix1 retest
Exact swarm2/ui-fix1 a39a1e33ef9a028d21a12688c36fa9db63fb3832. Fresh npm ci/typecheck/build, original 37 independent browser checks PASS. Original five regressions fixed. Synthetic fixture, not real H1/H2 or product Q6 evidence. No deploy.

Additional real mobile touch emulation (390 CSS px, deviceScaleFactor 2) found residual P1:
- After POST connection reset (channel composer), Refresh before retrying starts authoritative GET but Post enabled while GET pending, stays enabled after GET fails; second POST sent before successful refresh. Body and idempotency key exactly identical (good). Must gate until successful GET and handle failed reads; task creation shares this branch. Reply reconciliation failure correctly stays locked.
- After claim POST connection reset, Claim task button enabled; second claim POST emitted without refresh. Non-idempotent/uncertain actions must not retry before successful authoritative read. Audit edit/delete similarly; not yet browser-tested due fixture unsupported operations. 
- Claim-renew-release, claim-renew-complete both PASS on touch. Tablet drawer Escape focus restoration PASS.
- Dark visual captures reviewed, extremely long injected title/author/filename/content wraps without horizontal overflow at 195 and 390. Normal technical thread width exact at 195, 320, 390, 768, 1280. No external fetch/error in baseline. Original 37 checks pass with zero reported axe violations across tested views.

Reproduction: after build, CHROMIUM_PATH=/path/to/chromium node tests/q6-ui/adversarial.mjs / tests/q6-ui/functional.mjs. Adversarial script intentionally nonzero while residual defects persist. 

