// THROWAWAY driver for #117, run 5: one tab; three Surface State commits ~20 ms apart.
// Which of them does the kernel ack? Env: MARIMO_CMD, WRITER, OUT (as for two_tabs.mjs).
import { spawn } from "node:child_process";
import { appendFileSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("/opt/node22/lib/node_modules/playwright");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (o) => { console.log(JSON.stringify(o)); appendFileSync(process.env.OUT, JSON.stringify(o) + "\n"); };
const marimo = spawn("bash", ["-c", process.env.MARIMO_CMD], { stdio: "ignore", detached: true });
await sleep(5000);
const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome" });
const page = await (await browser.newContext()).newPage();
await page.goto("http://127.0.0.1:2718/");
await page.waitForFunction(() => /probe-ack \{/.test(document.body.innerText), null, { timeout: 60000 });
await sleep(1500);
for (const body of [{ layer: "Parking" }, { layer: "AirBox" }, { district: "北投區" }]) {
  const r = await fetch(process.env.WRITER + "/filter", { method: "POST", body: JSON.stringify(body) });
  log({ event: "commit", body, updated_at: (await r.json()).state.updated_at });
  await sleep(20);
}
await sleep(4000);
for (const line of readFileSync(process.env.PROBE_ACK_LOG, "utf8").trim().split("\n")) {
  const a = JSON.parse(line);
  log({ event: "ack", state_key: a.state_key, layer: a.layer, district: a.district, latency_ms: a.latency_ms });
}
await browser.close();
process.kill(-marimo.pid, "SIGTERM");
