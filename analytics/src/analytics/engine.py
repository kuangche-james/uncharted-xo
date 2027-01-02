"""PulseEngine: the deep module behind the HUD control plane and the Workbench.

Captures Pulse Snapshots into a 24h rolling Parquet file and keeps Surface State
in a separate JSON file (ADR-0002). Both are published by atomic write-and-rename.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import Enum, auto
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Event, Lock, Thread
from typing import Any, Literal, NamedTuple, Protocol

import polars as pl

from analytics._feed import download
from analytics.surface_log import (
    SURFACE_LOG_FILENAME,
    Cause,
    SurfaceLog,
    UnknownStateIdError,
)
from analytics.theme import ThemePalette, load_theme_palette
from analytics.transforms import (
    FEED_NUMBER_LIMIT,
    LAYER_TABLE,
    LAYERS,
    PULSE_SCHEMA,
    TAIPEI_DISTRICTS,
    WGS84_LAT_BOUNDS,
    WGS84_LON_BOUNDS,
    District,
    Layer,
    SourceOrigin,
    airbox_in_taipei,
    count_live_snapshots,
    load_feed,
    parking_lots,
    query_latest_entities,
    query_temporal_series,
    summarize_district_pulses,
    synthesize_demo_backfill,
)

LOG = logging.getLogger(__name__)
PACKAGE_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
TOP_DISTRICTS = 8
TEMPORAL_HISTORY_MIN_SNAPSHOTS = 3
PULSE_FILENAME = "taipei_pulse.parquet"
AIRBOX_BOUNDARY = "COUNTY_MOI_1140318"
MAX_SESSION_ID_CHARS = 64  # Marimo's session ids are far shorter (ADR-0006)
WRITER_LOCK_FILENAME = ".writer.lock"


class WriterLockedError(RuntimeError):
    """Another process already writes this data folder."""


def utc_now() -> datetime:
    """The default clock of PulseEngine."""
    return datetime.now(UTC)


def seconds_since_boot() -> float:
    """The default clock of HttpxTaipeiSource: it can't be set, and unlike `time.monotonic` it
    counts the time the VM spends suspended. macOS has no CLOCK_BOOTTIME; its CLOCK_MONOTONIC
    counts sleep."""
    return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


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
    """Driven Seam: where a Layer's raw payload comes from."""

    def fetch_layer(self, layer: Layer) -> RawLayerPayload: ...

    def reject(self, layer: Layer) -> None:
        """The engine found no usable rows in the payload `fetch_layer` just gave for `layer`
        (its parse raised or returned no rows); drop any cache that payload came from."""


class FixtureLayerSource:
    """Serves the committed offline fixtures."""

    def __init__(self, fixtures_dir: Path = PACKAGE_FIXTURES_DIR) -> None:
        self.fixtures_dir = fixtures_dir

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        spec = LAYER_TABLE[layer]
        secondary = spec.secondary_fixture
        return RawLayerPayload(
            layer,
            (self.fixtures_dir / spec.fixture).read_bytes(),
            None if secondary is None else (self.fixtures_dir / secondary).read_bytes(),
        )

    def reject(self, layer: Layer) -> None:
        """The committed fixtures hold no cache to drop."""


class _NoLayerSource:
    """The LayerSource of a read-only engine, which never captures."""

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        raise RuntimeError(f"a read-only PulseEngine fetches no {layer} payload")

    def reject(self, layer: Layer) -> None:
        """Holds no cache to drop."""


PARKING_METADATA_TTL_SECONDS = 3600.0


class HttpxTaipeiSource:
    """Fetches each Layer from Taipei's open-data endpoints; raises on network errors and non-2xx.

    Parking Lot metadata (names, capacities, positions) changes rarely, so it is cached for an hour,
    unless the engine rejects a Parking payload built on it. `monotonic` times that hour in seconds:
    a wall clock set back would keep old metadata for longer (#417).
    """

    def __init__(self, *, monotonic: Callable[[], float] = seconds_since_boot) -> None:
        self._monotonic = monotonic
        self._metadata: tuple[float, bytes] | None = None  # when it was fetched, and the body
        self._metadata_lock = Lock()

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        spec = LAYER_TABLE[layer]
        secondary = spec.secondary_url
        return RawLayerPayload(
            layer,
            download(spec.url),
            None if secondary is None else self._parking_metadata(secondary),
        )

    def _parking_metadata(self, url: str) -> bytes:
        with self._metadata_lock:
            now = self._monotonic()
            if self._metadata is None or now - self._metadata[0] >= PARKING_METADATA_TTL_SECONDS:
                body = download(url)
                # Cache only metadata parse_parking can use; a bad body is retried next capture.
                # One malformed lot costs only itself, but a mostly broken body would be served for
                # an hour. About 97% of the live lots are usable.
                usable = parking_lots(body).height
                listed = len(load_feed(body, record_depth=3)["data"]["park"])
                if 2 * usable <= listed:
                    raise ValueError(f"TCMSV metadata has {usable} of {listed} Parking Lots usable")
                self._metadata = (now, body)
            return self._metadata[1]

    def reject(self, layer: Layer) -> None:
        """Drop cached Parking metadata, so the next capture refetches it."""
        if LAYER_TABLE[layer].secondary_url is not None:
            with self._metadata_lock:
                self._metadata = None


@dataclass(frozen=True, slots=True)
class PulseConfig:
    data_dir: Path = Path("data")
    fixtures_dir: Path = PACKAGE_FIXTURES_DIR
    theme_path: Path | None = None  # None: Omarchy's active theme, resolved at each load
    retention_hours: int = 24


@dataclass(frozen=True, slots=True)
class SurfaceState:
    district: District | None
    layer: Layer
    theme_version: int
    updated_at: datetime
    state_id: str = ""  # minted afresh by the Writer on every Surface Commit (ADR-0006)

    @classmethod
    def default(cls, updated_at: datetime) -> SurfaceState:
        """All of Taipei on the YouBike Layer, before any Theme Palette reload."""
        return cls(district=None, layer="YouBike", theme_version=0, updated_at=updated_at)

    def to_json(self) -> str:
        return json.dumps(_jsonable(asdict(self)), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: bytes) -> SurfaceState:
        """The Surface State in a published file. Raises ValueError for anything to_json can't
        have written, so no reader has to list the ways it can fail."""
        try:
            doc = json.loads(raw.decode("utf-8"))
            state = cls(
                district=doc["district"],
                layer=doc["layer"],
                theme_version=doc["theme_version"],
                updated_at=datetime.fromisoformat(doc["updated_at"]),
                state_id=doc.get("state_id", ""),  # an older Writer's file has none
            )
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            # Cut short, and not repr(error): either can repeat the whole file.
            raise ValueError(f"{type(error).__name__}: {error!s:.200}") from error
        # Past 2**53 a reader that holds numbers as floats, like the HUD, can't see a +1.
        version, state_id = state.theme_version, state.state_id
        if type(version) is not int or not 0 <= version < 2**53 or not isinstance(state_id, str):
            raise ValueError("unusable theme_version or state_id")
        if state.district is not None and state.district not in TAIPEI_DISTRICTS:
            raise ValueError(f"unknown District: {state.district!r:.80}")
        if state.layer not in LAYERS:
            raise ValueError(f"unknown Layer: {state.layer!r:.80}")
        return state


@dataclass(frozen=True, slots=True)
class StateUpdate:
    state: SurfaceState
    palette: ThemePalette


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


class _LayerCapture(NamedTuple):
    origin: SourceOrigin
    frame: pl.DataFrame
    parse_ms: float  # spent parsing, over every attempt, failed ones included


@dataclass(frozen=True, slots=True)
class SnapshotReport:
    captured_at: datetime
    snapshot_count: int
    origins: dict[Layer, SourceOrigin]
    entity_counts: dict[Layer, int]
    polars_ms: float  # each Layer's parse time, summed, plus storing; fetch time excluded


@dataclass(frozen=True, slots=True)
class HudReadout:
    captured_at: datetime | None
    snapshot_count: int
    # Stored, non-synthetic Pulse Snapshots whose active Layer is not from a fallback (the HUD's n/3)
    live_snapshot_count: int
    # True once the sparkline has 3 points: live ones plus opt-in --backfill-demo ones (ADR-0003)
    has_temporal_history: bool
    state: SurfaceState
    citywide_bikes: int
    citywide_open_parking: int
    citywide_avg_pm25: float | None
    citywide_avg_temp_c: float | None
    top_districts: tuple[DistrictPulse, ...]  # up to 8, by the active Layer's metric, ties by District name
    sparkline: tuple[float, ...]  # the active Layer's metric per snapshot; empty while warming up
    degraded_layers: tuple[Layer, ...]
    # Each Layer's origin in the newest snapshot; None if stored before origins were recorded
    layer_origins: dict[Layer, SourceOrigin | None]
    layer_tags: dict[Layer, str | None]
    polars_ms: float


@dataclass(frozen=True, slots=True)
class LayerDisplay:
    """How the Workbench labels one Layer's charts."""

    entity_metric: str  # entities column the map and table measure
    entity_title: str
    district_metric: str  # district_pulses column the bar and trend charts plot
    district_title: str

    @classmethod
    def of(cls, layer: Layer) -> LayerDisplay:
        spec = LAYER_TABLE[layer]
        return cls(spec.entity_metric, spec.entity_title, spec.district_metric, spec.district_title)


type Bounds = tuple[float, float]
MAP_BOUNDS: tuple[Bounds, Bounds] = (WGS84_LAT_BOUNDS, WGS84_LON_BOUNDS)


@dataclass(frozen=True, slots=True)
class WorkbenchView:
    captured_at: datetime | None
    state: SurfaceState
    palette: ThemePalette
    entities: pl.DataFrame  # the active Layer's newest Pulse Snapshot rows in view
    district_pulses: pl.DataFrame  # one row per District in view
    history: pl.DataFrame | None  # captured_at, value; None while it would have under 3 points
    snapshot_count: int
    live_snapshot_count: int  # as in HudReadout, for state.layer
    degraded_layers: tuple[Layer, ...]
    layer_origins: dict[Layer, SourceOrigin | None]  # as in HudReadout
    layer_tags: dict[Layer, str | None]
    polars_ms: float
    layer_display: LayerDisplay  # metric columns and chart titles for state.layer
    map_bounds: tuple[Bounds, Bounds]  # ((lat_min, lat_max), (lon_min, lon_max)): Taipei City


class _PulseRead(NamedTuple):
    """One published version of the Pulse file, as lazy scans for a readout's queries."""

    all: pl.LazyFrame  # every stored Pulse Snapshot
    newest: pl.LazyFrame  # the newest Pulse Snapshot only, by its literal time
    captured_at: datetime | None
    snapshot_count: int

    @classmethod
    def of(cls, pulse_lf: pl.LazyFrame) -> _PulseRead:
        # One pass over captured_at alone; the literal newest time then lets the newest-
        # snapshot queries skip every other row group of the time-sorted file.
        times = pulse_lf.select(
            pl.col("captured_at").max().alias("newest"),
            pl.col("captured_at").n_unique().alias("count"),
        ).collect(engine="streaming")
        newest = times["newest"].item()
        newest_lf = pulse_lf.filter(
            pl.col("captured_at") == pl.lit(newest, dtype=PULSE_SCHEMA["captured_at"])
        )
        return cls(pulse_lf, newest_lf, newest, times["count"].item())


class PulseEngine:
    def __init__(
        self,
        config: PulseConfig,
        source: LayerSource,
        clock: Callable[[], datetime],
        source_origin: SourceOrigin,
        *,
        read_only: bool = False,
    ) -> None:
        self._config = config
        self._read_only = read_only
        self._source = source
        self._source_origin = source_origin
        self._clock = clock
        self._parquet_lock = Lock()
        self._fixtures = FixtureLayerSource(config.fixtures_dir)
        # Last payload per Layer that parsed to at least one row; in memory for this process.
        self._last_good: dict[Layer, RawLayerPayload] = {}
        self._state_lock = Lock()
        self._palette = load_theme_palette(config.theme_path)
        self._writer_lock: int | None = None
        self._closed = False
        if read_only:
            # A reader (the Workbench) adopts the shared Surface State as it is and writes nothing.
            self._state = SurfaceState.default(clock())
            self._state, self._palette = self._sync_surface_state()
            return
        config.data_dir.mkdir(parents=True, exist_ok=True)
        # Held for this engine's whole life; the OS drops it when the process ends.
        self._writer_lock = _take_writer_lock(config.data_dir / WRITER_LOCK_FILENAME)
        try:
            self._open_as_writer()
        except BaseException:
            self.close()  # a writer that failed to open must not keep the folder locked
            raise

    def _open_as_writer(self) -> None:
        # Only the lock holder publishes, so any temp file now is a dead publish's leftover.
        for published in (self._pulse_path, self._state_path):
            for stray in self._config.data_dir.glob(f".{published.name}.*.tmp"):
                stray.unlink(missing_ok=True)
        # Upgrade once under the Writer lock, before either Surface needs repeated history reads.
        if self._pulse_path.exists() and not _has_current_boundary(self._pulse_path):
            with pinned_scan(self._pulse_path) as checked:
                history = checked.collect(engine="streaming")
            publish_pulse(history, self._pulse_path)
        state = self._saved_state()
        self._surface_log = SurfaceLog.open(self._config.data_dir / SURFACE_LOG_FILENAME)
        with self._state_lock:
            self._commit_state(state, self._palette, "writer_start")

    def _saved_state(self) -> SurfaceState:
        """The Surface State to start on. A Writer that can't start would stall every Surface,
        so a damaged file is set aside for inspection. One that can't be read at all raises."""
        default = SurfaceState.default(self._clock())
        try:
            raw = self._state_path.read_bytes()
        except FileNotFoundError:
            return default
        try:
            stored = SurfaceState.from_json(raw)
        except ValueError as error:
            damaged = self._state_path.with_name(f"{self._state_path.name}.damaged")
            # A copy: the damaged file stays until the first Surface Commit replaces it, so a
            # Writer that dies before then finds it again instead of no Surface State at all.
            # Logging that commit syncs the folder first, so a power cut keeps one of the two.
            _atomic_write(damaged, lambda tmp: tmp.write_bytes(raw))
            LOG.warning("Starting on the default Surface State; kept %s: %s", damaged, error)
            # The old theme_version is lost, and a Surface still open on the same number would
            # keep its old palette. The time in seconds is far above any count of reloads.
            return replace(default, theme_version=int(default.updated_at.timestamp()))
        # The palette was just re-read; bump the version so watchers restyle to it.
        return replace(
            stored, theme_version=stored.theme_version + 1, updated_at=default.updated_at
        )

    @classmethod
    def open(
        cls,
        *,
        config: PulseConfig = PulseConfig(),
        source: LayerSource | None = None,
        clock: Callable[[], datetime] | None = None,
        read_only: bool = False,
    ) -> PulseEngine:
        """`read_only=True` opens a reader, like the Workbench, that never writes data_dir:
        capture_snapshot and set_state raise RuntimeError, and no HTTP client is built."""
        if source is None:
            source = _NoLayerSource() if read_only else HttpxTaipeiSource()
        return cls(
            config,
            source,
            clock or utc_now,
            source_origin="live",
            read_only=read_only,
        )

    @classmethod
    def from_fixtures(
        cls,
        data_dir: Path,
        *,
        fixtures_dir: Path = PACKAGE_FIXTURES_DIR,
        theme_path: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> PulseEngine:
        config = PulseConfig(data_dir=data_dir, fixtures_dir=fixtures_dir, theme_path=theme_path)
        return cls(
            config,
            FixtureLayerSource(fixtures_dir),
            clock or utc_now,
            source_origin="fixture",
        )

    def close(self) -> None:
        """Release the writer lock, so another writer may open this data folder. Waits for a
        capture or Surface State publish in progress; every later write raises."""
        with self._parquet_lock, self._state_lock:
            self._closed = True  # another writer may own the folder from here on
            lock = self._writer_lock
            if lock is not None:
                self._writer_lock = None
                try:
                    os.ftruncate(lock, 0)  # a later contender must not name this PID
                finally:
                    os.close(lock)

    @property
    def watch_paths(self) -> tuple[Path, Path]:
        """(taipei_pulse.parquet, surface_state.json), for the Workbench's file watchers."""
        return self._pulse_path, self._state_path

    @property
    def _pulse_path(self) -> Path:
        return self._config.data_dir / PULSE_FILENAME

    @property
    def _state_path(self) -> Path:
        return self._config.data_dir / "surface_state.json"

    def set_state(
        self,
        *,
        district: District | None | Unset = UNSET,
        layer: Layer | Unset = UNSET,
        reload_theme: bool = False,
    ) -> StateUpdate:
        self._refuse_if_read_only("set_state")
        if district is not UNSET and district is not None and district not in TAIPEI_DISTRICTS:
            raise ValueError(f"unknown District: {district!r}")
        if layer is not UNSET and layer not in LAYERS:
            raise ValueError(f"unknown Layer: {layer!r}")
        with self._state_lock:
            self._refuse_if_read_only("set_state")  # again: close() may have won the lock
            state = self._state
            palette = self._palette
            if district is not UNSET:
                state = replace(state, district=district)
            if layer is not UNSET:
                state = replace(state, layer=layer)
            if reload_theme:
                palette = load_theme_palette(self._config.theme_path)
                state = replace(state, theme_version=state.theme_version + 1)
            cause: Cause = "theme" if reload_theme else "filter"
            return self._commit_state(replace(state, updated_at=self._clock()), palette, cause)

    def _commit_state(
        self, state: SurfaceState, palette: ThemePalette, cause: Cause
    ) -> StateUpdate:
        """Log `state` as a Surface Commit under a fresh state_id, publish it, then adopt it
        in memory; the caller holds _state_lock."""
        state = replace(state, state_id=uuid.uuid4().hex)
        # Logged before it is published, so no Acknowledgement can name an unlogged state_id.
        self._surface_log.append_commit(state.state_id, cause, _jsonable(asdict(state)))
        try:
            publish_text(state.to_json(), self._state_path)
        except BaseException:
            # This state never reached a screen, so its Commit Verdict must be missing.
            try:
                self._surface_log.append_unpublished(state.state_id)
            except Exception:  # the publish error is the one to raise
                LOG.exception("Surface Log: could not record %s as unpublished", state.state_id)
            raise
        # Commit in memory only once the new theme_version is on disk.
        self._state, self._palette = state, palette
        try:
            self._surface_log.append_published(state.state_id)
        except Exception:  # the state is on screen; without the line it only supersedes nothing
            LOG.exception("Surface Log: could not record %s as published", state.state_id)
        return StateUpdate(state=state, palette=palette)

    def retry_fallback_theme(self) -> StateUpdate | None:
        """While on the Tokyo Night fallback, re-read colors.toml; once it loads, publish a
        theme_version bump so every Surface restyles. None while still on the fallback, or
        when the palette never fell back."""
        self._refuse_if_read_only("retry_fallback_theme")
        with self._state_lock:
            self._refuse_if_read_only("retry_fallback_theme")
            if not self._palette.is_fallback:
                return None
            palette = load_theme_palette(self._config.theme_path)
            if palette.is_fallback:
                return None
            state = replace(
                self._state,
                theme_version=self._state.theme_version + 1,
                updated_at=self._clock(),
            )
            return self._commit_state(state, palette, "theme_recovered")

    def acknowledge(self, state_id: str, session_id: str, applied_at: datetime) -> bool:
        """Record a Workbench Session's Acknowledgement of a Surface Commit, received now on
        the Writer's clock. True for the first per (state_id, session_id).

        Raises ValueError for a session_id that is empty or over 64 characters or an
        applied_at without a UTC offset, and UnknownStateIdError for a state_id this Writer
        never committed; each writes nothing."""
        self._refuse_if_read_only("acknowledge")
        if not 0 < len(session_id) <= MAX_SESSION_ID_CHARS:
            raise ValueError(f"session_id must be 1-{MAX_SESSION_ID_CHARS} characters")
        if applied_at.tzinfo is None:
            raise ValueError("applied_at needs a UTC offset")
        with self._state_lock:
            self._refuse_if_read_only("acknowledge")  # again: close() may have won the lock
            return self._surface_log.record_ack(state_id, session_id, applied_at, self._clock())

    def acknowledgements(self) -> list[dict[str, str]]:
        """Every first Acknowledgement this Writer has recorded, oldest first."""
        self._refuse_if_read_only("acknowledgements")
        return self._surface_log.acks()

    def capture_snapshot(
        self, *, now: datetime | None = None, backfill_demo: int = 0
    ) -> SnapshotReport:
        """Capture all three Layers; `backfill_demo=N` also adds N synthetic earlier snapshots."""
        self._refuse_if_read_only("capture_snapshot")
        if backfill_demo < 0:
            raise ValueError(f"backfill_demo must be >= 0, got {backfill_demo}")
        captured_at = now if now is not None else self._clock()
        with ThreadPoolExecutor(max_workers=len(LAYERS)) as pool:
            captured = dict(
                zip(LAYERS, pool.map(lambda layer: self._capture_layer(layer, captured_at), LAYERS))
            )
        origins = {layer: capture.origin for layer, capture in captured.items()}
        frames = {layer: capture.frame for layer, capture in captured.items()}
        # Parsing ran on the fetch threads; sum its time per Layer, but leave the fetches out.
        parse_ms = sum(capture.parse_ms for capture in captured.values())
        started = time.perf_counter()
        if all(origin == "empty" for origin in origins.values()):
            # Reject before touching storage: an empty capture must not replace a stored one.
            raise RuntimeError("every Layer failed live, last-good and fixture sources")
        frame = pl.concat(frames.values())
        if backfill_demo:
            frame = pl.concat([synthesize_demo_backfill(frame, snapshots=backfill_demo), frame])
        with self._parquet_lock:
            self._refuse_if_read_only("capture_snapshot")  # again: close() may have won the lock
            with self._pinned_pulse() as stored:
                history = stored.all.collect(engine="streaming")
            # Demo backfill fills gaps only: it never replaces a stored Pulse Snapshot.
            stored_times = history["captured_at"].unique().implode()
            frame = frame.filter(
                ~(pl.col("is_synthetic") & pl.col("captured_at").is_in(stored_times))
            )
            # A capture at an existing time replaces that Pulse Snapshot.
            history = history.filter(pl.col("captured_at") != captured_at)
            pulse = pl.concat([history, frame])
            newest = pulse["captured_at"].max()
            cutoff = newest - timedelta(hours=self._config.retention_hours)
            pulse = pulse.filter(pl.col("captured_at") >= cutoff)
            publish_pulse(pulse, self._pulse_path)
            snapshot_count = pulse["captured_at"].n_unique()
        return SnapshotReport(
            captured_at=captured_at,
            snapshot_count=snapshot_count,
            origins=origins,
            entity_counts={layer: layer_frame.height for layer, layer_frame in frames.items()},
            polars_ms=parse_ms + (time.perf_counter() - started) * 1000,
        )

    def _capture_layer(
        self, layer: Layer, captured_at: datetime
    ) -> _LayerCapture:
        """First usable rows from the source, then the last good payload, then the fixture."""
        primary = self._source_origin

        def last_good() -> RawLayerPayload:
            if layer not in self._last_good:
                raise LookupError("no payload has succeeded yet in this process")
            return self._last_good[layer]

        attempts: list[tuple[SourceOrigin, Callable[[], RawLayerPayload]]] = [
            (primary, lambda: self._source.fetch_layer(layer)),
            ("last_good", last_good),
            ("fixture", lambda: self._fixtures.fetch_layer(layer)),
        ]
        parse_ms = 0.0
        for origin, fetch in attempts:
            try:
                payload = fetch()
            except Exception as error:  # noqa: BLE001 - a feed fault degrades one Layer only
                LOG.warning("%s Layer: %s source failed: %r", layer, origin, error)
                continue
            started = time.perf_counter()
            frame: pl.DataFrame | None = None
            try:
                frame = LAYER_TABLE[layer].parse(
                    payload.primary, payload.secondary, captured_at, origin != primary, origin
                )
            except Exception as error:  # noqa: BLE001 - a feed fault degrades one Layer only
                LOG.warning("%s Layer: %s payload failed to parse: %r", layer, origin, error)
            # A parse that raises still cost its time.
            parse_ms += (time.perf_counter() - started) * 1000
            if frame is not None and not frame.is_empty():
                frame = frame.with_columns(pl.lit(origin, PULSE_SCHEMA["origin"]).alias("origin"))
                if origin == primary:
                    self._last_good[layer] = payload
                return _LayerCapture(origin, frame, parse_ms)
            if frame is not None:
                # A payload with no usable rows is as unusable as a failed fetch.
                LOG.warning("%s Layer: %s source had no usable rows", layer, origin)
            if origin == primary:
                # The source may drop the cache this payload came from before the next capture.
                self._source.reject(layer)
        return _LayerCapture("empty", pl.DataFrame(schema=PULSE_SCHEMA), parse_ms)

    def theme(self) -> ThemePalette:
        return self._palette

    def hud_readout(self) -> HudReadout:
        started = time.perf_counter()
        # The HUD process is the Surface State's writer, so its in-memory state is current.
        state = self._state
        with self._pinned_pulse() as pulse:
            snapshot_count = pulse.snapshot_count
            if snapshot_count == 0:
                return HudReadout(
                    captured_at=None,
                    snapshot_count=0,
                    live_snapshot_count=0,
                    has_temporal_history=False,
                    state=state,
                    citywide_bikes=0,
                    citywide_open_parking=0,
                    citywide_avg_pm25=None,
                    citywide_avg_temp_c=None,
                    top_districts=(),
                    sparkline=(),
                    degraded_layers=(),
                    layer_origins=dict.fromkeys(LAYERS, "empty"),
                    layer_tags=dict.fromkeys(LAYERS),
                    polars_ms=0.0,
                )
            layer = pl.col("layer")
            stats = (
                pulse.newest.select(
                    pl.col("available").filter(layer == "YouBike").sum().alias("bikes"),
                    pl.col("available").filter(layer == "Parking").sum().alias("open_parking"),
                    pl.col("pm25").filter(layer == "AirBox").mean().alias("pm25"),
                    pl.col("temp_c").filter(layer == "AirBox").mean().alias("temp_c"),
                )
                .collect(engine="streaming")
            )
            series = query_temporal_series(
                pulse.all, active_layer=state.layer, selected_district=state.district
            )
            # On once the trend has 3 points to draw, so n/3 and the trend never disagree.
            has_temporal_history = series.height >= TEMPORAL_HISTORY_MIN_SNAPSHOTS
            sparkline = tuple(series["value"]) if has_temporal_history else ()
            pulses = summarize_district_pulses(pulse.newest, active_layer=state.layer).sort(
                [LAYER_TABLE[state.layer].district_metric, "district"],
                descending=[True, False],
                nulls_last=True,
            )
            status = _layer_status(pulse)
            return HudReadout(
                captured_at=pulse.captured_at,
                snapshot_count=snapshot_count,
                live_snapshot_count=count_live_snapshots(pulse.all, active_layer=state.layer),
                has_temporal_history=has_temporal_history,
                state=state,
                citywide_bikes=stats["bikes"].item(),
                citywide_open_parking=stats["open_parking"].item(),
                citywide_avg_pm25=stats["pm25"].item(),
                citywide_avg_temp_c=stats["temp_c"].item(),
                top_districts=tuple(
                    DistrictPulse(**row) for row in pulses.head(TOP_DISTRICTS).iter_rows(named=True)
                ),
                sparkline=sparkline,
                degraded_layers=status.degraded,
                layer_origins=status.origins,
                layer_tags=status.tags,
                polars_ms=(time.perf_counter() - started) * 1000,
            )

    def workbench_view(
        self, *, brushed_ids: Sequence[str] | None = None, all_districts: bool = False
    ) -> WorkbenchView:
        """Everything the Marimo Workbench draws, following the Surface State.

        `brushed_ids` narrows entities to the brush and District Pulses to the brushed
        Districts, which keep their citywide scores. `all_districts` widens this view to all
        twelve Districts without changing the saved Surface State.
        """
        started = time.perf_counter()
        # The Workbench runs its own engine; another process (the HUD server) writes the state.
        state, palette = self._sync_surface_state()
        district = None if all_districts else state.district
        with self._pinned_pulse() as pulse:
            snapshot_count = pulse.snapshot_count
            entities = query_latest_entities(
                pulse.newest,
                active_layer=state.layer,
                selected_district=district,
                brushed_ids=brushed_ids,
            )
            # Scored across all twelve Districts first; the brush only chooses which rows to show.
            district_pulses = summarize_district_pulses(
                pulse.newest, active_layer=state.layer, selected_district=district
            )
            if snapshot_count == 0:
                district_pulses = district_pulses.clear()  # no Districts to describe yet
            elif brushed_ids is not None:
                district_pulses = district_pulses.filter(
                    pl.col("district").is_in(entities["district"].unique().implode())
                )
            history = query_temporal_series(
                pulse.all, active_layer=state.layer, selected_district=district
            )
            if history.height < TEMPORAL_HISTORY_MIN_SNAPSHOTS:
                history = None
            status = _layer_status(pulse)
            return WorkbenchView(
                captured_at=pulse.captured_at,
                state=state,
                palette=palette,
                entities=entities,
                district_pulses=district_pulses,
                history=history,
                snapshot_count=snapshot_count,
                live_snapshot_count=count_live_snapshots(pulse.all, active_layer=state.layer),
                degraded_layers=status.degraded,
                layer_origins=status.origins,
                layer_tags=status.tags,
                polars_ms=(time.perf_counter() - started) * 1000,
                layer_display=LayerDisplay.of(state.layer),
                map_bounds=MAP_BOUNDS,
            )

    def _refuse_if_read_only(self, method: str) -> None:
        if self._read_only:
            raise RuntimeError(f"{method} needs a writer; this PulseEngine is read-only")
        if self._closed:
            raise RuntimeError(f"{method} needs a writer; this PulseEngine is closed")

    @contextmanager
    def _pinned_pulse(self) -> Iterator[_PulseRead]:
        """The stored Pulse Snapshots as one published version; empty before the first capture.

        The file is opened once and every scan goes through that open file (`/dev/fd/N`), so
        a capture that atomically renames a new version over the path mid-readout can't mix
        two versions: the rename swaps the path, not the file already open. Scans stay lazy,
        so each query reads only the columns and row groups it needs.
        """
        with ExitStack() as stack:
            try:
                pulse_lf = stack.enter_context(pinned_scan(self._pulse_path))
            except FileNotFoundError as error:
                # A missing boundary while checking old rows must never erase stored history.
                if error.filename != os.fspath(self._pulse_path):
                    raise
                pulse_lf = pl.LazyFrame(schema=PULSE_SCHEMA)
            # A Writer from before #309 could store a reading parse_airbox now rejects. Polars
            # orders NaN above every number, so the limit catches it too.
            readings = pl.col("pm25", "temp_c", "humidity_pct")
            pulse_lf = pulse_lf.with_columns(pl.when(readings.abs() < FEED_NUMBER_LIMIT).then(readings))
            yield _PulseRead.of(pulse_lf)

    def _sync_surface_state(self) -> tuple[SurfaceState, ThemePalette]:
        """Adopt the Surface State on disk, which another engine (the HUD server) may have
        changed, and reload the Theme Palette when its theme_version moved. Writes nothing."""
        with self._state_lock:
            try:
                stored = SurfaceState.from_json(self._state_path.read_bytes())
            except (OSError, ValueError):
                return self._state, self._palette  # keep the last good state
            # Retry while on the fallback too: colors.toml may have been unreadable at the bump.
            # A writer leaves fallback recovery to retry_fallback_theme, which bumps the version.
            retry = self._palette.is_fallback and self._read_only
            if stored.theme_version != self._state.theme_version or retry:
                self._palette = load_theme_palette(self._config.theme_path)
            self._state = stored
            return self._state, self._palette


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: dict[str, object]


def dispatch_http(engine: PulseEngine, method: str, path: str, body: bytes = b"") -> HttpResponse:
    """In-memory Driving Adapter: one HTTP request against the engine, no socket."""
    if (method, path) == ("GET", "/kpi"):
        return HttpResponse(200, _jsonable(asdict(engine.hud_readout())))
    if (method, path) == ("POST", "/filter"):
        try:
            request = _json_object(body)
            update = engine.set_state(
                district=request.get("district", UNSET), layer=request.get("layer", UNSET)
            )
        except (ValueError, TypeError) as error:  # ValueError includes json.JSONDecodeError
            return HttpResponse(400, {"error": str(error)})
        return HttpResponse(200, _jsonable(asdict(update)))
    if (method, path) == ("GET", "/theme"):
        return HttpResponse(200, _jsonable(asdict(engine.theme())))
    if (method, path) == ("POST", "/theme/reload"):
        return HttpResponse(200, _jsonable(asdict(engine.set_state(reload_theme=True))))
    if (method, path) == ("POST", "/ack"):
        try:
            first = engine.acknowledge(*_parse_ack(body))
        except UnknownStateIdError as error:
            return HttpResponse(404, {"error": f"no Surface Commit has state_id {error}"})
        except (ValueError, TypeError) as error:  # ValueError includes json.JSONDecodeError
            return HttpResponse(400, {"error": str(error)})
        return HttpResponse(200, {"first": first})
    if (method, path) == ("GET", "/acks"):
        return HttpResponse(200, {"acks": engine.acknowledgements()})
    return HttpResponse(404, {"error": f"no route for {method} {path}"})


def _json_object(body: bytes) -> dict[str, Any]:
    """The JSON object in a POST body; no body means an empty one."""
    try:
        request = json.loads(body or b"{}")
    except RecursionError as error:  # neither ValueError nor TypeError
        raise ValueError("body is nested too deeply") from error
    if not isinstance(request, dict):
        raise TypeError("body must be a JSON object")
    return request


def _parse_ack(body: bytes) -> tuple[str, str, datetime]:
    """(state_id, session_id, applied_at) from a POST /ack body."""
    request = _json_object(body)
    fields = [request.get(name) for name in ("state_id", "session_id", "applied_at")]
    if not all(isinstance(field, str) for field in fields):
        raise TypeError("state_id, session_id and applied_at must each be a string")
    state_id, session_id, applied_at = fields
    return state_id, session_id, datetime.fromisoformat(applied_at)


def run_poller(
    engine: PulseEngine, *, interval_seconds: float = 60.0, halt: Event | None = None
) -> None:
    """Capture a Pulse Snapshot every `interval_seconds` until `halt` is set, and retry
    colors.toml each interval while the Theme Palette is the fallback.

    A capture that fails outright (every Layer empty) is logged and retried next interval.
    """
    halt = halt or Event()
    while not halt.is_set():
        try:
            report = engine.capture_snapshot()
        except RuntimeError as error:
            LOG.error("Pulse Snapshot skipped: %s", error)
        else:
            LOG.info("Pulse Snapshot %s: %s", report.captured_at.isoformat(), report.origins)
        if engine.retry_fallback_theme() is not None:
            LOG.info("Theme Palette recovered from the Tokyo Night fallback")
        halt.wait(interval_seconds)


LOOPBACK_HOST = "127.0.0.1"
MAX_BODY_BYTES = 16 * 1024  # /filter bodies are a few dozen bytes
REQUEST_TIMEOUT_SECONDS = 5


def serve_http(
    engine: PulseEngine,
    *,
    host: str = LOOPBACK_HOST,
    port: int = 8787,
    halt: Event | None = None,
) -> None:
    """Loopback TCP Driving Adapter for the HUD and the theme-set hook. Blocks until `halt`
    is set (forever without one). It then refuses any further dispatch with 503 and waits for
    requests already dispatched to the engine, so a Surface State publish finishes before the
    caller releases the writer lock. Requests still sending their body are never waited for:
    a slow client can't hold the lock."""
    in_flight = Condition()  # guards dispatching and closing
    dispatching = 0
    closing = False
    if host != LOOPBACK_HOST:
        raise ValueError(f"serve_http binds only to {LOOPBACK_HOST}, not {host!r}")

    class Handler(BaseHTTPRequestHandler):
        timeout = REQUEST_TIMEOUT_SECONDS

        def _handle_request(self) -> HttpResponse:
            if "Transfer-Encoding" in self.headers:
                return HttpResponse(400, {"error": "Transfer-Encoding is not supported"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY_BYTES:
                return HttpResponse(413, {"error": f"body must be 0-{MAX_BODY_BYTES} bytes"})
            body = self.rfile.read(length)
            if len(body) != length:
                return HttpResponse(400, {"error": "incomplete request body"})
            return self._dispatch(body)

        def _respond(self) -> None:
            response = self._handle_request()
            # A message may repeat half a surrogate pair from the request, which UTF-8 can't hold;
            # backslashreplace writes it as \ud800, the JSON escape for the same character (#450).
            text = json.dumps(response.body, ensure_ascii=False)
            payload = text.encode("utf-8", errors="backslashreplace")
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _dispatch(self, body: bytes) -> HttpResponse:
            nonlocal dispatching
            with in_flight:
                if closing:
                    return HttpResponse(503, {"error": "the Writer is stopping"})
                dispatching += 1
            try:
                return dispatch_http(engine, self.command, self.path, body)
            finally:
                with in_flight:
                    dispatching -= 1
                    in_flight.notify_all()

        do_GET = do_POST = _respond

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.block_on_close = False  # never join handlers; the drain below waits instead
        if halt is not None:
            # shutdown() blocks until serve_forever returns, so it can't run on this thread.
            Thread(target=lambda: (halt.wait(), server.shutdown()), daemon=True).start()
        try:
            server.serve_forever()
        finally:
            # Also when serving fails: no dispatch may outlive this call and the writer lock.
            with in_flight:
                closing = True
                # Engine calls are local and short (no network), so this wait is bounded.
                in_flight.wait_for(lambda: dispatching == 0)


class _LayerStatus(NamedTuple):
    origins: dict[Layer, SourceOrigin | None]
    tags: dict[Layer, str | None]

    @property
    def degraded(self) -> tuple[Layer, ...]:
        return tuple(layer for layer in LAYERS if self.tags[layer])


def _layer_status(pulse: _PulseRead) -> _LayerStatus:
    """One scan for the origins and advisory tags of the newest Pulse Snapshot."""
    origins = dict.fromkeys(LAYERS, "empty")
    tags = dict.fromkeys(LAYERS, "empty" if pulse.snapshot_count else None)
    rows = (
        pulse.newest.group_by("layer")
        .agg(pl.col("origin", "feed_at", "feed_time_missing").first(), pl.col("is_fallback").any())
        .collect(engine="streaming")
    )
    for layer, origin, feed_at, missing, fallback in rows.iter_rows():
        origins[layer] = origin
        tag = None
        if fallback:
            tag = (origin or "unknown").replace("_", " ")
        elif origin == "live" and missing:
            tag = "time unknown"
        elif origin == "live" and feed_at and pulse.captured_at - feed_at > timedelta(hours=1):
            zone = LAYER_TABLE[layer].feed_zone
            tag = f"old {feed_at.astimezone(zone).date()}"
        tags[layer] = tag
    return _LayerStatus(origins, tags)


def _jsonable(value: object) -> object:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _take_writer_lock(path: Path) -> int:
    """An advisory flock on `path`, stamped with this PID; WriterLockedError if held."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        holder = os.read(fd, 32).decode("ascii", "replace").strip() or "unknown"
        os.close(fd)
        raise WriterLockedError(
            f"{path.parent} already has a writer (PID {holder}). To run a one-off capture: "
            "stop the writer unit, run once, then start it again."
        ) from None
    try:
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
    except BaseException:
        os.close(fd)  # never keep a lock the caller can't release
        raise
    return fd


def _has_current_boundary(path: Path | str) -> bool:
    return pl.read_parquet_metadata(path).get("airbox_boundary") == AIRBOX_BOUNDARY


@contextmanager
def pinned_scan(path: Path) -> Iterator[pl.LazyFrame]:
    """A lazy scan of the Parquet file at `path` as it is now, for every query collected
    inside the block: the file is opened once and scanned through `/dev/fd/N`, so an atomic
    rename over `path` mid-read can't mix two published versions. Raises FileNotFoundError
    if `path` is missing. `/dev/fd/N` assumes Linux (the Arch VM) or macOS.

    The scan has PULSE_SCHEMA: a column the file lacks (`origin`, in a file stored before
    origins were recorded) reads as null."""
    fd = os.open(path, os.O_RDONLY)
    try:
        pinned = f"/dev/fd/{fd}"
        pulse = pl.scan_parquet(pinned, schema=PULSE_SCHEMA, missing_columns="insert")
        if not _has_current_boundary(pinned):
            pulse = _check_airbox_history(pulse)
        yield pulse
    finally:
        os.close(fd)


def _check_airbox_history(pulse: pl.LazyFrame) -> pl.LazyFrame:
    """Check each distinct Air Sensor position once in files from before #325."""
    airbox = pl.col("layer") == "AirBox"
    positions = pulse.filter(airbox).select("lat", "lon").unique().collect(engine="streaming")
    outside = positions.filter(
        pl.Series(
            [not airbox_in_taipei(lat, lon) for lat, lon in positions.iter_rows()], dtype=pl.Boolean
        )
    )
    if outside.is_empty():
        return pulse
    return pulse.filter(~airbox | ~pl.struct("lat", "lon").is_in(outside.to_struct().implode()))


def publish_pulse(frame: pl.DataFrame, path: Path) -> None:
    """Publish Pulse Snapshots to `path` whole, by atomic write-and-rename, sorted by time so
    a query for one snapshot reads only the row groups that hold it."""
    ordered = frame.sort("captured_at", maintain_order=True)
    _atomic_write(
        path, lambda tmp: ordered.write_parquet(tmp, metadata={"airbox_boundary": AIRBOX_BOUNDARY})
    )


def publish_text(text: str, path: Path) -> None:
    _atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def _atomic_write(path: Path, write: Callable[[Path], object]) -> None:
    """Same-directory temp file, fsync, then os.replace: readers never see a torn file."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write(tmp)
        with tmp.open("r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
