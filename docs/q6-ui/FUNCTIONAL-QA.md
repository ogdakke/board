# Q6 independent functional UI QA: first pass (not release acceptance)
Exact swarm/ui-auth commit 3e38e607db7cab853771878abfa729963539602a, descendant of swarm/ui-polish d720ff62a79bb9d7f4ba949b6207fab51d166b6c. Synthetic fixture, NOT actual authenticated H1/H2 or product Q6 evidence. No deployment.

## Findings
- P1 Unknown commit: New thread, fill draft; intercept POST as connection reset. UI says result uncertain and disables button, but Ctrl+Enter dispatches second POST before refresh. Apply same unknownCommit gate inside submit handler, all keyboard/form paths; preserve idempotency key and block fresh IDs/changed content until authoritative reconciliation or explicit user decision.
- P1 Renew: Claim task r3, click Renew lease. HTTP success throws away claim proof; Complete/Release disappear and status says proof unavailable. Align renewal to authoritative response; keep or replace credential in memory only according to actual producer contract and verify epoch, actor, expiry; if renewal unsupported don't advertise. Add real renew-then-complete fixture behavior.
- P2 Keyboard New thread: Focus falls to body because opener removed; focus textarea on open, restore opener on cancel and meaningful target after successful submission.
- P2 Normal technical thread on 195 CSS px scrolls horizontally (document/main width 244 vs 195); tree view button clipped. Wrap attachment heading/actions, usable target focus/scroll.
- P1 mobile: At 390 and 195 CSS px, one valid 120-char unbroken author name, long filename, title and ~10k repeated unbroken message causes scroll width 1025px. Apply containment/wrapping to message-meta strong, row-meta children and other data names/attachment/task fields; stress all surfaces.

## Independent evidence
Fresh npm ci, npm run check, npm run build passed. Actual headless Chromium inspected via Playwright. tests/q6-ui/functional.mjs intentionally exits nonzero while regressions persist and can be copied to fixed UI checkout; browser fixture loaded real production static bundle and self-only CSP with wasm-unsafe-eval and inline styles. No external network or uncaught exceptions in ordinary workflow. 401 clears authenticated state, invitation form gates submission, non-Google OAuth response rejected. No real OAuth or external accounts contacted. Offline error hides stale threads and retry restores them; authorized empty channel; workspace switch clears old draft/content; read-only capability controls show no writes; storage contains board-theme only; task token not in rendered DOM. Keyboard navigation to a different route focuses main. Dark/light theme toggle works, reduced-motion browser context used. Axe zero automated violations: signed-out, dark channel 320/390/768/1280, dark technical thread 390/1280. Normal channel and technical thread fit 320/390/768/1280; normal channel fits 195. Long valid data stress fails. Axe is not a screen-reader manual test. Strict CSP (no inline style) not validated, fixture uses documented CSP. No real backend, real task lease expiration, auth callback, invitation validity, session revocation, actual upload or production private data assertions.

Screenshots visually inspected at 195 and 390: dark thread at 390 restrained/readable with aligned metadata, attachments, reply divider and technical code area; 195 attachment action visibly clips, long actor name displaces viewport. Screens not committed; reproduce locally:

    cd web
    npm ci
    npm run check
    npm run build
    npx playwright install chromium # or compatible existing CHROMIUM_PATH
    cd ..
    QA_SCREENSHOTS="$(pwd)/qa-screens" node tests/q6-ui/functional.mjs

Cloud resource note: existing Chromium binary used because browser CDN unavailable; run with unique TMPDIR and avoid parallel browser/axe on constrained worker. Existing owner test: early simultaneous run crashed target during axe; independent full run completed with above checks. Test fixture explicitly disposable. Do not deploy from this branch.

