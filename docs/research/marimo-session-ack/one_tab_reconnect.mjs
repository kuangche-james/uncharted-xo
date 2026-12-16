// THROWAWAY driver for #117, run 2: one tab; UI click, network blip, marimo restart, click again.
// Env: MARIMO_CMD (shell command that starts marimo run on 127.0.0.1:2718), WRITER (base URL),
// THEME_DIR (Omarchy current/ dir under the fake HOME), PROBE_DIR (colors_a/b.toml), OUT (log).
import { spawn } from "node:child_process";
import { appendFileSync, copyFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("/opt/node22/lib/node_modules/playwright");

const OUT = process.env.OUT;
const t0 = Date.now();
const log = (event, data = {}) => {
  const line = JSON.stringify({ t: new Date().toISOString(), s: ((Date.now() - t0) / 1000).toFixed(1), event, ...data });
  console.log(line);
  appendFileSync(OUT, line + "\n");
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let marimo;
function startMarimo() {
  return new Promise((resolve) => {
    marimo = spawn("bash", ["-c", process.env.MARIMO_CMD], { stdio: ["ignore", "pipe", "pipe"], detached: true });
    let buf = "";
    const onData = (d) => {
      buf += d.toString();
      appendFileSync(OUT + ".marimo.log", d.toString());
      // marimo prints "URL: http://localhost:2718" (ANSI-coloured); we browse 127.0.0.1.
      if (/URL:/.test(buf)) { marimo.stdout.off("data", onData); resolve("http://127.0.0.1:2718/"); }
    };
    marimo.stdout.on("data", onData);
    marimo.stderr.on("data", (d) => appendFileSync(OUT + ".marimo.log", d.toString()));
  });
}
function stopMarimo() {
  return new Promise((resolve) => { marimo.on("exit", resolve); process.kill(-marimo.pid, "SIGTERM"); });
}

async function post(path, body) {
  const r = await fetch(process.env.WRITER + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body ?? {}) });
  const j = await r.json();
  log("writer_post", { path, body, status: r.status, state: j.state });
  return j;
}

async function read(page) {
  return page.evaluate(() => {
    const txt = document.body.innerText;
    const id = txt.match(/probe-identity session_id=(\S+) kernel_id=(\S+)/);
    const ack = txt.match(/probe-ack (\{.*\})/);
    const h1 = document.querySelector("h1")?.innerText ?? null;
    const banner = [...document.querySelectorAll("[role=alert], .text-destructive")].map((e) => e.innerText).join(" | ").slice(0, 200);
    return { session_id: id?.[1] ?? null, kernel_id: id?.[2] ?? null, ack: ack ? JSON.parse(ack[1]) : null, h1, banner };
  });
}

async function snap(label, pages) {
  for (const [name, page] of Object.entries(pages)) {
    const r = await read(page);
    log("tab", { label, tab: name, session_id: r.session_id, kernel_id: r.kernel_id, h1: r.h1, state_key: r.ack?.state_key, dup: r.ack?.duplicate_in_kernel, layer: r.ack?.layer, palette_bg: r.ack?.palette_background, altair_theme: r.ack?.altair_active_theme, banner: r.banner });
  }
}

async function waitAck(page, pred, ms = 30000) {
  const start = Date.now();
  while (Date.now() - start < ms) {
    const r = await read(page);
    if (r.ack && pred(r)) return Date.now() - start;
    await sleep(100);
  }
  return null;
}

function setTheme(which) {
  copyFileSync(`${process.env.PROBE_DIR}/colors_${which}.toml`, `${process.env.THEME_DIR}/theme/colors.toml`);
  writeFileSync(`${process.env.THEME_DIR}/theme.name`, `probe-${which}\n`);
  log("theme_file", { which });
}


async function toggleSwitch(page) {
  await page.getByRole("switch").first().click();
}

const url = await startMarimo();
log("marimo_up", { url });
const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome" });
const ctx = await browser.newContext();
const A = await ctx.newPage();
A.on("console", (m) => { if (/session|reconnect|kernel|disconnect|token|401/i.test(m.text())) log("console", { tab: "A", text: m.text().slice(0, 200) }); });
A.on("response", (r) => { if (r.status() >= 400) log("http_error", { status: r.status(), url: r.url().slice(0, 120) }); });
await A.goto(url);
log("first_render_ms", { A: await waitAck(A, () => true, 60000) });
await snap("initial", { A });

// a. UI interaction re-runs the ack cell with the same Surface State (in-kernel duplicate).
await toggleSwitch(A);
log("switch_on_ack_ms", { A: await waitAck(A, (r) => r.h1.includes("all of Taipei") && r.ack.duplicate_in_kernel) });
await snap("after switch on", { A });
await post("/filter", { district: "大安區" });
await sleep(2500);
await snap("after filter with switch on", { A });

// b. Network blip: offline 5 s, then online. Same kernel or a new one?
await ctx.setOffline(true);
log("offline");
await sleep(5000);
await ctx.setOffline(false);
log("online");
await sleep(6000);
await snap("after network blip", { A });
await post("/filter", { layer: "Parking" });
await sleep(2500);
await snap("after filter post-blip", { A });

// c. Commit while marimo is down, then restart marimo: does the reconnected tab catch up?
await stopMarimo();
log("marimo_stopped");
await post("/filter", { layer: "AirBox" });
await sleep(1000);
await startMarimo();
log("marimo_restarted");
await sleep(10000);
await snap("after marimo restart", { A });
await toggleSwitch(A);
await sleep(4000);
await snap("after switch click post-restart", { A });
await A.reload();
log("reload_ms", { A: await waitAck(A, () => true, 60000) });
await snap("after reload", { A });
await toggleSwitch(A);
await sleep(4000);
await snap("after switch click post-reload", { A });
await browser.close();
await stopMarimo();
log("done");
