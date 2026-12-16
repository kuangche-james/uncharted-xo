// THROWAWAY driver for #117, run 3: two tabs; print each kernel's identity facts (pid, thread,
// altair module id, request query keys). Env: MARIMO_CMD, as for two_tabs.mjs.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("/opt/node22/lib/node_modules/playwright");
const marimo = spawn("bash", ["-c", process.env.MARIMO_CMD], { stdio: "ignore", detached: true });
await new Promise((r) => setTimeout(r, 5000));
const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome" });
const ctx = await browser.newContext();
for (const name of ["A", "B"]) {
  const page = await ctx.newPage();
  await page.goto("http://127.0.0.1:2718/");
  await page.waitForFunction(() => /probe-identity .*facts=\{.*\}/.test(document.body.innerText), null, { timeout: 60000 });
  const line = await page.evaluate(() => document.body.innerText.match(/probe-identity .*facts=\{.*\}/)[0]);
  console.log(name, line);
}
await browser.close();
process.kill(-marimo.pid, "SIGTERM");
