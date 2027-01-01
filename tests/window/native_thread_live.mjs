/** Disposable native browser test: a direct /board/thread route receives live
 * updates from an independent browser session and native HTTP writes, without
 * reloads. No production URL, credential, or data is used. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cpSync, readdirSync, statSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, chmodSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import net from "node:net";
import crypto from "node:crypto";
import { settleFiniteAnimations } from "../axe-settle.mjs";

const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const { AxeBuilder } = require("@axe-core/playwright");

const repo = fileURLToPath(new URL("../..", import.meta.url));
const binary = path.resolve(process.argv[2] || path.join(repo, "plasma"));
const scratchArg = process.argv[3] || path.join(homedir(), ".cache", "plasma-window-test");
assert(existsSync(binary), "pass the built plasma binary path");
assert(binary.startsWith("/"), "binary path must be absolute");
mkdirSync(scratchArg, { recursive: true });
const root = mkdtempSync(path.join(scratchArg, "run-"));
chmodSync(root, 0o700);

const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer();
  s.on("error", reject);
  s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); });
});
const key = () => crypto.randomBytes(32).toString("base64url");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const until = async (check, ms = 15000, label = "condition") => {
  const end = Date.now() + ms;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error("timed out waiting for " + label);
    await sleep(100);
  }
};
const log = (...args) => console.log("[window-live]", ...args);

const web = path.join(root, "web");
const hardenTree=(p)=>{const st=statSync(p);chmodSync(p,st.mode&~0o022);if(st.isDirectory())for(const n of readdirSync(p))hardenTree(path.join(p,n))};
cpSync(path.join(repo, "web", "dist"), web, { recursive: true });
hardenTree(web);
const signInKey = key();
const secrets = { signIn: path.join(root, "sign-in.key"), session: path.join(root, "session.key"), cursor: path.join(root, "cursor.key") };
for (const [name, file] of Object.entries(secrets)) {
  const value = name === "signIn" ? signInKey : key();
  writeFileSync(file, value, { mode: 0o600 });
  chmodSync(file, 0o600);
}
const port = await freePort();
const origin = `http://127.0.0.1:${port}`;
const serverEnv = {
  PATH: process.env.PATH || "/usr/bin:/bin",
  HOME: root,
  TMPDIR: process.env.TMPDIR || "/tmp",
  BOARD_BIND: "127.0.0.1",
  BOARD_PORT: String(port),
  BOARD_PUBLIC_URL: origin,
  BOARD_DATA_DIR: path.join(root, "data"),
  BOARD_DB_DRIVER: "sqlite",
  BOARD_STORAGE_DRIVER: "local",
  BOARD_AUTH_PROVIDER: "local",
  BOARD_LOCAL_OWNER_NAME: "Window Live",
  BOARD_LOCAL_SIGN_IN_KEY_FILE: secrets.signIn,
  BOARD_AUTH_SESSION_KEY_FILE: secrets.session,
  BOARD_AUTH_CURSOR_KEY_FILE: secrets.cursor,
  BOARD_WEB_ROOT: web,
  BOARD_MIGRATIONS: "auto",
  BLOOD_WORKERS: "8",
};
let server = null;
let serverLog = "";
async function startServer() {
  if (server) return;
  const child = spawn(binary, ["serve"], { cwd: root, env: serverEnv, stdio: ["ignore", "pipe", "pipe"], detached: true });
  server = child;
  child.stdout.on("data", d => { serverLog = (serverLog + d).slice(-16000); });
  child.stderr.on("data", d => { serverLog = (serverLog + d).slice(-16000); });
  const until = Date.now() + 30000;
  while (Date.now() < until) {
    if (child.exitCode !== null) throw new Error(`native server exited before ready (status ${child.exitCode})\n${serverLog}`);
    try {
      const r = await fetch(origin + "/api/session", { cache: "no-store" });
      if (r.ok) { await r.arrayBuffer(); return; }
    } catch {}
    await sleep(100);
  }
  throw new Error(`native server readiness timeout\n${serverLog}`);
}
async function stopServer() {
  const child = server;
  if (!child) return;
  server = null;
  if (child.exitCode !== null) return;
  try { process.kill(-child.pid, "SIGTERM"); } catch {}
  const until = Date.now() + 12000;
  while (Date.now() < until && child.exitCode === null) await sleep(50);
  if (child.exitCode === null) { try { process.kill(-child.pid, "SIGKILL"); } catch {} }
}

let browser = null;
try {
  await startServer();
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
  const contexts = [await browser.newContext({ viewport: { width: 1280, height: 850 } }), await browser.newContext({ viewport: { width: 1280, height: 850 } })];
  const pages = await Promise.all(contexts.map(async (context, index) => {
    const page = await context.newPage();
    page._errors = [];
    page._docRequests = 0;
    page.on("pageerror", e => page._errors.push(e.message));
    page.on("request", r => { if (r.isNavigationRequest() && r.frame() === page.mainFrame()) page._docRequests += 1; });
    await page.goto(origin + "/board/sign-in#key=" + encodeURIComponent(signInKey));
    await page.getByRole("heading", { name: "Workspaces" }).waitFor({ timeout: 20000 });
    const session = await page.evaluate(async () => (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json());
    assert.equal(session.state, "signedIn", "local session signed in");
    assert.equal(session.workspaces.length, 1);
    log(`session ${index + 1} signed in as ${session.actor.name}`);
    return { page, session };
  }));
  const [a, b] = pages;
  const ws = a.session.workspaces[0];
  const apiBase = ws.apiBase;
  const api = async (page, method, resource, body) => {
    const result = await page.evaluate(async ({ method, resource, body }) => {
      const s = await (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json();
      const headers = { Accept: "application/json" };
      if (body !== undefined) { headers["Content-Type"] = "application/json"; headers["X-Board-CSRF"] = s.csrf; }
      const r = await fetch(resource, { method, credentials: "same-origin", cache: "no-store", redirect: "error", headers, body: body === undefined ? undefined : JSON.stringify(body) });
      const text = await r.text();
      let data = null; try { data = JSON.parse(text); } catch {}
      return { status: r.status, data, text };
    }, { method, resource: apiBase + resource, body });
    return result;
  };
  const ok = async (page, method, resource, body) => {
    const r = await api(page, method, resource, body);
    assert.ok(r.status >= 200 && r.status < 300, `${method} ${resource} -> ${r.status} ${r.text.slice(0, 200)}`);
    return r.data;
  };
  const streamResponse = page => page.waitForResponse(r => new URL(r.url()).pathname === apiBase + "/events/stream", { timeout: 20000 });

  // Create a channel and root thread through the authenticated native API.
  await ok(a.page, "POST", "/channels", { path: "window-live" });
  const rootTitle = "Window live direct thread";
  const root = (await ok(a.page, "POST", "/messages", { channel: "window-live", text: rootTitle + "\n\nOnly disposable local fixture data.", id: crypto.randomUUID() })).message;
  const wsId = ws.id;

  // Reproduce the direct /board/thread route in the second independent session.
  let sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/thread?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(root.id)}`);
  await b.page.getByRole("heading", { name: rootTitle }).waitFor();
  const sseResponse = await sse;
  assert.equal(sseResponse.status(), 200, "native SSE stream answered 200");
  assert.match(sseResponse.headers()["content-type"] || "", /^text\/event-stream/);
  const bDocBase = b.page._docRequests;
  log("direct thread route opened with native SSE");
  // A second active tab in the same browser session (same actor, shared
  // cookies) must stay live alongside the first tab and survive reconnect.
  const tab2=await b.page.context().newPage();
  tab2._errors=[];tab2._docRequests=0;
  tab2.on("pageerror",e=>tab2._errors.push(e.message));
  tab2.on("request",r=>{if(r.isNavigationRequest()&&r.frame()===tab2.mainFrame())tab2._docRequests+=1});
  const sseTab2=streamResponse(tab2);
  await tab2.goto(origin+`/board/thread?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(root.id)}`);
  await tab2.getByRole("heading",{name:rootTitle}).waitFor();
  const tab2Response=await sseTab2;
  assert.equal(tab2Response.status(),200,"second same-actor tab native SSE answered 200");
  const tab2DocBase=tab2._docRequests;
  log("direct thread route opened with native SSE in two tabs of one session");

  // Reply arrives live.
  const replyText = "Live reply from session A";
  const reply = (await ok(a.page, "POST", "/messages", { re: root.id, text: replyText, id: crypto.randomUUID() })).message;
  await b.page.locator(".message-card").filter({ hasText: replyText }).waitFor({ timeout: 15000 });
  assert.equal(b.page._docRequests, bDocBase, "no document reload for reply");
  await tab2.locator(".message-card").filter({hasText:replyText}).waitFor({timeout:15000});
  assert.equal(tab2._docRequests,tab2DocBase,"second tab received live reply without reload");

  // Edit arrives live.
  const editedText = "Live reply edited by session A";
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/edit`, { text: editedText, revision: 1 });
  await b.page.locator(".message-card").filter({ hasText: editedText }).waitFor({ timeout: 15000 });
  assert.equal(await b.page.getByText(replyText, { exact: true }).count(), 0, "old text replaced");

  // Reaction arrives live.
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/reactions`, { emoji: "thumbs_up", remove: false });
  await b.page.getByRole("button", { name: "thumbs_up 1 reactions" }).waitFor({ timeout: 15000 });
  await tab2.getByRole("button", { name: "thumbs_up 1 reactions" }).waitFor({ timeout: 15000 });

  // Label arrives live (LabelList is existing read-only display).
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/labels`, { set: { status: "live" } });
  await b.page.locator(".label-list").filter({ hasText: "status: live" }).waitFor({ timeout: 15000 });
  console.log("PASS: direct /board/thread route live reply, edit, reaction, label without reload");

  // Task claim arrives live in an open task view.
  const taskText = "Live task for claim";
  const task = (await ok(a.page, "POST", "/tasks", { channel: "window-live", text: taskText, id: crypto.randomUUID() })).message;
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/task?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(task.id)}`);
  await b.page.getByRole("heading", { name: taskText }).waitFor();
  await sse;
  await b.page.getByRole("button", { name: "Claim task" }).waitFor();
  const taskDocBase = b.page._docRequests;
  const claim = await ok(a.page, "POST", `/tasks/${encodeURIComponent(task.id)}/claim`, {});
  assert.ok(claim.claim && claim.claim.token, "claim proof returned to claimant");
  await b.page.getByText("Claimed by this actor; proof unavailable in this tab.", { exact: true }).waitFor({ timeout: 15000 });
  assert.equal(await b.page.getByRole("button", { name: "Claim task" }).count(), 0);
  assert.equal(b.page._docRequests, taskDocBase, "no document reload for task claim");
  console.log("PASS: live task claim updates open task view without reload");

  // Inbox add then remove arrive live. Start with the item removed so both
  // transitions are observable.
  await ok(a.page, "POST", "/me/inbox/remove", { id: root.id });
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/inbox?workspace=${encodeURIComponent(wsId)}`);
  await b.page.getByRole("heading", { name: "Inbox" }).waitFor();
  await sse;
  const inboxRows = b.page.locator(".inbox-list").getByRole("link", { name: rootTitle });
  assert.equal(await inboxRows.count(), 0, "removed inbox item absent before add");
  const inboxDocBase = b.page._docRequests;
  await ok(a.page, "POST", "/me/inbox", { id: root.id });
  await inboxRows.waitFor({ timeout: 15000 });
  assert.equal(b.page._docRequests, inboxDocBase, "no document reload for inbox add");
  await ok(a.page, "POST", "/me/inbox/remove", { id: root.id });
  await inboxRows.waitFor({ state: "detached", timeout: 15000 });
  console.log("PASS: inbox add and remove live without reload");

  // Unread tab: an item opened from Unread is marked read yet stays in the
  // Unread list and reader while open (Board inbox.tsx:66-85, store.ts:1132-1139).
  const itemOf = async (page, id) => {
    const all = await ok(page, "GET", "/me/inbox?limit=500");
    return all.items.find(item => (item.message ?? item.thread) === id);
  };
  const secondTitle = "Window live unread second";
  const second = (await ok(a.page, "POST", "/messages", { channel: "window-live", text: secondTitle, id: crypto.randomUUID() })).message;
  await ok(a.page, "POST", "/me/inbox/remove", { id: second.id });
  await ok(a.page, "POST", "/me/inbox", { id: root.id });
  await ok(a.page, "POST", "/me/inbox", { id: second.id });
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/inbox?workspace=${encodeURIComponent(wsId)}&show=unread&item=${encodeURIComponent(root.id)}`);
  await b.page.getByRole("heading", { name: "Inbox" }).waitFor();
  await sse;
  assert.equal(await b.page.getByRole("button", { name: "Unread", exact: true }).getAttribute("aria-pressed"), "true");
  const unreadRootRow = b.page.locator(".inbox-list").getByRole("link", { name: rootTitle });
  const unreadSecondRow = b.page.locator(".inbox-list").getByRole("link", { name: secondTitle });
  const unreadRootHeading = b.page.locator(".inbox-detail-header h2").filter({ hasText: rootTitle });
  const unreadSecondHeading = b.page.locator(".inbox-detail-header h2").filter({ hasText: secondTitle });
  await unreadRootRow.waitFor();
  await unreadSecondRow.waitFor();
  await unreadRootHeading.waitFor();
  await until(async () => (await itemOf(b.page, root.id))?.unread === 0, 15000, "Unread tab marks the open item read");
  await sleep(400);
  assert.equal(await unreadRootRow.count(), 1, "read item stays in the Unread list while open");
  assert.equal(await unreadRootHeading.count(), 1, "reader stays open after its Unread item is read");
  // Moving on releases it from the Unread list.
  await unreadSecondRow.click();
  await unreadSecondHeading.waitFor();
  await unreadRootRow.waitFor({ state: "detached", timeout: 15000 });
  await until(async () => (await itemOf(b.page, second.id))?.unread === 0, 15000, "second Unread item read");
  await sleep(400);
  assert.equal(await unreadSecondRow.count(), 1, "second read item stays in Unread while open");
  assert.equal(await unreadSecondHeading.count(), 1, "second reader stays open after read");
  // Removed in another tab: gone from the Unread list and reader at once, no reload.
  const unreadRemoveDocs = b.page._docRequests;
  await ok(a.page, "POST", "/me/inbox/remove", { id: second.id });
  await unreadSecondRow.waitFor({ state: "detached", timeout: 15000 });
  await unreadSecondHeading.waitFor({ state: "detached", timeout: 15000 });
  assert.equal(b.page._docRequests, unreadRemoveDocs, "no document reload when another tab removes the open Unread item");
  console.log("PASS: Unread open item reads and stays until moving on; removal elsewhere closes it at once");

  // Snoozed in another tab: leaves the Unread list but stays open, as Board's
  // inboxRows filters snoozed items while itemNamed still finds the item.
  const thirdTitle = "Window live unread snoozed elsewhere";
  const third = (await ok(a.page, "POST", "/messages", { channel: "window-live", text: thirdTitle, id: crypto.randomUUID() })).message;
  await ok(a.page, "POST", "/me/inbox", { id: third.id });
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/inbox?workspace=${encodeURIComponent(wsId)}&show=unread&item=${encodeURIComponent(third.id)}`);
  await b.page.getByRole("heading", { name: "Inbox" }).waitFor();
  await sse;
  const unreadThirdRow = b.page.locator(".inbox-list").getByRole("link", { name: thirdTitle });
  const unreadThirdHeading = b.page.locator(".inbox-detail-header h2").filter({ hasText: thirdTitle });
  await unreadThirdRow.waitFor();
  await unreadThirdHeading.waitFor();
  await until(async () => (await itemOf(b.page, third.id))?.unread === 0, 15000, "snooze setup item read");
  await sleep(400);
  const snoozeDocs = b.page._docRequests;
  await ok(a.page, "POST", "/me/inbox/snooze", { id: third.id, until: new Date(Date.now() + 3_600_000).toISOString() });
  await unreadThirdRow.waitFor({ state: "detached", timeout: 15000 });
  assert.equal(await unreadThirdHeading.count(), 1, "snoozing elsewhere leaves the reader open like Board");
  assert.equal(b.page._docRequests, snoozeDocs, "no document reload when snoozed elsewhere");
  await ok(a.page, "POST", "/me/inbox/snooze", { id: third.id, until: null });
  await ok(a.page, "POST", "/me/inbox/remove", { id: third.id });
  console.log("PASS: snoozing an open Unread item elsewhere removes its row and keeps its reader like Board");

  // A background tab waits to mark an opened item read until it is visible.
  // Leave the inbox on the other tab first so it does not auto-open this new item.
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/thread?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(root.id)}`);
  await b.page.getByRole("heading", { name: rootTitle }).waitFor();
  await sse;
  const hiddenTitle = "Window live hidden tab item";
  const hiddenItem = (await ok(a.page, "POST", "/messages", { channel: "window-live", text: hiddenTitle, id: crypto.randomUUID() })).message;
  await ok(a.page, "POST", "/me/inbox", { id: hiddenItem.id });
  const visPage = await b.page.context().newPage();
  const visErrors = [];
  visPage.on("pageerror", e => visErrors.push(e.message));
  await visPage.addInitScript(() => {
    let state = "hidden";
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
    Object.defineProperty(document, "hidden", { configurable: true, get: () => state !== "visible" });
    window.__windowLiveVisibility = next => { state = next === "visible" ? "visible" : "hidden" };
  });
  sse = streamResponse(visPage);
  await visPage.goto(origin + `/board/inbox?workspace=${encodeURIComponent(wsId)}&show=unread&item=${encodeURIComponent(hiddenItem.id)}`);
  await visPage.getByRole("heading", { name: "Inbox" }).waitFor();
  await sse;
  const hiddenRow = visPage.locator(".inbox-list").getByRole("link", { name: hiddenTitle });
  const hiddenHeading = visPage.locator(".inbox-detail-header h2").filter({ hasText: hiddenTitle });
  await hiddenRow.waitFor();
  await hiddenHeading.waitFor();
  await sleep(600);
  assert.equal((await itemOf(visPage, hiddenItem.id))?.unread, 1, "hidden tab does not mark the open item read");
  await visPage.evaluate(() => { window.__windowLiveVisibility("visible"); document.dispatchEvent(new Event("visibilitychange")); });
  await until(async () => (await itemOf(visPage, hiddenItem.id))?.unread === 0, 15000, "visible tab marks the open item read");
  await sleep(400);
  assert.equal(await hiddenRow.count(), 1, "item read on visibility stays in Unread while open");
  assert.equal(await hiddenHeading.count(), 1, "reader stays open after visibility read");
  assert.deepEqual(visErrors, [], "no uncaught browser errors in visibility tab");
  await visPage.close();
  await ok(a.page, "POST", "/me/inbox/remove", { id: hiddenItem.id });
  console.log("PASS: hidden tab defers marking read until visibilitychange");

  // Reconnect: restart the disposable native service; the open direct thread
  // reconnects and receives a later reply without a reload.
  sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/thread?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(root.id)}`);
  await b.page.getByRole("heading", { name: rootTitle }).waitFor();
  await sse;
  const reconnectDocBase = b.page._docRequests;
  await stopServer();
  await sleep(1200);
  await startServer();
  // The session cookie and data survive the restart.
  const after = "Live reply after native reconnect";
  let posted = false;
  let lastStatus = 0;
  for (let i = 0; i < 40 && !posted; i++) {
    const r = await api(a.page, "POST", "/messages", { re: root.id, text: after, id: crypto.randomUUID() });
    lastStatus = r.status;
    if (r.status >= 200 && r.status < 300) posted = true; else await sleep(250);
  }
  assert.equal(posted, true, `reply after restart posted (last ${lastStatus})`);
  await b.page.locator(".message-card").filter({ hasText: after }).waitFor({ timeout: 30000 });
  assert.equal(b.page._docRequests, reconnectDocBase, "no document reload across stream reconnect");
  await tab2.locator(".message-card").filter({hasText:after}).waitFor({timeout:30000});
  assert.equal(tab2._docRequests,tab2DocBase,"second tab also reconnected without reload");
  console.log("PASS: native stream reconnect delivered a reply to two same-actor tabs without reload");

  for (const { page } of pages) assert.deepEqual(page._errors, [], "no uncaught browser errors");
  assert.deepEqual(tab2._errors, [], "no uncaught browser errors in second tab");
  await settleFiniteAnimations(b.page, "accessible direct thread after live updates");
  const axe = await new AxeBuilder({ page: b.page }).analyze();
  assert.deepEqual(axe.violations.map(v => v.id), [], "accessible direct thread after live updates");
  console.log("PASS: window native live direct-thread two-session suite");
} catch (e) {
  console.error("FAIL: window native live suite\n" + (serverLog ? serverLog.split("\n").slice(-30).join("\n") : ""));
  throw e;
} finally {
  await browser?.close();
  await stopServer();
  if (process.env.WINDOW_KEEP_SCRATCH !== "1") rmSync(root, { recursive: true, force: true });
}
