"""Shared test data, and the one way tests keep the real Omarchy theme out."""

from __future__ import annotations

import json
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analytics.engine import FixtureLayerSource, RawLayerPayload
from analytics.transforms import Layer

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)  # the instant every test captures at

# One digit past what CPython converts by default. `json.dumps` can't write such an integer either,
# so a test puts OVERSIZED where the integer goes and passes the payload through `oversize`.
OVERSIZED = "<oversized integer>"


def oversize(payload: bytes) -> bytes:
    """`payload` with each OVERSIZED value as a bare 4,301-digit JSON integer."""
    assert json.dumps(OVERSIZED).encode() in payload
    return payload.replace(json.dumps(OVERSIZED).encode(), b"9" * 4301)


# A test puts NESTED where a deeply nested value goes and passes the payload through `nest`. Python's
# decoder takes the first depth and raises RecursionError on the second (#443).
NESTED = "<nested value>"
TOO_DEEP = (100, 100_000)


def nest(payload: bytes, levels: int) -> bytes:
    """`payload` with each NESTED value as `levels` arrays inside each other."""
    assert json.dumps(NESTED).encode() in payload
    return payload.replace(json.dumps(NESTED).encode(), b"[" * levels + b"]" * levels)


GRUVBOX_TOML = """
accent = "#d79921"
foreground = "#ebdbb2"
background = "#282828"
muted = "#928374"
red = "#cc241d"
dark_background = "#1d2021"
green = "#98971a"
yellow = "#d79921"
blue = "#458588"
magenta = "#b16286"
cyan = "#689d6a"
"""


class DownSource:
    """Every live feed is down, so each capture falls back to the fixtures."""

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        raise OSError(f"{layer} feed is down")

    def reject(self, layer: Layer) -> None:
        pass


INACTIVE_STATION = {
    "sno": "x",
    "sna": "n",
    "sarea": "大安區",
    "Quantity": 10,
    "available_rent_bikes": 5,
    "available_return_bikes": 5,
    "latitude": 25.03,
    "longitude": 121.54,
    "mday": "",
    "act": "0",
}


class FlakySource:
    """Serves the fixtures as if live, except for the Layers the test breaks."""

    def __init__(self) -> None:
        self.failing: set[Layer] = set()
        self.payloads: dict[Layer, bytes] = {}
        self._fixtures = FixtureLayerSource(FIXTURES_DIR)

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        if layer in self.failing:
            raise OSError(f"{layer} feed is down")
        if layer in self.payloads:
            return RawLayerPayload(layer, self.payloads[layer])
        return self._fixtures.fetch_layer(layer)

    def reject(self, layer: Layer) -> None:
        pass


def stations_by_district(stressed_and_total: dict[str, tuple[int, int]]) -> bytes:
    """Active Bike Stations per District: `(stressed, total)`, the stressed ones bike-starved."""
    stations = [
        {
            **INACTIVE_STATION,
            "sno": f"{district}-{i}",
            "sarea": district,
            "act": "1",
            "available_rent_bikes": 0 if i < stressed else 5,
        }
        for district, (stressed, total) in stressed_and_total.items()
        for i in range(total)
    ]
    return json.dumps(stations, ensure_ascii=False).encode("utf-8")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty HOME, so a theme_path of None loads no Omarchy theme: Tokyo Night."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


def free_port() -> int:
    """A loopback port nothing listens on right now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# Hand-written Surface Log lines (ADR-0006), at seconds from T0.


def at(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).isoformat()


def commit(state_id: str, seconds: float, cause: str = "filter") -> dict[str, object]:
    state = {
        "district": None,
        "layer": "YouBike",
        "theme_version": 0,
        "updated_at": at(seconds),
        "state_id": state_id,
    }
    return {"kind": "commit", "state_id": state_id, "cause": cause, "state": state}


def landed(state_id: str, seconds: float, cause: str = "filter") -> list[dict[str, object]]:
    """A commit and the `published` line the Writer appends once its publish succeeds."""
    return [commit(state_id, seconds, cause), {"kind": "published", "state_id": state_id}]


def ack(state_id: str, seconds: float, session_id: str = "s-1") -> dict[str, object]:
    return {
        "kind": "ack",
        "state_id": state_id,
        "session_id": session_id,
        "applied_at": at(seconds - 0.1),
        "received_at": at(seconds),
    }


def write_log(path: Path, *lines: dict[str, object]) -> Path:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path
