/** Exact-key reconciliation and non-idempotent mutation gates against synthetic producer. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { makeFixture } from "./fixture-server.mjs";
const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const fixture = await makeFixture(), browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
try {
  const p = await browser.newPage({ viewport: { width: 1280, height: 850 } });
  await p.goto(fixture.origin + "/board/channel?workspace=w1&path=engineering");
  await p.getByRole("button", { name: "New thread" }).click();
  let input = p.getByRole("textbox", { name: "Start a thread" });
  await input.fill("Already committed fixture");
  let writes = 0; const keys = [];
  await p.route("**/fixture/w1/messages", async r => {
    if (r.request().method() !== "POST") return r.continue();
    writes++; keys.push(r.request().postDataJSON().id);
    if (writes === 1) await r.fetch();
    return r.abort("connectionreset");
  });
  // Every answer is lost: the pending row keeps the post, and each Retry reuses the one key.
  await p.getByRole("button", { name: "Post", exact: true }).click();
  const pending = p.locator(".pending-post").filter({ hasText: "Already committed fixture" });
  await pending.getByRole("button", { name: "Retry", exact: true }).waitFor();
  assert.equal(writes, 1, "no hidden automatic retry");
  assert.equal(new Set(keys).size, 1);
  await pending.getByRole("button", { name: "Retry", exact: true }).click();
  for (let i = 0; i < 200 && writes < 2; i++) await p.waitForTimeout(25);
  await pending.getByRole("button", { name: "Retry", exact: true }).waitFor();
  assert.equal(writes, 2); assert.equal(new Set(keys).size, 1, "Retry reuses the exact creation key");
  await pending.getByRole("button", { name: "Discard", exact: true }).click();
  await pending.waitFor({ state: "detached" });
  assert.equal(await p.getByRole("button", { name: /refresh before/i }).count(), 0);
  await p.unroute("**/fixture/w1/messages");
  await p.getByRole("button", { name: "Cancel" }).click();
  // Someone else replies while a reply is being written: it must still go out at once.
  await p.goto(fixture.origin + "/board/thread?workspace=w1&root=r1");
  const reply = p.getByRole("textbox", { name: "Write a reply" });
  await reply.fill("Written while others post");
  const sent = [];
  await p.route("**/fixture/w1/messages", async r => {
    if (r.request().method() !== "POST") return r.continue();
    const b = r.request().postDataJSON(); sent.push(b);
    return b.after !== undefined ? r.fulfill({ status: 409, json: { error: { code: "newer_message", message: "newer" } } }) : r.continue();
  });
  await p.getByRole("button", { name: "Reply", exact: true }).click();
  await p.locator(".message-card:not(.pending-post)").getByText("Written while others post", { exact: true }).waitFor();
  assert.equal(sent.length, 1);
  // A pasted picture shows in the composer, is sent, and shows in the message.
  const paste = (html) => reply.evaluate(async (e, html) => {
    const c = document.createElement("canvas"); c.width = 40; c.height = 30; c.getContext("2d").fillRect(0, 0, 40, 30);
    const b = await new Promise(r => c.toBlob(r, "image/png"));
    const d = new DataTransfer(); d.items.add(new File([b], "image.png", { type: "image/png" }));
    if (html) d.setData("text/html", html);
    e.dispatchEvent(new ClipboardEvent("paste", { clipboardData: d, bubbles: true, cancelable: true }));
  }, html);
  await reply.focus(); await paste("<img src='https://invalid.invalid/a.png'>"); await paste();
  const shown = p.locator(".composer-files img");
  await shown.nth(1).waitFor(); assert.equal(await shown.count(), 2); assert(await shown.first().evaluate(i => i.naturalWidth === 40));
  await p.getByText("image-2.png", { exact: true }).waitFor();
  await paste("<table><tr><td>copied cells</td></tr></table>"); await p.waitForTimeout(100); assert.equal(await shown.count(), 2);
  await p.getByRole("button", { name: "Remove image-2.png" }).click();
  if (process.env.SHOT) await p.screenshot({ path: process.env.SHOT + "/composer.png" });
  await p.getByRole("button", { name: "Reply", exact: true }).click();
  await shown.first().waitFor({ state: "detached" });
  for (let i = 0; i < 200 && sent.length < 2; i++) await p.waitForTimeout(25);
  assert.equal(sent.length, 2); assert.equal(sent[1].attachments.length, 1);
  await p.locator(".attachment").getByText("image.png", { exact: true }).last().waitFor();
  if (process.env.SHOT) await p.screenshot({ path: process.env.SHOT + "/sent.png", fullPage: true });
  await p.unroute("**/fixture/w1/messages");
  await p.goto(fixture.origin + "/board/thread?workspace=w1&root=r1");
  await p.getByRole("heading", { name: "Release notes · Winter build" }).waitFor();
  const article = p.locator("#message-reply-2");
  await article.hover(); await article.getByRole("button", { name: "Edit", exact: true }).click();
  await article.getByRole("textbox", { name: "Edit message" }).fill("Uncertain edit fixture");
  let edits = 0;
  await p.route("**/fixture/w1/messages/reply-2/edit", async r => { edits++; await r.abort("connectionreset") });
  await article.getByRole("button", { name: "Save edit" }).click();
  await article.getByText(/could not confirm the result/i).waitFor();
  assert(await article.getByRole("button", { name: "Save edit" }).isEnabled()); assert.equal(edits, 1);
  await article.getByRole("textbox", { name: "Edit message" }).waitFor();
  assert.equal(await article.getByRole("textbox", { name: "Edit message" }).inputValue(), "Uncertain edit fixture");
  await article.getByRole("button", { name: "Cancel", exact: true }).click();
  await article.getByRole("button", { name: "Delete", exact: true }).waitFor();
  await article.getByRole("button", { name: "Delete", exact: true }).click();
  let deletes = 0;
  await p.route("**/fixture/w1/messages/reply-2/delete", async r => { deletes++; await r.abort("connectionreset") });
  await article.getByRole("button", { name: "Delete message" }).click();
  await article.getByText(/could not confirm the result/i).waitFor();
  await p.waitForTimeout(300);
  assert(await article.getByRole("button", { name: "Delete message" }).isEnabled()); assert.equal(deletes, 1);
  console.log("PASS: lost answers keep one pending key for Retry/Discard; replies ignore newer messages; pasted pictures show and send; unknown edits and deletes reread the message once and never send again.");
} finally {
  await browser.close();
  await fixture.close();
}
