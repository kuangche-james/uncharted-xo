"""PulseEngine: the deep module behind the HUD control plane and the Workbench.

Captures Pulse Snapshots into a 24h rolling Parquet file and keeps Surface State
in a separate JSON file (ADR-0002). Both are published by atomic write-and-rename.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import Enum, auto
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Literal, Protocol

import httpx
import polars as pl

from analytics.theme import ThemePalette, load_theme_palette
from analytics.transforms import (
    LAYERS,
    TAIPEI_DISTRICTS,
    District,
    Layer,
    newest_snapshot,
    parse_youbike,
    summarize_district_pulses,
)

type SourceOrigin = Literal["live", "last_good", "fixture", "empty"]

PACKAGE_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
TOP_DISTRICTS = 8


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


class FixtureLayerSource:
    """Serves the committed offline fixtures."""

    def __init__(self, fixtures_dir: Path = PACKAGE_FIXTURES_DIR) -> None:
        self.fixtures_dir = fixtures_dir

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        if layer != "YouBike":
            raise NotImplementedError(f"{layer} Layer arrives with issue #4")
        return RawLayerPayload(layer, (self.fixtures_dir / "youbike_immediate.json").read_bytes())


YOUBIKE_URL = "https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json"
HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class HttpxTaipeiSource:
    """Fetches each Layer from Taipei's open-data endpoints; raises on network errors and non-2xx."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=HTTP_TIMEOUT)

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        if layer != "YouBike":
            raise NotImplementedError(f"{layer} Layer arrives with issue #4")
        response = self._client.get(YOUBIKE_URL)
        response.raise_for_status()
        return RawLayerPayload(layer, response.content)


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

    def to_json(self) -> str:
        return json.dumps(_jsonable(asdict(self)), ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> SurfaceState:
        doc = json.loads(text)
        return cls(
            district=doc["district"],
            layer=doc["layer"],
            theme_version=int(doc["theme_version"]),
            updated_at=datetime.fromisoformat(doc["updated_at"]),
        )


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
    spatial_anomaly: float
    active_entities: int


@dataclass(frozen=True, slots=True)
class SnapshotReport:
    captured_at: datetime
    snapshot_count: int
    origins: dict[Layer, SourceOrigin]
    entity_counts: dict[Layer, int]
    polars_ms: float


@dataclass(frozen=True, slots=True)
class HudReadout:
    captured_at: datetime | None
    snapshot_count: int
    state: SurfaceState
    citywide_bikes: int
    top_districts: tuple[DistrictPulse, ...]
    polars_ms: float


class PulseEngine:
    def __init__(
        self,
        config: PulseConfig,
        source: LayerSource,
        clock: Callable[[], datetime],
        source_origin: SourceOrigin,
    ) -> None:
        self._config = config
        self._source = source
        self._source_origin = source_origin
        self._clock = clock
        self._parquet_lock = Lock()
        self._state_lock = Lock()
        config.data_dir.mkdir(parents=True, exist_ok=True)
        self._palette = load_theme_palette(config.theme_path)
        if self._state_path.exists():
            stored = SurfaceState.from_json(self._state_path.read_text(encoding="utf-8"))
            # The palette was just re-read; bump the version so watchers restyle to it.
            self._state = replace(
                stored, theme_version=stored.theme_version + 1, updated_at=clock()
            )
            _publish_text(self._state.to_json(), self._state_path)
        else:
            self._state = SurfaceState(
                district=None, layer="YouBike", theme_version=0, updated_at=clock()
            )
            _publish_text(self._state.to_json(), self._state_path)

    @classmethod
    def open(
        cls,
        *,
        config: PulseConfig = PulseConfig(),
        source: LayerSource | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> PulseEngine:
        return cls(
            config,
            source or HttpxTaipeiSource(),
            clock or (lambda: datetime.now(UTC)),
            source_origin="live",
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
            clock or (lambda: datetime.now(UTC)),
            source_origin="fixture",
        )

    @property
    def watch_paths(self) -> tuple[Path, Path]:
        """(taipei_pulse.parquet, surface_state.json), for the Workbench's file watchers."""
        return self._pulse_path, self._state_path

    @property
    def _pulse_path(self) -> Path:
        return self._config.data_dir / "taipei_pulse.parquet"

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
        if district is not UNSET and district is not None and district not in TAIPEI_DISTRICTS:
            raise ValueError(f"unknown District: {district!r}")
        if layer is not UNSET and layer not in LAYERS:
            raise ValueError(f"unknown Layer: {layer!r}")
        with self._state_lock:
            state = self._state
            palette = self._palette
            if district is not UNSET:
                state = replace(state, district=district)
            if layer is not UNSET:
                state = replace(state, layer=layer)
            if reload_theme:
                palette = load_theme_palette(self._config.theme_path)
                state = replace(state, theme_version=state.theme_version + 1)
            state = replace(state, updated_at=self._clock())
            _publish_text(state.to_json(), self._state_path)
            # Commit in memory only once the new theme_version is on disk.
            self._state, self._palette = state, palette
            return StateUpdate(state=state, palette=palette)

    def capture_snapshot(self, *, now: datetime | None = None) -> SnapshotReport:
        captured_at = now if now is not None else self._clock()
        payload = self._source.fetch_layer("YouBike")
        started = time.perf_counter()
        frame = parse_youbike(payload.primary, captured_at)
        if frame.is_empty():
            # Reject before touching storage: an empty capture must not replace a stored one.
            raise ValueError("no usable Bike Stations in the YouBike payload")
        with self._parquet_lock:
            history = self._read_pulse()
            if history is not None:
                # A capture at an existing time replaces that Pulse Snapshot.
                history = history.filter(pl.col("captured_at") != captured_at)
            pulse = frame if history is None else pl.concat([history, frame])
            newest = pulse["captured_at"].max()
            cutoff = newest - timedelta(hours=self._config.retention_hours)
            pulse = pulse.filter(pl.col("captured_at") >= cutoff)
            _publish_parquet(pulse, self._pulse_path)
            snapshot_count = pulse["captured_at"].n_unique()
        return SnapshotReport(
            captured_at=captured_at,
            snapshot_count=snapshot_count,
            origins={"YouBike": self._source_origin},
            entity_counts={"YouBike": frame.height},
            polars_ms=(time.perf_counter() - started) * 1000,
        )

    def theme(self) -> ThemePalette:
        return self._palette

    def hud_readout(self) -> HudReadout:
        started = time.perf_counter()
        if not self._pulse_path.exists():
            return HudReadout(
                captured_at=None,
                snapshot_count=0,
                state=self._state,
                citywide_bikes=0,
                top_districts=(),
                polars_ms=0.0,
            )
        # Read the file once, so a capture publishing mid-readout can't mix two versions.
        pulse_lf = pl.scan_parquet(self._pulse_path).collect(engine="streaming").lazy()
        stats = newest_snapshot(pulse_lf).select(
            pl.col("captured_at").max(),
            pl.col("available").filter(pl.col("layer") == "YouBike").sum().alias("bikes"),
        ).collect(engine="streaming")
        snapshot_count = (
            pulse_lf.select(pl.col("captured_at").n_unique()).collect(engine="streaming").item()
        )
        pulses = summarize_district_pulses(pulse_lf, active_layer="YouBike").sort(
            "rebalancing_urgency", descending=True, nulls_last=True
        )
        return HudReadout(
            captured_at=stats["captured_at"].item(),
            snapshot_count=snapshot_count,
            state=self._state,
            citywide_bikes=stats["bikes"].item(),
            top_districts=tuple(
                DistrictPulse(**row) for row in pulses.head(TOP_DISTRICTS).iter_rows(named=True)
            ),
            polars_ms=(time.perf_counter() - started) * 1000,
        )

    def _read_pulse(self) -> pl.DataFrame | None:
        if not self._pulse_path.exists():
            return None
        return pl.scan_parquet(self._pulse_path).collect(engine="streaming")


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
            request = json.loads(body or b"{}")
            if not isinstance(request, dict):
                raise TypeError("body must be a JSON object")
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
    return HttpResponse(404, {"error": f"no route for {method} {path}"})


LOOPBACK_HOST = "127.0.0.1"
MAX_BODY_BYTES = 16 * 1024  # /filter bodies are a few dozen bytes
REQUEST_TIMEOUT_SECONDS = 5


def serve_http(engine: PulseEngine, *, host: str = LOOPBACK_HOST, port: int = 8787) -> None:
    """Loopback TCP Driving Adapter for the HUD and the theme-set hook. Blocks until stopped."""
    if host != LOOPBACK_HOST:
        raise ValueError(f"serve_http binds only to {LOOPBACK_HOST}, not {host!r}")

    class Handler(BaseHTTPRequestHandler):
        timeout = REQUEST_TIMEOUT_SECONDS

        def _respond(self) -> None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY_BYTES:
                response = HttpResponse(413, {"error": f"body must be 0-{MAX_BODY_BYTES} bytes"})
            else:
                response = dispatch_http(engine, self.command, self.path, self.rfile.read(length))
            payload = json.dumps(response.body, ensure_ascii=False).encode("utf-8")
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = _respond

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()


def _jsonable(value: object) -> object:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _publish_parquet(frame: pl.DataFrame, path: Path) -> None:
    _atomic_write(path, frame.write_parquet)


def _publish_text(text: str, path: Path) -> None:
    _atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def _atomic_write(path: Path, write: Callable[[Path], object]) -> None:
    """Same-directory temp file, fsync, then os.replace: readers never see a torn file."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write(tmp)
        # Windows only fsyncs a handle opened for writing; "rb" fails there with EBADF.
        with tmp.open("r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
