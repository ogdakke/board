/** Gauge independent browser SSE checks against the actual native listener.
 * Two independent browser contexts/sessions, built web app, signed disposable
 * fixture. Never reloads a page manually and never contacts production. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";

const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const cfg = JSON.parse(readFileSync(0, "utf8").trim());
const results = [];
const pageErrors = [];

function record(name, passed, detail = "") {
  results.push({ name, passed: !!passed, detail: String(detail).slice(0, 2000) });
}

async function check(name, fn) {
  try {
    await fn();
    record(name, true, "ok");
  } catch (error) {
    record(name, false, error?.message || String(error));
  }
}

function attachDiagnostics(page, label) {
  const state = { loads: 0, stream: [], requests: [] };
  page.on("load", () => { state.loads += 1; });
  page.on("pageerror", (error) => pageErrors.push(`${label}: ${error.message}`));
  page.on("response", (response) => {
    if (response.url().includes("/events/stream")) {
      state.stream.push(response.status());
      state.requests.push({ kind: "response", status: response.status(), url: response.url() });
    }
  });
  page.on("requestfailed", (request) => {
    if (request.url().includes("/events/stream")) {
      state.requests.push({ kind: "failed", error: request.failure()?.errorText || "failed", url: request.url() });
    }
  });
  return state;
}

async function newSessionPage(browser, session, label) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 850 } });
  for (const [name, value] of Object.entries(session.cookies)) {
    await context.addCookies([{ name, value, url: cfg.origin, httpOnly: true, sameSite: "Lax" }]);
  }
  const page = await context.newPage();
  const diag = attachDiagnostics(page, label);
  return { context, page, diag };
}

async function apiPost(session, path, body) {
  const response = await fetch(cfg.origin + path, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-board-csrf": session.csrf,
      origin: cfg.origin,
      cookie: Object.entries(session.cookies).map(([k, v]) => `${k}=${v}`).join("; "),
    },
    body: JSON.stringify(body),
  });
  const text = await response.text();
  assert.ok(response.ok, `POST ${path} returned ${response.status}: ${text.slice(0, 300)}`);
  return text ? JSON.parse(text) : null;
}

const threadUrl = `${cfg.origin}/board/thread?workspace=${encodeURIComponent(cfg.workspace)}&root=${encodeURIComponent(cfg.root)}`;
const taskUrl = `${cfg.origin}/board/task?workspace=${encodeURIComponent(cfg.workspace)}&root=${encodeURIComponent(cfg.task)}`;
const inboxUrl = `${cfg.origin}/board/inbox?workspace=${encodeURIComponent(cfg.workspace)}`;
const apiBase = cfg.apiBase;

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || undefined,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});

try {
  const owner = await newSessionPage(browser, cfg.owner, "owner");
  const member = await newSessionPage(browser, cfg.member, "member");

  await check("direct thread route renders existing data in two sessions", async () => {
    await owner.page.goto(threadUrl);
    await owner.page.getByText(cfg.rootText, { exact: true }).first().waitFor({ timeout: 15000 });
    await member.page.goto(threadUrl);
    await member.page.getByText(cfg.rootText, { exact: true }).first().waitFor({ timeout: 15000 });
    assert.equal(new URL(owner.page.url()).pathname, "/board/thread");
    assert.equal(new URL(member.page.url()).pathname, "/board/thread");
    assert.equal(new URL(owner.page.url()).searchParams.get("workspace"), cfg.workspace);
    assert.equal(new URL(owner.page.url()).searchParams.get("root"), cfg.root);
    await owner.page.waitForTimeout(1200);
    const statuses = [...owner.diag.stream, ...member.diag.stream];
    record(
      "observed_events_stream_response",
      statuses.length > 0 && statuses.every((s) => s === 200),
      JSON.stringify({ owner: owner.diag.requests, member: member.diag.requests }),
    );
  });

  await check("new reply posted in member session appears live in owner session", async () => {
    const replyText = cfg.replyText;
    await member.page.getByRole("textbox", { name: "Write a reply" }).fill(replyText);
    await member.page.getByRole("button", { name: "Reply", exact: true }).click();
    await owner.page.getByText(replyText, { exact: true }).first().waitFor({ timeout: 7000 });
    assert.equal(owner.diag.loads, 1, "owner page loaded more than once (manual reload or navigation)");
    assert.equal(member.diag.loads, 1, "member page loaded more than once (manual reload or navigation)");
  });

  await check("edit in owner session appears live in member session", async () => {
    const card = owner.page.locator(`#message-${cfg.root}`);
    await card.getByRole("button", { name: "Edit", exact: true }).click();
    const editBox = card.locator("textarea");
    await editBox.fill(cfg.editedRootText);
    await card.getByRole("button", { name: "Save edit" }).click();
    await member.page.getByText(cfg.editedRootText, { exact: true }).first().waitFor({ timeout: 7000 });
    assert.equal(owner.diag.loads, 1, "owner page reloaded during edit");
    assert.equal(member.diag.loads, 1, "member page reloaded while receiving edit");
  });

  await check("reaction in member session appears live in owner session", async () => {
    const card = member.page.locator(`#message-${cfg.root}`);
    await card.getByRole("button", { name: "Add reaction" }).click();
    await card.getByRole("button", { name: "React thumbs_up" }).click();
    await owner.page
      .locator(`#message-${cfg.root}`)
      .getByRole("button", { name: "thumbs_up 1 reactions" })
      .waitFor({ timeout: 7000 });
    assert.equal(owner.diag.loads, 1, "owner page reloaded while receiving reaction");
    assert.equal(member.diag.loads, 1, "member page reloaded during reaction");
  });

  await check("task claim in owner session appears live in member task view", async () => {
    const ownerTask = await newSessionPage(browser, cfg.owner, "owner-task");
    const memberTask = await newSessionPage(browser, cfg.member, "member-task");
    try {
      await ownerTask.page.goto(taskUrl);
      await ownerTask.page.getByRole("button", { name: "Claim task" }).waitFor({ timeout: 15000 });
      await memberTask.page.goto(taskUrl);
      await memberTask.page.locator(".task-panel .state-ready").waitFor({ timeout: 15000 });
      await ownerTask.page.getByRole("button", { name: "Claim task" }).click();
      await ownerTask.page.getByRole("button", { name: "Complete task" }).waitFor({ timeout: 10000 });
      await memberTask.page.locator(".task-panel .state-claimed").waitFor({ timeout: 7000 });
      assert.equal(memberTask.diag.loads, 1, "member task view reloaded manually");
    } finally {
      await ownerTask.context.close();
      await memberTask.context.close();
    }
  });

  await check("inbox changes appear live in follower inbox view", async () => {
    const memberInbox = await newSessionPage(browser, cfg.member, "member-inbox");
    try {
      await memberInbox.page.goto(inboxUrl);
      await memberInbox.page.getByRole("heading", { name: "Inbox", exact: true }).waitFor({ timeout: 15000 });
      await memberInbox.page.waitForTimeout(500);
      const before = await memberInbox.page.locator(".inbox-list li").count();
      await apiPost(cfg.owner, `${apiBase}/messages`, {
        re: cfg.root,
        text: cfg.ownerLiveReplyText,
        id: cfg.ownerLiveReplyKey,
      });
      await memberInbox.page.getByText(cfg.ownerLiveReplyText, { exact: true }).first().waitFor({ timeout: 7000 });
      assert.ok((await memberInbox.page.locator(".inbox-list li").count()) > before, "inbox row count did not grow");
      assert.equal(memberInbox.diag.loads, 1, "member inbox page reloaded manually");
    } finally {
      await memberInbox.context.close();
    }
  });

  await check("browser traverses a brief connection outage and resumes without reload", async () => {
    const reconnect = await newSessionPage(browser, cfg.owner, "owner-reconnect");
    try {
      await reconnect.page.goto(threadUrl);
      await reconnect.page.getByText(cfg.editedRootText, { exact: true }).first().waitFor({ timeout: 15000 });
      await reconnect.page.waitForTimeout(1200);
      const beforeLoads = reconnect.diag.loads;
      const beforeRequests = reconnect.diag.requests.length;
      const cdp = await reconnect.context.newCDPSession(reconnect.page);
      await cdp.send("Network.enable");
      await cdp.send("Network.emulateNetworkConditions", {
        offline: true,
        latency: 0,
        downloadThroughput: 0,
        uploadThroughput: 0,
      });
      await reconnect.page.waitForTimeout(700);
      await apiPost(cfg.member, `${apiBase}/messages`, {
        re: cfg.root,
        text: cfg.reconnectText,
        id: cfg.reconnectKey,
      });
      await cdp.send("Network.emulateNetworkConditions", {
        offline: false,
        latency: 0,
        downloadThroughput: -1,
        uploadThroughput: -1,
      });
      await reconnect.page.getByText(cfg.reconnectText, { exact: true }).first().waitFor({ timeout: 15000 });
      assert.equal(reconnect.diag.loads, beforeLoads, "reconnect page reloaded manually");
      const afterRequests = reconnect.diag.requests.length;
      assert.ok(afterRequests > beforeRequests, "no second /events/stream request was observed");
    } finally {
      await reconnect.context.close();
    }
  });

  await check("no uncaught browser errors in the two primary sessions", async () => {
    const relevant = pageErrors.filter((x) => x.startsWith("owner:") || x.startsWith("member:"));
    assert.deepEqual(relevant, [], relevant.join("\n"));
  });
} finally {
  await browser.close();
}

const report = {
  schema: 1,
  harness: "tests/gauge/browser_sse.mjs",
  productSha: cfg.revision,
  checks: results,
  pageErrors,
  passed: results.every((x) => x.passed) && pageErrors.length === 0,
};
writeFileSync(cfg.report_path, JSON.stringify(report, null, 2) + "\n");
for (const row of results) {
  console.log(`${row.passed ? "PASS" : "FAIL"} ${row.name}${row.passed ? "" : ": " + row.detail}`);
}
process.exit(report.passed ? 0 : 1);
