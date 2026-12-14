# PROTOTYPE: 3-zone HUD layouts (#80), throwaway

Answers [#80](https://github.com/kuangche-james/uncharted-xo/issues/80) (map [#73](https://github.com/kuangche-james/uncharted-xo/issues/73)): what the HUD should look like at half the VM screen. **Not `exact-app/`. Do not merge.** The decision lands in #80's resolution comment; the real HUD is written fresh from it.

## What it is

`app.contract` draws the three zones in three layouts, on the seam decided in [#79](https://github.com/kuangche-james/uncharted-xo/issues/79): declared sources only (`kpi()`, `theme(version)`, POST `setFilter`), no `app.ts`, an empty Rust data crate (`data/`), a 5 s `every` timer.

| Layout | Zone 1 (KPIs) | Zone 2 (top 8 + trend) | Zone 3 (controls) |
|---|---|---|---|
| A · Stacked bands | 4 tiles in a row | full-width `StatBar`-style rows, then a bar strip | layer chips + Refresh, then 13 district chips wrapping, at the bottom |
| B · Control rail | 2 × 2 grid | bar strip (110 px), then compact inline rows | left rail: 3 layers, All + 12 districts, Refresh at its foot |
| C · Glance | one hero number for the active layer + one text line | inline SVG `polyline` line, then 8 columns | layer tabs on top, districts as one horizontally scrolling strip |

The pink pill at the bottom is the prototype's switcher, not part of any design.

## How the screenshots were made (2026-12-14, agent sandbox)

- `rig/mkroot.sh`: an Arch root from the bootstrap tarball (chroot), with Exact's packages plus `sway`, `grim`, `noto-fonts-cjk`.
- `rig/exact-setup.sh`: `expo/exact@e525fdb` and `exact setup` (CHROME=/usr/bin/chromium), as `arch`.
- The real Writer ran on the host on the committed fixtures: `--once --fixtures --backfill-demo 90`, then `--serve --fixtures`, with `tokyo-night`'s `colors.toml`. Arch's Python 3.14 is outside `requires-python`, and the sandbox can't download uv's Python, hence the host.
- `rig/sway-up.sh` + `rig/sway.config`: headless sway with one 960×1080 output, standing in for one Hyprland half tile (Hyprland needs a DRM device; the QEMU rig from #77 was not rebuilt). tiny-skia (`EXACT_PAINTER=cpu`), Noto CJK from fontconfig.
- `rig/shoot-all.sh`: per layout, a dev build with that layout first, then three Surface States set by `POST /filter` (and the theme by swapping `colors.toml` + `POST /theme/reload`): All/YouBike on tokyo-night, 中正區/Parking on tokyo-night, 大安區/AirBox on catppuccin-latte. `shots/contact-sheet.png` has all nine.

Neither the virtual keyboard (`wtype`) nor sway's seat cursor reached the window in headless sway, so layouts were switched by rebuilding, not by the pill.

## Data caveats

- The trend's left part is `--backfill-demo` noise, and its flat tail is the same fixture captured every minute. Live data will look different.
- 大安區's AirBox series is all zeros in the fixtures, so its trend is flat.

## Q2 follow-up: a line through all 1,440 snapshots (layout B)

The owner chose an SVG `polyline` through every snapshot. `rig/kpi1440.py` sits on `:8787` in front of the Writer (moved to `:8788`) and stretches `/kpi`'s sparkline to 1,440 points, a full 24h at 60 s (the backfill is 5-minute spaced, so it tops out at 288). `rig/measure.sh` runs layout B for 60 s at the 5 s refresh, once with the line and once with the 60-bar strip:

| Trend | CPU over 60 s | RSS |
|---|---|---|
| SVG line, 1,440 points | 0.4% | 66 MB |
| bar strip, 60 sampled | 0.3% | 66 MB |

Sandbox CPU, tiny-skia, headless sway. The VM's CPU is slower (about 1.5–2.5×, *estimate*), so expect about 1% there. Shot: `shots/B-trend-line-true.png` (the stretched series repeats, so its shape is synthetic).
