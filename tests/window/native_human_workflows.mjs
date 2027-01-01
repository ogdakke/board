/** Disposable native browser test for human workflows: labels on messages
 * and new threads, queue label/channel filters, follows management, workspace
 * grants, typing presence and the go-to/jump dialog against the real native
 * routes, with no production access. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cpSync, readdirSync, statSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, chmodSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import net from "node:net";
import crypto from "node:crypto";
import "../ui/places.mjs";

const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const { AxeBuilder } = require("@axe-core/playwright");
const repo = fileURLToPath(new URL("../..", import.meta.url));
const externalOrigin = process.env.WINDOW_SERVER_ORIGIN || "";
const binary = path.resolve(process.argv[2] || path.join(repo, "plasma"));
const scratchArg = process.argv[3] || path.join(homedir(), ".cache", "plasma-window-test");
if (!externalOrigin) assert(existsSync(binary), "pass the built plasma binary path");
assert(binary.startsWith("/"), "binary path must be absolute");
mkdirSync(scratchArg, { recursive: true });
const root = mkdtempSync(path.join(scratchArg, "human-"));
chmodSync(root, 0o700);
const freePort = () => new Promise((resolve, reject) => { const s = net.createServer(); s.on("error", reject); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
const key = () => crypto.randomBytes(32).toString("base64url");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const screenshotDir = process.env.WINDOW_SCREENSHOTS || "";
if (screenshotDir) mkdirSync(screenshotDir, { recursive: true });
const log = (...a) => console.log("[window-human]", ...a);
const web = path.join(root, "web");
cpSync(path.join(repo, "web", "dist"), web, { recursive: true });
const hardenTree = (p) => { const st = statSync(p); chmodSync(p, st.mode & ~0o022); if (st.isDirectory()) for (const name of readdirSync(p)) hardenTree(path.join(p, name)); };
hardenTree(web);
const signInKey = key();
const secretFiles = { signIn: path.join(root, "sign-in.key"), session: path.join(root, "session.key"), cursor: path.join(root, "cursor.key") };
for (const [name, file] of Object.entries(secretFiles)) { writeFileSync(file, name === "signIn" ? signInKey : key(), { mode: 0o600 }); chmodSync(file, 0o600); }
const port = externalOrigin ? Number(new URL(externalOrigin).port) : await freePort();
const origin = externalOrigin || `http://127.0.0.1:${port}`;
const env = { PATH: process.env.PATH || "/usr/bin:/bin", HOME: root, TMPDIR: process.env.TMPDIR || "/tmp", BOARD_BIND: "127.0.0.1", BOARD_PORT: String(port), BOARD_PUBLIC_URL: origin, BOARD_DATA_DIR: path.join(root, "data"), BOARD_DB_DRIVER: process.env.WINDOW_DB_DRIVER || "sqlite", ...(process.env.WINDOW_DB_URL ? { BOARD_DB_URL: process.env.WINDOW_DB_URL } : {}), BOARD_STORAGE_DRIVER: "local", BOARD_AUTH_PROVIDER: "local", BOARD_LOCAL_OWNER_NAME: "Window Human", BOARD_LOCAL_SIGN_IN_KEY_FILE: secretFiles.signIn, BOARD_AUTH_SESSION_KEY_FILE: secretFiles.session, BOARD_AUTH_CURSOR_KEY_FILE: secretFiles.cursor, BOARD_WEB_ROOT: web, BOARD_MIGRATIONS: "auto", BLOOD_WORKERS: "8" };
let serverLog = "", child = null;
async function start() {
  child = spawn(binary, ["serve"], { cwd: root, env, stdio: ["ignore", "pipe", "pipe"], detached: true });
  child.stdout.on("data", d => { serverLog = (serverLog + d).slice(-12000); });
  child.stderr.on("data", d => { serverLog = (serverLog + d).slice(-12000); });
  const until = Date.now() + 30000;
  while (Date.now() < until) {
    if (child.exitCode !== null) throw new Error(`native server exited (${child.exitCode})\n${serverLog}`);
    try { const r = await fetch(origin + "/api/session", { cache: "no-store" }); if (r.ok) { await r.arrayBuffer(); return; } } catch {}
    await sleep(100);
  }
  throw new Error("native server readiness timeout\n" + serverLog);
}
let browser = null;
try {
  if (!externalOrigin) await start();
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
  const context = await browser.newContext({ viewport: { width: 1280, height: 850 } });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  if (externalOrigin) {
    const proof = process.env.WINDOW_BOOTSTRAP_PROOF || "";
    assert(proof, "WINDOW_BOOTSTRAP_PROOF is required with WINDOW_SERVER_ORIGIN");
    await page.route("https://accounts.google.com/**", async route => {
      const u = new URL(route.request().url());
      const state = u.searchParams.get("state");
      assert(state);
      await route.fulfill({ status: 302, headers: { location: origin + "/auth/google/callback?" + new URLSearchParams({ state, code: "owner" }) } });
    });
    await page.goto(origin + "/board/sign-in");
    await page.getByRole("heading", { name: "Welcome to Plasma." }).waitFor();
    await page.getByLabel("Sign-in method").selectOption("bootstrap");
    await page.getByLabel("One-time setup token").fill(proof);
    await page.getByRole("button", { name: "Continue with Google" }).click();
  } else {
    await page.goto(origin + "/board/sign-in#key=" + encodeURIComponent(signInKey));
  }
  await page.getByRole("heading", { name: "Workspaces" }).waitFor({ timeout: 20000 });
  const session = await page.evaluate(async () => (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json());
  assert.equal(session.state, "signedIn");
  const ws = session.workspaces[0], apiBase = ws.apiBase;
  const api = async (method, resource, body) => page.evaluate(async ({ method, resource, body }) => {
    const s = await (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json();
    const headers = { Accept: "application/json" };
    if (body !== undefined) { headers["Content-Type"] = "application/json"; headers["X-Board-CSRF"] = s.csrf; }
    const r = await fetch(resource, { method, credentials: "same-origin", cache: "no-store", redirect: "error", headers, body: body === undefined ? undefined : JSON.stringify(body) });
    const text = await r.text(); let data = null; try { data = JSON.parse(text); } catch {}
    return { status: r.status, data, text };
  }, { method, resource: apiBase + resource, body });
  const ok = async (method, resource, body) => { const r = await api(method, resource, body); assert.ok(r.status >= 200 && r.status < 300, `${method} ${resource} -> ${r.status} ${r.text.slice(0, 200)}`); return r.data; };
  await ok("POST", "/channels", { path: "general" });
  const title = "Native label and follow thread";
  const rootMessage = (await ok("POST", "/messages", { channel: "general", text: title + "\n\nDisposable native fixture.", id: crypto.randomUUID() })).message;
  await page.goto(origin + `/board/thread?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(rootMessage.id)}`);
  await page.getByRole("heading", { name: title }).waitFor();
  // Add a label through the browser, persist it, then remove it there.
  const rootCard = page.locator("#message-" + rootMessage.id);
  await rootCard.getByRole("button", { name: "Labels", exact: true }).click();
  const editor = page.getByRole("group", { name: "Edit labels" });
  await editor.getByLabel("Label key").fill("status");
  await editor.getByLabel("Label value (optional)").fill("live");
  await editor.getByRole("button", { name: "Add label", exact: true }).click();
  await editor.getByRole("button", { name: "Save labels", exact: true }).click();
  await rootCard.locator(".label-list").getByText("status: live", { exact: true }).waitFor();
  let stored = (await ok("GET", `/messages/${encodeURIComponent(rootMessage.id)}`)).message;
  assert.equal(stored.labels.status, "live", "label persisted natively");
  await rootCard.getByRole("button", { name: "Labels", exact: true }).click();
  await page.getByRole("group", { name: "Edit labels" }).getByRole("button", { name: "Remove label status" }).click();
  await page.getByRole("group", { name: "Edit labels" }).getByRole("button", { name: "Save labels", exact: true }).click();
  await rootCard.locator(".label-list").waitFor({ state: "detached" });
  stored = (await ok("GET", `/messages/${encodeURIComponent(rootMessage.id)}`)).message;
  assert.equal(stored.labels.status, undefined, "label removed natively");
  // Message menu: copy text, copy id, and add the thread to the inbox.
  const more = rootCard.getByRole("button", { name: "More message actions" });
  await more.click();
  const messageMenu = page.getByRole("menu");
  await messageMenu.getByRole("menuitem", { name: "Copy text", exact: true }).click();
  await rootCard.getByRole("status").getByText("Copied text", { exact: true }).waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), title + "\n\nDisposable native fixture.", "copy text uses the full message text");
  await more.click();
  await page.getByRole("menuitem", { name: /^Copy id/ }).click();
  await rootCard.getByRole("status").getByText("Copied id", { exact: true }).waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), rootMessage.id, "copy id copies the message id");
  const beforeInbox = await ok("GET", "/me/inbox");
  if (beforeInbox.items.some(i => i.thread === rootMessage.id)) await ok("POST", "/me/inbox/remove", { id: rootMessage.id });
  await more.click();
  await page.getByRole("menuitem", { name: "Add thread to inbox", exact: true }).click();
  await rootCard.getByRole("status").getByText("Added to your inbox", { exact: true }).waitFor();
  const afterInbox = await ok("GET", "/me/inbox");
  assert.ok(afterInbox.items.some(i => i.thread === rootMessage.id), "message menu adds the thread to the inbox");
  await ok("POST", "/me/inbox/remove", { id: rootMessage.id });
  // A new thread with a composer label.
  await page.getByRole("link", { name: "general", exact: true }).first().click();
  await page.getByRole("button", { name: "New thread" }).click();
  await page.getByRole("button", { name: "Labels", exact: true }).click();
  const composerEditor = page.getByRole("group", { name: "Edit labels" });
  await composerEditor.getByLabel("Label key").fill("status");
  await composerEditor.getByLabel("Label value (optional)").fill("ready");
  await composerEditor.getByRole("button", { name: "Add label", exact: true }).click();
  await composerEditor.getByRole("button", { name: "Save labels", exact: true }).click();
  const newTitle = "Composer labeled native thread";
  await page.getByRole("textbox", { name: "Start a thread" }).fill(newTitle);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await page.getByRole("link", { name: new RegExp(newTitle) }).click();
  await page.getByRole("heading", { name: newTitle }).waitFor();
  await page.locator(".label-list").getByText("status: ready", { exact: true }).waitFor();
  // Queue label + channel filter against the real task list.
  const taskTitle = "Native filtered task";
  const task = (await ok("POST", "/tasks", { channel: "general", text: taskTitle, id: crypto.randomUUID() })).message;
  await ok("POST", `/messages/${encodeURIComponent(task.id)}/labels`, { set: { area: "api" } });
  await page.getByRole("navigation", { name: "Workspace navigation" }).getByRole("link", { name: "Tasks", exact: true }).click();
  await page.getByText(taskTitle, { exact: true }).first().waitFor();
  await page.locator("#tasks-label-filter").fill("area=api");
  await page.getByRole("button", { name: "Add filter", exact: true }).click();
  await page.getByText(taskTitle, { exact: true }).first().waitFor();
  await page.getByLabel("Filter tasks by channel").selectOption("general");
  await page.getByText(taskTitle, { exact: true }).first().waitFor();
  await axeFor(page, "native task filters");
  // Task management against real routes: assign/unassign, dependencies, hold/unblock, fail/reopen and cancel.
  const dependency = (await ok("POST", "/tasks", { channel: "general", text: "Native dependency task", id: crypto.randomUUID() })).message;
  await page.goto(origin + `/board/task?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(task.id)}`);
  await page.getByRole("heading", { name: taskTitle }).waitFor();
  const taskFacts = page.locator(".task-facts"), taskState = page.locator(".task-panel-top");
  await page.getByLabel("Assignee actor ID", { exact: true }).fill(session.actor.id);
  await page.getByRole("button", { name: "Assign task", exact: true }).click();
  await taskFacts.getByText(session.actor.id, { exact: true }).waitFor();
  let taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.equal(taskMessage.task.for, session.actor.id, "native assignment persisted");
  await page.getByRole("button", { name: "Unassign", exact: true }).click();
  await taskFacts.getByText("Unassigned", { exact: true }).waitFor();
  taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.equal(taskMessage.task.for, null, "native unassignment persisted");
  await page.getByLabel("Dependencies", { exact: true }).fill(dependency.id);
  await page.getByRole("button", { name: "Save dependencies", exact: true }).click();
  await taskState.getByText("waiting", { exact: true }).waitFor();
  taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.deepEqual(taskMessage.task.needs, [dependency.id], "native dependencies persisted");
  assert.equal(taskMessage.task.state, "waiting", "native dependency makes task waiting");
  await page.getByLabel("Dependencies", { exact: true }).fill("");
  await page.getByRole("button", { name: "Save dependencies", exact: true }).click();
  await taskState.getByText("ready", { exact: true }).waitFor();
  taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.deepEqual(taskMessage.task.needs, [], "native dependencies cleared");
  await page.getByLabel("Block reason", { exact: true }).fill("Native hold");
  await page.getByRole("button", { name: "Block task", exact: true }).click();
  await taskState.getByText("blocked", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Unblock task", exact: true }).click();
  await taskState.getByText("ready", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Claim task", exact: true }).click();
  await page.getByLabel("Failure reason", { exact: true }).fill("Native failure");
  await page.getByRole("button", { name: "Fail task", exact: true }).click();
  await taskState.getByText("failed", { exact: true }).waitFor();
  taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.equal(taskMessage.task.state, "failed", "native fail persisted");
  assert.equal(taskMessage.task.reason, "Native failure", "native failure reason persisted");
  await page.getByRole("button", { name: "Reopen task", exact: true }).click();
  await taskState.getByText("ready", { exact: true }).waitFor();
  await page.getByLabel("Cancel reason", { exact: true }).fill("Native cancel");
  await page.getByRole("button", { name: "Cancel task", exact: true }).click();
  await taskState.getByText("canceled", { exact: true }).waitFor();
  taskMessage = (await ok("GET", `/messages/${encodeURIComponent(task.id)}`)).message;
  assert.equal(taskMessage.task.state, "canceled", "native cancel persisted");
  assert.equal(taskMessage.task.reason, "Native cancel", "native cancel reason persisted");
  assert.equal(await page.getByLabel("Cancel reason", { exact: true }).count(), 0, "cancel form hidden after cancel");
  await axeFor(page, "native task management");
  // Follow channel, see it in Settings, unfollow it there.
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  await page.locator("[aria-label='Follow this channel']:not([disabled])").waitFor();
  const bell = page.getByRole("button", { name: "Follow this channel" });
  if (await bell.getAttribute("aria-pressed") !== "true") await bell.click();
  await page.locator("[aria-pressed=true][aria-label='Follow this channel']").waitFor();
  await page.getByRole("button", { name: /Account menu/ }).click();
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("heading", { name: "Settings" }).waitFor();
  await page.getByRole("link", { name: "#general", exact: true }).waitFor();
  await page.getByRole("button", { name: "Unfollow #general", exact: true }).click();
  await page.getByRole("link", { name: "#general", exact: true }).waitFor({ state: "detached" });
  const follows = await ok("GET", "/me/inbox/follows");
  assert.equal(follows.follows.some(f=>f.channel==="general"&&!f.thread),false, "native channel unfollow persisted");
  // Workspace grants: create, edit, explain, revoke through the browser.
  await page.getByRole("heading", { name: "Workspace grants" }).waitFor();
  await page.getByRole("button", { name: "New grant", exact: true }).click();
  const form = page.locator("form.board-grant-form").last();
  await form.getByLabel("Principal kind").selectOption("everyone");
  await form.getByRole("button", { name: "Add principal", exact: true }).click();
  await form.getByLabel("Channel pattern").fill("general/");
  await form.getByRole("button", { name: "Add rule", exact: true }).click();
  await form.getByRole("button", { name: "Create grant", exact: true }).click();
  let grantRow = page.locator(".board-grant-row").filter({ hasText: "everyone" });
  await grantRow.waitFor();
  await grantRow.getByText("general/: read", { exact: true }).waitFor();
  const grantRows = await ok("GET", "/grants");
  assert.ok(grantRows.grants.length >= 2, "native grant listed");
  await grantRow.getByRole("button", { name: "Edit grant", exact: true }).click();
  const editForm = grantRow.locator("form.board-grant-form");
  await editForm.getByRole("button", { name: "Remove rule general/" }).click();
  await editForm.getByLabel("Channel pattern").fill("general/release");
  await editForm.getByLabel("post", { exact: true }).check();
  await editForm.getByRole("button", { name: "Add rule", exact: true }).click();
  await editForm.getByRole("button", { name: "Save grant", exact: true }).click();
  grantRow = page.locator(".board-grant-row").filter({ hasText: "everyone" });
  await grantRow.getByText("general/release: read, post", { exact: true }).waitFor();
  await page.getByLabel("Channel to explain").fill("general/release");
  await page.getByRole("button", { name: "Explain", exact: true }).click();
  const explained = page.locator(".grant-explain .grant-result");
  await explained.waitFor();
  assert.match(await explained.innerText(), /general\/release/);
  await axeFor(page, "native workspace grants");
  await grantRow.getByLabel(/Revoke this workspace grant/).check();
  await grantRow.getByRole("button", { name: "Revoke grant", exact: true }).click();
  await grantRow.waitFor({ state: "detached" });
  // Typing presence: the composer announces the draft through the native snapshot endpoint, and the reader's own entry is filtered out.
  await page.goto(origin + `/board/thread?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(rootMessage.id)}`);
  await page.getByRole("heading", { name: title }).waitFor();
  await page.getByRole("textbox", { name: "Write a reply" }).fill("Typing draft");
  let typingPage = null;
  for (let i = 0; i < 60 && !typingPage; i++) {
    const r = await api("GET", "/typing?channel=general");
    if (r.status === 200 && r.data && Array.isArray(r.data.typing) && r.data.typing.some(e => e.thread === rootMessage.id)) typingPage = r.data;
    else await sleep(250);
  }
  assert.ok(typingPage, "composer typing presence reached the native typing snapshot");
  assert.equal(await page.locator(".typing-indicator").count(), 0, "own typing presence is excluded from the indicator");
  await page.getByRole("textbox", { name: "Write a reply" }).fill("");
  await axeFor(page, "native typing presence");
  // Go-to/jump dialog: place ordering, matching, shortcuts, IME guard, focus
  // return, keyboard selection, light/dark contrast and real navigation.
  for (const path of ["deploys", "incidents", "ops/deploys", "redeploys", "teams/web/bugs", "teams/web/deploys"]) {
    await ok("POST", "/channels", { path });
  }
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  const jumpButton = page.getByRole("button", { name: "Go to a channel" });
  await jumpButton.waitFor();
  const focusTarget = page.getByRole("link", { name: "general", exact: true }).first();
  await focusTarget.focus();
  assert(await focusTarget.evaluate(el => document.activeElement === el), "focus starts on the channel link");
  // An IME composition must keep its keys: neither isComposing nor keyCode 229 opens jump.
  await page.evaluate(() => {
    const target = document.activeElement || document.body;
    for (const mark of ["isComposing", "keyCode229"]) {
      const event = new KeyboardEvent("keydown", { key: "k", code: "KeyK", ctrlKey: true, bubbles: true, cancelable: true });
      if (mark === "isComposing") Object.defineProperty(event, "isComposing", { value: true });
      else Object.defineProperty(event, "keyCode", { value: 229 });
      target.dispatchEvent(event);
    }
  });
  await page.waitForTimeout(50);
  assert.equal(await page.getByRole("dialog", { name: /^Go to/ }).count(), 0, "IME composition must not open jump");
  await page.keyboard.press("Control+k");
  const jump = page.getByRole("dialog", { name: /^Go to/ });
  await jump.waitFor();
  const jumpField = jump.getByRole("combobox", { name: "Go to a channel" });
  await jumpField.waitFor();
  assert(await jumpField.evaluate(el => document.activeElement === el), "jump field receives focus");
  assert.equal(await jumpField.getAttribute("placeholder"), "Go to a channel…");
  assert.equal(await jumpField.getAttribute("aria-expanded"), "true");
  assert.equal(await jumpField.getAttribute("aria-controls"), "jump-list");
  const jumpOptions = async () => jump.getByRole("option").allInnerTexts();
  assert.deepEqual(await jumpOptions(), ["Inbox", "Activity", "Channels", "Tasks", "Search", "Settings", "deploys", "general", "incidents", "ops/deploys", "redeploys", "teams/web/bugs", "teams/web/deploys"], "jump lists views then sorted channels");
  const cases = [
    ["deploys", ["deploys", "ops/deploys", "teams/web/deploys", "redeploys"]],
    ["twd", ["teams/web/deploys"]],
    ["ts", ["incidents", "Tasks", "Settings", "teams/web/bugs", "teams/web/deploys"]],
    ["web bugs", ["teams/web/bugs"]],
    ["Web DEP", ["teams/web/deploys"]],
    ["task", ["Tasks"]],
    ["zzz", []],
  ];
  for (const [typed, expected] of cases) {
    await jumpField.fill(typed);
    assert.deepEqual(await jumpOptions(), expected, `jump results for ${JSON.stringify(typed)}`);
    if (expected.length === 0) {
      await jump.getByRole("status").getByText("Nothing by that name", { exact: true }).waitFor();
      assert.equal(await jumpField.getAttribute("aria-activedescendant"), null, "empty result has no active option");
      assert.equal(await jump.locator("#jump-list[role=listbox]").count(), 1, "empty result keeps the referenced listbox mounted");
    } else {
      const activeId = await jump.getByRole("option").first().getAttribute("id");
      assert.equal(await jumpField.getAttribute("aria-activedescendant"), activeId, "combobox points at the active option");
      assert.equal(await jump.getByRole("option").first().getAttribute("aria-selected"), "true");
    }
  }
  await page.keyboard.press("Escape");
  await jump.waitFor({ state: "hidden" });
  assert(await focusTarget.evaluate(el => document.activeElement === el), "Escape closes jump and returns focus");
  // Ctrl+P overrides the browser print shortcut because Board maps both keys to jump.
  await page.keyboard.press("Control+p");
  await jump.waitFor();
  assert(await jumpField.evaluate(el => document.activeElement === el), "Ctrl+P opens jump");
  await jumpField.fill("zzz");
  await jump.getByText("Nothing by that name", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await jump.waitFor({ state: "hidden" });
  assert(await focusTarget.evaluate(el => document.activeElement === el), "Ctrl+P close returns focus");
  await jumpButton.click();
  await jump.waitFor();
  await page.keyboard.press("Escape");
  await jump.waitFor({ state: "hidden" });
  assert(await jumpButton.evaluate(el => document.activeElement === el), "sidebar button closes back to itself");
  // Arrows loop and Enter navigates to the selected channel.
  await page.keyboard.press("Control+k");
  await jump.waitFor();
  await jumpField.fill("deploys");
  const selected = async () => jump.locator('[role="option"][aria-selected="true"]').innerText();
  assert.equal(await selected(), "deploys");
  await page.keyboard.press("ArrowDown");
  assert.equal(await selected(), "ops/deploys");
  await page.keyboard.press("ArrowUp");
  assert.equal(await selected(), "deploys");
  await page.keyboard.press("ArrowUp");
  assert.equal(await selected(), "redeploys");
  await page.keyboard.press("ArrowDown");
  assert.equal(await selected(), "deploys");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  assert.equal(await selected(), "teams/web/deploys");
  await page.keyboard.press("Enter");
  await jump.waitFor({ state: "hidden" });
  await page.getByRole("heading", { name: /teams\/web\/deploys/ }).waitFor();
  assert.equal(new URL(page.url()).searchParams.get("path"), "teams/web/deploys", "jump navigates to the selected channel");
  // A view is found and opened like a channel.
  await page.keyboard.press("Control+k");
  await jump.waitFor();
  await jumpField.fill("tasks");
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Tasks", exact: true }).waitFor();
  assert(new URL(page.url()).pathname.endsWith("/board/tasks"), "jump navigates to a view");
  // Light and dark dialog contrast, selected option and screenshots.
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  for (const scheme of ["light", "dark"]) {
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByLabel("Appearance").selectOption(scheme);
    await page.keyboard.press("Escape");
    await page.locator(".account-popup").waitFor({ state: "detached" });
    await page.keyboard.press("Control+k");
    await jump.waitFor();
    await jumpField.fill("deploys");
    await axeFor(page, `native jump dialog ${scheme}`);
    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, `jump-${scheme}.png`) });
    await page.keyboard.press("Escape");
    await jump.waitFor({ state: "hidden" });
  }
  // Composer drafts persist per place across navigation, and Up-arrow in an
  // empty composer edits the last own message.
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  await page.getByRole("button", { name: "New thread" }).click();
  const startDraft = page.getByRole("textbox", { name: "Start a thread" });
  await startDraft.fill("Channel draft");
  await page.goto(origin + `/board/tasks?workspace=${encodeURIComponent(ws.id)}`);
  await page.getByRole("heading", { name: "Tasks", exact: true }).waitFor();
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  assert.equal(await page.getByRole("textbox", { name: "Start a thread" }).innerText(), "Channel draft", "channel draft restores after leaving");
  await page.getByRole("textbox", { name: "Start a thread" }).fill("");
  await page.goto(origin + `/board/thread?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(rootMessage.id)}`);
  await page.getByRole("heading", { name: title }).waitFor();
  await page.getByRole("textbox", { name: "Write a reply" }).fill("Draft kept per place");
  await page.goto(origin + `/board/tasks?workspace=${encodeURIComponent(ws.id)}`);
  await page.getByRole("heading", { name: "Tasks", exact: true }).waitFor();
  await page.goto(origin + `/board/thread?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(rootMessage.id)}`);
  await page.getByRole("heading", { name: title }).waitFor();
  assert.equal(await page.getByRole("textbox", { name: "Write a reply" }).innerText(), "Draft kept per place", "thread draft restores after leaving");
  await page.getByRole("textbox", { name: "Write a reply" }).fill("");
  await ok("POST", "/messages", { re: rootMessage.id, text: "Own reply for edit", id: crypto.randomUUID() });
  await page.goto(origin + `/board/thread?workspace=${encodeURIComponent(ws.id)}&root=${encodeURIComponent(rootMessage.id)}`);
  await page.getByRole("heading", { name: title }).waitFor();
  await page.getByText("Own reply for edit", { exact: true }).waitFor();
  await page.getByRole("textbox", { name: "Write a reply" }).press("ArrowUp");
  const editBox = page.getByLabel("Edit message", { exact: true });
  await editBox.waitFor();
  assert.equal(await editBox.inputValue(), "Own reply for edit", "Up-arrow edits the last own message");
  assert(await editBox.evaluate(el => document.activeElement === el), "edit field receives focus");
  await editBox.fill("Own reply edited with Up arrow");
  await page.getByRole("button", { name: "Save edit", exact: true }).click();
  await page.locator(".message-card").filter({ hasText: "Own reply edited with Up arrow" }).waitFor();
  const editedThread = await ok("GET", `/messages/${encodeURIComponent(rootMessage.id)}`);
  assert.ok(editedThread.replies.some(r => r.text === "Own reply edited with Up arrow"), "Up-arrow edit persisted");
  // Activity: cross-channel feed, live arrival through the existing stream,
  // text/label filters, and a composer that starts threads in any channel.
  const activityAlpha = (await ok("POST", "/messages", { channel: "general", text: "Activity alpha from general", id: crypto.randomUUID() })).message;
  const activityBeta = (await ok("POST", "/messages", { channel: "deploys", text: "Activity beta from deploys", id: crypto.randomUUID() })).message;
  await ok("POST", `/messages/${encodeURIComponent(activityBeta.id)}/labels`, { set: { topic: "ops" } });
  await ok("POST", "/messages", { re: activityAlpha.id, text: "Activity reply from general", id: crypto.randomUUID() });
  await page.goto(origin + `/board/activity?workspace=${encodeURIComponent(ws.id)}`);
  await page.getByRole("heading", { name: "Activity", exact: true }).waitFor();
  await page.getByText("Activity alpha from general", { exact: true }).waitFor();
  await page.getByText("Activity beta from deploys", { exact: true }).waitFor();
  await page.getByText("Activity reply from general", { exact: true }).waitFor();
  assert.equal(await page.getByRole("link", { name: "#deploys", exact: true }).count(), 1, "activity shows channel context");
  await ok("POST", "/messages", { channel: "general", text: "Activity live arrival", id: crypto.randomUUID() });
  await page.getByText("Activity live arrival", { exact: true }).waitFor({ timeout: 15000 });
  await page.getByLabel("Filter activity by text").fill("beta");
  await page.getByText("Activity beta from deploys", { exact: true }).waitFor();
  await page.getByText("Activity alpha from general", { exact: true }).waitFor({ state: "detached" });
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await page.getByText("Activity alpha from general", { exact: true }).waitFor();
  await page.locator("#activity-label-filter").fill("topic=ops");
  await page.getByRole("button", { name: "Add filter", exact: true }).click();
  await page.getByText("Activity beta from deploys", { exact: true }).waitFor();
  await page.getByText("Activity alpha from general", { exact: true }).waitFor({ state: "detached" });
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await page.getByText("Activity alpha from general", { exact: true }).waitFor();
  await page.getByLabel("Post in channel").selectOption("general");
  await page.getByRole("textbox", { name: "Start a thread" }).fill("Activity composer post");
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await page.getByText("Activity composer post", { exact: true }).waitFor();
  await axeFor(page, "native activity view");
  // More than one channel page: opening jump loads the remaining pages with a
  // visible loading state, finds a second-page channel, and arrow keys scroll
  // the active option into view in a long list.
  const bulk = Array.from({ length: 100 }, (_, i) => `bulk-${String(i).padStart(3, "0")}`);
  await page.evaluate(async ({ base, paths }) => {
    const s = await (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json();
    for (const path of paths) {
      const r = await fetch(base + "/channels", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Board-CSRF": s.csrf },
        body: JSON.stringify({ path }),
      });
      if (!r.ok) throw new Error(`create ${path}: ${r.status}`);
      await r.arrayBuffer();
    }
  }, { base: apiBase, paths: bulk });
  await page.goto(origin + `/board/channel?workspace=${encodeURIComponent(ws.id)}&path=general`);
  await page.getByRole("heading", { name: /general/ }).waitFor();
  await jumpButton.waitFor();
  let releaseChannels;
  const channelGate = new Promise((resolve) => { releaseChannels = resolve; });
  const channelRoute = /\/channels\?/;
  let delayed = false;
  await page.route(channelRoute, async (route) => {
    const url = new URL(route.request().url());
    if (!delayed && url.searchParams.has("after")) {
      delayed = true;
      await channelGate;
    }
    await route.continue();
  });
  await jumpButton.click();
  await jump.waitFor();
  const loading = jump.locator(".jump-loading");
  await loading.getByText("Loading channels…", { exact: true }).waitFor();
  assert.equal(await jump.getByRole("option", { name: "teams/web/deploys", exact: true }).count(), 0, "second-page channel is not present before pages load");
  releaseChannels();
  await jump.getByRole("option", { name: "teams/web/deploys", exact: true }).waitFor();
  await loading.waitFor({ state: "hidden" });
  await page.unroute(channelRoute);
  await jumpField.fill("teams/web/deploys");
  assert.deepEqual(await jumpOptions(), ["teams/web/deploys"], "jump finds a channel on the second page");
  await jumpField.fill("");
  assert.ok((await jumpOptions()).length > 105, "all channel pages are in the jump list");
  for (let i = 0; i < 45; i++) await page.keyboard.press("ArrowDown");
  await page.waitForTimeout(50);
  const scrolled = await page.evaluate(() => {
    const list = document.getElementById("jump-list");
    const active = list?.querySelector('[role="option"][aria-selected="true"]');
    if (!list || !active) return { ok: false };
    const a = list.getBoundingClientRect(), b = active.getBoundingClientRect();
    return { ok: b.top >= a.top - 1 && b.bottom <= a.bottom + 1, scrollTop: list.scrollTop, selected: active.textContent };
  });
  assert.ok(scrolled.ok, `active option scrolled into view: ${JSON.stringify(scrolled)}`);
  assert.ok(scrolled.scrollTop > 0, "long jump list scrolled");
  await page.keyboard.press("Escape");
  await jump.waitFor({ state: "hidden" });
  assert.deepEqual(errors, [], "no uncaught browser errors");
  log("PASS: native browser labels, queue filters, task lifecycle management, follows management, workspace grants, typing presence and go-to/jump dialog");
} catch (e) {
  console.error("FAIL: window native human workflows\n" + serverLog.split("\n").slice(-30).join("\n"));
  throw e;
} finally {
  await browser?.close();
  if (child && child.exitCode === null) { try { process.kill(-child.pid, "SIGTERM"); } catch {} }
  if (process.env.WINDOW_KEEP_SCRATCH !== "1") rmSync(root, { recursive: true, force: true });
}
async function settleFiniteAnimations(page, label, timeoutMs = 5000) {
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
function axeDetails(violations) {
  return violations.flatMap(v => v.nodes.map(n => {
    const checks = [...(n.any ?? []), ...(n.all ?? []), ...(n.none ?? [])];
    const contrast = checks.find(c => c.id === "color-contrast") ?? checks.find(c => c.data && Object.keys(c.data).some(k => /fgColor|bgColor|contrastRatio/.test(k)));
    const data = contrast?.data ?? {};
    return {
      rule: v.id,
      impact: v.impact,
      target: (n.target ?? []).join(" "),
      foreground: data.fgColor ?? null,
      background: data.bgColor ?? null,
      ratio: data.contrastRatio ?? null,
      required: data.expectedContrastRatio ?? null,
      html: (n.html ?? "").slice(0, 240),
      message: n.failureSummary ?? contrast?.message ?? "",
    };
  }));
}
async function axeFor(page, label) {
  await settleFiniteAnimations(page, label);
  const result = await new AxeBuilder({ page }).analyze();
  if (result.violations.length) console.error("AXE FAIL " + label + "\n" + JSON.stringify(axeDetails(result.violations), null, 2));
  assert.deepEqual(result.violations.map(v => v.id), [], label);
}
