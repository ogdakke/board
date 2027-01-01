/** Disposable two-session browser check for the direct thread route and native SSE.
 * No production URL, credential or data: loopback local sign-in and temporary web copy. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, chmodSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import net from "node:net";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const repo = fileURLToPath(new URL("../..", import.meta.url));
const binary = path.resolve(process.argv[2] || path.join(repo, "plasma"));
const scratchArg = path.resolve(process.argv[3] || path.join(repo, ".beacon-browser"));
assert(existsSync(binary), "pass a built plasma binary");
mkdirSync(scratchArg, { recursive: true });
const root = mkdtempSync(path.join(scratchArg, "run-"));
chmodSync(root, 0o700);
const key = () => crypto.randomBytes(32).toString("base64url");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer();
  s.on("error", reject);
  s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); });
});
const web = path.join(root, "web");
cpSync(path.join(repo, "web", "dist"), web, { recursive: true });
const signInKey = key();
const secrets = { signIn: path.join(root, "sign-in.key"), session: path.join(root, "session.key"), cursor: path.join(root, "cursor.key") };
for (const [name, file] of Object.entries(secrets)) {
  writeFileSync(file, name === "signIn" ? signInKey : key(), { mode: 0o600 });
  chmodSync(file, 0o600);
}
const port = await freePort();
const origin = `http://127.0.0.1:${port}`;
const serverEnv = {
  PATH: process.env.PATH || "/usr/bin:/bin",
  HOME: root,
  LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH || "",
  BOARD_BIND: "127.0.0.1", BOARD_PORT: String(port), BOARD_PUBLIC_URL: origin,
  BOARD_DATA_DIR: path.join(root, "data"), BOARD_DB_DRIVER: "sqlite", BOARD_STORAGE_DRIVER: "local",
  BOARD_AUTH_PROVIDER: "local", BOARD_LOCAL_OWNER_NAME: "Beacon Live",
  BOARD_LOCAL_SIGN_IN_KEY_FILE: secrets.signIn, BOARD_AUTH_SESSION_KEY_FILE: secrets.session,
  BOARD_AUTH_CURSOR_KEY_FILE: secrets.cursor, BOARD_WEB_ROOT: web, BOARD_MIGRATIONS: "auto", BLOOD_WORKERS: "8",
};
let server = null;
let serverLog = "";
async function startServer() {
  if (server) return;
  const child = spawn(binary, ["serve"], { cwd: root, env: serverEnv, stdio: ["ignore", "pipe", "pipe"], detached: true });
  server = child;
  child.stdout.on("data", d => { serverLog = (serverLog + d).slice(-8000); });
  child.stderr.on("data", d => { serverLog = (serverLog + d).slice(-8000); });
  const until = Date.now() + 30000;
  while (Date.now() < until) {
    if (child.exitCode !== null) throw new Error(`native server exited before ready (${child.exitCode})`);
    try {
      const r = await fetch(origin + "/api/session", { cache: "no-store" });
      if (r.ok) { await r.arrayBuffer(); return; }
    } catch {}
    await sleep(100);
  }
  throw new Error("native server readiness timeout");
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
    page._errors = []; page._docRequests = 0;
    page.on("pageerror", e => page._errors.push(e.message));
    page.on("request", r => { if (r.isNavigationRequest() && r.frame() === page.mainFrame()) page._docRequests += 1; });
    await page.goto(origin + "/board/sign-in#key=" + encodeURIComponent(signInKey));
    await page.getByRole("heading", { name: "Workspaces" }).waitFor({ timeout: 20000 });
    const session = await page.evaluate(async () => (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json());
    assert.equal(session.state, "signedIn", "local session signed in");
    return { page, session };
  }));
  const [a, b] = pages;
  const ws = a.session.workspaces[0];
  const apiBase = ws.apiBase;
  const api = async (page, method, resource, body) => page.evaluate(async ({ method, resource, body }) => {
    const s = await (await fetch("/api/session", { credentials: "same-origin", cache: "no-store" })).json();
    const headers = { Accept: "application/json" };
    if (body !== undefined) { headers["Content-Type"] = "application/json"; headers["X-Board-CSRF"] = s.csrf; }
    const r = await fetch(resource, { method, credentials: "same-origin", cache: "no-store", redirect: "error", headers, body: body === undefined ? undefined : JSON.stringify(body) });
    const text = await r.text(); let data = null; try { data = JSON.parse(text); } catch {}
    return { status: r.status, data, text };
  }, { method, resource: apiBase + resource, body });
  const ok = async (page, method, resource, body) => {
    const r = await api(page, method, resource, body);
    assert.ok(r.status >= 200 && r.status < 300, `${method} ${resource} -> ${r.status}`);
    return r.data;
  };
  const streamResponse = page => page.waitForResponse(r => new URL(r.url()).pathname === apiBase + "/events/stream" && r.status() === 200, { timeout: 25000 });
  await ok(a.page, "POST", "/channels", { path: "beacon-live" });
  const title = "Beacon direct thread live";
  const rootMessage = (await ok(a.page, "POST", "/messages", { channel: "beacon-live", text: title, id: crypto.randomUUID() })).message;
  const wsId = ws.id;
  const sse = streamResponse(b.page);
  await b.page.goto(origin + `/board/thread?workspace=${encodeURIComponent(wsId)}&root=${encodeURIComponent(rootMessage.id)}`);
  await b.page.getByRole("heading", { name: title }).waitFor();
  const sseResponse = await sse;
  assert.equal(sseResponse.status(), 200, "direct route native SSE status");
  assert.match(sseResponse.headers()["content-type"] || "", /^text\/event-stream/);
  const docBase = b.page._docRequests;
  const replyText = "Live reply from the other session";
  const reply = (await ok(a.page, "POST", "/messages", { re: rootMessage.id, text: replyText, id: crypto.randomUUID() })).message;
  await b.page.locator(".message-card").filter({ hasText: replyText }).waitFor({ timeout: 15000 });
  assert.equal(b.page._docRequests, docBase, "no document reload for live reply");
  const edited = "Edited reply from the other session";
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/edit`, { text: edited, revision: 1 });
  await b.page.locator(".message-card").filter({ hasText: edited }).waitFor({ timeout: 15000 });
  assert.equal(await b.page.getByText(replyText, { exact: true }).count(), 0, "edited text replaced");
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/reactions`, { emoji: "thumbs_up", remove: false });
  await b.page.getByRole("button", { name: "thumbs_up 1 reactions" }).waitFor({ timeout: 15000 });
  await ok(a.page, "POST", `/messages/${encodeURIComponent(reply.id)}/labels`, { set: { state: "live" } });
  await b.page.locator(".label-list").filter({ hasText: "state: live" }).waitFor({ timeout: 15000 });
  // Two sessions see a new root thread arrive without reload too.
  const channelSse = streamResponse(b.page);
  await b.page.goto(origin + `/board/channel?workspace=${encodeURIComponent(wsId)}&path=beacon-live`);
  await b.page.getByRole("link", { name: new RegExp(title) }).waitFor();
  await channelSse;
  const channelSse2 = streamResponse(b.page);
  await b.page.reload();
  await channelSse2;
  const channelDocBase = b.page._docRequests;
  const secondTitle = "Second live thread";
  await ok(a.page, "POST", "/messages", { channel: "beacon-live", text: secondTitle, id: crypto.randomUUID() });
  await b.page.getByRole("link", { name: new RegExp(secondTitle) }).waitFor({ timeout: 15000 });
  assert.equal(b.page._docRequests, channelDocBase, "no document reload for live thread");
  // A momentary database outage must not sign the browser out. Hold the
  // SQLite writer lock (revalidate/authenticate take a short write transaction)
  // while the open stream rechecks; it should get transient unavailable and
  // reconnect, never session_ended, and recover without a document reload.
  let locker = null;
  try {
    const dbReady = path.join(root, "beacon-db-lock-ready");
    const lockCode = [
      "import sqlite3, sys, time",
      "c = sqlite3.connect(sys.argv[1], timeout=0, isolation_level=None)",
      "c.execute('BEGIN IMMEDIATE')",
      "open(sys.argv[2], 'w').write('locked')",
      "time.sleep(17)",
      "c.execute('ROLLBACK')",
      "c.close()",
    ].join("\n");
    locker = spawn("python3", ["-c", lockCode, path.join(root, "data", "board.sqlite3"), dbReady], { cwd: root, stdio: "ignore" });
    const lockUntil = Date.now() + 8000;
    while (!existsSync(dbReady)) {
      if (Date.now() > lockUntil) throw new Error("db lock helper did not start");
      await sleep(50);
    }
    // Wait past the idle recheck (10s) plus SQLite busy timeout (3s) while the
    // database write lock is still held; the page must remain signed in.
    await sleep(14500);
    assert.ok(await b.page.getByRole("link", { name: new RegExp(title) }).count() > 0, "browser lost its signed-in view during database outage");
    assert.equal(await b.page.getByRole("heading", { name: "Welcome to Plasma." }).count(), 0, "browser showed sign-in during transient database outage");
    assert.equal(b.page._docRequests, channelDocBase, "browser reloaded during database outage");
    await new Promise((resolve, reject) => {
      if (locker.exitCode !== null) return locker.exitCode === 0 ? resolve() : reject(new Error("db lock helper failed " + locker.exitCode));
      locker.once("exit", code => code === 0 ? resolve() : reject(new Error("db lock helper failed " + code)));
    });
    locker = null;
    const readyUntil = Date.now() + 20000;
    let serverReady = false;
    while (Date.now() < readyUntil) {
      try {
        const r = await fetch(origin + "/health/ready", { cache: "no-store" });
        if (r.status === 200) { await r.arrayBuffer(); serverReady = true; break; }
      } catch {}
      await sleep(200);
    }
    assert.ok(serverReady, "server did not report ready after database outage");
    const recoveredTitle = "After transient database outage";
    await ok(a.page, "POST", "/messages", { channel: "beacon-live", text: recoveredTitle, id: crypto.randomUUID() });
    await b.page.getByRole("link", { name: new RegExp(recoveredTitle) }).waitFor({ timeout: 30000 });
    assert.equal(b.page._docRequests, channelDocBase, "no document reload across database outage recovery");
  } finally {
    if (locker && locker.exitCode === null) { try { locker.kill(); } catch {} }
  }
  // Restart service; session cookie/data stay, browser reconnects and receives later post.
  const reconnectSse = streamResponse(b.page);
  await b.page.reload();
  await reconnectSse;
  const reconnectDocBase = b.page._docRequests;
  await stopServer();
  await sleep(1200);
  await startServer();
  const after = (await ok(a.page, "POST", "/messages", { channel: "beacon-live", text: "After native reconnect", id: crypto.randomUUID() })).message;
  await b.page.getByRole("link", { name: /After native reconnect/ }).waitFor({ timeout: 25000 });
  assert.equal(b.page._docRequests, reconnectDocBase, "no document reload across reconnect");
  for (const { page } of pages) assert.deepEqual(page._errors, [], "no uncaught browser errors");
  console.log("PASS: two browser sessions, direct /board/thread route, SSE reply/edit/reaction/label/thread live updates, transient database outage recovery without sign-out, reconnect after native restart, no reloads");
} catch (e) {
  console.error("server log:", serverLog.slice(-2000));
  throw e;
} finally {
  await browser?.close();
  await stopServer();
  if (process.env.BEACON_KEEP_SCRATCH !== "1") rmSync(root, { recursive: true, force: true });
}
