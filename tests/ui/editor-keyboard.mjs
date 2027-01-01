/** P2 regression: tiny logo accessible, editable code wraps without changing wire,
 * Ctrl+K focuses input and Escape restores exact ProseMirror selection. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import { makeFixture } from "./fixture-server.mjs";
const require = createRequire(new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const { AxeBuilder } = require("@axe-core/playwright");
const fixture = await makeFixture();
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
const output = process.env.UI_SCREENSHOTS;
if (output) await mkdir(output, { recursive: true });
try {
  for (const width of [195, 320, 390, 1280]) {
    const context = await browser.newContext({ viewport: { width, height: 850 }, colorScheme: "dark", isMobile: width < 600, hasTouch: width < 600, reducedMotion: "reduce" });
    const p = await context.newPage();
    await p.goto(fixture.origin + "/board/channel?workspace=w1&path=engineering");
    await p.getByRole("button", { name: "New thread" }).click();
    const e = p.getByRole("textbox", { name: "Start a thread" });
    await e.fill("a useful link");
    await e.press("ControlOrMeta+a");
    await e.press("ControlOrMeta+k");
    const link = p.getByRole("textbox", { name: "Link address" });
    await link.waitFor();
    assert(await link.evaluate(n => document.activeElement === n));
    await link.fill("https://example.com/");
    await link.press("Escape");
    await link.waitFor({ state: "hidden" });
    assert(await e.evaluate(n => document.activeElement === n));
    assert.equal(await p.evaluate(() => getSelection().toString()), "a useful link");
    await e.press("ControlOrMeta+k");
    await link.waitFor();
    assert(await link.evaluate(n => document.activeElement === n));
    await link.fill("https://example.com/");
    await p.getByRole("button", { name: "Add link" }).click();
    await e.locator("a").waitFor();
    assert.equal(await e.locator("a").textContent(), "a useful link");
    assert.equal(await e.locator("a").getAttribute("href"), "https://example.com/");
    assert(await e.evaluate(n => document.activeElement === n));
    // Escape from ProseMirror itself also closes the form and keeps selection.
    await e.press("ControlOrMeta+a");
    await e.press("ControlOrMeta+k");
    await link.waitFor();
    await e.focus();
    await e.press("Escape");
    await link.waitFor({ state: "hidden" });
    assert.equal(await p.evaluate(() => getSelection().toString()), "a useful link");
    const sent = [];
    await p.route("**/fixture/w1/messages", r => {
      if (r.request().method() === "POST") sent.push(r.request().postDataJSON());
      return r.continue();
    });
    await p.getByRole("button", { name: "Post", exact: true }).click();
    await e.waitFor({ state: "hidden" });
    assert.equal(sent.length, 1);
    assert(sent[0].text.includes("[a useful link](https://example.com/)"));
    // Enter sends now, so the code block starts in a fresh composer.
    await p.getByRole("button", { name: "New thread" }).click();
    const codeEditor = p.getByRole("textbox", { name: "Start a thread" });
    await codeEditor.press("ControlOrMeta+Alt+c");
    const code = 'const result = "long code line testing overflow without corrupting layout";';
    await codeEditor.pressSequentially(code);
    await p.locator("span[class^=syntax-]").first().waitFor({ state: "attached" });
    const pre = p.locator("pre");
    assert.equal(await pre.textContent(), code);
    assert(await pre.evaluate(n => n.scrollWidth <= n.clientWidth));
    const axe = await new AxeBuilder({ page: p }).analyze();
    assert.deepEqual(axe.violations.map(v => v.id), [], `${width}px editor axe`);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), width);
    assert.equal(await p.locator(".editor-toolbar").count(), 0);
    if (width <= 390) assert(await p.getByRole("button", { name: "Post", exact: true }).evaluate(n => n.getBoundingClientRect().height >= 44));
    if (output) await p.screenshot({ path: output + "/keyboard-code-" + width + ".png" });
    await p.getByRole("button", { name: "Post", exact: true }).click();
    await codeEditor.waitFor({ state: "hidden" });
    assert.equal(sent.length, 2);
    assert(sent[1].text.includes(code));
    console.log("PASS", width, "link focus/selection/Escape, code wrapping and exact Markdown, axe");
    await context.close();
  }
} finally {
  await browser.close();
  await fixture.close();
}
