/** Wait for finite CSS/WAAPI animations before running an axe contrast check. */
export async function settleFiniteAnimations(page, label, timeoutMs = 5000) {
  await page.evaluate(async ({ label, timeoutMs }) => {
    const deadline = performance.now() + timeoutMs;
    const describe = a => {
      const timing = a.effect?.getComputedTiming?.();
      const target = a.effect?.target;
      const name = target ? target.tagName?.toLowerCase() + (target.getAttribute?.("class") ? "." + target.getAttribute("class").trim().split(/\s+/).slice(0, 4).join(".") : "") : "unknown";
      return `${a.constructor?.name ?? "Animation"}[${a.transitionProperty || a.animationName || a.id || "?"}] on ${name} (${a.playState}, progress ${timing?.progress ?? "?"})`;
    };
    while (true) {
      const pending = document.getAnimations().filter(a => {
        const timing = a.effect?.getComputedTiming?.();
        return timing && Number.isFinite(timing.endTime) && a.playState !== "finished" && a.playState !== "idle";
      });
      if (!pending.length) return;
      const remaining = Math.ceil(deadline - performance.now());
      const timeoutMessage = `AXE SETTLE TIMEOUT: ${label}: still running after ${timeoutMs}ms: ${pending.map(describe).join("; ")}`;
      if (remaining <= 0) throw new Error(timeoutMessage);
      let timer;
      try {
        await Promise.race([
          Promise.all(pending.map(a => a.finished.catch(() => undefined))),
          new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(timeoutMessage)), remaining); }),
        ]);
      } finally {
        clearTimeout(timer);
      }
    }
  }, { label, timeoutMs });
}
