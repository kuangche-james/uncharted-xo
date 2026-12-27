"""Live Taipei LayerSource, exercised offline through httpx.MockTransport."""

from __future__ import annotations

import gzip
import json
from collections import Counter
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from analytics.engine import HttpxTaipeiSource, PulseConfig, PulseEngine, dispatch_http
from conftest import FIXTURES_DIR, T0

YOUBIKE_URL = "https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json"
TCMSV_AVAILABLE_URL = "https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_allavailable.json"
TCMSV_DESC_URL = "https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_alldesc.json"
AIRBOX_URL = "https://pm25.lass-net.org/data/last-all-airbox.json"


class TaipeiFeeds:
    """MockTransport handler serving each live URL from its fixture, counting requests."""

    def __init__(self) -> None:
        self.requests: Counter[str] = Counter()
        self.bodies = {
            YOUBIKE_URL: (FIXTURES_DIR / "youbike_immediate.json").read_bytes(),
            TCMSV_AVAILABLE_URL: (FIXTURES_DIR / "tcmsv_allavailable.json").read_bytes(),
            TCMSV_DESC_URL: (FIXTURES_DIR / "tcmsv_alldesc.json").read_bytes(),
            # The live AirBox feed is plain JSON; only the fixture is gzipped.
            AIRBOX_URL: gzip.decompress((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes()),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests[url] += 1
        return httpx.Response(200, content=self.bodies[url])

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))


def test_live_source_fills_all_three_layers_from_the_taipei_urls(tmp_path: Path) -> None:
    feeds = TaipeiFeeds()
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(client=feeds.client()),
        clock=lambda: T0,
    )

    report = engine.capture_snapshot()

    assert set(feeds.requests) == {YOUBIKE_URL, TCMSV_AVAILABLE_URL, TCMSV_DESC_URL, AIRBOX_URL}
    assert report.origins == {"YouBike": "live", "Parking": "live", "AirBox": "live"}
    assert report.entity_counts == {"YouBike": 72, "Parking": 47, "AirBox": 26}


def test_frozen_feeds_keep_their_rows_and_show_their_dates_after_reopening(tmp_path: Path) -> None:
    feeds = TaipeiFeeds()
    stations = json.loads(feeds.bodies[YOUBIKE_URL])
    stations[0]["updateTime"] = "2026-12-06 15:59:00"  # one minute before T0
    feeds.bodies[YOUBIKE_URL] = json.dumps(stations).encode()
    config = PulseConfig(data_dir=tmp_path / "data")
    source = HttpxTaipeiSource(client=feeds.client())
    with closing(PulseEngine.open(config=config, source=source)) as writer:
        writer.capture_snapshot(now=T0)

    reader = PulseEngine.open(config=config, read_only=True)
    kpi = dispatch_http(reader, "GET", "/kpi").body
    assert kpi["layer_origins"] == {"YouBike": "live", "Parking": "live", "AirBox": "live"}
    assert kpi["citywide_open_parking"] == 6242
    assert kpi["citywide_avg_pm25"] == pytest.approx(51 / 26)
    assert kpi["degraded_layers"] == ["Parking", "AirBox"]
    assert kpi["layer_tags"] == {
        "YouBike": None, "Parking": "old 2026-10-19", "AirBox": "old 2026-09-01"
    }


def test_parking_lot_metadata_is_refetched_only_after_an_hour() -> None:
    feeds = TaipeiFeeds()
    now = T0
    source = HttpxTaipeiSource(client=feeds.client(), clock=lambda: now)

    for minutes in (0, 59, 61):
        now = T0 + timedelta(minutes=minutes)
        payload = source.fetch_layer("Parking")
        assert payload.secondary == feeds.bodies[TCMSV_DESC_URL]

    assert feeds.requests[TCMSV_AVAILABLE_URL] == 3
    assert feeds.requests[TCMSV_DESC_URL] == 2


def test_live_source_raises_on_a_non_200_response() -> None:
    unavailable = httpx.MockTransport(lambda request: httpx.Response(503))
    source = HttpxTaipeiSource(client=httpx.Client(transport=unavailable))

    with pytest.raises(httpx.HTTPStatusError):
        source.fetch_layer("YouBike")


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"data": {"park": []}}',
        b'{"data": {"park": [{"id": "TPE0011"}]}}',
        json.dumps(
            {
                "data": {
                    "park": [
                        {"id": "TPE0011", "area": "中正區", "name": "lot", "tw97x": "1", "tw97y": "2"}
                    ]
                }
            }
        ).encode(),
        json.dumps(
            {
                "data": {
                    "park": [
                        {"id": "A", "area": "中正區", "name": "a", "tw97x": "1", "tw97y": "2"},
                        {"id": "B", "area": "中正區", "name": "b", "tw97x": "1", "tw97y": "2", "totalcar": 0},
                        {"id": "C", "area": "中正區", "name": "c", "tw97x": "1", "tw97y": "2", "totalcar": -9},
                    ]
                }
            }
        ).encode(),
    ],
    ids=[
        "malformed",
        "no-lots",
        "lot-without-fields",
        "no-lot-with-totalcar",
        "no-lot-with-a-positive-totalcar",
    ],
)
def test_unusable_parking_lot_metadata_is_not_cached(body: bytes) -> None:
    feeds = TaipeiFeeds()
    good = feeds.bodies[TCMSV_DESC_URL]
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(client=feeds.client(), clock=lambda: T0)

    with pytest.raises(ValueError):
        source.fetch_layer("Parking")
    feeds.bodies[TCMSV_DESC_URL] = good  # the endpoint recovers within the hour

    assert source.fetch_layer("Parking").secondary == good
    assert feeds.requests[TCMSV_DESC_URL] == 2


def test_a_lot_missing_a_car_count_leaves_the_live_parking_layer_live(tmp_path: Path) -> None:
    feeds = TaipeiFeeds()
    for url, lot_id, count in (
        (TCMSV_DESC_URL, "TPE0011", "totalcar"),
        (TCMSV_AVAILABLE_URL, "TPE0055", "availablecar"),
    ):
        payload = json.loads(feeds.bodies[url])
        for lot in payload["data"]["park"]:
            if lot["id"] == lot_id:
                del lot[count]
        feeds.bodies[url] = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(client=feeds.client()),
        clock=lambda: T0,
    )

    report = engine.capture_snapshot()

    assert report.origins["Parking"] == "live"
    assert report.entity_counts["Parking"] == 45  # the fixture's 47 kept lots, less those two


@pytest.mark.parametrize("field", ["id", "area", "name", "tw97x", "tw97y", "totalcar"])
def test_metadata_with_one_malformed_lot_is_still_served_and_cached(field: str) -> None:
    feeds = TaipeiFeeds()
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    del metadata["data"]["park"][0][field]
    metadata["data"]["park"].append(None)
    body = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(client=feeds.client(), clock=lambda: T0)

    assert source.fetch_layer("Parking").secondary == body
    assert source.fetch_layer("Parking").secondary == body
    assert feeds.requests[TCMSV_DESC_URL] == 1


def test_metadata_with_mostly_malformed_lots_is_refused_and_not_cached() -> None:
    feeds = TaipeiFeeds()
    good = feeds.bodies[TCMSV_DESC_URL]
    metadata = json.loads(good)
    for lot in metadata["data"]["park"][1:]:
        del lot["tw97x"]
    feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    source = HttpxTaipeiSource(client=feeds.client(), clock=lambda: T0)

    with pytest.raises(ValueError, match="1 of 48"):
        source.fetch_layer("Parking")
    feeds.bodies[TCMSV_DESC_URL] = good

    assert source.fetch_layer("Parking").secondary == good


def test_parking_lot_metadata_that_joins_no_live_lot_is_refetched_next_capture(
    tmp_path: Path,
) -> None:
    feeds = TaipeiFeeds()
    good = feeds.bodies[TCMSV_DESC_URL]
    # The check inside the source passes, but no lot in the metadata has an availability.
    metadata = json.loads(good)
    for lot in metadata["data"]["park"]:
        lot["id"] = f"NOT-IN-AVAILABILITY-{lot['id']}"
    feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    now = T0
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(client=feeds.client(), clock=lambda: now),
        clock=lambda: now,
    )

    first = engine.capture_snapshot()
    feeds.bodies[TCMSV_DESC_URL] = good  # TCMSV corrects its metadata within the hour
    now = T0 + timedelta(minutes=5)
    second = engine.capture_snapshot()

    assert first.origins["Parking"] == "fixture"
    assert second.origins["Parking"] == "live"
    assert second.entity_counts["Parking"] == 47


def test_parking_lot_metadata_that_yields_live_lots_stays_cached_for_the_hour(
    tmp_path: Path,
) -> None:
    feeds = TaipeiFeeds()
    now = T0
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(client=feeds.client(), clock=lambda: now),
        clock=lambda: now,
    )

    for minutes in (0, 59):
        now = T0 + timedelta(minutes=minutes)
        assert engine.capture_snapshot().origins["Parking"] == "live"

    assert feeds.requests[TCMSV_AVAILABLE_URL] == 2
    assert feeds.requests[TCMSV_DESC_URL] == 1
