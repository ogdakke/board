/** Sidebar channel tree, persisted folds, recent threads, unread counts and copy menu. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { makeFixture } from "./fixture-server.mjs";
const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const fixture = await makeFixture();
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: fixture.origin });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  await page.goto(fixture.origin + "/board/channel?workspace=w1&path=engineering");
  await page.getByRole("heading", { name: /engineering/ }).waitFor();
  const sidebar = page.locator(".app-frame > .sidebar");
  // Nested groups follow the channel path.
  const product = sidebar.getByRole("button", { name: "product", exact: true });
  await product.waitFor();
  assert.equal(await product.getAttribute("aria-expanded"), "true");
  const design = sidebar.getByRole("link", { name: "design", exact: true });
  await design.waitFor();
  // Unread counts appear on the inbox view and the channel row.
  await sidebar.getByTitle("2 unread in your inbox").first().waitFor();
  await sidebar.getByRole("link", { name: /Inbox/ }).getByText("1", { exact: true }).waitFor();
  // Recent threads are listed under their channel and fold independently.
  const engineering = sidebar.locator(".channel-item").filter({ hasText: "engineering" }).first();
  await engineering.waitFor();
  const threads = sidebar.locator(".channel-node").filter({ has: page.getByRole("link", { name: "engineering", exact: true }) }).locator(".channel-threads");
  await threads.getByRole("link", { name: "Release notes · Winter build", exact: true }).waitFor();
  assert.ok(await threads.getByRole("link").count() >= 3, "recent threads are listed under engineering");
  await engineering.getByRole("button", { name: "Threads in engineering" }).click();
  await threads.waitFor({ state: "detached" });
  assert.equal(await engineering.getByRole("button", { name: "Threads in engineering" }).getAttribute("aria-expanded"), "false");
  // Group folds persist across reload in the same workspace.
  await product.click();
  await design.waitFor({ state: "detached" });
  await page.reload();
  await page.getByRole("heading", { name: /engineering/ }).waitFor();
  assert.equal(await sidebar.getByRole("link", { name: "design", exact: true }).count(), 0, "folded group stays folded after reload");
  assert.equal(await engineering.getByRole("button", { name: "Threads in engineering" }).getAttribute("aria-expanded"), "false");
  assert.deepEqual(JSON.parse(await page.evaluate(() => localStorage.getItem("board.folded:w1"))).sort(), ["#engineering", "product"]);
  await sidebar.getByRole("button", { name: "product", exact: true }).click();
  await sidebar.getByRole("link", { name: "design", exact: true }).waitFor();
  // Channel menu copies the name and the Plasma read command.
  const generalNode = sidebar.locator(".channel-node").filter({ has: page.getByRole("link", { name: "general", exact: true }) });
  await generalNode.hover();
  await generalNode.getByRole("button", { name: "Channel actions for general" }).click();
  await page.getByRole("menuitem", { name: "Copy name", exact: true }).click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "general");
  await generalNode.getByRole("button", { name: "Channel actions for general" }).click();
  await page.getByRole("menuitem", { name: "Copy plasma read command", exact: true }).click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "plasma read general");
  // Live events keep recent threads current and throttled.
  const until = async (check, ms = 8000, label = "condition") => {
    const end = Date.now() + ms;
    while (!(await check())) { if (Date.now() > end) throw new Error("timed out waiting for " + label); await new Promise(r => setTimeout(r, 50)); }
  };
  const env = (id, kind, subject, channelId = "general") => `id: ${id}\nevent: envelope\ndata: ${JSON.stringify({ schemaVersion: 1, id, kind, workspaceId: "w1", channelId, actorId: "agent-1", occurredAt: "2027-01-02T00:00:00Z", subject: { type: "message", id: subject }, data: {} })}\n\n`;
  await page.goto(fixture.origin + "/board/tasks?workspace=w1");
  await page.getByRole("heading", { name: "Tasks", exact: true }).waitFor();
  await until(() => fixture.stream.count() >= 1, 8000, "live stream");
  fixture.addRoot("live-sidebar-new", "general", "Fresh sidebar thread", { createdAt: "2027-01-02T00:00:00Z" });
  fixture.stream.send(env("sidebar-c1", "message.created", "live-sidebar-new"));
  const generalThreads = sidebar.locator(".channel-node").filter({ has: page.getByRole("link", { name: "general", exact: true }) }).locator(".channel-threads");
  await generalThreads.getByRole("link", { name: "Fresh sidebar thread", exact: true }).waitFor({ timeout: 8000 });
  assert.equal((await generalThreads.getByRole("link").allInnerTexts())[0], "Fresh sidebar thread", "new live thread appears first in recent threads");
  const threadRequests = () => fixture.recorded.filter(r => r.path === "/fixture/w1/threads").length;
  const before = threadRequests();
  for (let i = 0; i < 50; i++) {
    fixture.stream.send(env("sidebar-burst-" + i, "message.created", "r2", "engineering"));
    await new Promise(r => setTimeout(r, 30));
  }
  await until(() => threadRequests() > before, 5000, "throttled sidebar refresh");
  await page.waitForTimeout(2300);
  const burstRequests = threadRequests() - before;
  assert.ok(burstRequests >= 1 && burstRequests <= 2, `burst of 50 events makes few sidebar thread requests (${burstRequests})`);
  assert.deepEqual(errors, []);
  console.log("PASS: sidebar channel tree nests groups, persists folds, lists recent threads, shows unread counts, copies names/read commands and refreshes throttled on live events.");
} finally { await browser.close(); await fixture.close(); }
