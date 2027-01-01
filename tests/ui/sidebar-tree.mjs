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
  // Channel menu copies the name and the Board read command.
  const generalNode = sidebar.locator(".channel-node").filter({ has: page.getByRole("link", { name: "general", exact: true }) });
  await generalNode.hover();
  await generalNode.getByRole("button", { name: "Channel actions for general" }).click();
  await page.getByRole("menuitem", { name: "Copy name", exact: true }).click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "general");
  await generalNode.getByRole("button", { name: "Channel actions for general" }).click();
  await page.getByRole("menuitem", { name: "Copy vb read command", exact: true }).click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "vb read general");
  assert.deepEqual(errors, []);
  console.log("PASS: sidebar channel tree nests groups, persists folds, lists recent threads, shows unread counts and copies names/read commands.");
} finally { await browser.close(); await fixture.close(); }
