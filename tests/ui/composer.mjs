/** Window-5 composer: keyboard send, composition, Board-only, task Needs, optimistic pending rows,
 * Retry with the same creation key after a lost answer, and Discard. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { makeFixture } from "./fixture-server.mjs";
const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const fixture = await makeFixture();
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
const until = async (check, ms = 10000, label = "condition") => {
  const end = Date.now() + ms;
  while (!(await check())) { if (Date.now() > end) throw new Error("timed out waiting for " + label); await new Promise(r => setTimeout(r, 50)); }
};
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 850 } });
  const page = await context.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const posts = [], tasks = [];
  page.on("request", request => {
    if (request.method() !== "POST") return;
    if (request.url().endsWith("/fixture/w1/messages")) posts.push(request.postDataJSON());
    if (request.url().endsWith("/fixture/w1/tasks")) tasks.push(request.postDataJSON());
  });
  const openComposer = async () => {
    if (!await page.getByRole("textbox", { name: "Start a thread" }).count()) await page.getByRole("button", { name: "New thread" }).click();
    return page.getByRole("textbox", { name: "Start a thread" });
  };
  await page.goto(fixture.origin + "/board/channel?workspace=w1&path=engineering");
  await page.getByRole("heading", { name: /engineering/ }).waitFor();
  const editor = await openComposer();

  // Shift+Enter keeps a newline; an IME composition Enter never sends.
  await editor.fill("Line one");
  await editor.press("Shift+Enter");
  await editor.pressSequentially("Line two");
  assert.equal(posts.length, 0, "Shift+Enter does not send");
  assert.equal((await editor.innerText()).replace(/\r/g, ""), "Line one\nLine two", "Shift+Enter inserts a newline");
  await editor.evaluate(el => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 229, isComposing: true, bubbles: true, cancelable: true })));
  await page.waitForTimeout(100);
  assert.equal(posts.length, 0, "Enter during IME composition does not send");

  // Plain Enter sends and Mod+Enter still sends.
  await editor.fill("Plain Enter post");
  await editor.press("Enter");
  await page.locator("main").getByText("Plain Enter post", { exact: true }).waitFor();
  assert.equal(posts.length, 1, "plain Enter sends once");
  assert.equal(posts[0].text, "Plain Enter post");
  await page.getByRole("button", { name: "New thread" }).waitFor();
  assert.equal(await editor.count(), 0, "composer closes after a successful new-thread post");
  const editor2 = await openComposer();
  await editor2.fill("Mod Enter post");
  await editor2.press("ControlOrMeta+Enter");
  await page.locator("main").getByText("Mod Enter post", { exact: true }).waitFor();
  assert.equal(posts.length, 2, "Mod+Enter still sends");
  await page.getByRole("button", { name: "New thread" }).waitFor();

  // Board-only toggle is sent and shown on the landed message.
  const editor3 = await openComposer();
  await page.getByRole("button", { name: "Board only", exact: true }).click();
  assert.equal(await page.getByRole("button", { name: "Board only", exact: true }).getAttribute("aria-pressed"), "true");
  await editor3.fill("Board only post");
  await editor3.press("Enter");
  await page.locator("main").getByText("Board only post", { exact: true }).waitFor();
  assert.equal(posts.at(-1).noSync, true, "Board-only is sent as noSync");
  await page.locator(".message-card").filter({ hasText: "Board only post" }).getByText("Board only", { exact: true }).waitFor();
  await page.getByRole("button", { name: "New thread" }).waitFor();

  // Task toggle + Needs: creates a task with the parsed dependencies.
  const editor4 = await openComposer();
  await page.getByRole("button", { name: "Task", exact: true }).click();
  await page.getByLabel("Needs", { exact: true }).fill("#r3, r4 r3");
  await editor4.fill("Task with needs");
  await editor4.press("Enter");
  await until(() => tasks.length === 1, 5000, "task request");
  assert.deepEqual({ channel: tasks[0].channel, text: tasks[0].text, needs: tasks[0].needs }, { channel: "engineering", text: "Task with needs", needs: ["r3", "r4"] }, "task creation carries Needs");
  await page.locator("main").getByText("Task with needs", { exact: true }).waitFor();
  await page.getByRole("button", { name: "New thread" }).waitFor();

  // Optimistic pending row is visible while the request is held; Discard removes a failed row.
  let held;
  const started = new Promise(resolve => { held = resolve; });
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const holdOnce = async route => {
    if (route.request().method() !== "POST") return route.continue();
    held();
    await gate;
    return route.abort("connectionreset");
  };
  await page.route("**/fixture/w1/messages", holdOnce);
  const editor5 = await openComposer();
  await editor5.fill("Pending visible post");
  await editor5.press("Enter");
  await page.locator(".pending-post").filter({ hasText: "Pending visible post" }).waitFor();
  assert.match(await page.locator(".pending-post").filter({ hasText: "Pending visible post" }).innerText(), /sending…/);
  await started;
  assert.equal((await page.getByRole("textbox", { name: "Start a thread" }).innerText()).trim(), "", "composer clears at submit");
  release();
  await page.locator(".pending-post").getByRole("button", { name: "Retry", exact: true }).waitFor();
  await page.locator(".pending-post").getByRole("alert").waitFor();
  assert.match(await page.locator(".pending-post").innerText(), /Couldn’t reach Plasma/);
  await page.locator(".pending-post").getByRole("button", { name: "Discard", exact: true }).click();
  await page.locator(".pending-post").waitFor({ state: "detached" });
  assert.equal(await page.locator("main").getByText("Pending visible post", { exact: true }).count(), 0, "Discard does not post");
  await page.unroute("**/fixture/w1/messages", holdOnce);

  // Lost response: the server commits, the browser sees a reset, Retry reuses the SAME creation key and posts once.
  const retries = [];
  let first = true;
  const loseOnce = async route => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON();
    retries.push(body);
    if (first) {
      first = false;
      await route.fetch();
      return route.abort("connectionreset");
    }
    return route.continue();
  };
  await page.route("**/fixture/w1/messages", loseOnce);
  const editor6 = await openComposer();
  await editor6.fill("Lost answer post");
  await editor6.press("Enter");
  const pendingLost = page.locator(".pending-post").filter({ hasText: "Lost answer post" });
  await pendingLost.getByRole("button", { name: "Retry", exact: true }).waitFor();
  assert.equal(retries.length, 1, "one request before Retry");
  await pendingLost.getByRole("button", { name: "Retry", exact: true }).click();
  await pendingLost.waitFor({ state: "detached" });
  await page.locator("main").getByText("Lost answer post", { exact: true }).waitFor();
  assert.equal(retries.length, 2, "Retry sent the same post again");
  assert.equal(retries[0].id, retries[1].id, "Retry reuses the same idempotency key");
  assert.deepEqual(retries[0], retries[1], "Retry sends the same request body");
  assert.equal(await page.locator("main").getByText("Lost answer post", { exact: true }).count(), 1, "a lost answer cannot post twice");
  await page.unroute("**/fixture/w1/messages", loseOnce);

  assert.deepEqual(errors, [], "no uncaught page errors");
  console.log("PASS: composer Enter/Shift+Enter/Mod+Enter, IME composition, Board-only, Task Needs, optimistic pending rows, Retry same key after lost answer, and Discard.");
} finally {
  await browser.close();
  await fixture.close();
}
