// THROWAWAY driver for #117: two headless Chromium tabs on `marimo run`, Writer POSTs between.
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
    log("tab", { label, tab: name, session_id: r.session_id, kernel_id: r.kernel_id, h1: r.h1, state_key: r.ack?.state_key, layer: r.ack?.layer, palette_bg: r.ack?.palette_background, altair_theme: r.ack?.altair_active_theme, banner: r.banner });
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

const url = await startMarimo();
log("marimo_up", { url });
const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome" });
const ctx = await browser.newContext();
const A = await ctx.newPage();
const B = await ctx.newPage();
const pages = { A, B };
for (const [n, p] of Object.entries(pages)) {
  p.on("console", (m) => { if (/session|reconnect|kernel|disconnect/i.test(m.text())) log("console", { tab: n, text: m.text().slice(0, 200) }); });
  await p.goto(url);
}
log("first_render_ms", { A: await waitAck(A, () => true, 60000), B: await waitAck(B, () => true, 60000) });
await snap("initial", pages);

// 1. Two Surface State changes through the Writer.
for (const body of [{ layer: "Parking" }, { district: "大安區" }]) {
  const j = await post("/filter", body);
  const key = j.state.updated_at;
  const [a, b] = await Promise.all([A, B].map((p) => waitAck(p, (r) => r.ack.state_key.startsWith(key))));
  log("dom_ack_after_filter_ms", { body, A: a, B: b });
  await snap(`after filter ${JSON.stringify(body)}`, pages);
}

// 2. Theme reload with a different colors.toml (theme A was in place at start).
setTheme("b");
{
  const j = await post("/theme/reload", {});
  const key = j.state.updated_at;
  const [a, b] = await Promise.all([A, B].map((p) => waitAck(p, (r) => r.ack.state_key.startsWith(key))));
  log("dom_ack_after_theme_reload_ms", { A: a, B: b });
  await snap("after theme reload", pages);
  for (const [n, p] of Object.entries(pages)) await p.screenshot({ path: `${process.env.SHOTS}/after-theme-${n}.png`, fullPage: false });
}

// 3. Reload tab B: new session? old kernel still acking during the TTL?
await B.reload();
log("tab_B_reload_render_ms", { B: await waitAck(B, () => true, 60000) });
await snap("after reload of B", pages);
{
  const j = await post("/filter", { layer: "AirBox" });
  const key = j.state.updated_at;
  const [a, b] = await Promise.all([A, B].map((p) => waitAck(p, (r) => r.ack.state_key.startsWith(key))));
  log("dom_ack_after_filter_ms", { body: { layer: "AirBox" }, A: a, B: b });
  await snap("after filter post-reload", pages);
}

// 4. Close tab B: does its kernel keep acking until the 120 s TTL closes it?
await B.close();
log("tab_B_closed");
await sleep(5000);
await post("/filter", { district: "信義區" });
await sleep(4000);
await sleep(125000);
await post("/filter", { district: "中山區" });
await sleep(4000);
log("after_ttl_window");

// 5. Restart marimo with tab A open.
await stopMarimo();
log("marimo_stopped");
await sleep(3000);
await snap("marimo down", { A });
await startMarimo();
log("marimo_restarted");
const back = await waitAck(A, (r) => true, 60000);
await sleep(8000);
await snap("after marimo restart (no page reload)", { A });
{
  const j = await post("/filter", { layer: "YouBike" });
  const key = j.state.updated_at;
  log("dom_ack_after_restart_filter_ms", { A: await waitAck(A, (r) => r.ack.state_key.startsWith(key), 20000) });
  await snap("after filter post-restart", { A });
}
await A.reload();
log("tab_A_reload_after_restart_ms", { A: await waitAck(A, () => true, 60000) });
await snap("after A reload post-restart", { A });

await browser.close();
await stopMarimo();
log("done");
