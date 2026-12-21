"""Shared test data, and the one way tests keep the real Omarchy theme out."""

from __future__ import annotations

import json
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics.engine import FixtureLayerSource, RawLayerPayload
from analytics.transforms import Layer

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)  # the instant every test captures at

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
