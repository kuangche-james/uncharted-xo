# Analytics Module Design (`analytics/`)

> **Pattern:** Recommended Hybrid — synchronous deep **Module** (`PulseEngine`) with 2 smart constructors, `watch_paths`, 5 entry points, the Writer's `retry_fallback_theme`, `acknowledge` and `acknowledgements` (ADR-0006), and `close`, flanked by exactly 2 real **Seams** (`LayerSource` and HTTP transport).

---

## 1. Design Summary

- **Deep Module (`PulseEngine`):** Hides Polars LazyFrame execution, TWD97→WGS84 projection, missing and `-9` sentinel count filtering, nearest-centroid **District** mapping, cross-district **Spatial Anomaly** z-scores, 24h rolling Parquet compaction, atomic `os.replace()` swaps, per-**Layer** fallback, and Omarchy `Theme Palette` loading behind a compact, synchronous **Interface**.
- **Zero `async` coloring & minimal dependencies:** Concurrency across the 3 municipal feeds is hidden inside `HttpxTaipeiSource` / `capture_snapshot`, and the loopback HTTP **Adapter** uses stdlib `ThreadingHTTPServer`. Dependencies stay strictly `polars`, `marimo`, `altair`, `httpx`, `pytest`, and `ruff`.
- **Two real Seams, zero speculative ports:** Every **Seam** in `analytics/` has at least two real **Adapters**. Local files (`taipei_pulse.parquet`, `surface_state.json`, `surface_log.jsonl`, `colors.toml`) are parameterized via `PulseConfig` paths and verified against real files in `pytest` `tmp_path`.

---

## 2. Core Domain Types & Unified Schema (PR 1 — `analytics/theme.py`, `analytics/transforms.py`)

### Canonical Types & Constants (`analytics/transforms.py`, `analytics/theme.py`)

```python
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import polars as pl

type Layer = Literal["YouBike", "Parking", "AirBox"]
type District = Literal[
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
]

TAIPEI_DISTRICTS: tuple[District, ...] = (
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
)

# Static WGS84 (lat, lon) centroids for assigning Air Sensors and Bike Stations without an official District
TAIPEI_DISTRICT_CENTROIDS: dict[District, tuple[float, float]] = {
    "中正區": (25.0324, 121.5183),
    "大同區": (25.0631, 121.5133),
    "中山區": (25.0697, 121.5382),
    "松山區": (25.0598, 121.5579),
    "大安區": (25.0267, 121.5436),
    "萬華區": (25.0295, 121.4970),
    "信義區": (25.0306, 121.5720),
    "士林區": (25.1029, 121.5249),
    "北投區": (25.1324, 121.5014),
    "內湖區": (25.0836, 121.5906),
    "南港區": (25.0553, 121.6170),
    "文山區": (24.9897, 121.5705),
}

WGS84_LAT_BOUNDS: tuple[float, float] = (24.95, 25.22)
WGS84_LON_BOUNDS: tuple[float, float] = (121.45, 121.67)

PULSE_SCHEMA: dict[str, pl.DataType] = {
    "captured_at": pl.Datetime("us", "UTC"),
    "layer": pl.Enum(["YouBike", "Parking", "AirBox"]),
    "entity_id": pl.String,
    "name": pl.String,
    "district": pl.String,
    "lat": pl.Float64,
    "lon": pl.Float64,
    "capacity": pl.Int32,              # Bike Station docks or Parking Lot spaces; null for Air Sensor
    "available": pl.Int32,             # Rentable bikes or open spaces; null for Air Sensor
    "bike_fill": pl.Float64,           # Bike Fill (0..1); null outside YouBike
    "station_stress": pl.Boolean,      # Station Stress (bike_fill <= 0.10 or >= 0.90)
    "parking_saturation": pl.Float64,  # Parking Saturation (1 - available/capacity, 0..1)
    "pm25": pl.Float64,                # Air Sensor PM2.5; null outside AirBox
    "temp_c": pl.Float64,
    "humidity_pct": pl.Float64,
    "is_fallback": pl.Boolean,
    "is_synthetic": pl.Boolean,
    "origin": pl.Enum(["live", "last_good", "fixture"]),  # Layer Origin, set by PulseEngine after
                                       # parsing (parsers leave it null); null in files stored before #17
    "feed_at": pl.Datetime("us", "UTC"),  # one Feed time per Layer
    "feed_time_missing": pl.Boolean,      # true for missing/unreadable time, null before #183
}

LAYERS: tuple[Layer, ...] = ("YouBike", "Parking", "AirBox")
type SourceOrigin = Literal["live", "last_good", "fixture", "empty"]
STORED_ORIGINS: tuple[SourceOrigin, ...] = ("live", "last_good", "fixture")  # an `empty` Layer stores no rows

# The one Layer table: everything that differs between Layers, from Feed to chart title. It lives here,
# beside the parsers it names, so the engine's LayerSources and the Workbench read one source (#18).
type LayerParser = Callable[[bytes, bytes | None, datetime, bool, SourceOrigin], pl.DataFrame]  # (primary, secondary, captured_at, is_fallback, origin)

@dataclass(frozen=True, slots=True)
class LayerSpec:
    fixture: str                       # e.g. "youbike_immediate.json"
    feed_zone: timezone                # local date on both Surfaces
    url: str                           # live Feed
    parse: LayerParser                 # (primary, secondary, captured_at, is_fallback, origin) -> Pulse Snapshot rows
    entity_metric: str                 # Pulse Snapshot column measuring one Entity: bike_fill / parking_saturation / pm25
    entity_title: str
    district_metric: str               # District Pulse column scored for Spatial Anomaly: rebalancing_urgency / parking_saturation / avg_pm25
    district_title: str
    history_metric: pl.Expr            # the District metric, aggregated over rows of this Layer only
    secondary_fixture: str | None = None  # TCMSV Parking metadata; None for YouBike / AirBox
    secondary_url: str | None = None

LAYER_TABLE: dict[Layer, LayerSpec] = {...}  # one entry per Layer
```

### Pure In-Process Interfaces (PR 1)

```python
# analytics/theme.py
@dataclass(frozen=True, slots=True)
class ThemePalette:
    name: str
    background: str
    foreground: str
    accent: str
    muted: str
    alert: str
    ansi: tuple[str, ...]  # ANSI order from Omarchy's semantic keys: dark_background, red, green, yellow, blue, magenta, cyan, foreground
    is_fallback: bool

    def apply_altair_theme(self) -> str: ...  # registers & enables Altair theme, returns theme name

def load_theme_palette(theme_path: Path | None = None) -> ThemePalette: ...
```

```python
# analytics/transforms.py
def parse_youbike(raw_json: bytes, captured_at: datetime, *, is_fallback: bool = False, live: bool = False) -> pl.DataFrame: ...
def load_feed(raw_json: bytes, *, record_depth: int) -> Any: ...  # Feed JSON; an integer over 640 characters reads as an infinity, a record nested over 64 levels as None
def parking_lots(meta_json: bytes) -> pl.DataFrame: ...  # usable TCMSV metadata lots, one row each
def parse_parking(
    avail_json: bytes,
    meta_json: bytes,
    captured_at: datetime,
    *,
    is_fallback: bool = False,
) -> pl.DataFrame: ...
def parse_airbox(raw: bytes, captured_at: datetime, *, is_fallback: bool = False, live: bool = False) -> pl.DataFrame: ...
# Transparently accepts either plain UTF-8 JSON (live last-all-airbox.json) or gzipped JSON (raw[:2] == b"\x1f\x8b" offline fixture)
def assemble_pulse_snapshot(frames: Sequence[pl.DataFrame]) -> pl.DataFrame: ...
def summarize_district_pulses(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
) -> pl.DataFrame: ...
def query_latest_entities(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
    brushed_ids: Sequence[str] | None = None,
) -> pl.DataFrame: ...
def query_temporal_series(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
) -> pl.DataFrame: ...  # leaves out snapshots whose active Layer fell back; --backfill-demo points always plot
def count_live_snapshots(pulse_lf: pl.LazyFrame, *, active_layer: Layer) -> int: ...  # citywide, not synthetic, not from a fallback
def synthesize_demo_backfill(
    base_snapshot: pl.DataFrame,
    *,
    snapshots: int = 12,
    interval_minutes: int = 5,
) -> pl.DataFrame: ...
```

---

## 3. Orchestration Module & Real Seams (PR 2 — `analytics/engine.py`)

### Value Types, Sentinel & Driven Seam

```python
from collections.abc import Callable
from enum import Enum, auto
from threading import Event
from typing import Protocol

# SourceOrigin (Layer Origin) is defined in transforms.py beside STORED_ORIGINS and imported here:
# type SourceOrigin = Literal["live", "last_good", "fixture", "empty"]

class _Unset(Enum):
    UNSET = auto()

UNSET = _Unset.UNSET
type Unset = Literal[_Unset.UNSET]

@dataclass(frozen=True, slots=True)
class RawLayerPayload:
    layer: Layer
    primary: bytes
    secondary: bytes | None = None  # TCMSV Parking metadata JSON; None for YouBike / AirBox

class LayerSource(Protocol):
    """Driven Seam backed by two real Adapters, HttpxTaipeiSource and FixtureLayerSource;
    a read-only engine holds a no-op source that refuses to fetch."""

    def fetch_layer(self, layer: Layer) -> RawLayerPayload: ...

    def reject(self, layer: Layer) -> None:
        """The engine found no usable rows in the payload `fetch_layer` just gave for `layer`
        (parse raised or returned no rows); HttpxTaipeiSource drops its cached Parking
        metadata so the next capture refetches it (#53). The other sources do nothing."""

@dataclass(frozen=True, slots=True)
class PulseConfig:
    data_dir: Path = Path("data")
    fixtures_dir: Path = PACKAGE_FIXTURES_DIR  # the package's committed fixtures
    theme_path: Path | None = None  # None: Omarchy's active theme (~/.local/state/omarchy/current/theme/colors.toml)
    retention_hours: int = 24

@dataclass(frozen=True, slots=True)
class SurfaceState:
    district: District | None
    layer: Layer
    theme_version: int
    updated_at: datetime
    # Minted afresh by the Writer on every Surface Commit (ADR-0006); "" only in memory before
    # a Writer's first commit, or when read from an older Writer's file. The HUD ignores it.
    state_id: str = ""

    @classmethod
    def default(cls, updated_at: datetime) -> SurfaceState: ...  # all of Taipei, YouBike, theme_version 0
    def to_json(self) -> str: ...
    @classmethod
    def from_json(cls, raw: bytes) -> SurfaceState: ...  # raises ValueError if it isn't a whole Surface State

def utc_now() -> datetime: ...  # the default clock of PulseEngine
def seconds_since_boot() -> float: ...  # the default clock of HttpxTaipeiSource

@dataclass(frozen=True, slots=True)
class DistrictPulse:
    district: District
    rebalancing_urgency: float | None
    parking_saturation: float | None
    avg_pm25: float | None
    avg_temp_c: float | None
    avg_humidity_pct: float | None
    spatial_anomaly: float
    active_entities: int

@dataclass(frozen=True, slots=True)
class SnapshotReport:
    captured_at: datetime
    snapshot_count: int
    origins: dict[Layer, SourceOrigin]
    entity_counts: dict[Layer, int]
    polars_ms: float                         # each Layer's parse time, summed, plus storing; fetch time excluded

@dataclass(frozen=True, slots=True)
class HudReadout:
    captured_at: datetime | None
    snapshot_count: int
    live_snapshot_count: int                 # non-synthetic snapshots whose active Layer is not from a fallback (the HUD's n/3)
    has_temporal_history: bool               # True iff the sparkline has >= 3 points: live ones plus --backfill-demo ones
    state: SurfaceState
    citywide_bikes: int
    citywide_open_parking: int
    citywide_avg_pm25: float | None
    citywide_avg_temp_c: float | None
    top_districts: tuple[DistrictPulse, ...]  # up to 8 Districts by active Layer metric, ties by District name
    sparkline: tuple[float, ...]             # empty while has_temporal_history is False; skips snapshots whose active Layer fell back
    degraded_layers: tuple[Layer, ...]
    layer_origins: dict[Layer, SourceOrigin | None]  # newest snapshot; `empty` when a Layer stored no rows, None if stored before #17
    layer_tags: dict[Layer, str | None]  # warning for each Degraded Layer, otherwise None
    polars_ms: float

@dataclass(frozen=True, slots=True)
class WorkbenchView:
    captured_at: datetime | None
    state: SurfaceState
    palette: ThemePalette
    entities: pl.DataFrame
    district_pulses: pl.DataFrame
    history: pl.DataFrame | None             # None while it would have < 3 points
    snapshot_count: int
    live_snapshot_count: int                 # as in HudReadout, for state.layer
    degraded_layers: tuple[Layer, ...]
    layer_origins: dict[Layer, SourceOrigin | None]  # as in HudReadout
    layer_tags: dict[Layer, str | None]  # as in HudReadout
    polars_ms: float
    layer_display: LayerDisplay              # entity/district metric columns and chart titles for state.layer
    map_bounds: tuple[Bounds, Bounds]        # ((lat_min, lat_max), (lon_min, lon_max)): Taipei City

@dataclass(frozen=True, slots=True)
class LayerDisplay:
    entity_metric: str
    entity_title: str
    district_metric: str
    district_title: str

    @classmethod
    def of(cls, layer: Layer) -> LayerDisplay: ...  # copied from LAYER_TABLE[layer]

type Bounds = tuple[float, float]
MAP_BOUNDS: tuple[Bounds, Bounds] = (WGS84_LAT_BOUNDS, WGS84_LON_BOUNDS)

@dataclass(frozen=True, slots=True)
class StateUpdate:
    state: SurfaceState
    palette: ThemePalette

@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: dict[str, object]
```

### Deep Module & Driving Seam (`PulseEngine`, `dispatch_http`, `serve_http`)

```python
class PulseEngine:
    @classmethod
    def open(
        cls,
        *,
        config: PulseConfig = PulseConfig(),
        source: LayerSource | None = None,
        clock: Callable[[], datetime] | None = None,
        read_only: bool = False,  # readers such as the Workbench never write data_dir
    ) -> PulseEngine: ...

    @classmethod
    def from_fixtures(
        cls,
        data_dir: Path,
        *,
        fixtures_dir: Path = PACKAGE_FIXTURES_DIR,
        theme_path: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> PulseEngine: ...

    @property
    def watch_paths(self) -> tuple[Path, Path]: ...  # (taipei_pulse.parquet, surface_state.json)

    def close(self) -> None: ...  # releases the writer lock (a writer holds it until then)

    # 5 public entry points; three more methods, Writer only, follow them
    def capture_snapshot(
        self,
        *,
        now: datetime | None = None,
        backfill_demo: int = 0,
    ) -> SnapshotReport: ...

    def hud_readout(self) -> HudReadout: ...

    def workbench_view(
        self,
        *,
        brushed_ids: Sequence[str] | None = None,
        all_districts: bool = False,
    ) -> WorkbenchView: ...

    def set_state(
        self,
        *,
        district: District | None | Unset = UNSET,
        layer: Layer | Unset = UNSET,
        reload_theme: bool = False,
    ) -> StateUpdate: ...

    def theme(self) -> ThemePalette: ...

    # Writer only: while on the Tokyo Night fallback, re-read colors.toml and, once it loads,
    # publish a theme_version bump. run_poller calls it every interval.
    def retry_fallback_theme(self) -> StateUpdate | None: ...

    # Writer only (ADR-0006): record a Workbench Session's Acknowledgement, received now on the
    # Writer's clock. True for the first per (state_id, session_id), False (writing nothing)
    # for a repeat; ValueError for a session_id that is empty or over 64 characters;
    # UnknownStateIdError (a LookupError) for a state_id this Writer never committed.
    def acknowledge(self, state_id: str, session_id: str, applied_at: datetime) -> bool: ...
    def acknowledgements(self) -> list[dict[str, str]]: ...  # every first Acknowledgement, oldest first

# A writer engine (not read_only) raises WriterLockedError if another process holds
# <data_dir>/.writer.lock; see §7.

# Driving Seam: 2 real Adapters (in-memory dispatcher for pytest, loopback TCP server for HUD)
def dispatch_http(engine: PulseEngine, method: str, path: str, body: bytes = b"") -> HttpResponse: ...
def serve_http(
    engine: PulseEngine, *, host: str = "127.0.0.1", port: int = 8787, halt: Event | None = None
) -> None: ...  # blocks until halt is set
def run_poller(engine: PulseEngine, *, interval_seconds: float = 60.0, halt: Event | None = None) -> None: ...
# History activates at TEMPORAL_HISTORY_MIN_SNAPSHOTS = 3. CLI: `python -m analytics.poller`
# (analytics/poller.py: --serve, --port, --once, --fixtures, --interval, --data-dir, --backfill-demo;
# --data-dir defaults to $TAIPEI_PULSE_DATA_DIR, else data).
```

### Driving Adapter Route Mapping (`dispatch_http` / `serve_http`)

| Route | Underlying `PulseEngine` Call | Notes |
| :--- | :--- | :--- |
| All routes via `serve_http` | Checked before dispatch | Any `Transfer-Encoding` (including chunked, even with `Content-Length`) or an incomplete body (EOF before `Content-Length` bytes) gets `400` with a JSON `error`. A declared length over 16 KiB without `Transfer-Encoding` gets `413`. Neither changes the **Surface State** or **Surface Log**. With neither header or just `Content-Length: 0`, the body is empty. Responses are UTF-8 JSON; half a surrogate pair repeated from a request is sent as its `\ud800`-style escape (#450). |
| `GET /kpi` | `engine.hud_readout()` | Returns serialized `HudReadout` JSON for **HUD**; its `state` carries `state_id`, which the HUD ignores |
| `POST /filter` | `engine.set_state(district=..., layer=...)` | Validates **District** / **Layer** (`400` on invalid input). Every successful call, even with an empty body, is a new **Surface Commit** whose `state_id` the response's `state` carries |
| `GET /theme` | `engine.theme()` | Returns serialized **Theme Palette** tokens |
| `POST /theme/reload` | `engine.set_state(reload_theme=True)` | Accepts an empty body from the `theme-set` hook. Re-reads `colors.toml` and bumps `theme_version` in `surface_state.json`. The response's `state` carries the new **Surface Commit**'s `state_id` |
| `POST /ack` | `engine.acknowledge(state_id, session_id, applied_at)` | Body `{state_id, session_id, applied_at}`, all strings. `200 {"first": true}` for a first **Acknowledgement**, `200 {"first": false}` (writing nothing) for a repeat; `404` for an unknown `state_id`; `400` for a body that isn't a JSON object, a missing or non-string field, a `session_id` that is empty or over 64 characters, or an `applied_at` that isn't an ISO 8601 time with a UTC offset. `404` and `400` write nothing |
| `GET /acks` | `engine.acknowledgements()` | `{"acks": [{state_id, session_id, applied_at, received_at}, ...]}`, every first **Acknowledgement**, reloaded from the **Surface Log** after a restart |

### Surface Log & Commit Verdict (`analytics/surface_log.py`, ADR-0006)

```python
SURFACE_LOG_FILENAME = "surface_log.jsonl"  # in data_dir, beside surface_state.json
LATE_BUDGET = timedelta(seconds=5)
type Cause = Literal["filter", "theme", "writer_start", "theme_recovered"]
type Verdict = Literal["confirmed", "late", "superseded", "missing"]

class SurfaceLog:  # the Writer's handle; PulseEngine opens it, nothing else writes the file
    @classmethod
    def open(cls, path: Path) -> SurfaceLog: ...  # cuts a torn last line, reloads commits and first acks
    def append_commit(self, state_id: str, cause: Cause, state: dict[str, object]) -> None: ...
    def append_published(self, state_id: str) -> None: ...
    def append_unpublished(self, state_id: str) -> None: ...
    def record_ack(self, state_id: str, session_id: str, applied_at: datetime, received_at: datetime) -> bool: ...
    def acks(self) -> list[dict[str, str]]: ...

@dataclass(frozen=True, slots=True)
class CommitVerdict:
    state_id: str
    cause: Cause
    updated_at: datetime  # the commit's time, on the Writer's clock
    verdict: Verdict | None  # None: pending, unacknowledged and not yet 5 s old
    first_ack_at: datetime | None  # received_at of the first counted Acknowledgement

def read_lines(path: Path) -> Iterator[dict[str, object]]: ...  # whole lines only; [] if missing
def read_ack(line: dict[str, object]) -> tuple[str, datetime]: ...  # state_id, received_at; raises if the line can't count
def commit_verdicts(
    log_path: Path, *, now: datetime | None = None, session_id: str | None = None
) -> list[CommitVerdict]: ...  # every Surface Commit, in log order
def main(argv: Sequence[str] | None = None) -> int: ...  # python -m analytics.surface_log wait
```

- **Lines** (one JSON object each, `ensure_ascii=False`): `{"kind": "commit", "state_id", "cause", "state"}`, where `state` is the published Surface State with `updated_at` and `state_id`; `{"kind": "published", "state_id"}`; `{"kind": "unpublished", "state_id"}`; `{"kind": "ack", "state_id", "session_id", "applied_at", "received_at"}` (Workbench and Writer clocks).
- **Writer side:** `PulseEngine` logs each Surface Commit under its state lock, *before* publishing `surface_state.json`, then appends `published` once the publish succeeds (not fsynced, to keep `set_state` under 5 ms: a power-off can only lose it, which leaves that commit superseding nothing, and the next fsynced line flushes it); if the publish raises, it appends `unpublished` and re-raises the publish error. If the `published` append itself fails, the Writer logs it and carries on with the new state, which then supersedes nothing. The first append in each process fsyncs the data folder too, so the file's name survives a power-off even if an earlier process created it and died first. On reload, only the first `ack` line per (`state_id`, `session_id`) counts. `POST /ack` also takes the state lock, so no Acknowledgement is written after `close()`. A Writer that finds a line it can't read when reloading logs a warning and skips it rather than refusing to start; `commit_verdicts` skips it the same way, and also skips a line whose timestamp has no UTC offset, since it can't be compared with the others. Each append is one `os.write` of a whole line to a file opened `O_APPEND`, then `fsync` (all but `published`), serialized by `SurfaceLog`'s own lock. At start, `SurfaceLog.open` truncates any bytes after the last newline, then reloads the committed `state_id`s and first Acknowledgements.
- **Commit Verdict**, on the Writer's clock: `unpublished` commits are *missing* at once. Otherwise a commit is *superseded* if the next commit after it with a `published` line came `<= 5 s` after its `updated_at` and before its first counted Acknowledgement, unless a `writer_start` commit comes first (supersession never reaches back across a Writer start; a `writer_start` commit can itself be superseded). Only a `published` line says a commit landed: one with no outcome line (the Writer died, or both the publish and its `unpublished` append failed) supersedes nothing and is never superseded. The Writer holds its state lock from a commit's line through its outcome line, and every other append takes that lock too, so while the next commit is the log's last line, and could still supersede (it is inside the 5 s and before the first counted Acknowledgement), its outcome may still come and the earlier commit stays pending, for at most 5 s past that commit's `updated_at`; after that its outcome counts as lost. Otherwise *confirmed* if its first counted Acknowledgement's `received_at` is `<= 5 s` after `updated_at`, *late* if later, *missing* once `now` is more than 5 s past `updated_at` with none, and pending (`None`) before that. A *missing* commit can still turn *late* if an Acknowledgement arrives afterwards. With `session_id`, only that Workbench Session's Acknowledgements count. Commits are logged in time order, so only the next published one needs checking.
- **CLI:** `python -m analytics.surface_log wait --state-id ID [--session-id S] [--data-dir D] [--timeout SECONDS]` (`--data-dir` defaults to `$TAIPEI_PULSE_DATA_DIR`, else `data`) polls every 0.2 s until the commit has a verdict, which takes about 5 s at most when the Writer and the caller share a clock, prints it, and exits `0` for *confirmed* or *superseded*, `1` for *late* or *missing*, `3` if it is still pending at the deadline (default 30 s), and `4` at once if the log holds no such commit (`2` stays argparse's, for a usage error).


### End-to-end driver test (`analytics/e2e.py`, #134)

M4's cross-surface check, decided on [#123](https://github.com/kuangche-james/uncharted-xo/issues/123): it drives the HUD through Exact's agent drive, reads `data/` without writing it, and judges each of its own Surface Commits with `commit_verdicts` in-process.

```python
def main(argv: Sequence[str] | None = None) -> int: ...  # python -m analytics.e2e
# --exact-dir (EXACT for exact.mjs), --app-dir (default: exact-app/), --data-dir ($TAIPEI_PULSE_DATA_DIR,
# else data), --writer-url (http://127.0.0.1:8787), --session-id, --out-dir, --agent-cmd (tests)
```

- **Drive:** `bun exact.mjs agent linux --stdin --json --size 960x1080 --storage e2e-<12 hex> --reset-storage` in `--app-dir`, one op line in and one JSON line out (a `{"error"}` answer fails the step). The named store is new each run, and it and its lock are deleted on exit (`$XDG_CACHE_HOME/exact/*/agent/<name>` and `~/.cache/exact/agent-store-locks/*/*/*/<name>` at the pin). The first op may wait up to 600 s, because the drive builds a stale app first; later ones wait 60 s.
- **Flow:** save the Surface State's selection; reset to YouBike / All Taipei through `POST /filter` if it is elsewhere, wait for that commit's verdict (it is a `filter` commit, so *late* or *missing* fails), then `clock +5000` so the HUD polls it. Then six taps (`district-中正區`, `district-all`, `district-大安區`, `district-all`, `layer-Parking`, `layer-YouBike`), each followed by `clock data`. For each: the first `filter` commit logged after the tap (waited for up to 5 s) is the harness's own; `surface_state.json` must hold its `state_id` and selection; `commit_verdicts(session_id=--session-id)` is polled until that commit has a verdict (30 s at most): *late* or *missing* fails, *superseded* never does; then `state k` and the `tree` node `title` must show the selection. The first failed check ends the run. Then `perf` and `logs`, and on any exit (a failure, or SIGINT, SIGTERM or SIGHUP: exit `128 + signum`) the drive is closed (end of input; after 30 s, SIGTERM to its process group, so a build it started stops too; 10 s later, SIGKILL) and the saved selection goes back through `POST /filter`, always, since a commit of the harness's own may still be landing.
- **Output:** `- PASS|FAIL end-to-end <check>: …` lines and `- RECORD end-to-end acknowledging sessions: …` (every `session_id` that acknowledged a harness commit), for `gate-report.sh`'s `copy_gate_lines`; exit `1` on any FAIL. `--out-dir` gets `e2e-district.png` (on 中正區), `e2e-layer-Parking.png` and `e2e-summary.json`: `steps` (`tap`, `district`, `layer`, `state_id`, `session_id` of the first counted Acknowledgement, `verdict`, `tap_ms`, `clock_data_ms`, `commit_seen_ms`, `ack_seen_ms`, all from the tap), `acknowledging_session_ids`, `perf` (the drive's reply) and `http_timings` (the `logs` lines with `HTTP` and `wall`).

### Evidence assembler (`analytics/evidence.py`, #136)

Turns the files `omarchy/capture-evidence.sh` ([#138](https://github.com/kuangche-james/uncharted-xo/issues/138)) captured into M4's evidence folder, decided on [#124](https://github.com/kuangche-james/uncharted-xo/issues/124) and [#125](https://github.com/kuangche-james/uncharted-xo/issues/125). It reads only the staged copies, never `data/`.

```python
def main(argv: Sequence[str] | None = None) -> int: ...  # python -m analytics.evidence DIR
# --scripted-window FILE (required), --owner-window, --cold-start, --steady-state, --painter-bench, --bringup
```

- **In `DIR`, all required:** `surface_log.jsonl`, `e2e-summary.json`, `gate.md`, `packages-pacman.txt`, `baseline.json`, `rebuild.json`, `expected/{kpi,theme,surface_state}.json` and the 5 PNGs in `screenshots/` (`analytics.e2e` saves its two at the top of `~/m4-stage/`, so the caller moves them). A file is unusable if it is missing or empty, a `.json` that holds no JSON object (or holds `NaN`, an infinity or half a surrogate pair), or a PNG without its signature or last chunk.
- **By flag:** each file is one JSON object. The windows and `--bringup` hold `started_at` and `ended_at` with a UTC offset, and nothing else in them reaches the outputs except the scripted window's `alt_theme`, in its session's `notes`. The probe files (#135) are copied in whole. A flag left out means *skipped*: `null` in the output and a line on stdout. A flag whose file is absent is an error.
- **`sessions.json`:** `sessions.scripted` and `sessions.owner-operated` (UTC window, `state_ids` committed inside it, distinct `workbench_session_ids` that acknowledged them, `notes`), and `independent: 0` with its note. Windows that overlap are unusable.
- **`verdicts.json`:** `commits`, each with its session (`scripted`, `owner-operated` or `unassigned`) and Commit Verdict (`null` while pending), and `totals` by session, cause and verdict.
- **`timings.json`:** `polars` (`gate.md`'s best-of-5 lines, by window and readout; `null` for one the gate failed untimed), `commit_to_ack` (count, min, median, nearest-rank p95 and max in ms by session, for `filter` and `theme`; confirmed and late commits only), `e2e`, `cold_start`, `steady_state`, `painter_bench`, `rebuild` and `bringup_wall_minutes`.
- **`manifest.json`, written last, once the other names are on disk (the folder is fsynced):** path, bytes and SHA256 of every other file in `DIR`, and a pointer to `docs/reviews/m4/`.
- **Exit `1`, two cases:**
  - *Unusable input* (a missing, corrupt or unreadable file, a link or a pipe anywhere in `DIR`, because a tar of it would not carry what a link points to, an unusable or overlapping window): none of the four outputs is left, an earlier run's included. A second run on a folder another run holds (`flock`) is refused and touches nothing.
  - *Failed evidence*: all four are written, so the owner can read them and defer the failure ([#126](https://github.com/kuangche-james/uncharted-xo/issues/126) Q5). That is a *late*, *missing* or pending verdict in either session (`writer_start` apart), a session with no `filter` or `theme` commit, a Surface Log line that can't be read and so could hide a commit (a torn last line is fine only if a commit or Acknowledgement before it is later than the sessions; otherwise the copy may have lost some), or a Polars readout with no timing.
- **When to copy the Surface Log:** at least 5 s after the last session ends, because verdicts are judged when this runs: an Acknowledgement that lands after the copy leaves its commit *missing*.
- **Running it again** needs the first run's flags: one left out turns its slot back to `null`. So `docs/evidence/m4/inputs/` keeps the window, probe and bring-up files, and [#140](https://github.com/kuangche-james/uncharted-xo/issues/140) stamped `bringup_wall_minutes` by running this again with `--bringup`. Never edit an output by hand: the manifest would no longer match it.

### M6 review report (`analytics/review_report.py`, #258)

Reads `#256`'s frozen evidence (`docs/evidence/m6/manifest.json`, `pulls.jsonl`, `docs/reviews/m4/`, `docs/reviews/m5/`), runs one versioned Polars calculation, and writes `report.json` and `report.md` verified to agree. Any missing, changed, unlisted, symlinked, or malformed frozen file refuses the entire run and writes nothing.

```python
def build_report(root: Path) -> dict[str, Any]: ...
def render_markdown(report: dict[str, Any]) -> str: ...
def verify_report_agreement(json_text: str, md_text: str) -> list[str]: ...
def write_reports(root: Path, out_dir: Path) -> dict[str, Any]: ...
def main(argv: Sequence[str] | None = None) -> int: ...  # python -m analytics.review_report [ROOT] [--out-dir DIR] [--check]
```

- **Offline recovery ([#266](../evidence/m6/rebuild.md)).** For the pinned #256 manifest, compare normalized merges, findings, events and reduced attempts with calculation 1.0.0 before aggregation. A change to a single row can leave every published quantile unchanged. Reject drift without updating the reference.
- **Seven policy regimes** (never pooled): `m1_pre_coderabbit`, `m1_coderabbit`, `m2_m3_coderabbit_cubic`, `m4_coderabbit_only`, `m4_coderabbit_codex`, `m5_pre_bootstrap`, `m5_two_reviewers` (plus `m6_one_reviewer` for future snapshots, pending placeholders for ADR-0007 M6 and `#341`, and separate optional [offline replay receipts](../evidence/m6/promptfoo.md) for `#355`).
- **`#284` confirmed defects:** keeps `distinct_confirmed_defects` strictly owner-confirmed (`verdict_by == "owner"`, deduplicated per canonical group, excluding conflicting owner verdicts) separate from `distinct_historical_real_findings` (whose `post_pr_only` counts true escapes with no `self-review` row, and whose `agent_assessed_groups` + `owner_confirmed_groups` + `owner_disputed_or_overruled_groups` partition all historical real groups).
- **Quantiles, units & warnings:** UTC elapsed seconds with Polars `quantile(q, interpolation="linear")` for median and p90; exact seconds stored alongside 2-decimal minutes; versioned tolerances in `report.json`; optional gaps recorded in `warnings` (and emitted to `stderr` while exiting `0`).
- **Single-read verification & write safety:** reads frozen inputs once relative to `root` (`dir_fd` walk with `O_NOFOLLOW` and `O_NONBLOCK`, size caps, canonical allowlisted paths), verifies JSON↔Markdown agreement in memory before touching `out_dir`, holds `LOCK_EX` on `out_dir` (opened with `O_NOFOLLOW`), rejects symlinks on `out_dir`, missing ancestors, and both targets before staging both `0644` temp files + `fsync` + sequential `os.replace` (POSIX cannot replace two files atomically as one) + directory `fsync` (and parent chain if newly created). `--check` holds `LOCK_SH` and detects drift without overwriting existing outputs.

---

## 4. Thin Marimo Workbench Caller (PR 3 — `analytics/workbench.py`)

`workbench.py` crosses only `PulseEngine`'s public **Interface**—zero raw Parquet reads, zero TOML parsing, and zero Polars transform logic. It reads its data folder from `TAIPEI_PULSE_DATA_DIR` (default `data`), and takes each chart's metric column, title and the map bounds from `WorkbenchView.layer_display` and `map_bounds` rather than importing from `transforms`. Its only write is an HTTP one: each run posts an **Acknowledgement** to the Writer on loopback (ADR-0006, #132):

```python
engine = PulseEngine.open(read_only=True)  # never rewrites the shared Surface State
parquet_path, state_path = engine.watch_paths
_pq_watch = mo.watch.file(parquet_path)
_st_watch = mo.watch.file(state_path)

view = engine.workbench_view()
view.palette.apply_altair_theme()
# Render linked mo.ui.altair_chart geo-scatter + Rebalancing Urgency bar chart,
# brushed_ids = brushed_entity_ids(map.selections, map.value)  # None: no brush; []: brush over nothing
# -> engine.workbench_view(brushed_ids=brushed_ids) -> bar chart + mo.ui.table,
# and render temporal line chart when view.history is not None (else collecting-history notice:
# under 3 live snapshots citywide "n of 3", from 3 on "Fewer than 3 {Layer} readings in {scope} yet").

# Acknowledgement (ADR-0006). The map, bar chart, table and trend cells each return the
# state_id they drew from; the acknowledging cell depends on all four, so it runs last.
session_id = request.query_params["session_id"][0]  # mo.app_meta().request: marimo's Workbench Session id
# ... else, offline or over 64 characters, "k_" + 8 hex chars minted once per marimo kernel.
if every view cell saw the same non-empty state_id:
    httpx.post("http://127.0.0.1:{TAIPEI_PULSE_WRITER_PORT or 8787}/ack",  # only a port, 1-65535
               json={state_id, session_id, applied_at: now (UTC, ISO 8601)},
               timeout=0.5, trust_env=False)  # never through a proxy from the environment
# A TAIPEI_PULSE_WRITER_PORT that isn't a port turns Acknowledgements off, with one warning.
# One attempt, no retry. Any httpx.HTTPError (refused, timeout, non-2xx) is a warning on the
# "analytics.workbench" logger, which reaches marimo's stderr (the unit's journal); the view
# carries on. A run whose cells saw two state_ids posts nothing: the watched file changed, so
# marimo re-runs them.
```

---

## 5. Invariants, Ordering, Error Modes & Performance

- **Atomic dual-file publication:** Both `data/taipei_pulse.parquet` and `data/surface_state.json` write to a same-directory temp file, `fsync`, and `os.replace()`. Independent Parquet and state locks keep `set_state()` (`< 5 ms`) unblocked during `capture_snapshot()`.
- **Streaming & retention:** `taipei_pulse.parquet` retains at most `retention_hours` (24h) relative to newest `captured_at`. All Parquet reads use `pl.scan_parquet(...).collect(engine="streaming")`. The HUD readout and Workbench view complete in `< 100 ms` (best of five) across a full 24h window at live scale (about 20× fixture Entities, 4.6M rows; `tests/test_performance.py`). `capture_snapshot` still reads the whole file and has no timing target.
- **One version per readout, with pushdown (#16):** Each readout opens `taipei_pulse.parquet` once and scans through that open file (`/dev/fd/N`, Linux or macOS), so an atomic rename mid-readout can't mix two published versions. It reads `captured_at` once for the newest time and `snapshot_count`, then scans the newest snapshot by that literal time and the history by **Layer** (for the trend and `live_snapshot_count`), so filters and columns reach the file. `publish_pulse` writes the file sorted by `captured_at` so row-group statistics skip every other snapshot.
- **Scratch live-scale data (`analytics/scale.py`):** `build_scale_folder(source, scratch_dir, snapshots=1440, entity_multiplier=1)` copies the newest Pulse Snapshot into a full 24h at one-minute spacing, every copy labelled `is_synthetic`, for the offline performance test (20×) and the M2 gate report script (1×, live station counts). It refuses a `scratch_dir` that is not new or empty, so it never overwrites a `data/` an engine has opened; callers pass a path separate from `data/`, since an empty, never-opened `data/` is accepted.
- **Gate checks (`analytics/gate.py`, #48):** `python -m analytics.gate` is the Python half of `omarchy/gate-report.sh`. It runs one live `capture_snapshot()` in a scratch folder (PASS when `origins["YouBike"] == "live"`), then times `hud_readout` and `workbench_view` (best of five, `< 100 ms`) first on `build_scale_folder`'s synthetic 24h from the newest real snapshot (FAIL, untimed, unless that snapshot's YouBike came live), then on the real window so far, through a read-only reader. It prints `- PASS|FAIL <name>: <detail>` per check and exits 1 on any FAIL (`analytics.evidence` reads the timing lines back from `gate.md`, so change their format only together with it); a check that raises becomes a FAIL and the rest still run, and an empty window FAILs rather than timing nothing. Scratch folders are temporary; `data/` is only read. `--fixtures` is an offline dry run whose live check FAILs by design.
- **AirBox history (#325).** `publish_pulse` marks checked snapshots with `airbox_boundary=COUNTY_MOI_1140318` in Parquet file metadata. For older files, `pinned_scan` checks each distinct AirBox position against the same bounds and polygon before serving either Surface or retaining history. It cannot recover original Feed labels from stored rows. On startup the Writer holds its exclusive lock and atomically republishes older history with the marker before serving requests. A reader can still filter a file from an older Writer without writing it. If the boundary is missing or its checksum fails during upgrade, startup stops and the original data stays intact. The Pulse Snapshot columns are unchanged.
- **Spatial invariants:** Parking excludes lots with a missing or `-9` sentinel count and non-positive capacities (`<= 0`), and converts TWD97 TM2 (`EPSG:3826`) → WGS84; all three **Layers** enforce `WGS84_LAT_BOUNDS` and `WGS84_LON_BOUNDS`; **Air Sensors** require both `area=taipei` (#192) and a position inside or on the [official Taipei City boundary](../research/taipei-city-boundary.md) (#325), and map—along with any **Bike Station** or **Parking Lot** whose `sarea` or `area` is not one of the twelve **Districts**—to nearest `TAIPEI_DISTRICT_CENTROIDS`.
- **Top-8 order (#86):** `hud_readout` ranks `top_districts` by the active **Layer**'s District metric, descending with nulls last, then by **District** name ascending (code point order), so **Districts** tied on the metric hold the same places, the 8th included, on every read. Sorting on the metric alone let two reads of one snapshot swap the 7th and 8th places (seen in #80's runs).
- **Cross-district `Spatial Anomaly`:** Computed across all 12 **Districts** *prior* to any **District** filter (`0.0` when cross-district `std == 0`). Authentic live observations only (`is_synthetic=False` unless `backfill_demo > 0`).
- **Cold start & warmup:** All read/state methods are safe when `taipei_pulse.parquet` does not exist yet (`snapshot_count=0`, `has_temporal_history=False`, `history=None`). Temporal sparklines and history activate automatically once the active Layer's trend (for the selected District, if any) has three points: live ones (`live_snapshot_count` counts them citywide: the active Layer not from a fallback, not synthetic; it changes with the Layer) plus any opt-in `--backfill-demo` ones, which always plot and keep plotting in later runs until 24h retention drops them (ADR-0003). A point whose active Layer came from a fallback payload never plots, and a snapshot with no reading for the metric has no point.
- **Per-Layer fault isolation:** `capture_snapshot` fetches all 3 **Layers** concurrently across 3 worker threads; a failing **Layer** falls back `live -> last_good -> fixture` and appears in `degraded_layers` / `origins`. Each Pulse Snapshot stores its **Layer Origin** in the `origin` column, so `hud_readout`, `GET /kpi` and `workbench_view` return `layer_origins` from the stored file, in any process. Only if live, last-good, and fixture all fail for every **Layer** does `capture_snapshot` raise `RuntimeError`.
- **Feed deadline (#194).** Each live download has a 30-second monotonic deadline covering connection, headers and body. HTTPX still allows 5 seconds to connect and 10 seconds of read inactivity. The Writer starts a short-lived process for each download so it can stop even a blocked lookup or a trickling response. On expiry it kills and reaps the process, discards partial data and follows the usual fallback for that Layer. Parking availability and uncached metadata are separate downloads, so a stop during capture can wait for both budgets plus processing and publication.
- **Feed age (#183).** Store the newest `updateTime` of the **Bike Stations** kept and Parking availability `data.UPDATETIME` (both Taipei, UTC+8) in UTC. AirBox uses its UTC `version`, or the newest readable `timestamp` of the **Air Sensors** it keeps when `version` is unreadable or in the future. A time more than five minutes after `captured_at` (`FEED_CLOCK_SLACK`: the capture is stamped before the fetch, and clocks differ) counts only when the Feed has no earlier one, so one wrong future time can't make an old Feed look current ([#342](https://github.com/kuangche-james/uncharted-xo/issues/342)). Compare each live Feed with `captured_at`. Over one hour yields `old YYYY-MM-DD` in the Feed's own time zone. An absent or unreadable time yields `time unknown`. Exactly one hour and future times produce no warning. A pre-#183 file reads both new columns as null and keeps its original status. Both Surfaces use `layer_tags` for the warning or fallback origin. Age leaves rows, history counts, fallback selection and timing checks unchanged.
- **Live Feed majority ([#357](https://github.com/kuangche-james/uncharted-xo/issues/357)).** Before replacing the last good payload, require more than half of eligible records to be usable. Count records before dropping malformed fields. YouBike excludes explicitly inactive stations (`act=0`). An active station needs a readable ID, a position in bounds, positive capacity and a usable bike count. AirBox excludes known other city labels (`new_taipei`, `newtaipei`, `kaohsiung`, `taichuang`) and valid WGS84 positions outside the bounds or city boundary. An unknown label alone cannot establish that a sensor is outside Taipei. A sensor needs a readable ID, `area=taipei`, a position in bounds and a usable PM2.5 value if reported. Absent or null PM2.5 means no reading. Zero is valid for both Feeds. Optional fields do not affect eligibility or usability. On rejection use the usual Layer fallback. On acceptance keep the per-record rules below. Fixture and last good reads and Parking keep their existing rules.
- **Malformed AirBox records ([#309](https://github.com/kuangche-james/uncharted-xo/issues/309)).** `parse_airbox` lets a malformed record or reading cost only itself. It drops a record that isn't an object, has no readable `device_id` (text or a whole number), or has an unusable coordinate. An unusable PM2.5, temperature, humidity or `SiteName` is stored as null, and the **Air Sensor** keeps its other readings. A usable number is a JSON number under 1,000,000 in size, so text (even `"12.5"`), `true`, `NaN`, infinities and values large enough to overflow an average never reach `/kpi`. The engine's reads of the stored file apply the same limit, because a Writer from before this fix could have stored such a reading. The **Layer** still falls back when the payload isn't valid UTF-8 JSON, when no record is usable, or when unusable values leave it with no PM2.5 at all (a Feed that simply reports none stays live).
- **Malformed YouBike and Parking records ([#343](https://github.com/kuangche-james/uncharted-xo/issues/343)).** The same rule: a malformed record costs only itself. Both parsers drop a record that isn't an object, has no readable or an empty id (`sno`, `id`), or has an unusable position or capacity. A usable count is a whole number from 0 to 999,999. Unlike AirBox, these Feeds may send a number as text (`tw97x` always does). An unusable bike count is stored as null and the **Bike Station** stays; an unusable `availablecar` drops the **Parking Lot**, because the count is its only reading. An unreadable name is null. `HttpxTaipeiSource` accepts and caches metadata by the same rule (`parking_lots`), as long as more than half its lots are usable, so a lot malformed there stays out until the next refetch, at most an hour. The **Layer** still falls back when no record is usable, or when YouBike is left with no usable bike count at all, a renamed field included.
- **Oversized integers ([#401](https://github.com/kuangche-james/uncharted-xo/issues/401)).** CPython refuses to convert an integer over 4,300 digits, so one such value used to fail the decode and discard the whole **Layer**. Every read of a **Feed** goes through `load_feed`, which reads an integer over 640 characters as an infinity. The rules above then treat it as an unusable value in its own record; an AirBox PM2.5 like that still counts as reported. 640 digits convert under any process-wide limit, so that limit stays as it is.
- **Deeply nested values ([#443](https://github.com/kuangche-james/uncharted-xo/issues/443)).** Python's decoder raises `RecursionError` for a value nested too deeply, and how deep varies by version, so one such value used to discard the whole **Layer**. Before decoding, `load_feed` counts brackets outside text and replaces a record nested over 64 levels (`MAX_RECORD_NESTING`, the record itself included; real records reach 4) with `null`. The rules above then treat it as a record that isn't an object, and it counts as eligible in the live majority. Nothing else in that record is checked, so invalid JSON inside it costs only the record too, except brackets that don't pair up: those leave the payload as it is, for the decoder to refuse. `record_depth` says how many arrays and objects enclose a record: 1 for YouBike, 2 for AirBox, 3 for both Parking Feeds. A Feed cut off inside such a value still falls back.
- **Loopback security & theme safety:** `serve_http` rejects any `host != "127.0.0.1"` with `ValueError`. `load_theme_palette` never raises on missing/corrupt `colors.toml` (returns Tokyo Night with `is_fallback=True`).

---

## 6. Dependency Classification & Testing Strategy (Replace, Don't Layer)

| Dependency Category | Concrete Dependency | Seam? | Adapters & Offline Verification |
| :--- | :--- | :--- | :--- |
| **In-process** | `transforms.py` & `theme.py` | **No** | Pure **Modules** inside `PulseEngine`'s **Implementation**. |
| **Local-substitutable** | `taipei_pulse.parquet`, `surface_state.json`, `surface_log.jsonl`, `colors.toml` | **No** | Parameterized via `PulseConfig` paths; `pytest` passes `tmp_path` so real `os.replace()` and `pl.scan_parquet()` run offline. |
| **Remote but owned** | Loopback HTTP (`127.0.0.1:8787`) for **HUD**, `theme-set` hook & the Workbench's Acknowledgements | **Yes (Driving)** | `dispatch_http` (in-memory `pytest` **Adapter**) + `serve_http` (`ThreadingHTTPServer` **Adapter**). |
| **True external** | 3 municipal HTTP sources (YouBike, TCMSV Parking live+meta, AirBox gzip) | **Yes (`LayerSource`)** | `HttpxTaipeiSource` (one `httpx.get` per live download + 1h `TCMSV_alldesc.json` cache, timed by a clock that can't be set and counts a suspend, and dropped when the engine `reject`s a live Parking payload) + `FixtureLayerSource` (offline `pytest` & runtime fallback). |

### PR Test Responsibilities
- **PR 1 (`theme.py` + `transforms.py`):** Narrow mathematical and parser invariant tests against `analytics/fixtures/` (TWD97 accuracy, `-9` exclusion, Taipei WGS84 bounds, nearest-centroid **District**, zero-variance **Spatial Anomaly**, malformed `colors.toml`).
- **PR 2 (`engine.py`):** Tests at `PulseEngine`'s **Interface** (`from_fixtures(tmp_path)`) + `dispatch_http` covering Snapshot 1 spatial rankings, `snapshot_count >= 3` warmup, 24h retention pruning, per-**Layer** fault fallback, `--backfill-demo`, atomic JSON state updates, and `/theme/reload` (`theme_version` bump).
- **PR 3 (`workbench.py`):** Offline smoke test verifying Marimo cells execute cleanly against a fixture-populated `tmp_path`.

---

## 7. Processes and files

Exactly one process, the **Writer** (`python -m analytics.poller --serve`), writes `data/`. It runs the poller on a background thread and `serve_http` on its main thread, both on one `PulseEngine` (#15). Settled in [Process sketch: which process writes which file on the VM](https://github.com/kuangche-james/uncharted-xo/issues/28).

| Process | Started by | Writes | Reads | Keeps in memory |
| :--- | :--- | :--- | :--- | :--- |
| **Writer**: `poller --serve` (poller + HUD API, one `PulseEngine`) | systemd user unit for `arch`, linger on | `data/taipei_pulse.parquet` (whole 24h file, atomic rename every 60 s); `data/surface_state.json`; `data/surface_state.json.damaged` (only after a start on a damaged one); `data/surface_log.jsonl` (appended, never trimmed; ADR-0006); `.…tmp` temp files; holds `data/.writer.lock` | Taipei feeds, fixtures, `colors.toml`, `surface_log.jsonl` and `surface_state.json` at start | last good (lost on restart), Surface State, Theme Palette, committed `state_id`s and first Acknowledgements (reloaded from the Surface Log), both locks |
| Feed download (`analytics/_feed.py`) | Writer or live one-off CLI | HTTP status and successful body to a pipe, nothing in `data/` | one Taipei Feed | one response |
| **Workbench**: `marimo run`, `127.0.0.1:2718` only, `read_only=True` | `workbench.service`, a systemd user unit ([#38](https://github.com/kuangche-james/uncharted-xo/issues/38)) | nothing on disk; sends `POST /ack` to the Writer (port `TAIPEI_PULSE_WRITER_PORT`, default 8787) | both data files (`mo.watch.file`), `colors.toml` | synced copy of the Surface State and palette; its Workbench Session's `session_id` |
| **HUD**: `exact-app` (M3) | `exact-app.service`, started by `console-launch` ([#131](https://github.com/kuangche-james/uncharted-xo/issues/131)) | nothing on disk | HTTP only: `/kpi`, `/theme`, `POST /filter` | none |
| **Workbench window**: Chromium in `--app` mode (M4) | `workbench-window.service`, started by `console-launch` | only its own browser profile, `~/.local/state/workbench-window/` | the Workbench's page on `127.0.0.1:2718` | the open page |
| **End-to-end driver test**: `python -m analytics.e2e` (M4) | `omarchy/gate-report.sh`, or a person | only `--out-dir` (screenshots, `e2e-summary.json`; without it, the screenshots go to a temporary folder it deletes) and the drive's scratch store; sends `POST /filter` for its baseline and restore, and taps the HUD through Exact's agent drive | `surface_state.json`, `surface_log.jsonl` | the saved selection, its steps' timings and verdicts |
| **Evidence assembler**: `python -m analytics.evidence` (M4) | `omarchy/capture-evidence.sh` (#138), or a person | only its evidence folder (`sessions.json`, `verdicts.json`, `timings.json`, `manifest.json`) | that folder's captured files, the windows and probe JSON named by flag; nothing in `data/` | none |
| **M6 review report**: `python -m analytics.review_report` (M6) | a person or CI (`#258`, `#266`) | `--out-dir` (default `ROOT/docs/evidence/m6`: `report.json`, `report.md`, and transient `.report.*.tmp`; nothing with `--check`) | `#256`'s frozen files (`docs/evidence/m6/manifest.json`, `pulls.jsonl`, `docs/reviews/m4/`, `docs/reviews/m5/`); nothing in `data/` | none |
| **`theme-set` hook** | `omarchy-theme-set` | nothing | — | sends `POST /theme/reload` |
| **Omarchy** | the owner | `~/.local/state/omarchy/current/theme/colors.toml`, `theme.name` | — | — |
| **One-off CLI**: `poller --once` / `--fixtures` / `--backfill-demo` | a person | same files as the Writer | same as the Writer | its own last good and state |
| **Stoppers**: idle `poweroff`, nightly instance schedule, Spot preemption, `stop.sh` | systemd / GCP | nothing | — | send SIGTERM to the Writer at any moment |

Footnotes: `pytest` writes only `tmp_path`. `uv sync` and `git pull` touch `analytics/.venv` and the code, not `data/`. `git clean -fdx` deletes `data/`, so stop the Writer first: deleting `data/.writer.lock` under a running Writer would let a second writer lock a new file. It loses at most 24h of snapshot history, and Spatial Anomaly works again from the next Pulse Snapshot (ADR-0003). It also deletes the Surface Log, the whole never-trimmed record of commits and Acknowledgements, which nothing can rebuild, so copy `data/surface_log.jsonl` off first unless the reset is meant to clear it.

Rules:

- **One writer per data folder.** Every engine opened for writing holds an advisory `fcntl.flock` on `<data>/.writer.lock` for its whole life; the kernel drops it however the process ends. A second writer exits at once, naming the holder's PID and the steps: stop the writer unit, run once, start it again. The read-only Workbench never takes the lock.
- **One data folder for everyone.** `python -m analytics.poller` (the Writer and any one-off run) and the Workbench read `TAIPEI_PULSE_DATA_DIR`, set to the absolute path of the checkout's `data/` in one shared env file that the units and interactive shells load; the poller's `--data-dir` still overrides it. `PulseConfig` itself does not read the variable: code that calls `PulseEngine.open()` directly passes `PulseConfig(data_dir=Path(os.environ["TAIPEI_PULSE_DATA_DIR"]))`.
- **Clean stops.** The Writer's main thread handles SIGTERM and SIGINT by setting the poller's `halt` Event. The poller thread blocks both signals. Its workers and download processes inherit that mask, so a systemd stop of the whole control group lets an active capture finish under the usual 30-second deadline per download. The HTTP server answers later requests with 503 and waits for requests already dispatched to the engine, but never for a client still sending its body. The Writer waits for the capture to publish before it exits. At start, the Writer deletes leftover `.taipei_pulse.parquet.*.tmp` and `.surface_state.json.*.tmp` files, which a power-off that doesn't wait can still leave.
- **Damaged Surface State ([#512](https://github.com/kuangche-james/uncharted-xo/issues/512)).** `SurfaceState.from_json` raises `ValueError` for anything that isn't a whole Surface State, an unknown **District** or **Layer** included. A Writer that starts on such a file copies its bytes to `data/surface_state.json.damaged` (replacing an older copy), logs one warning with the reason and starts on the default Surface State. Its `theme_version` is then the time in seconds, so a Surface that was already open sees a change and restyles. A file that can't be read at all, such as one without permission, still stops the Writer. A reader keeps its last good state in both cases.
- **Theme recovery.** While its Theme Palette is the Tokyo Night fallback, the Writer retries `colors.toml` every poll interval and publishes a `theme_version` bump once it loads, so `GET /theme` and the Workbench agree again.
- **Journal contract.** Each capture logs exactly one line `Pulse Snapshot <ISO time>: {origins}`. The M2 gate report script (`omarchy/gate-report.sh`) reads the latest one ([#39](https://github.com/kuangche-james/uncharted-xo/issues/39)), and `omarchy/bin/m4-bench` the first since boot with YouBike `live` ([#135](https://github.com/kuangche-james/uncharted-xo/issues/135)), so change the format only together with those scripts.
- **Disk contract.** Exactly one published `data/taipei_pulse.parquet`, always replaced whole. Partitions or versioned files need a new ADR first. `data/surface_log.jsonl` is the one file that grows: only the Writer appends to it, it is never trimmed or rewritten except for cutting a torn last line at start, and readers (`commit_verdicts`, M4's evidence capture, `m4-bench cold-start`) skip a torn last line; the evidence assembler fails if that may have cost a session some lines.
- **Last good is memory only.** Every VM session starts with none; a Layer whose first live fetch fails shows fixture rows, flagged `is_fallback`, until the next good fetch.
