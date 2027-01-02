# PoC Report: Taipei Urban Pulse at the Close of Milestone 4

What the PoC proved on the real VM, what it costs to keep, and what M5 starts from. Measured at the M4 bring-up on 2026-12-23 ([#139](https://github.com/kuangche-james/uncharted-xo/issues/139)) at commit `ae7d7e1`. Every number comes from [`docs/evidence/m4/`](evidence/m4/) unless a link says otherwise; [`manifest.json`](evidence/m4/manifest.json) holds each file's SHA256.

## 1. Executive Summary & Go/No-Go Verdict

**Go: build M5–M11 on this stack.** Merging this report is the owner's Go; the milestone's own sign-off review follows ([`sdlc.md`](agents/sdlc.md) § Milestone close).

- **It works end to end.** Tapping a District or Layer in the native HUD changes the Workbench beside it, and a theme switch restyles both live. All 30 filter and theme commits that needed an answer in the two recorded sessions got one within 1.2 s.
- **It passed everything.** Every M4 gate line, every M3 and M2 regression line, and the three owner checks passed ([gate report](https://github.com/kuangche-james/uncharted-xo/issues/139#issuecomment-7992775456)), and the evidence capture finished on its second try (§ 4). **Nothing was deferred.**
- **It is cheap.** NTD 23.16 for the month to date against the NTD 100 budget, and at most about $1.23 a month to keep while stopped.

Three things to know before relying on it:

1. **Two of the three Feeds are frozen upstream.** Parking has not changed since 2026-10-19 and AirBox since 2026-09-01, yet the Console calls both Layers `live` ([#183](https://github.com/kuangche-james/uncharted-xo/issues/183)). Only YouBike's numbers in this report describe December.
2. **A clean restore is unproven.** M4's setup was timed as a rerun on the existing disk, never as a first boot from `arch-base-xo` (§ 2). `teardown.sh` stays off limits until one succeeds. How to prove one without touching the working VM: [infra/gcp/README.md § Proving a clean restore](../infra/gcp/README.md#proving-a-clean-restore) ([#187](https://github.com/kuangche-james/uncharted-xo/issues/187)); the run itself is [#317](https://github.com/kuangche-james/uncharted-xo/issues/317).
3. **Arch keeps moving.** The bring-up itself broke on a systemd update that arrived that day ([#179](https://github.com/kuangche-james/uncharted-xo/issues/179), fixed in PR 181).

## 2. Reference Baseline & Stack

The VM is a Spot `e2-standard-4` (4 vCPU, 16 GB) in `us-central1-a` with a 30 GB `pd-standard` disk and no GPU. Later milestones compare against these versions ([`baseline.json`](evidence/m4/baseline.json); all packages in [`packages-pacman.txt`](evidence/m4/packages-pacman.txt)):

| Part | Version | Part | Version |
| --- | --- | --- | --- |
| Linux | 7.3.9-arch1-1 | Python | 3.13.18 |
| Hyprland | 0.57.2-5 | Polars | 2.2.0 |
| Mesa, Lavapipe (`vulkan-swrast`) | 26.3.3-1 | marimo | 0.26.0 |
| Chromium | 159.0.8154.112-1 | Altair | 6.3.0 |
| wayvnc | 0.10.2-1 | uv | 0.14.0-1 |
| seatd | 0.9.3-1 | Bun | 1.4.5-1 |
| systemd | 262.3-1 | Rust (`rustc`, `cargo`) | 1.100.1 |

| Pin | Value |
| --- | --- |
| `expo/exact` (`exact-app/exact.pin`) | `e525fdb` |
| Omarchy theme engine (`omarchy/vendor/SOURCE`) | `a5874a3` |
| arch-boxes image (`infra/gcp/arch-boxes.pin`) | `20261201.633489` |
| `analytics/uv.lock` | SHA256 `a3bdb81f…` |

**Rebuild record** ([`rebuild.json`](evidence/m4/rebuild.json)): `setup.sh` took **224 s** as a `rerun` and ended `READY` with 16.0 GiB free. The Exact build was 217 s of it. This is an incremental rerun that reused earlier downloads and build output, so it says nothing about how long a first boot takes.

It was the third run of the day. A Spot preemption cut off the first, and the second hit [#179](https://github.com/kuangche-james/uncharted-xo/issues/179). The bring-up took **132.4 minutes** of wall-clock time from `up.sh` to `stop.sh`, including finding and fixing that bug ([steps 1 and 2](https://github.com/kuangche-james/uncharted-xo/issues/139#issuecomment-7991305020)).

## 3. Visual Proof & End-to-End Verification

All five screenshots were taken on the VM, three of the whole desktop with `grim` and two of the HUD alone by Exact's driver. The Parking, PM2.5 and °C values on them are months old ([#183](https://github.com/kuangche-james/uncharted-xo/issues/183)).

**The Console at rest:** HUD on the left, Workbench on the right, `tokyo-night`.

![Console on tokyo-night, YouBike, All Taipei](evidence/m4/screenshots/console-baseline-tokyo-night.png)

**Filtered to 中正區:** the HUD's title and trend, and the Workbench's title, map and bar chart follow. The HUD's four big numbers stay citywide by design, which their labels don't say yet ([#185](https://github.com/kuangche-james/uncharted-xo/issues/185)).

![Console filtered to 中正區](evidence/m4/screenshots/console-filtered-district.png)

**Switched to `catppuccin-latte`,** with neither app restarted. Marimo's page around the charts is light in both themes (§ 6).

![Console on catppuccin-latte](evidence/m4/screenshots/console-theme-switched.png)

**The HUD as the end-to-end test drove it:** 中正區, then the Parking Layer, whose flat trend is the frozen Feed.

| `district-中正區` | `layer-Parking` |
| --- | --- |
| ![HUD on YouBike, 中正區](evidence/m4/screenshots/e2e-district.png) | ![HUD on Parking, All Taipei](evidence/m4/screenshots/e2e-layer-Parking.png) |

**End-to-end test** (`python -m analytics.e2e`, [`e2e-summary.json`](evidence/m4/e2e-summary.json)): six taps, on two Districts, All Taipei and two Layers. After each one, the HUD and `surface_state.json` showed the new selection and the Workbench acknowledged it. The acknowledgement was seen 0.9 to 1.1 s after the tap.

**Commit Verdicts** ([ADR-0006](adr/0006-acknowledgements-through-the-writer-into-one-surface-log.md), [`verdicts.json`](evidence/m4/verdicts.json)): *confirmed* means the Workbench computed its view for that Surface Commit within 5 s.

| Session | Filter | Theme | Late or missing |
| --- | --- | --- | --- |
| `scripted` (the gate) | 9 confirmed, 1 superseded | 2 confirmed | 0 |
| `owner-operated` (19 clicks in noVNC) | 19 confirmed | none made | 0 |
| `independent` | 0 sessions: only the owner can reach this VM. Deferred to M5+ | | |

A verdict proves the computation, not the paint; the screenshots cover the paint. Commits outside the two sessions are recorded as `unassigned` and judge nothing. One filter commit among them is *missing*: a click about a second before the log was copied. The Writer's own six start commits are record-only: 4 *late*, 1 *missing* and 1 *confirmed*, because no Workbench page is open yet when the Writer starts.

## 4. Performance Benchmarks

### Console cold start

One reboot, so the page cache started empty ([`inputs/cold-start.json`](evidence/m4/inputs/cold-start.json)). It was the second try: the probe refused the first reboot because the clock was set 53.5 s after that boot ([#182](https://github.com/kuangche-james/uncharted-xo/issues/182)). **Boot-to-Console: 50.6 s**, from the kernel's start to the Workbench's first Acknowledgement. **Services-to-Console: 23.5 s**, from the Writer's start; the M4 spike measured 23.6 s ([#120](https://github.com/kuangche-james/uncharted-xo/issues/120)).

| Milestone | Seconds since the kernel's start |
| --- | --- |
| Writer started | 27.1 |
| Hyprland's socket | 36.2 |
| HUD started | 36.9 |
| Workbench serving | 40.5 |
| Workbench window started, Console up | 40.7 |
| Writer's first live Pulse Snapshot | 43.9 |
| First Acknowledgement | 50.6 |

More than half of it passes before any of our services start.

### Polars readouts, M1 to M4

Best of five, limit 100 ms. "Synthetic 24h" is 1,440 Pulse Snapshots at live station counts; "real window" is whatever the Writer had captured.

| Milestone | HUD, synthetic 24h | Workbench, synthetic 24h | HUD, real window | Workbench, real window |
| --- | --- | --- | --- | --- |
| M1, off the VM, fixture scale | ~21 ms | ~16–18 ms | | |
| M1, off the VM, ~20× fixtures | 100–125 ms, both readouts; led to [#16](https://github.com/kuangche-james/uncharted-xo/issues/16) | | | |
| M2, VM | 48.0 ms | 46.4 ms | 20.6 ms (119 Pulse Snapshots) | 18.5 ms |
| M3, VM | 69.3 ms | 74.6 ms | 32.1 ms (32 Pulse Snapshots) | 32.6 ms |
| **M4, VM** | **60.5 ms** | **58.6 ms** | **28.3 ms** (95 Pulse Snapshots) | **26.0 ms** |

M1 to M3 are from [`poc-plan.md`](poc-plan.md)'s gate records. M3 and M4 are slower than M2; why was not measured. The VM also runs more now than it did at M2.

### Commit to Acknowledgement

From the Writer publishing a commit to the Workbench's first Acknowledgement, both on the Writer's clock ([`timings.json`](evidence/m4/timings.json)).

| Session, cause | Count | Min | Median | p95 | Max |
| --- | --- | --- | --- | --- | --- |
| `scripted`, filter | 9 | 493 ms | 824 ms | 1,108 ms | 1,108 ms |
| `scripted`, theme | 2 | 509 ms | 587 ms | 665 ms | 665 ms |
| `owner-operated`, filter | 19 | 208 ms | 482 ms | 973 ms | 973 ms |

With counts this small, p95 is the slowest one.

### Steady state

The Console idle for 10 s after the walkthrough ([`inputs/steady-state.json`](evidence/m4/inputs/steady-state.json)), except for one click: the one with the *missing* verdict in § 3 landed at the very end of the probe, so CPU or memory may read slightly high. PSS counts a page that processes share once, so it is the column to add up. CPU is in percent of one of the four vCPUs; its total was added before rounding.

| Unit | RSS | PSS | CPU |
| --- | --- | --- | --- |
| `workbench-window` (Chromium) | 1,444,608 kB | 851,999 kB | 19.3% |
| `hyprland-headless` | 346,976 kB | 253,930 kB | 22.4% |
| `writer` | 245,828 kB | 212,421 kB | 4.2% |
| `workbench` (marimo) | 238,220 kB | 205,157 kB | 3.0% |
| `exact-app` (HUD) | 89,972 kB | 77,511 kB | 0.2% |
| `wayvnc` | 83,412 kB | 56,923 kB | 0.8% |
| **Total** | | **1,657,941 kB** | **50.0%** |

The whole VM used 1,753,988 kB of 16,367,520 kB, with 14,613,532 kB available. The browser half of the Console takes 11 times the native half's memory, before counting marimo.

## 5. Painter Evaluation

**`tiny-skia` stays the default.** Both painters ran the same production build as the same transient unit, so only the painter differs ([`inputs/painter-bench.json`](evidence/m4/inputs/painter-bench.json)). "Cold" cleared the shader caches and dropped the page cache first; "warm" is the next start. CPU is the average from the start to 5 s after the window appeared.

| M4 | Time to window | CPU | RSS | PSS |
| --- | --- | --- | --- | --- |
| `tiny-skia` cold | 3,040 ms | 2.4% | 70,408 kB | 59,930 kB |
| `tiny-skia` warm | **330 ms** | 2.7% | 70,564 kB | 60,053 kB |
| `vello` cold | 10,170 ms | 41.4% | 451,592 kB | 405,061 kB |
| `vello` warm | 690 ms | 17.3% | 355,652 kB | 318,569 kB |

`vello` on Lavapipe is 3.3 times slower to start cold and 2.1 times warm, and costs 6 to 17 times the CPU and 5 to 6 times the memory (RSS).

| Earlier runs | `tiny-skia` | `vello` |
| --- | --- | --- |
| M3 spike ([#78](https://github.com/kuangche-james/uncharted-xo/issues/78#issuecomment-7673125341), the spike's own app) | 425 ms, 1.5%, 78,184 kB | 10,237 ms, 36.9%, 453,868 kB |
| M3 gate ([#94](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)) | 1,101 ms, 2.5%, 87,496 kB | 721 ms, 24.9%, 385,808 kB |

**M3's 721 ms, explained.** The M3 gate had `vello` opening faster than `tiny-skia`, which looked wrong. It was most likely a warm start: 721 ms matches M4's warm 690 ms, not its cold 10,170 ms, and the spike's 10,237 ms matches cold. A `vello` run of the dev build earlier in the same M3 report took 9,475 ms to boot and had probably warmed the caches; which cache mattered was not measured. The comparison was also coarse: that check looked for the window only every 0.5 s, which is more than the 380 ms between the two. M4's bench looks every 50 ms.

**M4's gate has its own odd number.** It recorded 36 ms and 0.5% CPU for `tiny-skia`, most likely from the Console's HUD that was already running rather than a fresh start ([#186](https://github.com/kuangche-james/uncharted-xo/issues/186)). The table above doesn't use it, and no pass line depends on it.

**`NODEVICE_SELECT=1` is required for `vello`.** Without it, Mesa's device-select layer crashes the process when `WAYLAND_DISPLAY` is set, as it is for the HUD (found in [#78](https://github.com/kuangche-james/uncharted-xo/issues/78)).

## 6. Known Limits & Architectural Trade-Offs

**Data**

- **`live` means the Feed answered, not that it is current.** Read from the Feeds on 2026-12-23: Parking's own timestamp was 65 days old and AirBox's 113 ([#183](https://github.com/kuangche-james/uncharted-xo/issues/183)).

**Proof**

- **`independent: 0`.** Nobody but the owner has used the Console.
- **An Acknowledgement attests that the Workbench computed its view,** not that the browser painted it. A local process could forge one (accepted in ADR-0006, since the Writer listens on loopback only).
- **The Workbench names its session through `mo.app_meta().request`,** marimo's own view of the page's request. Where that has no usable id, it falls back to one made up per kernel, so verdicts still work but can't be tied to a page. A marimo upgrade should recheck it.

**Look**

- **Marimo's outer page stays light** in every theme; only the charts follow the Theme Palette ([#122](https://github.com/kuangche-james/uncharted-xo/issues/122)).
- **The driver's screenshots don't show the desktop's font.** Exact's headless host draws Latin text in DejaVu Sans, where Hyprland's HUD uses Noto Sans. District names need `noto-fonts-cjk`: the VM has it, but in CI's screenshots they are boxes.
- **The mouse pointer is invisible over the HUD in noVNC** ([#184](https://github.com/kuangche-james/uncharted-xo/issues/184)). Clicks work.

**Platform**

- **Exact is held at `e525fdb`,** a pre-1.0 commit. A bump needs a blocker fixed upstream and its own issue.
- **Arch is a rolling release,** and each `setup.sh` run upgrades it, so § 2 records a day and is not a lock. The Python, Exact, Omarchy and image pins are locks.
- **Spot VMs get preempted.** One was, 10 minutes into this bring-up; `up.sh` and a rerun recovered it.

**Decisions behind it**

| ADR | Trade-off taken |
| --- | --- |
| [0001](adr/0001-omarchy-lite-headless-on-gce.md) | Software rendering on a cheap VM, instead of a cloud GPU |
| [0002](adr/0002-split-pulse-snapshot-and-surface-state.md) | Two atomically replaced files as the link between Surfaces, instead of a message bus |
| [0003](adr/0003-spatial-anomaly-without-synthetic-backfill.md) | Trends wait for three Live Pulse Snapshots, instead of showing invented history |
| [0004](adr/0004-hermes-http-seam-with-rust-fallback.md) | Superseded by 0005 |
| [0005](adr/0005-declared-source-seam-with-rust-fallback.md) | The HUD reads the Writer through Contract declared sources, with no JavaScript engine |
| [0006](adr/0006-acknowledgements-through-the-writer-into-one-surface-log.md) | Acknowledgements go through the Writer into one log that is never trimmed |

## 7. GCP Cost, Shutdown Proof & Retained Storage

**Shutdown** ([steps 8 to 10](https://github.com/kuangche-james/uncharted-xo/issues/139#issuecomment-7992921622)): `stop.sh` showed `omarchy-exact-poc` `TERMINATED`, with no external IP, and no reserved static addresses in the project. There is no stray builder VM or disk.

**Retained storage,** all that still bills while the VM is stopped:

| Kept | Size | Estimated cost a month |
| --- | --- | --- |
| Boot disk, `pd-standard` | 30 GB | $0.00 to $1.20; the free tier may cover it |
| `arch-base-xo` image, `us-central1` | 557,005,888 bytes (0.52 GiB) | about $0.03 |
| **Total** | | **about $0.03 to $1.23** |

Rates are from [`gcp-guardrails.md` § 3](research/gcp-guardrails.md#3-what-a-stopped-spot-vm-still-bills).

**Billing:** NTD 23.16 gross, month to date, read on 2026-12-23 at 12:40 UTC. That is 23% of the NTD 100 budget, with no credits used and no alert. Every VM session of the PoC was in December, so it is also the total so far. Billing can lag by up to a day, so part of the bring-up may be missing. The next-day check and the first invoice, which settles the free-tier question, are [#68](https://github.com/kuangche-james/uncharted-xo/issues/68) in M5.

**Retention reviews:** the owner looks at the storage and the bill on **2026-12-29** and **2027-01-29**. `teardown.sh` runs only with the owner's explicit approval, after a clean restore is proven ([infra/gcp/README.md](../infra/gcp/README.md#after-m4-retention-access-and-teardown)).

## 8. M5 Handoff & Follow-Ups

**Ready for M5:**

- A stopped VM that `up.sh` starts again, at `ae7d7e1`, with a Console that comes up by itself.
- [`docs/evidence/m4/`](evidence/m4/): the raw Surface Log, sessions, verdicts, timings and expected outputs. [`inputs/`](evidence/m4/inputs/) holds the window and probe files; with them and the rest of the folder, `python -m analytics.evidence` rebuilds the sessions, verdicts, timings and manifest.
- [`docs/reviews/m4/`](reviews/m4/): every review finding on M4's PRs from #141 on, as JSONL, for M5's evaluation work.

**Open:**

| Issue | What | State |
| --- | --- | --- |
| [#183](https://github.com/kuangche-james/uncharted-xo/issues/183) | Parking and AirBox are frozen upstream but shown as `live` | needs triage |
| [#180](https://github.com/kuangche-james/uncharted-xo/issues/180) | `setup.sh` doesn't notice a `seatd` that dies after it starts | needs triage |
| [#182](https://github.com/kuangche-james/uncharted-xo/issues/182) | `m4-bench cold-start` refuses a boot whose clock was set later | needs triage |
| [#184](https://github.com/kuangche-james/uncharted-xo/issues/184) | The mouse pointer is invisible over the HUD in noVNC | needs triage |
| [#185](https://github.com/kuangche-james/uncharted-xo/issues/185) | The HUD's citywide numbers don't say they are citywide | needs triage |
| [#186](https://github.com/kuangche-james/uncharted-xo/issues/186) | `hud-window-check` seems to time the running HUD | needs triage |
| [#187](https://github.com/kuangche-james/uncharted-xo/issues/187) | No documented way to prove a clean restore before `teardown.sh` | documented in M8; the run is [#317](https://github.com/kuangche-james/uncharted-xo/issues/317) |
| [#154](https://github.com/kuangche-james/uncharted-xo/issues/154) | `hud-window-check` leaves the Console's HUD stopped | M5, ready to build |
| [#150](https://github.com/kuangche-james/uncharted-xo/issues/150) | Codex, Claude and Antigravity as PR checks | M5, needs triage |
| [#175](https://github.com/kuangche-james/uncharted-xo/issues/175) | Microsoft AGT as a PR check | M5, needs triage |
| [#68](https://github.com/kuangche-james/uncharted-xo/issues/68) | Next-day billing check and first invoice | M5 |

The first data problem to settle is #183: until it is, two of the three Layers show old data as current.
