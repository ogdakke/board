# Native public auth/MCP admission gate

Scope any optional edge rate rules to this Plasma instance. On a shared zone, avoid path-only rules that would also affect sibling services. Operators can use Cloudflare WAF or Tunnel; neither is required by the native admission layer. Native process-wide rate buckets protect only registered Plasma auth/MCP routes. The worker pool remains bounded; there is no separate per-agent request-count quota after authentication. Admission is before opening DB or invoking auth helpers; method/path classification comes from router IDs after expected Host check. No forwarding header or attacker-controlled IP key is trusted; no dynamic map/eviction, eight fixed buckets, shared across all workers in one process. This is a conservative abuse bound, not a distributed edge DDoS guarantee. For multi-process deployment, multiply by process count until a separate shared limiter is implemented. An attacker can exhaust a category for legitimate callers; separate critical callback/revoke buckets limit collateral denial. Ordinary routes not rate-limited by this layer.

| Category | Rate/s | Burst |
| --- | ---: | ---: |
| Google login start/link | 4 | 8 |
| Google callback | 8 | 16 |
| OAuth authorize GET/POST | 8 | 16 |
| OAuth token | 8 | 16 |
| OAuth revoke | 4 | 8 |
| OAuth client registration | 4 | 8 |
| OAuth metadata (2 routes) | 30 | 60 |
| MCP exact routed GET/POST/OPTIONS/DELETE | 80 | 160 |

Integer fixed-point token bucket and monotonic clock, backward clock fail closed, cap before multiplication (overflow-safe). All limited responses 429 JSON generic no-store with Retry-After: 1; never HTML captcha, credential or attacker-supplied content. Auth revalidation still occurs for admitted requests. Resource-limited worker queue/body bounds remain upstream; no claims about per-IP rate or network DoS. Restart resets in-memory buckets; no persisted credential or personal identifiers.

Tests: native unit deterministic time/refill/cap/backward/bucket isolation/exact route classification in `src/runtime/http/admission.blood`; actual TCP disposable fixture `tests/coordinator/public_admission.py` using exact candidate binary+source and pinned signed provider bundle (same as root MCP OAuth test). Execute with `--repo`, `--revision`, `--binary`, `--sha256`, `--venv`, `--scratch`, `--out`; no production credentials. Actual listener checks malformed token/revoke/registration floods with varied spoofed forwarded headers, independent callback/revoke/MCP allowance, unchanged RFC9728 challenge, 429 no-store + retry, refill and normal unmetered route, graceful shutdown. Require actual test pass before removing outer Board-only Access gate. SDK rate failures must not retry automatically or broaden scope. The independent per-principal simultaneous-stream limit still applies.
