"""Live Taipei LayerSource, exercised offline through httpx.MockTransport."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from analytics.engine import HttpxTaipeiSource, PulseCockpit, PulseConfig

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
YOUBIKE_URL = "https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json"


def test_live_source_fills_the_youbike_layer_from_the_taipei_url(tmp_path: Path) -> None:
    requested: list[str] = []

    def taipei(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=(FIXTURES_DIR / "youbike_immediate.json").read_bytes())

    source = HttpxTaipeiSource(client=httpx.Client(transport=httpx.MockTransport(taipei)))
    cockpit = PulseCockpit.open(
        config=PulseConfig(data_dir=tmp_path / "data", theme_path=tmp_path / "none.toml"),
        source=source,
        clock=lambda: datetime(2026, 12, 6, 8, 0, tzinfo=UTC),
    )

    report = cockpit.capture_snapshot()

    assert requested == [YOUBIKE_URL]
    assert report.origins == {"YouBike": "live"}
    assert report.entity_counts == {"YouBike": 72}


def test_live_source_raises_on_a_non_200_response() -> None:
    unavailable = httpx.MockTransport(lambda request: httpx.Response(503))
    source = HttpxTaipeiSource(client=httpx.Client(transport=unavailable))

    with pytest.raises(httpx.HTTPStatusError):
        source.fetch_layer("YouBike")
