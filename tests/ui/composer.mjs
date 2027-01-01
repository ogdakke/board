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
  const posts = [], tasks = [], uploads = [];
  page.on("request", request => {
    if (request.method() !== "POST") return;
    if (request.url().endsWith("/fixture/w1/messages")) posts.push(request.postDataJSON());
    if (request.url().endsWith("/fixture/w1/tasks")) tasks.push(request.postDataJSON());
    if (request.url().endsWith("/fixture/w1/attachments")) uploads.push(request.url());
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
  await page.locator("main .thread-row, main .message-card:not(.pending-post)").filter({ hasText: "Board only post" }).getByText("Board only", { exact: true }).waitFor();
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
  const uploadsBeforeLost = uploads.length;
  await page.route("**/fixture/w1/messages", loseOnce);
  const editor6 = await openComposer();
  await page.getByLabel("Choose files").setInputFiles({ name: "lost-file.txt", mimeType: "text/plain", buffer: Buffer.from("lost bytes") });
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
  assert.equal(retries[0].attachments?.length, 1, "lost answer carried its attachment");
  assert.equal(uploads.length, uploadsBeforeLost + 1, "uncertain commit keeps uploaded ids on Retry");
  assert.equal(await page.locator("main").getByText("Lost answer post", { exact: true }).count(), 1, "a lost answer cannot post twice");
  await page.unroute("**/fixture/w1/messages", loseOnce);

  // Two Enter presses in the same tick post once, even with a file attached.
  {
    const rapid = await openComposer();
    await rapid.fill("Rapid double Enter");
    const before = posts.length;
    await rapid.evaluate(el => { for (let i = 0; i < 2; i++) el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true, cancelable: true })); });
    await page.locator("main").getByText("Rapid double Enter", { exact: true }).waitFor();
    await page.waitForTimeout(200);
    assert.equal(posts.length, before + 1, "two rapid Enter presses post once");
    await page.getByRole("button", { name: "New thread" }).waitFor();
  }
  {
    const rapidFile = await openComposer();
    await page.getByLabel("Choose files").setInputFiles({ name: "rapid.txt", mimeType: "text/plain", buffer: Buffer.from("rapid") });
    await rapidFile.fill("Rapid double Enter with file");
    const beforePosts = posts.length, beforeUploads = uploads.length;
    await rapidFile.evaluate(el => { for (let i = 0; i < 2; i++) el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true, cancelable: true })); });
    await page.locator("main").getByText("Rapid double Enter with file", { exact: true }).waitFor();
    await page.locator(".pending-post").waitFor({ state: "detached" });
    assert.equal(posts.length, beforePosts + 1, "two rapid Enter presses with a file post once");
    assert.equal(uploads.length, beforeUploads + 1, "one upload for the rapid file post");
    await page.getByRole("button", { name: "New thread" }).waitFor();
  }

  // Text typed while a send is in flight survives both success and failure.
  {
    let startedResolve, releaseResolve;
    const started = new Promise(resolve => { startedResolve = resolve; });
    const release = new Promise(resolve => { releaseResolve = resolve; });
    const holdSuccess = async route => {
      if (route.request().method() !== "POST") return route.continue();
      startedResolve();
      await release;
      return route.continue();
    };
    await page.route("**/fixture/w1/messages", holdSuccess);
    const typed = await openComposer();
    await typed.fill("Sent while typing");
    await typed.press("Enter");
    await started;
    await typed.pressSequentially("Next draft text");
    assert.equal((await typed.innerText()).trim(), "Next draft text");
    releaseResolve();
    await page.locator("main").getByText("Sent while typing", { exact: true }).waitFor();
    await page.locator(".pending-post").waitFor({ state: "detached" });
    assert.equal((await typed.innerText()).trim(), "Next draft text", "text typed while sending survives success");
    assert.equal(await typed.count(), 1, "composer stays open with the next draft after success");
    await page.unroute("**/fixture/w1/messages", holdSuccess);
    await typed.fill("");
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
  }
  {
    let startedResolve, releaseResolve;
    const started = new Promise(resolve => { startedResolve = resolve; });
    const release = new Promise(resolve => { releaseResolve = resolve; });
    const holdFailure = async route => {
      if (route.request().method() !== "POST") return route.continue();
      startedResolve();
      await release;
      return route.abort("connectionreset");
    };
    await page.route("**/fixture/w1/messages", holdFailure);
    const typed = await openComposer();
    await typed.fill("Failed while typing");
    await typed.press("Enter");
    await started;
    await typed.pressSequentially("Keep after failure");
    releaseResolve();
    const failed = page.locator(".pending-post").filter({ hasText: "Failed while typing" });
    await failed.getByRole("button", { name: "Retry", exact: true }).waitFor();
    assert.equal((await typed.innerText()).trim(), "Keep after failure", "text typed while sending survives failure");
    await failed.getByRole("button", { name: "Discard", exact: true }).click();
    await failed.waitFor({ state: "detached" });
    await page.unroute("**/fixture/w1/messages", holdFailure);
    await typed.fill("");
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
  }

  // Success swaps the pending row for the message in one step: while the
  // refetch is held the row stays, and once the message arrives both never show.
  {
    let startedResolve, releaseResolve;
    const started = new Promise(resolve => { startedResolve = resolve; });
    const release = new Promise(resolve => { releaseResolve = resolve; });
    let held = false;
    const matchThreads = url => url.pathname === "/fixture/w1/threads" && url.searchParams.get("channel") === "engineering";
    const holdThreads = async route => {
      if (route.request().method() === "GET" && !held) { held = true; startedResolve(); await release; }
      return route.continue();
    };
    await page.route(matchThreads, holdThreads);
    await page.evaluate(text => {
      window.__swapCheck = { both: false, missing: false, started: false };
      const hasPending = () => [...document.querySelectorAll(".pending-post")].some(el => el.textContent.includes(text));
      const hasReal = () => [...document.querySelectorAll("main .thread-row, main .message-card:not(.pending-post)")].some(el => el.textContent.includes(text));
      const check = () => {
        if (!window.__swapCheck.started) return;
        const pending = hasPending(), real = hasReal();
        if (pending && real) window.__swapCheck.both = true;
        if (!pending && !real) window.__swapCheck.missing = true;
      };
      window.__swapCheck.check = check;
      new MutationObserver(check).observe(document.querySelector("main"), { subtree: true, childList: true, characterData: true });
    }, "Swap row post");
    const swapEditor = await openComposer();
    await swapEditor.fill("Swap row post");
    await swapEditor.press("Enter");
    const pendingSwap = page.locator(".pending-post").filter({ hasText: "Swap row post" });
    await pendingSwap.waitFor();
    await started;
    await page.evaluate(() => { window.__swapCheck.started = true; window.__swapCheck.check(); });
    assert.equal(await pendingSwap.count(), 1, "pending row stays while the landed refetch is in flight");
    assert.equal(await page.locator("main .thread-row, main .message-card:not(.pending-post)").filter({ hasText: "Swap row post" }).count(), 0);
    releaseResolve();
    const realSwap = page.locator("main .thread-row, main .message-card:not(.pending-post)").filter({ hasText: "Swap row post" });
    await realSwap.waitFor();
    await pendingSwap.waitFor({ state: "detached" });
    assert.equal(await realSwap.count(), 1);
    assert.deepEqual(await page.evaluate(() => ({ both: window.__swapCheck.both, missing: window.__swapCheck.missing, started: window.__swapCheck.started })), { both: false, missing: false, started: true }, "pending and landed never show together and never leave a gap");
    await page.unroute(matchThreads, holdThreads);
    await page.getByRole("button", { name: "New thread" }).waitFor();
  }

  // An expired upload clears stored ids: Retry re-uploads under the same key.
  {
    const expiredBodies = [];
    const expireOnce = async route => {
      if (route.request().method() !== "POST") return route.continue();
      const body = route.request().postDataJSON();
      expiredBodies.push(body);
      if (expiredBodies.length === 1) return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ error: { code: "attachment_not_found", message: "fixture refusal" } }) });
      return route.continue();
    };
    await page.route("**/fixture/w1/messages", expireOnce);
    const expiredEditor = await openComposer();
    await page.getByLabel("Choose files").setInputFiles({ name: "expired.txt", mimeType: "text/plain", buffer: Buffer.from("expired bytes") });
    await expiredEditor.fill("Expired upload retry");
    await expiredEditor.press("Enter");
    const expiredRow = page.locator(".pending-post").filter({ hasText: "Expired upload retry" });
    await expiredRow.getByRole("button", { name: "Retry", exact: true }).waitFor();
    assert.equal(expiredBodies.length, 1);
    const firstAttachment = expiredBodies[0].attachments?.[0];
    assert.ok(firstAttachment, "initial attempt sent an uploaded attachment id");
    const uploadsAfterExpired = uploads.length;
    await expiredRow.getByRole("button", { name: "Retry", exact: true }).click();
    await expiredRow.waitFor({ state: "detached" });
    await page.locator("main").getByText("Expired upload retry", { exact: true }).waitFor();
    assert.equal(expiredBodies.length, 2, "Retry sent once");
    assert.equal(expiredBodies[1].id, expiredBodies[0].id, "retry after an expired upload keeps the same message key");
    assert.ok(uploads.length > uploadsAfterExpired, "retry uploaded the file again");
    assert.notEqual(expiredBodies[1].attachments?.[0], firstAttachment, "retry uses a fresh attachment id");
    await page.unroute("**/fixture/w1/messages", expireOnce);
    await page.getByRole("button", { name: "New thread" }).waitFor();
  }

  // Task creation sends attachments, labels and noSync from the channel composer.
  {
    const taskEditor = await openComposer();
    const beforeTasks = tasks.length, beforeUploads = uploads.length;
    await page.getByRole("button", { name: "Task", exact: true }).click();
    const boardOnly = page.locator(".composer").getByRole("button", { name: "Board only", exact: true });
    if ((await boardOnly.getAttribute("aria-pressed")) !== "true") await boardOnly.click();
    await page.locator(".composer").getByRole("button", { name: "Labels", exact: true }).click();
    const labelEditor = page.getByRole("group", { name: "Edit labels" });
    await labelEditor.getByLabel("Label key").fill("area");
    await labelEditor.getByLabel("Label value (optional)").fill("compose");
    await labelEditor.getByRole("button", { name: "Add label", exact: true }).click();
    await labelEditor.getByRole("button", { name: "Save labels", exact: true }).click();
    await page.getByLabel("Choose files").setInputFiles({ name: "task-file.txt", mimeType: "text/plain", buffer: Buffer.from("task bytes") });
    await page.getByRole("list", { name: "Files to attach" }).getByText("task-file.txt", { exact: true }).waitFor();
    assert.equal(await page.getByText(/Files can’t be attached/i).count(), 0, "tasks accept files");
    await page.getByLabel("Needs", { exact: true }).fill("r3");
    await taskEditor.fill("Task with files labels");
    await taskEditor.press("Enter");
    await until(() => tasks.length === beforeTasks + 1, 5000, "task with files and labels request");
    const taskBody = tasks.at(-1);
    assert.equal(taskBody.noSync, true, "task carries noSync");
    assert.deepEqual(taskBody.labels, { area: "compose" }, "task carries labels");
    assert.equal(taskBody.attachments?.length, 1, "task carries attachment ids");
    assert.deepEqual(taskBody.needs, ["r3"], "task carries Needs");
    assert.equal(uploads.length, beforeUploads + 1, "task uploaded its file");
    await page.locator("main").getByRole("link", { name: /Task with files labels/ }).click();
    await page.getByRole("heading", { name: "Task with files labels" }).waitFor();
    await page.locator(".attachment").getByText("task-file.txt", { exact: true }).waitFor();
    await page.locator(".label-list").getByText("area: compose", { exact: true }).waitFor();
    await page.locator(".message-card .message-meta").getByText("Board only", { exact: true }).waitFor();
  }

  // Activity composer creates a task with its file and label too.
  {
    await page.goto(fixture.origin + "/board/activity?workspace=w1");
    await page.getByRole("heading", { name: "Activity", exact: true }).waitFor();
    const beforeTasks = tasks.length, beforeUploads = uploads.length;
    const composer = page.locator(".composer");
    await composer.getByRole("button", { name: "Task", exact: true }).click();
    const boardOnly = composer.getByRole("button", { name: "Board only", exact: true });
    if ((await boardOnly.getAttribute("aria-pressed")) !== "true") await boardOnly.click();
    await composer.getByRole("button", { name: "Labels", exact: true }).click();
    const labelEditor = page.getByRole("group", { name: "Edit labels" });
    await labelEditor.getByLabel("Label key").fill("area");
    await labelEditor.getByLabel("Label value (optional)").fill("activity");
    await labelEditor.getByRole("button", { name: "Add label", exact: true }).click();
    await labelEditor.getByRole("button", { name: "Save labels", exact: true }).click();
    await page.getByLabel("Choose files").setInputFiles({ name: "activity-file.txt", mimeType: "text/plain", buffer: Buffer.from("activity bytes") });
    await page.getByRole("list", { name: "Files to attach" }).getByText("activity-file.txt", { exact: true }).waitFor();
    const activityEditor = composer.getByRole("textbox", { name: "Start a thread" });
    await activityEditor.fill("Activity task with file");
    await activityEditor.press("Enter");
    await until(() => tasks.length === beforeTasks + 1, 5000, "activity task request");
    const taskBody = tasks.at(-1);
    assert.equal(taskBody.noSync, true, "activity task carries noSync");
    assert.deepEqual(taskBody.labels, { area: "activity" }, "activity task carries labels");
    assert.equal(taskBody.attachments?.length, 1, "activity task carries attachment ids");
    assert.equal(uploads.length, beforeUploads + 1, "activity task uploaded its file");
    await page.locator(".pending-post").waitFor({ state: "detached" });
  }

  // Tasks page composer supports files, labels, noSync and sends them all.
  {
    await page.goto(fixture.origin + "/board/tasks?workspace=w1");
    await page.getByRole("heading", { name: "Tasks", exact: true }).waitFor();
    await page.getByRole("button", { name: "New task", exact: true }).click();
    await page.getByLabel("Channel", { exact: true }).selectOption("engineering");
    const composer = page.locator(".composer");
    const beforeTasks = tasks.length, beforeUploads = uploads.length;
    const boardOnly = composer.getByRole("button", { name: "Board only", exact: true });
    if ((await boardOnly.getAttribute("aria-pressed")) !== "true") await boardOnly.click();
    await composer.getByRole("button", { name: "Labels", exact: true }).click();
    const labelEditor = page.getByRole("group", { name: "Edit labels" });
    await labelEditor.getByLabel("Label key").fill("area");
    await labelEditor.getByLabel("Label value (optional)").fill("tasks");
    await labelEditor.getByRole("button", { name: "Add label", exact: true }).click();
    await labelEditor.getByRole("button", { name: "Save labels", exact: true }).click();
    await page.getByLabel("Choose files").setInputFiles({ name: "tasks-file.txt", mimeType: "text/plain", buffer: Buffer.from("tasks bytes") });
    await page.getByRole("list", { name: "Files to attach" }).getByText("tasks-file.txt", { exact: true }).waitFor();
    assert.equal(await page.getByText(/Files can’t be attached/i).count(), 0, "Tasks composer accepts files");
    await composer.getByRole("textbox", { name: "Task description" }).fill("Tasks page task with file");
    await composer.getByRole("button", { name: "Create task", exact: true }).click();
    await until(() => tasks.length === beforeTasks + 1, 5000, "Tasks page task request");
    const taskBody = tasks.at(-1);
    assert.equal(taskBody.channel, "engineering");
    assert.equal(taskBody.noSync, true, "Tasks composer carries noSync");
    assert.deepEqual(taskBody.labels, { area: "tasks" }, "Tasks composer carries labels");
    assert.equal(taskBody.attachments?.length, 1, "Tasks composer carries attachment ids");
    assert.equal(uploads.length, beforeUploads + 1, "Tasks composer uploaded its file");
    await page.locator("main").getByText("Tasks page task with file", { exact: true }).waitFor();
  }

  // Sign-out clears pending rows; another account never sees them.
  {
    await page.goto(fixture.origin + "/board/channel?workspace=w1&path=engineering");
    await page.getByRole("heading", { name: /engineering/ }).waitFor();
    const sessionA = await (await fetch(fixture.origin + "/fixture/session")).json();
    let activeSession = sessionA;
    await page.route("**/fixture/session", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(activeSession) }));
    await page.route("**/fixture/sign-out", route => route.fulfill({ status: 204 }));
    const failPending = async route => {
      if (route.request().method() === "POST") return route.abort("connectionreset");
      return route.continue();
    };
    await page.route("**/fixture/w1/messages", failPending);
    const signEditor = await openComposer();
    await signEditor.fill("Secret pending after sign out");
    await signEditor.press("Enter");
    const signRow = page.locator(".pending-post").filter({ hasText: "Secret pending after sign out" });
    await signRow.getByRole("button", { name: "Retry", exact: true }).waitFor();
    await page.unroute("**/fixture/w1/messages", failPending);
    const signOut = async () => {
      await page.getByRole("button", { name: /Account menu/ }).click();
      await page.locator(".account-popup").getByRole("button", { name: "Sign out" }).click();
    };
    // Same actor returns without a document reload: pending state must be gone.
    await signOut();
    await page.getByRole("heading", { name: /engineering/ }).waitFor();
    assert.equal(await page.locator(".pending-post").count(), 0, "sign-out clears pending rows");
    assert.equal(await page.getByText("Secret pending after sign out", { exact: true }).count(), 0);
    // Another account in the same tab sees no pending rows either.
    await openComposer();
    const leakEditor = page.getByRole("textbox", { name: "Start a thread" });
    await page.route("**/fixture/w1/messages", failPending);
    await leakEditor.fill("Leak pending row");
    await leakEditor.press("Enter");
    const leakRow = page.locator(".pending-post").filter({ hasText: "Leak pending row" });
    await leakRow.getByRole("button", { name: "Retry", exact: true }).waitFor();
    await page.unroute("**/fixture/w1/messages", failPending);
    activeSession = { ...sessionA, actor: { id: "person-2", name: "Jordan Lee", kind: "person" } };
    await signOut();
    await page.getByRole("heading", { name: /engineering/ }).waitFor();
    assert.equal(await page.locator(".pending-post").count(), 0, "another account never sees pending rows");
    assert.equal(await page.getByText("Leak pending row", { exact: true }).count(), 0);
    await page.unroute("**/fixture/session");
    await page.unroute("**/fixture/sign-out");
  }

  assert.deepEqual(errors, [], "no uncaught page errors");
  console.log("PASS: composer Enter/Shift+Enter/Mod+Enter, IME composition, Board-only, task attachments/labels/noSync, rapid Enter, typed-during-send, pending swap, expired-upload retry, sign-out clearing, optimistic pending rows, Retry same key after lost answer, and Discard.");
} finally {
  await browser.close();
  await fixture.close();
}
