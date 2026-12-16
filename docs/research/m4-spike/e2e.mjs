// SPIKE (#119), throwaway: drive the HUD through Exact's agent drive, then wait on the
// Writer until a Workbench session acks the state_id the tap committed.
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

const WRITER = "http://127.0.0.1:8787";
const DISTRICTS = (process.env.DISTRICTS || "中正區,all,大安區,all").split(",");
const ACK_DEADLINE_MS = Number(process.env.ACK_DEADLINE_MS || 60000);

const agent = spawn("bun", ["exact.mjs", "agent", "linux", "--stdin", "--json"], {
  stdio: ["pipe", "pipe", "inherit"],
});
const lines = createInterface({ input: agent.stdout })[Symbol.asyncIterator]();
async function op(line) {
  const t = performance.now();
  agent.stdin.write(line + "\n");
  const { value } = await lines.next();
  return { reply: JSON.parse(value), ms: Math.round(performance.now() - t) };
}
const acks = async () => (await fetch(`${WRITER}/acks`)).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (o) => console.log(JSON.stringify(o));

log({ step: "launch", ms: (await op("clock data")).ms }); // a drive starts before its first data (#116)
for (const d of DISTRICTS) {
  const before = (await acks()).state_id;
  const t0 = performance.now();
  const tap = await op(`tap district-${d}`);
  const data = await op("clock data");
  let commit = null, ack = null, current = null;
  while (performance.now() - t0 < ACK_DEADLINE_MS) {
    current = await acks();
    if (!commit && current.state_id !== before) commit = Math.round(performance.now() - t0);
    if (commit && current.acks.length) { ack = Math.round(performance.now() - t0); break; }
    await sleep(100);
  }
  const hud = (await op("state k")).reply;
  log({
    district: d, tap_ms: tap.ms, clock_data_ms: data.ms,
    writer_commit_seen_ms: commit, first_ack_seen_ms: ack,
    state_id: current?.state_id, acks: current?.acks,
    hud_district: hud?.state?.district ?? hud?.value?.state?.district ?? null,
  });
}
agent.stdin.end();
await new Promise((r) => agent.on("exit", r));
