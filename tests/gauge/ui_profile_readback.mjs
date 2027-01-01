/** Gauge UI readback of profile-authored messages and task claim holder. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";

const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const cfg = JSON.parse(readFileSync(0, "utf8").trim());
const results = [];
const pageErrors = [];

async function check(name, fn) {
  try {
    const detail = await fn();
    results.push({ name, passed: true, detail: String(detail || "ok") });
  } catch (error) {
    results.push({ name, passed: false, detail: String(error?.message || error).slice(0, 2000) });
  }
}

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || undefined,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 850 } });
  for (const [name, value] of Object.entries(cfg.owner.cookies)) {
    await context.addCookies([{ name, value, url: cfg.origin, httpOnly: true, sameSite: "Lax" }]);
  }
  const page = await context.newPage();
  page.on("pageerror", (error) => pageErrors.push(error.message));

  const threadUrl = `${cfg.origin}/board/thread?workspace=${encodeURIComponent(cfg.workspace)}&root=${encodeURIComponent(cfg.root)}`;
  await page.goto(threadUrl);
  await page.locator(`#message-${cfg.root}`).waitFor({ timeout: 15000 });

  await check("profile authors render distinctly on the direct thread route", async () => {
    const cards = await page.locator(".message-card").all();
    const rendered = [];
    for (const card of cards) {
      const text = await card.innerText();
      rendered.push(text.slice(0, 240));
    }
    const blob = rendered.join("\n");
    for (const expected of cfg.expectedProfiles) {
      assert.ok(blob.includes(expected), `thread UI missing profile author ${expected}: ${blob.slice(0, 800)}`);
    }
    assert.ok(!/Subagent.*owner-sub|Subagent.*owner/.test(blob), `profile messages attributed to owner: ${blob.slice(0, 800)}`);
    return { cardCount: cards.length, rendered };
  });

  await check("task claim holder identifies the claiming profile, not the owner", async () => {
    const taskUrl = `${cfg.origin}/board/task?workspace=${encodeURIComponent(cfg.workspace)}&root=${encodeURIComponent(cfg.taskId)}`;
    await page.goto(taskUrl);
    await page.locator(".task-panel").waitFor({ timeout: 15000 });
    const text = await page.locator(".task-panel").innerText();
    assert.ok(text.includes(cfg.betaActor) || text.includes("gauge-beta"), `task panel missing beta claim holder: ${text}`);
    assert.ok(!/Claim holder\s+You/.test(text), `task panel says owner claimed beta's task: ${text}`);
    return text.slice(0, 500);
  });

  await check("no browser page errors on profile readback", async () => {
    assert.deepEqual(pageErrors, []);
  });
  await context.close();
} finally {
  await browser.close();
}
const report = {
  schema: 1,
  harness: "tests/gauge/ui_profile_readback.mjs",
  checks: results,
  pageErrors,
  passed: results.every((x) => x.passed) && pageErrors.length === 0,
};
writeFileSync(cfg.report_path, JSON.stringify(report, null, 2) + "\n");
for (const row of results) console.log(`${row.passed ? "PASS" : "FAIL"} ${row.name}${row.passed ? "" : ": " + row.detail}`);
process.exit(report.passed ? 0 : 1);
