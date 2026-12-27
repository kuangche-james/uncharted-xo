# M5 · HUD and Workbench verified together

[Issue #243](https://github.com/kuangche-james/uncharted-xo/issues/243) · [Spec #223](https://github.com/kuangche-james/uncharted-xo/issues/223) · [Tests](../../../analytics/tests/test_surfaces_agree.py) · [Application code tested](https://github.com/kuangche-james/uncharted-xo/commit/93894092d01a0c664b79b957e051a81ef44aedcc)

On 2026-12-27 both Surfaces gave the same answers on freshness, location and District for one set of recorded Feeds. No application code changed. They also agreed on the live Feeds that day. Two gaps in the AirBox labels remain open.

## Repeatable check

`test_surfaces_agree.py` sends the committed Feed payloads through a live Writer, then compares the `GET /kpi` body the HUD draws with what the Workbench app renders: its header, map, table, bars and trend. The values each fix decides are literals, so both Surfaces agreeing on a wrong one still fails. District humidity and the other Districts are only compared between the Surfaces.

```bash
cd analytics && uv sync --locked && uv run pytest tests/test_surfaces_agree.py
```

It is offline and runs in the required `analytics` check. All 13 cases passed, in the session and [in CI](https://github.com/kuangche-james/uncharted-xo/actions/runs/52083501717/job/161045499811).

| Fix | Same answer on both Surfaces | With the fix undone |
| --- | --- | --- |
| [#183](https://github.com/kuangche-james/uncharted-xo/issues/183) old Feeds ([PR 307](https://github.com/kuangche-james/uncharted-xo/pull/307)) | Parking “old 2026-10-19” and AirBox “old 2026-09-01”, rows kept. YouBike is current at exactly one hour and old one second later. A missing or malformed time reads “time unknown”. A future time, a fixture run and a snapshot stored without a Feed time get no tag. | No age limit: 3 cases fail. Missing time ignored: 2. Taipei time read as UTC: 1. |
| [#192](https://github.com/kuangche-james/uncharted-xo/issues/192) New Taipei sensors ([PR 308](https://github.com/kuangche-james/uncharted-xo/pull/308)) | 26 Air Sensors, citywide PM2.5 of 51/26 (about 2.0), 南港區 0.0 and 萬華區 1.0, in the map, table, bars and trend. | 2 cases fail |
| [#193](https://github.com/kuangche-james/uncharted-xo/issues/193) campus stations ([PR 310](https://github.com/kuangche-james/uncharted-xo/pull/310)) | 74 Bike Stations, each once; the twelve Districts add up to the city's 951 bikes. A `臺大公館校區` station counts in 大安區 and an unfamiliar label in 北投區, filters and trends included. | 1 case fails |

Breaking one Surface alone fails too: a Workbench header without the dates (5 cases), or a trend that ignores the selected District in the Workbench (2) or the HUD (2).

## The drawn Surfaces, one run

The real HUD (Exact at `exact.pin`, in the Arch root) and the Workbench (in Chromium) read one Writer serving the same payloads. [`hud.test.contract`](surfaces/hud.test.contract) passed, and `exact-app/scripts/check.sh` passed 14 of 14 before it.

| | HUD | Workbench |
| --- | --- | --- |
| YouBike | [951 bikes, 大安區 43%, both old dates](surfaces/hud-youbike.png) | [the same dates and bars](surfaces/workbench-youbike.png) |
| AirBox | [2 µg/m³, 萬華區 1, 南港區 0](surfaces/hud-airbox.png) | [the same bars](surfaces/workbench-airbox.png) |

To repeat it in a cloud session ([what the Arch root needs](../../../tools/cloud/README.md#where-the-arch-checks-run)), work in a throwaway clone, from its root:

1. Run `sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh`, which builds Exact (about 10 minutes the first time).
2. Start the Writer and leave it running. The chroot shares its port:
   `cd analytics && PYTHONPATH=tests uv run python ../docs/evidence/m5/surfaces/replay.py /tmp/replay-data`
3. Draw the HUD:
   `cp docs/evidence/m5/surfaces/hud.test.contract exact-app/app.test.contract && sudo exact-app/scripts/sandbox-root.sh sh -c 'cd exact-app && EXACT=/root/exact bun exact.mjs test linux'`
4. Open the Workbench on the same folder, at <http://127.0.0.1:2718>. It follows the selected Layer, so for AirBox run `curl -d '{"layer":"AirBox"}' http://127.0.0.1:8787/filter`:
   `cd analytics && TAIPEI_PULSE_DATA_DIR=/tmp/replay-data uv run marimo run src/analytics/workbench.py --host 127.0.0.1 --port 2718`

For another run, stop the Writer and start again at step 2 with a new folder.

District names need `noto-fonts-cjk` in the Arch root, or they show as boxes.

## Live observations

Single readings on 2026-12-27, not regression results. At 08:54 UTC a Writer captured the live Feeds three times within 20 seconds, and both Surfaces were read as in the tests.

| Feed | Seen | Both Surfaces |
| --- | --- | --- |
| YouBike | Updated 16:53:52 Taipei time, under a minute old. 1,836 stations; 65 carry `臺大公館校區`, the only label that isn't a District. | No tag. 1,818 active stations, each once, and 21,765 bikes. |
| Parking | Still frozen at 2026-10-19 10:26 Taipei time | “old 2026-10-19”. 1,106 lots and 48,404 open spaces. |
| AirBox | Still frozen at 2026-09-01T16:11:03Z. 462 records; of the 93 inside the bounds, 64 are `taipei`, 26 `new_taipei` and 3 carry another value. | “old 2026-09-01”. 64 sensors, PM2.5 1.14. |

For every Layer the top-eight values and the trend matched, the twelve Districts added up to the city, and each District filter gave the same count and trend.

## Unresolved live-data gaps

- **Two live sensors labelled `taipei` appear to be in New Taipei** ([#325](https://github.com/kuangche-james/uncharted-xo/issues/325)). They are two of 萬華區's four. One is that District's only sensor in the fixture, so its 1.0 above is the right result for the Feed's label, not proof of a reading inside 萬華區.
- **At least one sensor in Taipei is dropped.** The Feed labels `08BEAC0287E2` (25.0623, 121.5824) `taichuang` ([research note](../../research/polars-marimo-taipei-viz.md)).

Parking and AirBox stay old until [#201](https://github.com/kuangche-james/uncharted-xo/issues/201) replaces them.

## Limits

- The recorded YouBike payload has only official Districts and one old date. The test sets its time and adds two made-up stations, one at a campus position.
- The nearest centre is an approximation, so a station near a border can land in the neighbouring District.
- The HUD draws eight Districts. The sums over all twelve come from the Workbench.
- The drawn run was headless, not on the VM's Hyprland desktop.
