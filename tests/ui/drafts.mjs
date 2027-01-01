/** Draft isolation across workspaces and accounts, clearing on send, and an
 * activity send whose channel changes while the request is in flight. */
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
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 850 } });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const draftKeys = () => page.evaluate(() => Object.keys(sessionStorage).filter(k => k.startsWith("board.draft:")));
  const textOf = async locator => (await locator.innerText()).trim();
  const channel = async (workspace, path) => {
    await page.goto(fixture.origin + `/board/channel?workspace=${workspace}&path=${path}`);
    await page.getByRole("heading", { name: new RegExp(path) }).waitFor();
  };
  const sessionA = await (await fetch(fixture.origin + "/fixture/session")).json();

  // The same channel name in two workspaces keeps separate drafts.
  await channel("w1", "general");
  await page.getByRole("button", { name: "New thread" }).click();
  const start = page.getByRole("textbox", { name: "Start a thread" });
  await start.fill("Workspace A draft");
  const keysA = await draftKeys();
  assert.equal(keysA.length, 1, "draft stored under one key");
  assert(keysA[0].includes("person-1") && keysA[0].includes("w1"), "draft key includes actor and workspace");
  await channel("w2", "general");
  assert.equal(await page.getByRole("textbox", { name: "Start a thread" }).count(), 0, "workspace B does not open with workspace A's draft");
  await page.getByRole("button", { name: "New thread" }).click();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "", "workspace B #general has no draft from workspace A");
  await channel("w1", "general");
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "Workspace A draft", "switching back restores workspace A's draft");
  await page.reload();
  await page.getByRole("heading", { name: /general/ }).waitFor();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "Workspace A draft", "reload keeps the draft");

  // A failed send keeps the draft; a successful send clears it.
  let failedOne = false;
  const failRoute = async route => {
    if (route.request().method() === "POST" && !failedOne) {
      failedOne = true;
      return route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: { code: "invalid_request", message: "fixture refusal" } }) });
    }
    return route.continue();
  };
  await page.route("**/fixture/w1/messages", failRoute);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await page.getByRole("alert").waitFor();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "Workspace A draft", "failed send keeps the text");
  assert.equal((await draftKeys()).length, 1, "failed send keeps the stored draft");
  await page.unroute("**/fixture/w1/messages", failRoute);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await page.getByText("Workspace A draft", { exact: true }).waitFor();
  await until(async () => (await draftKeys()).length === 0, 5000, "successful send clears stored drafts");
  assert.equal(await page.getByRole("textbox", { name: "Start a thread" }).count(), 0, "successful send closes the cleared composer");

  // Activity: the channel changing during a send must not retarget it or lose
  // the next message typed while that send is in flight.
  await page.goto(fixture.origin + "/board/activity?workspace=w1");
  await page.getByRole("heading", { name: "Activity", exact: true }).waitFor();
  await page.getByLabel("Post in channel").selectOption("general");
  const activityEditor = page.getByRole("textbox", { name: "Start a thread" });
  await activityEditor.fill("Chosen at submit");
  const posts = [];
  let startedFirst, releaseFirst;
  const firstStarted = new Promise(resolve => { startedFirst = resolve; });
  const release = new Promise(resolve => { releaseFirst = resolve; });
  const holdRoute = async route => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON();
    posts.push(body);
    if (posts.length === 1) { startedFirst(); await release; }
    return route.continue();
  };
  await page.route("**/fixture/w1/messages", holdRoute);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await firstStarted;
  await page.getByLabel("Post in channel").selectOption("engineering");
  await activityEditor.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" next");
  releaseFirst();
  await page.getByText("Chosen at submit", { exact: true }).waitFor();
  assert.equal(posts[0].channel, "general", "send goes to the channel chosen at submit");
  assert.equal(posts[0].text, "Chosen at submit", "first send keeps exactly what was submitted");
  assert.equal(await textOf(activityEditor), "next", "only text typed after the sent text is kept");
  const activityDraft = (await draftKeys()).filter(k => decodeURIComponent(k).endsWith(":activity"));
  assert.equal(activityDraft.length, 1, "typed text stays stored for the activity composer");
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await until(() => posts.length === 2, 5000, "second activity send");
  await page.getByText("next", { exact: true }).first().waitFor();
  assert.equal(posts[1].channel, "engineering", "the next send uses the channel chosen for it");
  assert.equal(posts[1].text, "next", "the next send posts only the new text, not the sent text again");
  await until(async () => (await draftKeys()).length === 0, 5000, "activity send clears only its own draft");
  await page.unroute("**/fixture/w1/messages", holdRoute);

  // Changing place (channel A -> B) while a send is in flight clears the sent
  // place's stored draft and leaves the new place alone.
  await page.goto(fixture.origin + "/board/channel?workspace=w1&path=general");
  await page.getByRole("heading", { name: /general/ }).waitFor();
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("textbox", { name: "Start a thread" }).fill("Sent from channel A");
  let movedFirst, releaseMoved;
  const movedStarted = new Promise(resolve => { movedFirst = resolve; });
  const releaseMovedGate = new Promise(resolve => { releaseMoved = resolve; });
  const channelPosts = [];
  const heldChannel = async route => {
    if (route.request().method() !== "POST") return route.continue();
    channelPosts.push(route.request().postDataJSON());
    if (channelPosts.length === 1) { movedFirst(); await releaseMovedGate; }
    return route.continue();
  };
  await page.route("**/fixture/w1/messages", heldChannel);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await movedStarted;
  const nav = page.getByRole("navigation", { name: "Workspace navigation" });
  await nav.getByRole("link", { name: "engineering", exact: true }).click();
  await page.getByRole("heading", { name: /engineering/ }).waitFor();
  releaseMoved();
  await nav.getByRole("link", { name: "general", exact: true }).click();
  await page.getByRole("heading", { name: /general/ }).waitFor();
  assert.equal(await page.getByRole("textbox", { name: "Start a thread" }).count(), 0, "returning to channel A has no sent draft");
  await page.getByRole("button", { name: "New thread" }).click();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "", "channel A composer is empty after switching places during send");
  await page.unroute("**/fixture/w1/messages", heldChannel);

  // Signing out clears this app's drafts so another actor in the same tab starts empty.
  await page.goto(fixture.origin + "/board/channel?workspace=w1&path=general");
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("textbox", { name: "Start a thread" }).fill("Sign-out secret");
  assert.equal((await draftKeys()).length, 1);
  await page.getByRole("button", { name: /Account menu/ }).click();
  await page.locator(".account-popup").getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Welcome to Plasma." }).waitFor();
  assert.equal((await draftKeys()).length, 0, "sign-out clears this app's drafts");
  assert.equal(await page.evaluate(() => sessionStorage.getItem("board.draft-actor")), null, "sign-out clears the remembered draft actor");
  fixture.setSigned(true);
  fixture.setSession({ ...sessionA, actor: { id: "person-2", name: "Jordan Lee", kind: "person" } });
  await page.reload();
  await page.getByRole("heading", { name: /general/ }).waitFor();
  assert.equal(await page.getByRole("textbox", { name: "Start a thread" }).count(), 0, "another actor does not see the signed-out actor's draft");
  await page.getByRole("button", { name: "New thread" }).click();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "", "another actor starts with an empty composer");
  assert.deepEqual(errors, [], "no uncaught page errors");
  console.log("PASS: drafts are keyed by actor, workspace and place; reload keeps them, success clears them, failure keeps them, and an activity send keeps its chosen channel and concurrent text.");
} finally {
  await browser.close();
  await fixture.close();
}
