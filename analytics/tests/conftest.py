"""Shared test data, and the one way tests keep the real Omarchy theme out."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics.engine import RawLayerPayload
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


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty HOME, so a theme_path of None loads no Omarchy theme: Tokyo Night."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path
