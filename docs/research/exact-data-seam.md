# Research Note: Which Exact Data Seam Fits the HUD

> **Superseded where it differs from the code.** This is the research as done on 2026-12-12, kept as written. What was decided is in [ADR-0005](../adr/0005-declared-source-seam-with-rust-fallback.md) and [poc-plan.md § Milestone 3](../poc-plan.md#milestone-3-expoexact-linux-host--3-zone-native-taipei-hud); what gets built goes into `exact-app/` (pinned in `exact-app/exact.pin`) and `omarchy/setup.sh`, from [#87](https://github.com/kuangche-james/uncharted-xo/issues/87) on.

> **Scope:** For the HUD's five calls to the Writer on `127.0.0.1:8787` (`GET /kpi`, `POST /filter`, `GET /theme`, a timer that refreshes `/kpi` for live data, and picking up a theme reload), which `expo/exact` data seam works on the Omarchy-Lite VM (Arch Linux, x86_64): (1) `app.ts` on Hermes, (2) Contract declared sources (`source … url … pointer`, `send` with `method "POST"` and `body json`), or (3) a Rust data crate? This note answers [#75](https://github.com/kuangche-james/uncharted-xo/issues/75) for [M3 deliverable 3](../poc-plan.md#milestone-3-expoexact-linux-host--3-zone-native-taipei-hud) and revisits [ADR 0004](../adr/0004-hermes-http-seam-with-rust-fallback.md).
>
> **Pinned source:** `expo/exact@e525fdb` (`e525fdb8735f6fc44e4e97eb7c538ee1a2301853`, `HEAD` of `main` on 2026-12-12). [#76](https://github.com/kuangche-james/uncharted-xo/issues/76) picks the final pin; recheck the cited lines if it differs. Read from the code (`grants/`, `runner/`, `bake/`, `contract/lower/`, `host/executor/`, `host/painted/`, `js/value/`, `vendor/ibex/`, `scripts/`) as well as the docs. The pinned Hermes bundle for `x86_64-unknown-linux-gnu` was downloaded and its SHA-256 checked against the pin. Nothing was built or run; the spike ([#77](https://github.com/kuangche-james/uncharted-xo/issues/77)) does that.
>
> **Supersedes** the data-seam part of [expo-exact-framework.md](expo-exact-framework.md) §B, which predates declared sources and does not mention them.

---

## 1. Answer

**Declared sources first, `app.ts` on Hermes second, a Rust data crate last.** All three can reach plain `http://127.0.0.1:8787` in a production Linux build. The `development` restriction in `docs/reference.md` "Local network" applies only to the `net.fetch local-network development` line, which the HUD does not need.

- **Declared sources cover all five calls with no JavaScript engine and no Rust of our own.** `GET /kpi` and `GET /theme` are `source` reads, and `POST /filter` is a `source` with `method "POST"` and `body json` used by a `send`. The timer is a Contract `task … every(ms, action)` whose action runs `refresh kpi`. The theme reload is picked up because `/kpi` already carries `state.theme_version`: `resource theme = … with kpi.state.theme_version` asks `/theme` again when the version changes. An app with no `app.ts` links no JavaScript engine, so the Hermes-on-Arch risk in ADR 0004 goes away.
- **`app.ts` on Hermes also works, but adds nothing for these calls.** Its grant `net.fetch http://127.0.0.1:8787` is an exact origin, which every build admits. The pinned Hermes bundle for Linux x86_64 needs glibc ≥ 2.36 and `GLIBCXX_3.4.29`, which current Arch exceeds, so the risk is low. It is still a downloaded C++ toolchain artifact the HUD does not need. The timer still lives in Contract either way: TypeScript `setTimeout` runs only inside an answer.
- **A Rust data crate works with no Hermes, but needs the most wiring.** That is a `data/` crate in the generated workspace, `app.json` `rust.data`, a `DataSource` implementation with `answer` and `parse`, and `grants()`. Keep it as the fallback if declared sources hit a snag that the spike finds.

---

## 2. Is `http://127.0.0.1:8787` allowed in a production Linux build?

**Yes, for every seam, as long as the grant names the origin or uses `loopback`.** Sure: read in the grant parser, the admission check and the production bake check.

There are four ways to write the grant, and only one is limited to development builds:

| Grant line | Admits `http://127.0.0.1:8787` in production? | Source |
| --- | --- | --- |
| `net.fetch http://127.0.0.1:8787` (exact origin) | **Yes.** It parses as `Grant::Fetch(origin)` and admits that origin only (scheme, host, port equal). No build mode is consulted. Exact's own test parses `net.fetch http://127.0.0.1:8080` and expects it to admit. | [grants/src/lib.rs#L514-L537](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs#L514-L537), [#L244](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs#L244), [#L1233-L1241](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs#L1233-L1241); Hermes side: [vendor/ibex/crates/ibex2/src/grant.rs#L224](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/ibex2/src/grant.rs#L224) |
| `net.fetch loopback` | **Yes.** Any `http:`/`https:` loopback host (`127.0.0.0/8`, `[::1]`, `localhost`) at any port. It is not tied to the build mode. | [grants/src/lib.rs#L267-L268](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs#L267-L268), [#L471-L477](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs#L471-L477); [docs/reference.md#L4084-L4093](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L4084-L4093) |
| `net.fetch local-network` | **No.** It covers RFC 1918, link-local, ULA and `.local` hosts, not loopback. | [grants/src/local.rs#L1-L17](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/local.rs#L1-L17) |
| `net.fetch local-network development` | **No.** A production bake refuses the line: "a production build admits no loopback by this line; write `net.fetch local-network`, or `net.fetch loopback` for loopback". | [bake/src/reach.rs#L562-L569](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/bake/src/reach.rs#L562-L569), [docs/reference.md#L6097-L6104](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L6097-L6104) |

Per seam:

- **Declared sources.** The grant is the URL's origin, with no `grants` line. Lowering takes `scheme://host[:port]` from the literal head of `url` and accepts `http` as well as `https` ([contract/lower/src/fetches.rs#L83-L119](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/contract/lower/src/fetches.rs#L83-L119)). The runner adds `net.fetch <origin>` for each declared source to whatever grants the app has ([runner/src/grants.rs#L38-L63](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/grants.rs#L38-L63)). Each request carries `net.fetch <its origin>` as its own scope, so a redirect elsewhere is refused ([runner/src/runner/fetches.rs#L121-L125](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/runner/fetches.rs#L121-L125)). That is the exact-origin row above. The bake adds these origins to the binary's `grantCeiling` ([bake/src/compat.rs#L280-L288](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/bake/src/compat.rs#L280-L288)). The ceiling check refuses a plan with a declared origin outside it, but only for an over-the-air plan replacement in production ([host/painted/src/delivery.rs#L380-L390](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/delivery.rs#L380-L390)), which the HUD does not use.
- **`app.ts` on Hermes.** Write `export const grants = ['net.fetch http://127.0.0.1:8787'].join('\n')`, the form ADR 0004 already uses and Exact's own apps use for loopback helpers (for example [apps/agents/app.ts#L7-L9](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/agents/app.ts#L7-L9) with `http://127.0.0.1:4319`). The Hermes side's grant parser (`ibex2::grant`) mirrors `exact_grants` line for line ([vendor/ibex/crates/ibex2/src/grant.rs#L221-L252](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/ibex2/src/grant.rs#L221-L252)).
- **Rust data crate.** `DataSource::grants()` returns the same lines `app.ts` takes ([docs/reference.md#L8672](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L8672)), and the same `exact_grants` admission applies.

The Local Network permission check (`localNetworkStatus`, `person-required`) does not apply here either. It guards only reaches started by a tool, a wake or a package event. Loopback is never counted as a local-network risk ([host/executor/src/reach.rs#L159-L171](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/executor/src/reach.rs#L159-L171)), and Linux has no browse prompt ([docs/reference.md#L6107-L6115](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L6107-L6115)).

**Recommendation for the grant:** with `app.ts` or Rust, write the exact origin `net.fetch http://127.0.0.1:8787`. It is narrower than `loopback`, which would admit every local port. With declared sources there is nothing to write.

---

## 3. The five calls as declared sources

Grammar: a `source` takes `url` (required), `method` (`GET` default; `POST`, `PUT`, `PATCH`, `DELETE`), `header`, `body json`, `graphql` and `pointer` ([contract/lower/src/fetches.rs#L10-L11](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/contract/lower/src/fetches.rs#L10-L11), [#L203-L260](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/contract/lower/src/fetches.rs#L203-L260); [docs/contract-for-agents.md#L1804-L1853](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L1804-L1853)). `body json` sends every parameter as one JSON object keyed by name, with `Content-Type: application/json` ([runner/src/runner/fetches.rs#L166-L192](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/runner/fetches.rs#L166-L192)), and an `option` argument that is `none` goes as `null` ([js/value/src/lib.rs#L3](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/js/value/src/lib.rs#L3)). The runner writes the request itself and the host runs it, and no data module is asked ([runner/src/runner/fetches.rs#L1-L4](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/runner/fetches.rs#L1-L4)).

A sketch, not compiled (shapes trimmed; field names follow `HudReadout`, `SurfaceState`, `StateUpdate` and `ThemePalette` in `analytics/`):

```contract
shape Surface
  district: option<string>
  layer: string
  theme_version: number

shape Kpi
  state: Surface
  citywide_bikes: number
  polars_ms: number
  sparkline: number[]

shape Palette
  background: string
  foreground: string
  accent: string
  muted: string
  alert: string

shape Update
  state: Surface
  palette: Palette

source kpi() as shape Kpi
  url "http://127.0.0.1:8787/kpi"

source theme() as shape Palette
  url "http://127.0.0.1:8787/theme"

source setFilter(district: option<string>, layer: string) as shape Update
  url "http://127.0.0.1:8787/filter"
  method "POST"
  body json

component Hud
  resource k = kpi() as shape Kpi
  resource palette = theme() with k.state.theme_version as shape Palette
  mutation filtered as shape Update refreshes k
  action tick
    refresh k
  action pick(d: option<string>, layer: string)
    send filtered = setFilter(d, layer)
  task live mount
    every(15000, tick)
  view
    column background-color=palette.background color=palette.foreground
      text `${k.citywide_bikes}` color=palette.accent
```

| Call | Declared-source form | Confidence |
| --- | --- | --- |
| `GET /kpi` | `source kpi()`, `url "http://127.0.0.1:8787/kpi"`. The answer is read field by field: fields the shape leaves out are ignored, and an absent or `null` `option` is `none` ([docs/contract-for-agents.md#L1838-L1841](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L1838-L1841)). So the HUD declares only what it shows. | High (docs and lowering code) |
| `POST /filter` | `source setFilter(district: option<string>, layer: string)` with `method "POST"`, `body json`, called by `send` in an action. The body `{"district": null, "layer": "YouBike"}` matches `dispatch_http`, where `null` means all of Taipei. `mutation … refreshes k` asks `/kpi` again after the write. | High for the request shape (code); medium for `option` → `null` end to end (code read, not run) |
| `GET /theme` | `source theme()`, as for `/kpi`. | High |
| Timer refresh | `task live mount` + `every(<literal ms>, tick)`, and `action tick` does `refresh k` ([docs/contract-grammar.md#L516-L521](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-grammar.md#L516-L521), [#L602-L612](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-grammar.md#L602-L612)). The interval is a literal whole number of milliseconds. `refresh` asks past the GET cache ([docs/contract-for-agents.md#L1845-L1848](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L1845-L1848)). Exact's own apps use the same `task … mount` / `every(1000, tick)` pattern ([apps/weatherlight/app.contract#L298-L299](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/weatherlight/app.contract#L298-L299)). A Refresh button is the same action. | High for the idiom (grammar); medium that a timer-driven `refresh` of a declared source behaves exactly like the recipe's button-driven one |
| Theme reload | `/kpi` carries `state.theme_version`, which `POST /theme/reload` increments. `resource palette = theme() with k.state.theme_version` asks again when the version changes ([docs/contract-grammar.md#L839-L853](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-grammar.md#L839-L853)). The pickup is therefore at most one KPI interval after the hook runs. An alternative is `refresh palette` in `tick`, one extra request per interval. | Medium: `with` on a declared source is read in the grammar, not in the runner path |

**The GET cache.** Exact's executor keeps an RFC 9111 cache. A response with no `max-age`, `Expires`, `ETag` or `Last-Modified` gets no freshness lifetime ([host/executor/src/cache.rs#L895-L903](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/executor/src/cache.rs#L895-L903)), and the Writer sends only `Content-Type` and `Content-Length` (`analytics/src/analytics/engine.py` `serve_http`). So a re-ask through `with` should not be served stale (medium; the spike should watch the Writer's log).

**What declared sources cannot do** (none of these is needed for M3): token refresh, pagination, offline queues and retries, optimistic `overlay`, streams and sockets, uploads, form bodies, and an origin read from `app.json` `env` ([docs/contract-for-agents.md#L1849-L1853](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L1849-L1853)). The URL's origin must be written out in the source, so `8787` is hard-coded in `app.contract`. A port change means a new build, as a new grant would.

---

## 4. Seam 1: `app.ts` on Hermes

- **Grants:** `export const grants = ['net.fetch http://127.0.0.1:8787'].join('\n')` (§2). Exact's apps use this pattern ([apps/agents/app.ts#L7-L9](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/agents/app.ts#L7-L9): `` export const grants = [`net.fetch ${SERVICE}`, …].join('\n') `` with `SERVICE = 'http://127.0.0.1:4319'`).
- **Timer:** TypeScript `setTimeout` runs only inside an answer, on the app's clock ([docs/reference.md#L4078](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L4078)). There is no free-running interval in data code, so the periodic refresh is the same Contract `task … every` → `refresh` as in §3. TypeScript adds nothing for the timer.
- **How Hermes is obtained on Linux x86_64.** `bun scripts/exact.mjs setup` (not `--check`) runs `cargo run --locked --manifest-path vendor/ibex/crates/hermes-lean-sys-installer/Cargo.toml` for the host triple, and fails if there is no host bundle ([scripts/exact.mjs#L365-L369](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs#L365-L369), [scripts/app.mjs#L830-L850](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app.mjs#L830-L850)). The pin is in `hermes-lean-sys`:
  - release tag `hermes-vanilla-d412d3bd8512-v7` from `https://github.com/expo/ibex2/releases/download` ([vendor/ibex/crates/hermes-lean-sys/build_support.rs#L15-L16](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs#L15-L16)). This is the "pinned Ibex release" that `setup --check` reports.
  - asset `hermes-vanilla-x86_64-unknown-linux-gnu.tar.gz`, sha256 `44cf949d…0c0e5a` ([#L68-L72](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs#L68-L72)). It is cached at `~/.cargo/hermes-lean-sys/<tag>/<digest>`. `HERMES_LEAN_SYS_MIRROR` and `HERMES_LEAN_SYS_OFFLINE` override the source and the network ([#L350-L364](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs#L350-L364)).
  - Its receipt names upstream `facebook/hermes` at `hermes-v260318099.0.4` (`d412d3bd…`), with no patches applied, a release build, static ICU, and bytecode version 99.
- **Glibc and distro ties.** These figures were measured on the downloaded bundle; its sha256 matches the pin.
  - `bin/hermesc` is a dynamically linked PIE. It needs only `libstdc++.so.6`, `libm`, `libgcc_s`, `libc` and `ld-linux-x86-64`. Its highest symbol versions are `GLIBC_2.36` and `GLIBCXX_3.4.29`, which corresponds to a Debian 12-era build host and GCC ≥ 11.
  - The VM is linked from static archives (`libhermesvm_a.a`, `libjsi.a`, ICU, `libboost_context.a`, and a bundled static `libtinfo.a`). On Linux, `hermes-lean-sys` adds `static=tinfo` plus the system's dynamic `stdc++`, `dl`, `pthread` and `m` ([build_support.rs#L195-L208](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs#L195-L208)). Nothing names a distro.
  - glibc and libstdc++ are backward compatible, so a rolling Arch with a newer glibc and GCC satisfies these minimums. **Risk on Arch: low** (sure about the minimums; the claim that newer is fine rests on glibc's and libstdc++'s compatibility guarantees, not on a run).
  - The remaining risks are availability, not ABI: the GitHub release must be reachable at setup, or mirrored. It is also a C++ static-archive link into our binary, where a future GCC could warn or fail.
- **Cost to us:** Hermes in the binary, a bytecode compile step, a `setup` download, and a JS runtime in the HUD process, all to make three HTTP calls that declared sources make natively. The ICU data is full on Linux ([docs/reference.md#L4081](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L4081)), which helps `Intl` formatting of Traditional Chinese district names. The HUD gets those names as strings from the Writer and does not need `Intl`.

---

## 5. Seam 3: a Rust data crate

- **What it is:** a type implementing `exact_runner::DataSource`: `answer(store, source, args)` returns `Answer::Later(request)` for the host to run, `parse` reads the reply, and `grants()` returns the grant lines ([docs/reference.md#L8656-L8672](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L8656-L8672)). Without `app.ts`, the generated host crates link no JavaScript engine.
- **Wiring:**
  - `app.json` `"rust": { "data": { "crate": "…", "type": "…" } }`.
  - A `data/` crate whose `Cargo.toml` sets `package.workspace = "../.exact/shells"` and takes Exact crates by `<name>.workspace = true`. Naming them by path is refused.
  - `exact new <path> --rust` scaffolds this ([docs/reference.md#L8687-L8721](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L8687-L8721); [scripts/help.mjs#L660](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/help.mjs#L660)).
  - Exact's examples run 285 lines (`apps/fieldnotes/data/src/lib.rs`) and 449 lines (`apps/caltrain/data/src/lib.rs`). For our three requests, expect about 100–200 lines of Rust plus `serde` types that duplicate the Contract shapes.
- **Timer:** the same Contract `task … every` → `refresh`. A Rust source can also push: `changes()` gives a handle whose `changed.topic(…)` re-asks every resource that observed that topic ([docs/reference.md#L8670](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md#L8670)). That only pays off with a background thread watching something, which we don't have.
- **ADR 0004's objection still holds:** it is the most Exact-workspace wiring of the three, on a pre-1.0 API whose module ABI is versioned (ABI 19 at this SHA).

---

## 6. `/theme` palette tokens as colours at runtime

- **A colour attribute takes a computed string.** Exact's own apps bind colour attributes to data: `apps/textflow` declares `color: string` in a shape and writes `background-color=part.color` ([apps/textflow/app.contract#L16](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/textflow/app.contract#L16), [#L113](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/textflow/app.contract#L113)). `apps/exact-live` binds `background-color=theme.page` and `color=theme.ink` from a `derive` record ([apps/exact-live/app.contract#L158](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/exact-live/app.contract#L158), [#L449-L452](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/apps/exact-live/app.contract#L449-L452)). So `background-color=palette.background`, where `palette` is the `/theme` resource, should work with Omarchy's `#rrggbb` strings. Confidence: medium-high (the pattern is in shipped apps; not run with our values).
- **Mixes at runtime:** a `color-mix()` built at run time (`` `color-mix(in srgb, ${tint} 9%, surface)` ``) is made where its row is set, off the web by the same function the build uses ([docs/contract-for-agents.md#L10869-L10873](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L10869-L10873)). Bar tints from the accent colour can therefore be derived at runtime too.
- **What does not take runtime values:** Forma `theme` tokens in `app.forma` and `color("token")` for GPU surfaces take literal token names fixed at build ([docs/contract-for-agents.md#L5014-L5022](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md#L5014-L5022)). The Omarchy palette must therefore flow as resource strings into attributes, not as design tokens. A Canvas 2D or GPU drawing needs the colour passed as an ordinary string argument, which "passes its text to the module".

---

## 7. Ranking for our five calls

| Rank | Seam | Why |
| --- | --- | --- |
| 1 | **Declared sources** (Contract only, no `app.ts`) | Covers all five calls. Production-safe for `http://127.0.0.1:8787` with no grant line. No JS engine and no Rust of ours. Least code: three `source` blocks, one `mutation`, one `task`. Removes the Hermes-on-Arch question entirely. |
| 2 | **`app.ts` on Hermes** | Works: the grant is an exact origin, and the pinned bundle's glibc 2.36 / GLIBCXX 3.4.29 floor is below current Arch. Adds a downloaded C++ runtime, a bytecode step and a JS VM for no gain on these calls. The timer is still Contract's. Take it only if the HUD later needs what declared sources lack (streams, retries, `env`-driven origin). |
| 3 | **Rust data crate** | Works without Hermes. The most wiring (workspace membership, `app.json`, `DataSource`, duplicated serde types) on a versioned pre-1.0 ABI. Keep as the fallback if declared sources fail on the Linux host. |

ADR 0004 should be revisited after the spike: the accepted decision (Hermes first, Rust fallback) predates declared sources (LLP 1162.001). If the spike confirms §3, a successor ADR would record "declared sources; `app.ts` only for what they cannot do; Rust crate as fallback". The single `colors.toml` parser in `theme.py` and the `theme-set` → `POST /theme/reload` path stay unchanged under every seam.

---

## 8. Open questions for the spike ([#77](https://github.com/kuangche-james/uncharted-xo/issues/77))

1. **Declared-source-only app on Linux:** does an app with `app.contract` and no `app.ts` or `data/` build and run under `host/linux` on Hyprland? Confirm that the binary has no Hermes linked: `nm` or `ldd` shows no Hermes, and `setup --check --platform linux` marks the Hermes row "not linked by this app".
2. **Production build:** build `--release` (production trust) and confirm `GET http://127.0.0.1:8787/kpi` is admitted with no grant line and the Writer logs the request. Also confirm `net.fetch local-network development` is refused by the production bake, to check §2's reading.
3. **`POST /filter`:** `send` with `district = none` arrives as `{"district": null, "layer": "…"}` with `Content-Type: application/json`. A 400 from the Writer shows as `failed(filtered)` with `error`, and `refreshes k` re-asks `/kpi`.
4. **Timer:** `task … every(15000, tick)` with `refresh k` issues one request per interval and keeps going while the window is unfocused or tiled away. Watch whether a hidden window pauses it.
5. **Theme reload:** after `POST /theme/reload`, does `with k.state.theme_version` re-ask `/theme` on the next tick, with no stale GET cache hit? If not, fall back to `refresh palette` in `tick`.
6. **Runtime colours:** `background-color=palette.background` with Omarchy hex strings repaints on a theme change. Note what an unparseable string does.
7. **If the spike falls back to Hermes:** run `bun scripts/exact.mjs setup` on the VM. Record the `~/.cargo/hermes-lean-sys/hermes-vanilla-d412d3bd8512-v7/<digest>` install and the Arch glibc and GCC versions next to the 2.36 / 3.4.29 floors, and confirm `hermesc` runs.

---

## Primary Sources

All at `expo/exact@e525fdb8735f6fc44e4e97eb7c538ee1a2301853`:

- Grants: [grants/src/lib.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/lib.rs), [grants/src/local.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/grants/src/local.rs), [vendor/ibex/crates/ibex2/src/grant.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/ibex2/src/grant.rs), [bake/src/reach.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/bake/src/reach.rs)
- Declared sources: [contract/lower/src/fetches.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/contract/lower/src/fetches.rs), [runner/src/runner/fetches.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/runner/fetches.rs), [runner/src/grants.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/runner/src/grants.rs), [bake/src/compat.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/bake/src/compat.rs), [host/painted/src/delivery.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/painted/src/delivery.rs), [host/executor/src/cache.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/host/executor/src/cache.rs), [js/value/src/lib.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/js/value/src/lib.rs), [docs/recipes/declared-source.md](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/recipes/declared-source.md)
- Hermes: [vendor/ibex/crates/hermes-lean-sys/build_support.rs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/vendor/ibex/crates/hermes-lean-sys/build_support.rs), [scripts/exact.mjs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/exact.mjs), [scripts/app.mjs](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/scripts/app.mjs); the release asset `hermes-vanilla-x86_64-unknown-linux-gnu.tar.gz` of `expo/ibex2` tag `hermes-vanilla-d412d3bd8512-v7` (inspected with `objdump -T` / `readelf -d`)
- Reference docs: [docs/reference.md](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/reference.md) ("Local network", `net.fetch` grammar, "Rust data sources"), [docs/contract-grammar.md](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-grammar.md) (tasks, `with`), [docs/contract-for-agents.md](https://github.com/expo/exact/blob/e525fdb8735f6fc44e4e97eb7c538ee1a2301853/docs/contract-for-agents.md) ("Declared sources", runtime colours)
- This repo: `analytics/src/analytics/engine.py` (`dispatch_http`, `serve_http`, `HudReadout`, `SurfaceState`), `analytics/src/analytics/theme.py` (`ThemePalette`), [ADR 0004](../adr/0004-hermes-http-seam-with-rust-fallback.md)
