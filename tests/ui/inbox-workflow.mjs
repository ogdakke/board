/** Inbox master-detail, auto-read on open, keyboard next/keep/remove, and type-to-focus composer. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { makeFixture } from "./fixture-server.mjs";
const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const fixture = await makeFixture();
fixture.setSecondInboxItem(true);
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
const until = async (check, ms = 8000, label = "condition") => {
  const end = Date.now() + ms;
  while (!(await check())) { if (Date.now() > end) throw new Error("timed out waiting for " + label); await new Promise(r => setTimeout(r, 50)); }
};
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  await page.goto(fixture.origin + "/board/inbox?workspace=w1");
  await page.getByRole("heading", { name: "Inbox", exact: true }).waitFor();
  // The first unread item opens automatically and is marked read.
  await page.locator(".inbox-detail-header h2").filter({ hasText: "Release notes · Winter build" }).waitFor();
  assert.equal(new URL(page.url()).searchParams.get("item"), "r1", "first unread opens in the URL");
  await until(async () => fixture.inboxState().r1.unread === 0, 5000, "auto-read marks the open item read");
  await page.getByText("1 unread", { exact: true }).waitFor();
  // Right arrow goes to the next unread item and reads it too.
  await page.keyboard.press("ArrowRight");
  await page.locator(".inbox-detail-header h2").filter({ hasText: "Native HTTP transport" }).waitFor();
  assert.equal(new URL(page.url()).searchParams.get("item"), "r2");
  await until(async () => fixture.inboxState().r2.unread === 0, 5000, "next item auto-read");
  await page.getByText("0 unread", { exact: true }).waitFor();
  // Left arrow keeps the current item unread and moves to the next unread (none -> end).
  await page.keyboard.press("ArrowLeft");
  await page.getByText("Nothing unread", { exact: true }).waitFor();
  await until(async () => fixture.inboxState().r2.unread > 0, 5000, "keep unread restores the unread item");
  // Up/down walk the list without changing read state.
  await page.goto(fixture.origin + "/board/inbox?workspace=w1&item=r1");
  await page.locator(".inbox-detail-header h2").filter({ hasText: "Release notes · Winter build" }).waitFor();
  await page.keyboard.press("ArrowDown");
  await page.locator(".inbox-detail-header h2").filter({ hasText: "Native HTTP transport" }).waitFor();
  await page.keyboard.press("ArrowUp");
  await page.locator(".inbox-detail-header h2").filter({ hasText: "Release notes · Winter build" }).waitFor();
  // Typing anywhere outside a field focuses the open thread's composer and enters the text.
  await page.locator("h1").filter({ hasText: "Inbox" }).click();
  await page.keyboard.type("Typed from the inbox");
  const reply = page.getByRole("textbox", { name: "Write a reply" });
  await until(async () => (await reply.innerText()).trim() === "Typed from the inbox", 5000, "type-to-focus lands in the composer");
  assert(await reply.evaluate(el => document.activeElement === el), "composer is focused");
  await reply.fill("");
  await page.locator("h1").filter({ hasText: "Inbox" }).click();
  // Delete removes the open item and advances.
  await page.keyboard.press("Delete");
  await until(async () => fixture.inboxState().r1.removed === true, 5000, "Delete removes the open item");
  await page.locator(".inbox-row").filter({ hasText: "Release notes · Winter build" }).waitFor({ state: "detached" });
  assert.deepEqual(errors, []);
  console.log("PASS: inbox master-detail auto-reads opened items, walks with arrows, keeps unread, removes with Delete, and focuses the composer on typing.");
} finally { await browser.close(); await fixture.close(); }
