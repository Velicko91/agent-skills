#!/usr/bin/env node
// Opens one page of a running local app in the installed Google Chrome and saves a full-page PNG.
//
// node shoot.cjs --playwright <dir> --url <url> --out <png>
//   [--wait-text <text>] [--wait-role heading|button|img] [--start <url>]
//   [--width 1440] [--height 1000] [--settle-ms 1500] [--channel chrome]
//
// --playwright  folder of the @playwright/test (or playwright) package to require
// --wait-text   text that must be visible before the capture; with --wait-role, the accessible name
// --start       open this URL first, then move to --url inside the app (history.pushState), so
//               in-memory mock state survives; use it when a full page load resets the mocks
const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : fallback;
};

const playwrightDir = opt("playwright");
const url = opt("url");
const out = opt("out");
if (!playwrightDir || !url || !out) {
  console.error("usage: shoot.cjs --playwright <dir> --url <url> --out <png> [options]");
  process.exit(2);
}

const { chromium } = require(playwrightDir);
const waitText = opt("wait-text");
const waitRole = opt("wait-role");
const start = opt("start");
const width = Number(opt("width", "1440"));
const height = Number(opt("height", "1000"));
const settleMs = Number(opt("settle-ms", "1500"));
const channel = opt("channel", "chrome");

(async () => {
  const browser = await chromium.launch(channel === "bundled" ? {} : { channel });
  const page = await browser.newPage({ viewport: { width, height } });
  if (start) {
    await page.goto(start, { waitUntil: "networkidle" });
    const path = new URL(url).pathname + new URL(url).search;
    await page.evaluate((p) => {
      window.history.pushState({}, "", p);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, path);
  } else {
    await page.goto(url, { waitUntil: "networkidle" });
  }
  if (waitText) {
    const target = waitRole
      ? page.getByRole(waitRole, { name: waitText })
      : page.getByText(waitText, { exact: false }).first();
    await target.waitFor({ timeout: 60000 });
  }
  await page.waitForTimeout(settleMs);
  await page.screenshot({ path: out, fullPage: true });
  console.log(`saved ${out} (${page.url()})`);
  await browser.close();
})().catch(async (error) => {
  console.error(String(error).split("\n").slice(0, 4).join("\n"));
  process.exit(1);
});
