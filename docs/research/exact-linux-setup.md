# Research Note: `expo/exact` Pin and Linux Setup on Arch

> **Superseded where it differs from the code.** This is the research as done on 2026-12-12, kept as written apart from its two `hyprctl dispatch` lines, updated for Hyprland 0.57. What was decided is in [ADR-0005](../adr/0005-declared-source-seam-with-rust-fallback.md) and [poc-plan.md § Milestone 3](../poc-plan.md#milestone-3-expoexact-linux-host--3-zone-native-taipei-hud); what gets built goes into `exact-app/` (pinned in `exact-app/exact.pin`) and `omarchy/setup.sh`, from [#87](https://github.com/kuangche-james/uncharted-xo/issues/87) on.

> **Scope:** Which `expo/exact` commit Milestone 3 pins, and what that commit's Linux setup, checks, builds, painters and display modes need on our Arch VM (x86_64, Hyprland 0.57 on `vkms` through `seatd`, Mesa software rendering, Lavapipe for Vulkan, no GPU and no `/dev/dri` render node, `e2-standard-4`: 4 vCPU, 16 GB, about 25 GB free on a 30 GB disk). Answers [#76](https://github.com/kuangche-james/uncharted-xo/issues/76) (child of map [#73](https://github.com/kuangche-james/uncharted-xo/issues/73)). Nothing here was built or run: the spike [#77](https://github.com/kuangche-james/uncharted-xo/issues/77) does that.
>
> **Source:** a read of `expo/exact` at **`e525fdb8735f6fc44e4e97eb7c538ee1a2301853`** (2026-12-12, PR #4237), the recommended pin. Every `expo/exact` link below is at that SHA. Download sizes marked *measured* are `Content-Length` values from the real URLs on 2026-12-12. Everything marked *estimate* is a guess for the spike to replace with a number.
>
> **Supersedes:** the setup and verification parts of [expo-exact-framework.md](expo-exact-framework.md), which was written from docs alone. In particular `bun exact.mjs verify linux` does not exist (§ 4), and "vello vs tiny-skia" is two separate choices (§ 5).


---

## 1. The Pin

**Recommendation: pin `e525fdb8735f6fc44e4e97eb7c538ee1a2301853`** (the tip of `main` when this was researched; 2026-12-12 15:47 UTC).

How sure: **medium.** It is the best choice we can make from the repository alone, but no green Linux run can be shown for it or for any other commit. Why:

- **No "Linux lane" builds the Linux host on GitHub.** `expo/exact` has two Linux jobs, both `ubuntu-24.04`:
  - `ci` (every PR and every push to `main`) runs only `bun scripts/gate.mjs` ([ci.yml:77](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/ci.yml#L77)). The gate is `cargo fmt`, a few scripts, `cargo check --keep-going` and seven crates' unit tests ([gate.mjs:10-19](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/gate.mjs#L10-L19)).
  - `tests` (hourly cron, does not block landing) runs `cargo test --tests` ([tests.yml:95](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/tests.yml#L95)).
  - Both run without `--workspace`, so Cargo uses the workspace's 59 `default-members` ([Cargo.toml:4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/Cargo.toml#L4)). That list holds no `exact-linux`, no `exact-painted`, no `exact-ink` and no app's `linux` crate, and no default member depends on them (checked by reading each member's `Cargo.toml`). A green `ci` or `tests` run therefore says nothing about the Linux host.
- **The Linux host is checked outside GitHub.** The "async lane" (`scripts/async.mjs`, run by hand in tmux on a Mac Studio, [QUEUE.md:315](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L315)) cross-checks `cargo check -p '*-linux'` for `x86_64-unknown-linux-gnu` with Zig as the C/C++ compiler ([async.mjs:83](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/async.mjs#L83)). That proves the code compiles, not that it runs. Native runs happen on two fleet machines that QUEUE.md names: `expo-build-1000` (no GPU) and a Radeon "minisforum". Their results are not in the repository.
- **The GitHub API for `expo/exact` is not available to us** (`gh api` is limited to this repo), so we cannot read check-run results either. The repository has **no tags**.
- **What decides it, then:** the tip has every Linux fix from the 2026-12-09/10 batch (Linux staging, pre-boot hand-offs, frame health, clippy; for example `94d37fc06`, `54659fb76`, `334d8dc02`). The last commit touching the Linux host's inputs is `a526e5dc4` (serde_json, 2026-12-12). Every pin that `setup` reads has held still for over a week: Rust `1.100.1` since 2026-12-03 (`dea570cfe`), web nightly `nightly-2026-08-21`, Binaryen `version 132`, `wasm-bindgen` `0.2.130`, Hermes `hermes-vanilla-d412d3bd8512-v7` (table in § 2). An older commit would give up fixes and gain no evidence. The spike is the proof: if `build-linux.mjs` fails at this SHA, bisect over `git log -- host/linux host/painted host/ink Cargo.lock`.

**Pin-bump note.** Treat the pin as a set of pins. Before moving it, run
`git diff <old> <new> -- rust-toolchain.toml scripts/cargo-check.mjs host/web/stages.mjs game/Cargo.toml vendor/ibex/crates/hermes-lean-sys/build_support.rs package.json bun.lock Cargo.lock`.
If the first five change, rerun `exact setup` (a new toolchain is about 0.2 GB to download and 1–1.5 GB on disk). If only `Cargo.lock` changes, `cargo fetch --locked` is enough. `rust-toolchain.toml` says Exact moves to each stable Rust within two weeks of its release ([rust-toolchain.toml:1](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/rust-toolchain.toml#L1)), so expect a toolchain bump about every six weeks. Exact asks for Bun `>=1.4.2` ([package.json:5](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/package.json#L5)); Arch's `bun` 1.4.5 satisfies that. `exact.mjs`'s shebang prefers `~/.bun-1.4.2/bin/bun` when it exists, then `bun` on `PATH` ([exact.mjs:2](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L2)).

---

## 2. `bun scripts/exact.mjs setup` on Linux

`setup()` is [exact.mjs:316-425](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L316-L425.) On Linux with no flags it does the following, in order (how sure: **high**, read line by line):

| # | Step | Source | Download | Notes |
|---|---|---|---|---|
| 0 | Warn if `$HOME`'s volume has < `ROOM_GB` = **20 GB** free (advice, never a refusal) | [exact.mjs:319](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L319), [filesystem.mjs:22-24](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/filesystem.mjs#L22-L24) | n/a | "A cold native build can take 20 GB." |
| 1 | Refuse unless `rustup` is on `PATH` | [exact.mjs:331](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L331) | n/a | Arch `rustup` (already installed by `omarchy/setup.sh`). |
| 2 | `rustup toolchain install 1.100.1 --profile minimal` + `rustfmt clippy llvm-tools` + target `wasm32-unknown-unknown` | [exact.mjs:336-337](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L336-L337), [rust-toolchain.toml](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/rust-toolchain.toml) | **~205 MB** *measured* (rustc 85, cargo 11, std 31, wasm32 std 23, llvm-tools 41, clippy 5, rustfmt 3) | `setup --check` fails the Rust row without `llvm-tools` ([exact.mjs:491](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L491)). |
| 3 | `rustup toolchain install nightly-2026-08-21` + `rust-src llvm-tools clippy` + `wasm32-unknown-unknown`, then fetch the nightly std's locked sources | [exact.mjs:345-346](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L345-L346), [cargo-check.mjs:48](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/cargo-check.mjs#L48) | ~200–250 MB *estimate* | Web and wasm builds only. |
| 4 | `cargo +1.100.1 install wasm-bindgen-cli --version 0.2.130 --locked --force` (a source build) | [exact.mjs:347-348](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L347-L348), [game/Cargo.toml:38](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/game/Cargo.toml#L38) | crates ~20 MB *estimate* | Web only. Compiles about 200 crates: 5–10 min on 4 vCPU *estimate*. |
| 5 | Binaryen `version_132` tarball, checked by SHA-256, unpacked to `~/.cache/exact/binaryen/version_132` | [exact.mjs:349-362](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L349-L362), [stages.mjs:38](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/web/stages.mjs#L38) | **117 MB** *measured* | Web only (`wasm-opt`). |
| 6 | `bun install --frozen-lockfile` | [exact.mjs:366](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L366) | ~100–200 MB *estimate* | Needed: Exact's scripts import `node_modules` (rolldown, playwright-core, …). |
| 7 | Host Hermes bundle: `cargo run --locked --manifest-path vendor/ibex/crates/hermes-lean-sys-installer/Cargo.toml` → `x86_64-unknown-linux-gnu` | [exact.mjs:368-369](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L368-L369), [build_support.rs:15,69-71](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs#L15) | **26.9 MB** *measured* | Downloaded from `github.com/expo/ibex2/releases`, SHA-256 pinned, into `~/.cargo/hermes-lean-sys/<tag>/<digest>` ([app.mjs:838-850](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app.mjs#L838-L850)). Needed for any app with `app.ts` on a native host. |
| 8 | Apple cross targets: on Linux the iOS-simulator Hermes bundle and `rustup target add aarch64-apple-ios-sim` | [exact.mjs:86-97,374-381](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L86-L97), [link.mjs:49](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/apple/link.mjs#L49) | **12.7 MB** + **30 MB** *measured* | Useless to us, but cheap, and a failure here is only logged. |
| 9 | Android target and Hermes, **only if** an Android SDK exists | [exact.mjs:384-388](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L384-L388) | none here | Skipped on our VM. |
| 10 | Playwright's Chromium **and** `chromium-headless-shell`, unless `CHROME` is set | [exact.mjs:392-396](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L392-L396) | ~250–300 MB *estimate* (playwright-core 1.65.1) | A failure is only logged. The canvas parity smoke (§ 6) uses Chrome as its reference. |
| 11 | `cargo +1.100.1 fetch --locked` for the whole workspace (837 lock entries) | [exact.mjs:398](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L398) | ~150–300 MB *estimate* | Required: bakes resolve the lock offline, and `setup --check` has a "Cargo crates" row. |
| 12 | Game SDK lock fetch (`game/app/shells.lock`), then `cargo rustdoc -p exact-game` | [exact.mjs:399-409](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L399-L409) | small | Games only. Failures are listed, not fatal. The rustdoc build compiles the game engine: 10–20 min on 4 vCPU *estimate*. |
| 13 | Print the readiness table; throw if a required row fails | [exact.mjs:411-424](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L411-L424) | n/a | |

**Totals on our VM** (*estimate*, except the measured rows): **~1.2–1.5 GB downloaded**; **~6–9 GB on disk** after setup (two toolchains ~2.5–3.5 GB, crate registry ~1–2 GB, Playwright ~0.6 GB, Binaryen ~0.3 GB, `exact-game` rustdoc target ~1–2 GB, the checkout ~0.5 GB of working tree, *measured* with `--filter=blob:none`); **~25–45 min** on 4 vCPU, mostly steps 4 and 12. The first app build then adds its own `target/` (§ 4). Exact's own number for a cold native build is 20 GB of free space, so **with ~25 GB free we are at the edge.** M2's bring-up already noted that M3 grows the disk before `exact setup` ([poc-plan.md § M2](../poc-plan.md)). The invariant says 30 GB `pd-standard`, so growing it is the owner's call.

**Arch packages.** Exact's own Linux CI installs these Ubuntu packages for the host's DRM/KMS, input and font dependencies: `pkg-config clang lld libudev-dev libinput-dev libdrm-dev libgbm-dev libxkbcommon-dev libfontconfig1-dev libfreetype-dev libwayland-dev` ([ci.yml:35-37](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/ci.yml#L35-L37), [tests.yml:53-55](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/tests.yml#L53-L55)). Arch ships headers inside the library packages, so the Arch set is:

- **Add:** `base-devel` (gcc/g++ and make: `cc`-crate builds such as `ring`, `libsqlite3-sys`, `libmimalloc-sys`, and the C++ bindings of `ibex2`/`exact-js` that link Hermes, [lane-coverage issue](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/issues/closed/20261006-platform-specific-lane-coverage.md)), `clang` and `lld` (the hourly lane links with `clang -fuse-ld=lld`, [tests.yml:33-34](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/tests.yml#L33-L34;) optional, but a faster link), `git`.
- **Already on the VM** (pulled in by `hyprland`, `mesa`, `vulkan-swrast`, `vulkan-tools`, `fontconfig`, `wayland`, `libxkbcommon` in `omarchy/setup.sh`): `pkgconf`, `libinput`, `libdrm`, `mesa` (libgbm), `systemd-libs` (libudev), `libxkbcommon`, `fontconfig`, `freetype2`, `wayland`, `vulkan-icd-loader` (`vulkaninfo` ran in the M2 gate, so the loader is there). For the spike's bare `archlinux` container, add them all explicitly.
- **Not needed at build time:** the Linux host loads Wayland and X11 at run time (`wayland-dlopen`, `x11-dlopen`, [host/linux/Cargo.toml:43-44](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/Cargo.toml#L43-L44)). The iframe module loads WPE WebKit and GLib at run time ([host/linux/web/Cargo.toml:1-4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/web/Cargo.toml#L1-L4)). `exact-painted` uses fontique without fontconfig ([host/painted/Cargo.toml:74-78](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/Cargo.toml#L74-L78)). No crate in the lock uses `bindgen` or `cmake`.
- How sure: **medium-high.** The Ubuntu → Arch mapping is from memory of Arch packaging, not checked on archlinux.org (not reachable from here). The container run in #77 confirms it.

**Can parts be skipped for a Linux-only native build?** `setup` has no flag for that: it always does steps 2–7, 10, 11 and 12 (`--platform` without `--check` is refused unless it is `web`, [exact.mjs:1386-1387](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L1386-L1387)). What `setup --check --platform linux` needs (§ 3) is only steps 2, 6, 7 and 11, which are exactly the steps of Exact's own Linux CI job ([ci.yml:51-74](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/ci.yml#L51-L74)). The lean path is therefore:

```sh
rustup toolchain install   # reads rust-toolchain.toml: 1.100.1 + rustfmt clippy llvm-tools + wasm32
bun install --frozen-lockfile
cargo run --locked --manifest-path vendor/ibex/crates/hermes-lean-sys-installer/Cargo.toml -- --target x86_64-unknown-linux-gnu
cargo fetch --locked
```

It skips the nightly, `wasm-bindgen`, Binaryen, Playwright, the iOS-simulator bundle and the game rustdoc. That saves about 0.6 GB of download, 3–5 GB of disk and 15–30 min (*estimate*). What we lose: web builds of the app (`bun exact.mjs web`), games, and the Chrome-referenced canvas parity smoke. If only Chrome is wanted, `CHROME=/usr/bin/chromium` (the VM's Arch `chromium`) skips step 10 ([exact.mjs:392](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L392)). M3's deliverable names the full `setup`, so the spike should run the full one once and measure each step (§ 9). The lean path is the fallback if the disk is short.

---

## 3. `bun scripts/exact.mjs setup --check --platform linux`

How sure: **high.**

- It installs nothing ([exact.mjs:331,335](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L331)) and prints one table.
- The Linux rows are `rustup`, `Rust`, `Bun`, `node_modules`, and `Hermes bundle (x86_64-unknown-linux-gnu)` ([exact.mjs:441-449](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L441-L449)), plus a `Cargo crates` row ([exact.mjs:412,430-435](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L430-L435)):
  - **rustup:** any version.
  - **Rust:** `rustc +1.100.1 --version` matches; `cargo` is rustup's proxy, not another cargo first on `PATH`; `llvm-tools` is present ([exact.mjs:486-492](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L486-L492)).
  - **Bun:** `process.versions.bun` satisfies `>=1.4.2`.
  - **node_modules:** installed against `bun.lock`.
  - **Hermes bundle:** the vendored installer run with `--check --offline` says the digest-addressed bundle is valid ([exact.mjs:118-128](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L118-L128), [exact.mjs:559-569](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L559-L569)).
  - **Cargo crates:** `cargo fetch --locked --offline` succeeds, so every crate in the lock is in Cargo's cache.
- **Not checked for Linux:** Chrome, the nightly, `wasm-bindgen`, `wasm-opt`, free disk (the disk row appears only in the unscoped `--check`, [exact.mjs:558](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L558)), any system library, any display and any Vulkan driver. A pass does not mean the host will build or open a window.
- **The Hermes row depends on where you run it.** Run from the Exact root (no `app.contract` in the working directory), the row is not required ("TypeScript apps") ([exact.mjs:455](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L455)). Run inside an app with `app.ts`, or with `EXACT_APP_DIR` set, it is required.
- It exits non-zero only when a required row fails ([exact.mjs:416-417](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L416-L417)).

---

## 4. `bun exact.mjs verify linux` Does Not Exist

How sure: **high** (code and docs agree).

- Exact's guide says so in as many words: "There is no `verify macos` or `verify linux`" ([start-here.md:199](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/start-here.md#L199)).
- `app-cli.mjs` marks Linux "verify has no leg for it" ([app-cli.mjs:44](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app-cli.mjs#L44)). `verify.mjs` accepts only `web|ios|windows|android` and exits 2 on anything else: `verify: web, ios, windows or android, not linux (test linux runs the tests there)` ([verify.mjs:1113,1123](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/verify.mjs#L1113-L1123)).
- A bare `verify` for an app whose `app.json` names only Linux runs the Contract semantics check alone and says why ([app-cli.mjs:74-90](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app-cli.mjs#L74-L90)).
- `bun exact.mjs …` is the verb set of an app made with `exact new`, outside the checkout. For apps under `apps/`, the same verbs are scripts ([app-cli.mjs:333-347](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app-cli.mjs#L333-L347)).

**What Linux has instead** ([start-here.md:191](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/start-here.md#L191)):

| Step | App made by `exact new` | Sample under `apps/` |
|---|---|---|
| Build the development host (`cargo build --profile host-dev -p <app>-linux`, [app.mjs:871](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app.mjs#L871;) `host-dev` inherits `release` with 16 codegen units and incremental on, [Cargo.toml:192-196](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/Cargo.toml#L192-L196)) and print the binary and its `.desktop` file | `bun exact.mjs linux` | `bun scripts/build-linux.mjs <app>` ([build-linux.mjs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/build-linux.mjs)) |
| Run `app.test.contract` and other `*.test.contract` files headless (it does **not** build first) | `bun exact.mjs test linux` | `bun scripts/agent.mjs linux --app <app> --test apps/<app>/app.test.contract` |
| Headless screenshot | `bun exact.mjs agent linux "screenshot .exact/linux.png"` | `bun scripts/agent.mjs linux --app <app> "screenshot out.png"` |
| Host smoke (agent API, the app's tests, generic fixtures) | n/a | `bun scripts/smoke.mjs linux --app <app>` ([smoke.mjs:4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/smoke.mjs#L4)) |
| Canvas 2D parity against Chrome, CPU **and** GPU painters | n/a | `bun scripts/smoke.mjs canvas --hosts linux` ([smoke.mjs:135-145](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/smoke.mjs#L135-L145), [canvasparity.mjs:316](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/canvasparity.mjs#L316)) |

**No display is needed** for `test`/`agent`/`smoke`. The agent starts the binary with `EXACT_AGENT=1` ([agent-stdio.mjs:175](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/agent-stdio.mjs#L175)), and that alone makes the host headless ([app.rs:638-644](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/app.rs#L638-L644)). On Linux it also defaults `EXACT_PAINTER=cpu` and pins DejaVu Sans from `scripts/fixtures/fonts`, so pixels match across machines ([agent-stdio.mjs:180-188](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/agent-stdio.mjs#L180-L188)). The headless default size is 420×860 points (`EXACT_SIZE` overrides it, [app.rs:19-20](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/app.rs#L19-L20)).

**What this means for the M3 gate:** "`bun exact.mjs verify linux` passes cleanly" cannot pass as written. The nearest honest equivalent is: `build-linux.mjs` succeeds, `test linux` passes, a headless screenshot looks right, and a manual run happens in Hyprland. Rewording the gate is the map's decision, not this note's.

**Known Linux test failures to expect.** QUEUE.md lists seven script tests that fail on a Linux box on `main` ([QUEUE.md:244](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L244)). The hourly lane's `workspace-clippy` still warns in `exact-painted` and `exact-linux` ([QUEUE.md:229](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L229)). Neither blocks building or running an app.

---

## 5. Painter Selection: Two Separate Choices

How sure: **high** for the code paths; **medium** for how they behave on Lavapipe (§ 7).

**(a) The page painter** (`PainterChoice`, [painter.rs:9-26](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L9-L26)) decides who draws the whole window:

| Value | Backend | Linux behavior |
|---|---|---|
| `auto` (Linux default: an app with no `host.linux.painter` bakes to `Auto`, [painter.rs:43-58](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L43-L58)) | **vello** over wgpu when `Gpu::new()` succeeds, else **tiny-skia** with the stderr note `painting on the CPU: no GPU (…)` | [painter.rs:298-313](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L298-L313) |
| `gpu` | vello over wgpu, and a **boot error** `no GPU: …` if there is no adapter | [painter.rs:315](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L315) |
| `cpu` | tiny-skia | [raster.rs:1](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/raster.rs#L1) |
| `ink` | Exact's own instanced-geometry GPU painter (wgpu/Vulkan through `ash` on Linux). Opt-in per platform via `host.linux.painter: "ink"` ([reference.md:113](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L113)) | [painter.rs:286-289](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L286-L289), [host/ink/Cargo.toml](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/ink/Cargo.toml) |

- **Force one with `EXACT_PAINTER=cpu|gpu|ink|auto`** ([app.rs:24-25](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/app.rs#L24-L25), [painter.rs:60-77](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/presenter/painter.rs#L60-L77)). Any other value means `auto`. On Linux it is honored in every build; Windows limits the override to development trust.
- **How vello finds an adapter** ([gpu.rs:161-230](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L161-L230)):
  - `wgpu` 30 with `Backends::PRIMARY` (Vulkan on Linux; the crate links no GL backend, [host/painted/Cargo.toml:89-93](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/Cargo.toml#L89-L93)).
  - `request_adapter` with `HighPerformance`, no surface, and `force_fallback_adapter` left false.
  - wgpu ranks CPU adapters last but does not exclude them. With Lavapipe as the only ICD, `auto` will therefore pick **vello on Lavapipe**, not tiny-skia (*inferred* from wgpu's adapter ranking; the spike confirms it by the absence of the `painting on the CPU` note, or from the `painter:` report line, [app.rs:1218](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/app.rs#L1218)).
  - To choose the ICD, use the loader's `VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json`, as our `hyprland-headless.service` already does.
- **Minimum limits vello asks for** ([gpu.rs:119-142](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L119-L142)): 1 bind group, 9 bindings per group, 8 storage buffers per stage, 1 uniform buffer, 2 sampled textures, 1 storage texture, 16 KiB of workgroup storage, 256 invocations per workgroup, a workgroup size of 256×16×1, and compute shaders. If one is short, boot fails with `Vello needs <limit> >= <n>`. Lavapipe's limits should exceed all of these (*estimate*; not checked against Lavapipe's `vulkaninfo`. The spike prints it).
- **Pipeline cache:** where Vulkan offers `PIPELINE_CACHE`, compiled shaders persist to `$EXACT_CACHE`, `$XDG_CACHE_HOME/exact` or `~/.cache/exact`, as `pipelines-<adapter>.bin`. Only the first launch pays the shader compile ([gpu.rs:144-156,184-205](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L144-L156)).

**(b) Canvas 2D is always tiny-skia on Linux.** "Canvas 2D on Linux (LLP 1056 D7): the recorded lists replayed into a tiny-skia pixmap, the canvas's kept bitmap, under both painters" ([canvas2d/mod.rs:1-4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/canvas2d/mod.rs#L1-L4)). vello only composites the canvas's bitmap. `canvas/vello` is a separate, Metal-only GPU Canvas path for Apple (`Backends::METAL`, [canvas/vello/src/gpu.rs:64](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/canvas/vello/src/gpu.rs#L64)).

So the HUD's Zone 2 bars rasterize on the CPU whichever painter runs, and **Canvas 2D does not depend on Lavapipe.** The M3 question "vello vs tiny-skia" is really a question about the page painter: `EXACT_PAINTER=gpu` versus `EXACT_PAINTER=cpu`.

**How the picture reaches the screen:** in a Wayland or X11 window, every painter's frame is presented through `softbuffer` (shared memory) ([window.rs:232,300-318](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/window.rs#L232)). vello renders into a texture and reads it back ([gpu.rs:1-7](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L1-L7)). Only `ink` on a DRM/KMS console can scan out directly through Vulkan ([display.rs:1-5](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/display.rs#L1-L5)). On our VM, then, vello costs Lavapipe compute **plus** a readback and a CPU copy each frame.

---

## 6. Display Modes and the Best Sample

How sure: **high** (code), except where marked.

**How the host picks a mode** ([lib.rs:176-221](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/lib.rs#L176-L221), [lib.rs:533-552](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/lib.rs#L533-L552), [reference.md:172-184](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L172-L184)):

1. **Headless** when any of these is set: `EXACT_AGENT=1`, `EXACT_SMOKE=1`, `EXACT_SHOT=<png>`, or `EXACT_DISPLAY=headless` ([app.rs:371-383,638-644](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/app.rs#L371-L383)). The frame goes into a buffer; `EXACT_SIZE=WxH` sets it in points.
2. Else, if neither VNC nor a non-empty `EXACT_DRM` is requested: **Wayland** when `WAYLAND_DISPLAY` or `WAYLAND_SOCKET` is non-empty, else **X11** when `DISPLAY` is non-empty. `XDG_SESSION_TYPE` is not read. A bad `DISPLAY` exits 1; it never falls through to the console.
3. Else, **DRM/KMS full screen** on `EXACT_DRM` (default `/dev/dri/card0`), with evdev input ([display.rs:303-312](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/display.rs#L303-L312)). It needs a VT and the `video` group, and asks for DRM master when nobody holds it ([display.rs:70-79](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/display.rs#L70-L79)).

**`EXACT_VNC` belongs to mode 3, not a separate headless mode.** `EXACT_VNC=1` (or `host:port`) with `EXACT_VNC_PASSWORD` (1–8 bytes) serves the KMS screen on `127.0.0.1:5900`, and its viewer's pointer and keys are input. Requesting it turns the window path off ([lib.rs:539-541](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/lib.rs#L539-L541), [display.rs:411-440](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/display.rs#L411-L440), [reference.md:244-246](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L244-L246)). Production bakes ignore both variables.

**On our VM:**

- Hyprland holds `vkms` (`card0`) as DRM master, so mode 3 and `EXACT_VNC` cannot run while `hyprland-headless` runs.
- `EXACT_VNC=1` would also collide with `wayvnc` on `127.0.0.1:5900`.
- The usable modes are therefore **headless** (agent, tests, screenshots) and **a Wayland window inside Hyprland**, which `wayvnc` already streams.
- From an SSH shell, launch into the session by giving the binary Hyprland's socket: `XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1 <binary>` (`wayland-1` is what our `wayvnc.service` uses). (Hyprland 0.57's `hyprctl dispatch` takes Lua, not the old dispatchers, so the old `hyprctl dispatch exec <binary>` no longer works; the spike used this env-var launch. See [exact-spike.md](exact-spike.md) F2.)
- *Untested:* whether mode 3 with `EXACT_VNC=127.0.0.1:5901` works on `vkms` once Hyprland and `wayvnc` are stopped. Worth one try in #77, not needed for M3.

**Best stock sample: `apps/canvas-gallery`** (how sure: **medium-high**):

- It is the LLP 1056 Canvas 2D fixture: every Canvas 2D member, drawn through the recorder. Its contract is 208 lines.
- Its `linux` crate links the TypeScript data module through `exact-js`, so it exercises Hermes too ([apps/canvas-gallery/linux/Cargo.toml](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/canvas-gallery/linux/Cargo.toml)). Canvas 2D plus `app.ts` is the same mix as our HUD.
- It has a ready parity harness: `bun scripts/smoke.mjs canvas --hosts linux` draws it with **both** `EXACT_PAINTER=cpu` and `EXACT_PAINTER=gpu` and compares each against Chrome (the GPU band is looser: mean 2.5, [canvasparity.mjs:170,316](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/canvasparity.mjs#L170)).
- Its `app.json` does not list `linux` under `host`. `build-linux.mjs` needs only a `linux/` crate with `src/main.rs` ([app-shells.mjs:932-937](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app-shells.mjs#L932-L937)), so this does not matter for the smoke test (QUEUE.md shows Shelf built the same way).
- It has **no `app.test.contract`**, so `test linux` has nothing to run.

**For `test linux`, add `apps/variable-type`:**

- 120-line contract, `app.ts` with `grants = ''`, a 29-line `app.test.contract`, and a `linux` crate.

**Avoid `caltrain` for the first smoke.**

- It is Exact's Linux reference app, but it declares a GPU `canvas surface=glass(…)` shader module.
- That routes its build through the GPU-module bake ([build-linux.mjs:29,41-43](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/build-linux.mjs#L29)).
- QUEUE.md says that on a GPU-less Linux leg such a module draws no picture unless `EXACT_GPU_RENDER=1` is set ([QUEUE.md:419](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L419)).

---

## 7. Risks Under Lavapipe / llvmpipe (No GPU)

| Risk | Evidence | How sure |
|---|---|---|
| **`auto` picks vello on Lavapipe**, which is slower than tiny-skia: Lavapipe computes on the same 4 vCPUs that Hyprland's software renderer and the Writer use, then the frame is read back and copied through `softbuffer`. Expect slow first frames and possibly sluggish resizes. **Mitigation:** run the HUD with `EXACT_PAINTER=cpu` (the agent's default anyway). The AGENTS.md invariant already allows `tiny-skia` "if `vello`/Lavapipe glitches". | § 5; wgpu adapter ranking (*inferred*) | medium |
| First launch compiles vello's shaders through LLVM, which can take seconds; later launches read `~/.cache/exact/pipelines-*.bin` | [gpu.rs:144-205](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L144-L205) | medium |
| Vello needs compute plus the limits in § 5. On a shortfall, `gpu` refuses to boot and `auto` falls back to tiny-skia with a note | [gpu.rs:119-142](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/gpu.rs#L119-L142) | high (code) / medium (Lavapipe values) |
| **Lavapipe has run Exact's painter tests:** `cargo test -p exact-painted --lib` and `--test pinned` passed on Lavapipe 25.2.8 at 12, 48 and 96 test threads. The known segfault (`libvulkan.so.1` during "Vello shader init" with many threads) reproduces only on a Radeon box. Run those tests with `--test-threads=1` anyway if one crashes. | [QUEUE.md:267](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L267) | high |
| The Linux host's r2 (vello main, tiny-skia fallback) was "green on `expo-build-1000` (CPU), the minisforum (Vulkan/llvmpipe), and headless on macOS" (2026-08-29: old) | [QUEUE.md:1716-1719](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L1716-L1719) | medium (dated) |
| No render node (`/dev/dri/renderD*`) does not matter for Lavapipe (a CPU ICD). It does rule out `ink`'s direct KMS scanout, which we do not need | [display.rs:1-5](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/linux/src/display.rs#L1-L5) | medium-high |
| Canvas 2D is CPU-only on Linux, so the Zone 2 fallback in the plan ("if Canvas 2D under Lavapipe hits a pre-1.0 snag") guards against a risk that is mostly not there | [canvas2d/mod.rs:1-4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/canvas2d/mod.rs#L1-L4) | high |
| GPU *modules* (`canvas surface=…` shaders) do not draw on a GPU-less Linux leg without `EXACT_GPU_RENDER=1`. The HUD must not use them. | [QUEUE.md:419](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L419), [surfaces.rs:142](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/surfaces.rs#L142) | medium-high |
| Stack: the host boots on the main thread with the default `RLIMIT_STACK`. Keep `ulimit -s` at 8 MiB (the systemd default) for services | [QUEUE.md:585](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L585) | medium |
| Memory: Exact's hosted Linux job (16 GB, 4 vCPU, the same as `e2-standard-4`) needed `CARGO_BUILD_JOBS=1` to stop the **test** link from being killed for running out of memory. One app build is lighter, but set `CARGO_BUILD_JOBS=2` if `rustc` is killed | [tests.yml:22-34](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/.github/workflows/tests.yml#L22-L34) | medium |
| Bun in a fresh checkout can load its cached `rolldown` instead of the pinned one until the process restarts. Run `setup`, then start the next command fresh | [QUEUE.md:626](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L626) | medium |

**Build time** (*estimate*): Exact quotes 10–15 min for a first native macOS/iOS build on a laptop ([README.md:175](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/README.md#L175)), and about 13 min for a fresh app because it compiles wgpu, vello, the game engine and canvas ([QUEUE.md:787](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/QUEUE.md#L787)). On a shared-core `e2-standard-4`, plan on **30–60 min** for the first `build-linux.mjs canvas-gallery`, and **5–15 GB** for its `target/`.

---

## 8. Corrections to Earlier Notes

- [expo-exact-framework.md](expo-exact-framework.md):
  - `bun exact.mjs verify linux` does not exist (§ 4).
  - "`vello` renders via Mesa Lavapipe; `tiny-skia` CPU fallback" is right for the page painter, but Canvas 2D is tiny-skia under both (§ 5).
  - `EXACT_VNC` is a mode of the DRM/KMS console, not of headless runs (§ 6).
  - Its `pacman` list (`cmake`, `wayland-protocols`) is not what Exact's CI installs (§ 2).
- [poc-plan.md § Milestone 3](../poc-plan.md): deliverable 2 and the M3 gate name `verify linux`. The equivalent commands are in § 4. Changing the plan is left to the map (#73).

---

## 9. For the Spike (#77)

**Pin:** `expo/exact@e525fdb8735f6fc44e4e97eb7c538ee1a2301853`.

**A. Arch container** (`archlinux:latest`, x86_64, no display; proves the build and headless runs):

```sh
pacman -Syu --needed --noconfirm base-devel clang lld git curl rustup bun \
  wayland libxkbcommon fontconfig freetype2 libdrm mesa libinput systemd-libs \
  vulkan-icd-loader vulkan-swrast vulkan-tools ttf-dejavu
useradd -m spike && su - spike
git init exact && cd exact
git remote add origin https://github.com/expo/exact.git
git fetch --depth 1 origin e525fdb8735f6fc44e4e97eb7c538ee1a2301853 && git checkout FETCH_HEAD
df -h ~ && time bun scripts/exact.mjs setup 2>&1 | tee ~/setup.log      # time each step from the log
du -sh ~/.rustup ~/.cargo ~/.cache/exact ~/.cache/ms-playwright ~/exact; df -h ~
bun scripts/exact.mjs setup --check --platform linux
time bun scripts/build-linux.mjs canvas-gallery 2>&1 | tee ~/build-cg.log
du -sh ~/exact/target; df -h ~
bun scripts/agent.mjs linux --app canvas-gallery "screenshot /tmp/cg-cpu.png"
VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json EXACT_PAINTER=gpu \
  bun scripts/agent.mjs linux --app canvas-gallery "screenshot /tmp/cg-gpu.png"
VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json bun scripts/smoke.mjs canvas --hosts linux
time bun scripts/build-linux.mjs variable-type
bun scripts/agent.mjs linux --app variable-type --test apps/variable-type/app.test.contract
```

**B. Under QEMU in our image** (Hyprland + `vkms` + Lavapipe; as `arch` over SSH, after the disk decision in § 2):

```sh
# the same clone and setup as in A; then
bun scripts/exact.mjs setup --check --platform linux
bun scripts/build-linux.mjs canvas-gallery          # prints <bin> and <bin>.desktop
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
<bin> 2>&1 | tee /tmp/cg-auto.log                    # default auto: which painter line? vello on Lavapipe?
EXACT_PAINTER=cpu <bin> 2>&1 | tee /tmp/cg-cpu.log
EXACT_PAINTER=gpu <bin> 2>&1 | tee /tmp/cg-gpu.log
# in the wayvnc view: tile split, toggle floating (Hyprland 0.57 dispatch is Lua:
#   hyprctl dispatch 'hl.dsp.window.float({ action = "toggle" })'; see exact-spike.md F2),
# resize quickly, type into a field; compare cpu vs gpu; watch top for CPU load
bun scripts/agent.mjs linux --app variable-type --test apps/variable-type/app.test.contract
```

**Open questions only a run can answer:**

1. Real download, disk and time per `setup` step on 4 vCPU, and the size of `target/` for one app. Does it fit in ~25 GB free, or must the disk grow (or the lean path in § 2 be used)?
2. Do the Arch package names in § 2 build cleanly from a bare `archlinux` container? Is anything missing (for example a C++ header for `ibex2`/`exact-js`)?
3. Does `auto` pick vello on Lavapipe (expected), and with what adapter string, `device_ms` and `shaders_ms`, cold and with a warm cache?
4. Does vello on Lavapipe meet every limit in § 5, and are its pixels inside the canvas parity band against Chrome?
5. Frame rate and CPU load in Hyprland for `cpu` against `gpu` while resizing and tiling. Any wgpu panic? Does the Wayland window follow Hyprland's tiling and floating cleanly?
6. Does the Hermes host bundle link and run `app.ts` on Arch's glibc and libstdc++ (the bundle is built elsewhere)?
7. Do the 7 Linux script-test failures in QUEUE.md matter for us? (Expected: no, since we run no script tests.)
8. Optional: does DRM/KMS + `EXACT_VNC=127.0.0.1:5901` work on `vkms` with Hyprland stopped?
