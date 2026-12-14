# Spike Report: Exact at the Pin on Our Stack

> **Superseded where it differs from the code.** This is the research as done on 2026-12-12 and 2026-12-13, kept as written apart from one link moved from its research branch to the merged note. What was decided is in [ADR-0005](../adr/0005-declared-source-seam-with-rust-fallback.md) and [poc-plan.md § Milestone 3](../poc-plan.md#milestone-3-expoexact-linux-host--3-zone-native-taipei-hud); what gets built goes into `exact-app/` (pinned in `exact-app/exact.pin`) and `omarchy/setup.sh`, from [#87](https://github.com/kuangche-james/uncharted-xo/issues/87) on.

> **Scope:** answers [#77](https://github.com/kuangche-james/uncharted-xo/issues/77) (child of map [#73](https://github.com/kuangche-james/uncharted-xo/issues/73)). It builds `expo/exact@e525fdb8735f` on Arch and runs it on our Hyprland + `vkms` + Lavapipe image. The command list came from [exact-linux-setup.md § 9](exact-linux-setup.md), and the seam checks from [#75's resolution](https://github.com/kuangche-james/uncharted-xo/issues/75).
>
> **Where it ran (2026-12-12, 22:52–00:00 UTC):** the agent sandbox (4 vCPU, 15 GB RAM, no KVM).
> - **A. Arch root:** a chroot made from the Arch bootstrap tarball, on the host kernel. It used the research note's package list.
> - **B. QEMU guest:** our image under QEMU TCG (software CPU emulation, no KVM), with systemd as PID 1 and the VM's kernel `7.3.8-arch1-1`. `omarchy/setup.sh` was run at `ad90e75` in container mode, then its units were enabled by hand. Hyprland 0.57.2 ran on `Virtual-1`, with Mesa 26.3.1 (llvmpipe, LLVM 23.1.5), `wayvnc`, and the real `writer.service` on fixture data.
>
> Binaries were built in A and copied into B. **Times in B are emulated, so they are 5–20× slower than the VM. Use them only to compare one painter with the other.** Times in A are on a faster CPU than the VM's `e2-standard-4`, so expect about 1.5–2.5× longer there (*estimate*).
>
> **Throwaway artifacts** are in [exact-spike/](exact-spike/). They are the spike app (`hudspike/`), the guest scripts, and the draft VM command (`vm-check.sh`). None of this is merged into `exact-app/`.

## 1. Verdict

**The stack works at the pin.** These ran and passed:

- The research note's Arch package list.
- `exact setup` and `setup --check --platform linux`.
- `build-linux.mjs` for `canvas-gallery` and `variable-type`.
- `test linux` (5/5) and headless screenshots with tiny-skia and with vello.
- A Wayland window inside Hyprland with both painters. It survived floating, a 20-step resize burst and re-tiling.
- A declared-sources app with no Hermes, in a production build, against the real Writer. All six seam checks passed.

Six facts change plans. They are listed in § 2, most important first.

## 2. Facts That Change the Plan

| # | Fact | How sure | Affects |
|---|---|---|---|
| F1 | **vello in a Wayland window segfaults until `NODEVICE_SELECT=1` is set.** Mesa's `VK_LAYER_MESA_device_select` crashes in `vkEnumeratePhysicalDevices` whenever `WAYLAND_DISPLAY` is set on Hyprland/`vkms`. `vulkaninfo --summary` crashes the same way, so this is not specific to Exact. Headless runs (no `WAYLAND_DISPLAY`) never hit it. Backtrace: `libVkLayer_MESA_device_select.so` ← `vkEnumeratePhysicalDevices` ← `wgpu_hal::vulkan::Instance::enumerate_adapters` ← `exact_painted::gpu::Gpu::new`. With `NODEVICE_SELECT=1`, both `gpu` and `auto` run fine. tiny-skia (`EXACT_PAINTER=cpu`) never touches Vulkan, so it is unaffected. | Sure in the guest (same Mesa, kernel and `vkms` as the VM). The VM check confirms it. | #81 (unit env), #82, the invariant's "tiny-skia if vello glitches" |
| F2 | **Hyprland 0.57's `hyprctl dispatch` takes Lua, not the old dispatchers.** `togglefloating`, `resizewindowpixel` and similar now fail with a Lua syntax error. What works: `hyprctl dispatch 'hl.dsp.window.float({ action = "toggle" })'`, `'hl.dsp.window.resize({ x = 900, y = 700 })'`, `'hl.dsp.window.center()'` and `'hl.dsp.focus({ workspace = 2 })'`. Each acts on the active window. Queries (`hyprctl clients -j`, `monitors`) are unchanged. `hyprctl -i 0` said "no such instance" for a while after boot; setting `HYPRLAND_INSTANCE_SIGNATURE` from `$XDG_RUNTIME_DIR/hypr/` worked every time. | Sure (run) | #82's scripted tiling/floating/resize checks |
| F3 | **A declared-sources-only app needs an empty Rust data crate to build for Linux.** With no `app.ts` and no `rust.data`, the generated Linux shell falls back to the TypeScript bake and fails: `TypeScript bake needs app.ts and app.contract`. The fix is Exact's own pattern (`apps/hello`'s `hello-data`, used by `weather-now`): a 16-line `data/` crate whose `DataSource` answers nothing, named in `app.json` `rust.data`. The runner still answers every declared source. | Sure (run, and read in `scripts/app-shells.mjs:245-253`) | #79, #83 |
| F4 | **Canvas 2D needs code to draw: `app.ts` (Hermes) or a Rust data crate.** A `canvas surface=` is drawn either by `app.ts`'s `draw` ([reference.md](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md) "Canvas 2D surfaces") or by a Rust `DataSource`'s `canvas_surfaces` plus `draw_2d`, as `apps/caltrain/data/src/lib.rs:253` does. Declared sources alone cannot draw Zone 2's bars. A HUD without Hermes therefore takes one of two shapes: declared sources plus a small Rust crate that only draws, or Contract-built bars (no canvas). | High for code paths (read). Not run: the spike drew Canvas 2D only through `app.ts` (canvas-gallery). | #79, #80 |
| F5 | **Disk:** setup leaves about 5.7 GB. One app's first build adds its own `target/` of about 9 GB (spike app) to 12.6 GB (canvas-gallery). An app outside the checkout gets its own `target/`, so the Exact checkout's sample builds and `exact-app` do not share one. setup + `exact-app` ≈ **15 GB**. setup + `exact-app` + one sample ≈ **28 GB**, which does not fit in ~25 GB free. The canvas parity smoke also builds the web target (+5 GB). | Sure (measured in A, `du`) | #78 (what the VM check builds), #81 (grow the disk or not) |
| F6 | **The research sketch's `theme() with k.state.theme_version` does not type-check.** A `with` value is passed to the source as a trailing argument, so the source must declare it: `source theme(version: number)`. The URL can leave it unused. After that, the reload pickup works as #75 predicted. | Sure (compiler) | #79, #80 |

## 3. A. The Arch Root (Build and Headless)

| Step | Result | Time (sandbox) | Disk / RAM |
|---|---|---|---|
| `pacman -Syu --needed` with the research note's list (+ `sudo which time chromium`) | ok, every name resolved, nothing missing | 30 s | 348 MiB down, 1.5 GiB installed |
| Toolchain seen | glibc 2.44, GCC 16.2.1, clang 23.1.7, bun 1.4.5, rustup 1.29.3 | | |
| `bun scripts/exact.mjs setup` | ok on the 3rd run. Run 1: transient reset fetching Binaryen from GitHub releases (a retry worked). Run 2: Playwright's Chromium is from `cdn.playwright.dev`, which the sandbox blocks. Run 3 used `CHROME=/usr/bin/chromium` (Arch `chromium`, already on the VM). | 91 s + 120 s + 7 s ≈ **3.6 min**. `wasm-bindgen` + game rustdoc dominated. | `~/.rustup` 2.1 G, `~/.cargo` 1.2 G, `~/.cache/exact` 0.3 G, checkout + `target/` 2.1 G ≈ **5.7 GB**. Peak RSS 1.0 GB. |
| `setup --check --platform linux` | ok (rustup, Rust 1.100.1, Bun, node_modules, Hermes bundle, Cargo crates) | 1 s | |
| `build-linux.mjs canvas-gallery` (cold) | ok: `target/host-dev/canvas-gallery-linux`, 111 MB, links only libc/libstdc++/libm/libgcc_s (Wayland and Vulkan are loaded at run time) | **10 min 57 s**, 263% CPU | `target/` 1.4 → 14 GB, peak RSS 2.0 GB |
| `build-linux.mjs variable-type` (warm `target/`) | ok | 1 min 28 s | +1 GB |
| `agent.mjs linux --app variable-type --test …` | **5 passed, 0 failed** | | |
| Headless screenshot, `cpu` and `gpu` (`VK_ICD_FILENAMES=lvp`) | Both drew the canvas grid the same way (checked by eye) | 8 s / 4 s | |
| `EXACT_SMOKE=1` painter line | `cpu`: boot 32 ms. `gpu`: `llvmpipe (LLVM 23.1.5, 256 bits) (Vulkan); device 33 ms, shaders 151 ms`, boot 356 ms. **`auto` picks vello on Lavapipe**, as the research inferred. | | The pipeline cache file is 96 bytes: Lavapipe recompiles the shaders (~130–155 ms) on every launch. |
| Hermes host bundle | canvas-gallery's `app.ts` draws every canvas, so the pinned Hermes runs on Arch's glibc 2.44 and libstdc++ (GCC 16) | | 4,273 "hermes" strings in the binary |
| `smoke.mjs canvas --hosts linux` (Chrome parity) | **not finished:** it builds canvas-gallery's web target for the Chrome reference and hit the 15-min timeout. It is not needed for the gate. | >15 min | +5 GB |

## 4. B. Our Image Under QEMU (Hyprland + `vkms` + Lavapipe)

`window-check.sh` launches the binary into `wayland-1` from SSH and waits for its client. It then screenshots the window tiled, floats it at 900×700, does 20 resizes 200 ms apart, re-tiles it, and checks that the process is still alive.

| Painter | Window | Floating, burst, re-tile | Average CPU (emulated) | RSS |
|---|---|---|---|---|
| `cpu` (tiny-skia) | ok (`Wayland window presented 1920x1080`, then tiled to 1896×1056) | ok, alive, layout follows each size | 7% | 95 MB |
| `gpu` (vello/Lavapipe) | **segfault** without `NODEVICE_SELECT=1` (F1); ok with it | ok, alive | 50% | 476 MB |
| `auto` | same as `gpu` (picks vello) | ok, alive (with `NODEVICE_SELECT=1`) | 49% | 476 MB |

In this run vello costs about 7× the CPU and 5× the memory of tiny-skia, with the same pixels. On 4 vCPUs shared with Hyprland's software renderer and the Writer, **tiny-skia is the better default for the HUD** (*inferred* from the guest run; the VM check will give real numbers).

Rendering of names: the headless agent pins DejaVu Sans, so `中正區` draws as tofu in agent screenshots. In the Hyprland window, `noto-fonts-cjk` is used and the characters render correctly.

## 5. The Data Seam: Declared Sources ([#75](https://github.com/kuangche-james/uncharted-xo/issues/75)'s Checks)

The spike app is [exact-spike/hudspike/](exact-spike/hudspike/), made with `exact new … --with linux`. `app.ts` was removed and the empty data crate (F3) added. It has three `source`s (`kpi`, `theme(version)`, POST `setFilter`), POST `reloadTheme`, `task live mount` + `every(2000, tick)`, and colours bound to `palette.*`.

| # | Check | Result | How |
|---|---|---|---|
| 1 | Builds and runs on `host/linux` with no Hermes | **pass**: 72 MB binary, 0 "hermes" strings; `setup --check` says "Hermes bundle: not linked by this app" | A |
| 2 | Production build reaches `/kpi` with no grant line | **pass**: the bake writes `grants: "net.fetch http://127.0.0.1:8787"` from the source's origin. The production binary in the Hyprland window read `/kpi` every 2 s from `writer.service`. A production build ignores `EXACT_SHOT`/`EXACT_SMOKE`/agent ("LLP 1069.007 D2"), so it is checked only in a window. Not tried: the `local-network development` refusal (no grant line to write with declared sources). | B |
| 3 | `send` POST `/filter`: `none` → `null`, a 400 shows as `failed`, `refreshes k` asks again | **pass**: `中正區`/Parking, then `none`/YouBike cleared the district (`district null`). A 400 (`unknown Layer`) showed `filter failed: error`, and the agent noted `setFilter: HTTP 400`. Each POST was followed by `GET /kpi`, including after the 400. | A, `test linux` 4/4 |
| 4 | The timer keeps polling while unfocused and hidden | **pass**: `GET /kpi` per 10 s was 5 focused, 6 tiled beside another window, and 5 with its workspace hidden | B |
| 5 | `POST /theme/reload` → `with` asks `/theme` again | **pass** after F6: `theme_version` 1→2 on the next tick, then `GET /theme`. No stale cache. `/theme` is asked twice at launch (once before `/kpi` lands, once with its version). | A |
| 6 | Omarchy hex strings repaint | **pass**: `omarchy-theme-set catppuccin`, then `POST /theme/reload`, repainted the window from `#1a1b26` to `#1e1e2e` | B |
| 7 | Hermes fallback floors | not needed. Hermes runs anyway in canvas-gallery on glibc 2.44 / GCC 16 (§ 3). | A |

## 6. Answers to the Research Note's Open Questions (§ 9)

1. **Download, disk, time:** § 3. With `exact-app` plus a sample, the VM runs out of room (F5). Either `exact-app` alone, or a disk grow.
2. **Arch packages:** complete. Nothing was missing for `ibex2`/`exact-js`.
3. **`auto` on Lavapipe:** picks vello; `llvmpipe (LLVM 23.1.5, 256 bits)`. Device 25–33 ms, shaders 128–155 ms, warm or cold (the cache does not help).
4. **vello limits:** met, since it booted with no `Vello needs …`. The parity band was not measured (the smoke did not finish).
5. **Hyprland behaviour:** both painters follow tiling, floating and rapid resizes, with no wgpu panic once F1 is worked around. CPU: § 4.
6. **Hermes on Arch:** links and runs (canvas-gallery).
7. **QUEUE.md's 7 Linux script-test failures:** not relevant. No script tests were run.
8. **DRM/KMS + `EXACT_VNC`:** not tried. It is not needed for M3.

## 7. For [#78](https://github.com/kuangche-james/uncharted-xo/issues/78): the VM Command

Draft: [exact-spike/vm-check.sh](exact-spike/vm-check.sh) (not run on the VM). It runs on the VM as `arch` over SSH and prints one PASS/FAIL line per step, then free disk before and after. Steps:

1. `pacman -S --needed base-devel clang lld git`.
2. Shallow-fetch the pin into `~/exact`.
3. `CHROME=/usr/bin/chromium bun scripts/exact.mjs setup`, then `setup --check --platform linux`.
4. `exact new ~/hudspike`, copy `hudspike/` in, `bun exact.mjs linux`, check for no Hermes, then `bun exact.mjs test linux` against the VM's own Writer.
5. Headless `EXACT_SMOKE=1` painter lines for `cpu` and `gpu`.
6. `vulkaninfo` under `WAYLAND_DISPLAY`, to confirm F1, and with `NODEVICE_SELECT=1`.
7. A production build, then `window-check.sh` for `cpu` and `gpu` in Hyprland, which the owner watches in noVNC.
8. Optional `WITH_SAMPLE=1` canvas-gallery build, only after a disk grow.

#78 still decides the Cloud Shell wrapper, how the branch reaches the VM, and whether to grow the disk first.
