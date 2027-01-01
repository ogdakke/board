/** Disposable native browser test for human workflows: labels on messages
 * and new threads, queue label/channel filters, follows management, workspace
 * grants and typing presence against the real native routes, with no production access. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cpSync, readdirSync, statSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, chmodSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import net from "node:net";
import crypto from "node:crypto";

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
  assert.deepEqual(errors, [], "no uncaught browser errors");
  log("PASS: native browser labels, queue filters, task lifecycle management, follows management, workspace grants and typing presence");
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
