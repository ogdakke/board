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

  // A failed send moves into a pending row with Retry/Discard; its draft is cleared.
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
  await page.locator(".pending-post").getByText("Workspace A draft", { exact: true }).waitFor();
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "", "failed send clears the composer into the pending row");
  assert.equal((await draftKeys()).length, 0, "failed send clears the stored draft");
  await page.unroute("**/fixture/w1/messages", failRoute);
  await page.locator(".pending-post").getByRole("button", { name: "Retry", exact: true }).click();
  await page.locator(".pending-post").waitFor({ state: "detached" });
  await page.locator("main").getByText("Workspace A draft", { exact: true }).waitFor();
  await page.getByRole("button", { name: "New thread", exact: true }).waitFor();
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

  // A held send from channel A must not clear files/labels chosen in channel B.
  const nav = page.getByRole("navigation", { name: "Workspace navigation" });
  const openChannel = async path => {
    await nav.getByRole("link", { name: path, exact: true }).click();
    await page.getByRole("heading", { name: new RegExp(path) }).waitFor();
  };
  const holdFirstPost = async () => {
    const state = { posts: [], started: null, release: null };
    const started = new Promise(resolve => { state.started = resolve; });
    const gate = new Promise(resolve => { state.release = resolve; });
    state.route = async route => {
      if (route.request().method() !== "POST") return route.continue();
      state.posts.push(route.request().postDataJSON());
      if (state.posts.length === 1) { state.started(); await gate; }
      return route.continue();
    };
    await page.route("**/fixture/w1/messages", state.route);
    return { state, started };
  };
  await page.goto(fixture.origin + "/board/channel?workspace=w1&path=general");
  await page.getByRole("heading", { name: /general/ }).waitFor();
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("textbox", { name: "Start a thread" }).fill("Held from channel A");
  const firstHold = await holdFirstPost();
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await firstHold.started;
  await openChannel("engineering");
  await page.getByRole("button", { name: "New thread" }).click();
  const bFiles = page.getByRole("list", { name: "Files to attach" });
  await page.getByLabel("Choose files").setInputFiles([{ name: "b-only.txt", mimeType: "text/plain", buffer: Buffer.from("b") }]);
  await bFiles.getByText("b-only.txt", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Labels", exact: true }).click();
  const bLabels = page.getByRole("group", { name: "Edit labels" });
  await bLabels.getByLabel("Label key").fill("status");
  await bLabels.getByLabel("Label value (optional)").fill("ready");
  await bLabels.getByRole("button", { name: "Add label", exact: true }).click();
  await bLabels.getByRole("button", { name: "Save labels", exact: true }).click();
  const bComposer = page.locator("form.composer");
  await bComposer.getByText("status: ready", { exact: true }).waitFor();
  firstHold.state.release();
  await until(() => firstHold.state.posts.length === 1, 5000, "held channel A post released");
  await page.waitForTimeout(250);
  assert.equal(await bComposer.locator(".composer-files").getByText("b-only.txt", { exact: true }).count(), 1, "channel B keeps its chosen file");
  assert.equal(await bComposer.getByText("status: ready", { exact: true }).count(), 1, "channel B keeps its chosen label");
  await page.unroute("**/fixture/w1/messages", firstHold.state.route);

  // Typed remainder survives when A unmounts before the held send finishes.
  await openChannel("general");
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("textbox", { name: "Start a thread" }).fill("x");
  const secondHold = await holdFirstPost();
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await secondHold.started;
  const secondEditor = page.getByRole("textbox", { name: "Start a thread" });
  await secondEditor.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" next");
  await openChannel("engineering");
  secondHold.state.release();
  await until(() => secondHold.state.posts.length === 1, 5000, "second held send released");
  await page.unroute("**/fixture/w1/messages", secondHold.state.route);
  await openChannel("general");
  assert.equal(await textOf(page.getByRole("textbox", { name: "Start a thread" })), "next", "unmounted sent place keeps only the new remainder");
  await page.getByRole("textbox", { name: "Start a thread" }).fill("");
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  // Same result when A unmounts and remounts before the old send finishes.
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("textbox", { name: "Start a thread" }).fill("x");
  const thirdHold = await holdFirstPost();
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await thirdHold.started;
  const thirdEditor = page.getByRole("textbox", { name: "Start a thread" });
  await thirdEditor.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" next");
  await openChannel("engineering");
  await openChannel("general");
  const remountedEditor = page.getByRole("textbox", { name: "Start a thread" });
  assert.equal(await textOf(remountedEditor), "next", "remounted A shows the text typed after submit while the sent post is pending");
  thirdHold.state.release();
  await until(() => thirdHold.state.posts.length === 1, 5000, "third held send released");
  assert.equal(await textOf(remountedEditor), "next", "remounted A keeps only the new remainder");
  await page.unroute("**/fixture/w1/messages", thirdHold.state.route);
  await remountedEditor.fill("");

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
