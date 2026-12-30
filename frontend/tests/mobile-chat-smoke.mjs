// Run against a local frontend with Playwright installed. No sign-in or messages are sent.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
const base = process.env.BASE_URL || "http://localhost:3000";
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ viewport: { width: 320, height: 568 }, hasTouch: true });
  page.setDefaultTimeout(10000);
  async function visit(path) {
    await page.goto(base + path, { waitUntil: "domcontentloaded" });
    // The mobile sidebar is hidden, but the guest link mounts only after hydration.
    await page.locator('#workspace-navigation a[href="/login"]').waitFor({ state: "attached" });
  }
  await visit("/settings");
  const launcher = page.getByRole("button", { name: "Open AI assistant" });
  await launcher.click();
  const dialog = page.getByRole("dialog", { name: "Research Assistant" });
  await dialog.waitFor();
  const input = dialog.getByRole("textbox");
  await input.fill("A draft");
  async function checkVisible(top, height) {
    const { width } = page.viewportSize();
    for (const control of [dialog, input, dialog.getByLabel("Send message"), dialog.getByLabel("Close chat")]) {
      const box = await control.boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= width && box.y >= top && box.y + box.height <= top + height, JSON.stringify(box));
      assert.ok(box.width >= 44 && box.height >= 44);
    }
    assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight));
  }
  await checkVisible(0, 568);
  // Simulate browsers which pan the visual viewport without resizing the layout viewport.
  await page.evaluate(() => {
    Object.defineProperties(window.visualViewport, {
      height: { value: 224, configurable: true },
      offsetTop: { value: 70, configurable: true },
    });
    window.visualViewport.dispatchEvent(new Event("resize"));
    window.visualViewport.dispatchEvent(new Event("scroll"));
  });
  await checkVisible(70, 224);
  await page.evaluate(() => {
    delete window.visualViewport.height;
    delete window.visualViewport.offsetTop;
    window.visualViewport.dispatchEvent(new Event("resize"));
  });
  await page.keyboard.press("Escape");
  await launcher.waitFor();
  assert.ok(await launcher.evaluate(el => document.activeElement === el));
  for (const [width, height] of [[568, 320], [844, 390], [1366, 768]]) {
    await page.setViewportSize({ width, height });
    await launcher.click();
    await dialog.waitFor();
    assert.equal(await input.inputValue(), "A draft");
    await checkVisible(0, height);
    await dialog.getByLabel("Close chat").click();
    await launcher.waitFor();
  }
  console.log("Floating assistant, keyboard, focus and desktop checks passed");
  await page.setViewportSize({ width: 320, height: 568 });
  await visit("/assistant");
  const voice = page.getByRole("button", { name: "Voice conversation" });
  await voice.click();
  await page.getByRole("button", { name: "Speak", exact: true }).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.getByRole("button", { name: "Hide voice controls" }).click();
  await page.getByLabel("Toggle full screen").click();
  const question = page.getByLabel("Research question");
  await question.fill("Draft only");
  await page.keyboard.press("Escape");
  assert.equal(await page.getByLabel("Toggle full screen").getAttribute("aria-pressed"), "false");
  assert.equal(await question.inputValue(), "Draft only");
  await page.getByLabel("Open navigation menu").click();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
  await page.keyboard.press("Escape");
  await page.getByLabel("Open navigation menu").waitFor();
  console.log("Full assistant, voice controls and mobile navigation checks passed");
} finally {
  await browser.close();
}
