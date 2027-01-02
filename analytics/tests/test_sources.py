"""Live Taipei LayerSource, exercised offline through a loopback HTTP server."""

from __future__ import annotations

import gzip
import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import replace
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest

from analytics import _feed, poller
from analytics.engine import HttpxTaipeiSource, HudReadout, PulseConfig, PulseEngine, dispatch_http
from analytics.transforms import LAYER_TABLE
from conftest import FIXTURES_DIR, NESTED, OVERSIZED, T0, free_port, nest, oversize

YOUBIKE_URL = "https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json"
TCMSV_AVAILABLE_URL = "https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_allavailable.json"
TCMSV_DESC_URL = "https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_alldesc.json"
AIRBOX_URL = "https://pm25.lass-net.org/data/last-all-airbox.json"


class TaipeiFeeds:
    """Serve each live URL from its fixture, counting requests."""

    def __init__(self) -> None:
        self.requests: Counter[str] = Counter()
        self.bodies = {
            YOUBIKE_URL: (FIXTURES_DIR / "youbike_immediate.json").read_bytes(),
            TCMSV_AVAILABLE_URL: (FIXTURES_DIR / "tcmsv_allavailable.json").read_bytes(),
            TCMSV_DESC_URL: (FIXTURES_DIR / "tcmsv_alldesc.json").read_bytes(),
            # The live AirBox feed is plain JSON; only the fixture is gzipped.
            AIRBOX_URL: gzip.decompress((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes()),
        }

        self.status = 200
        self.slow = False
        self.slow_headers = False
        self.pending: dict[str, Event] = {}
        self.release = Event()
        self.sending = Event()
        self.disconnected = Event()


BUDGET = 1.5


def use_loopback(port: int, patch: pytest.MonkeyPatch) -> None:
    # Keep the original URL in the path so the tests check the real endpoint choices.
    root = f"http://127.0.0.1:{port}/"
    # HTTPX can try to construct even an unused proxy before dialing loopback.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        patch.delenv(name, raising=False)
        patch.delenv(name.lower(), raising=False)
    patch.delenv("SSL_CERT_FILE", raising=False)
    patch.delenv("SSL_CERT_DIR", raising=False)
    for layer, spec in LAYER_TABLE.items():
        secondary = root + spec.secondary_url if spec.secondary_url else None
        patch.setitem(
            LAYER_TABLE, layer, replace(spec, url=root + spec.url, secondary_url=secondary)
        )


@pytest.fixture
def feeds(monkeypatch: pytest.MonkeyPatch) -> Iterator[TaipeiFeeds]:
    feeds = TaipeiFeeds()

    class Feed(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = self.path[1:]
            feeds.requests[url] += 1
            self.send_response(feeds.status)
            if feeds.slow_headers:
                self.flush_headers()
                self.wfile.write(b"X-Feed: pending")
            else:
                self.end_headers()
                self.wfile.write(feeds.bodies[url])
            if url in feeds.pending:
                # Keep the response open until the test signals the Writer group.
                feeds.pending[url].set()
                feeds.release.wait()
            if url != YOUBIKE_URL or not feeds.slow:
                return
            # Valid JSON with trailing whitespace. Even a complete-looking payload
            # must be discarded when the response never finishes.
            feeds.sending.set()
            try:
                for _ in range(120):
                    self.wfile.write(b" ")
                    time.sleep(0.05)
            except OSError:
                feeds.disconnected.set()

    with ThreadingHTTPServer(("127.0.0.1", 0), Feed) as server:
        feeds.port = server.server_port
        use_loopback(feeds.port, monkeypatch)
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield feeds
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(params=[1, 20], ids=["fixture", "live-scale"])
def scaled_feeds(
    request: pytest.FixtureRequest, feeds: TaipeiFeeds, monkeypatch: pytest.MonkeyPatch
) -> TaipeiFeeds:
    monkeypatch.setattr(_feed, "FEED_DEADLINE_SECONDS", BUDGET)
    rows = json.loads(feeds.bodies[YOUBIKE_URL])
    feeds.bodies[YOUBIKE_URL] = json.dumps(
        [
            dict(row, sno=f"{copy}-{row['sno']}", available_rent_bikes=1)
            for copy in range(request.param)
            for row in rows
        ]
    ).encode()
    feeds.bikes = 72 * request.param
    return feeds


@pytest.fixture
def trickle(scaled_feeds: TaipeiFeeds) -> TaipeiFeeds:
    scaled_feeds.slow = True
    return scaled_feeds


def test_live_source_fills_all_three_layers_from_the_taipei_urls(
    feeds: TaipeiFeeds, tmp_path: Path
) -> None:
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        clock=lambda: T0,
    )

    report = engine.capture_snapshot()

    assert set(feeds.requests) == {YOUBIKE_URL, TCMSV_AVAILABLE_URL, TCMSV_DESC_URL, AIRBOX_URL}
    assert report.origins == {"YouBike": "live", "Parking": "live", "AirBox": "live"}
    assert report.entity_counts == {"YouBike": 72, "Parking": 47, "AirBox": 24}


def test_frozen_feeds_keep_their_rows_and_show_their_dates_after_reopening(
    feeds: TaipeiFeeds, tmp_path: Path
) -> None:
    stations = json.loads(feeds.bodies[YOUBIKE_URL])
    stations[0]["updateTime"] = "2026-12-06 15:59:00"  # one minute before T0
    feeds.bodies[YOUBIKE_URL] = json.dumps(stations).encode()
    config = PulseConfig(data_dir=tmp_path / "data")
    with closing(PulseEngine.open(config=config)) as writer:
        writer.capture_snapshot(now=T0)

    reader = PulseEngine.open(config=config, read_only=True)
    kpi = dispatch_http(reader, "GET", "/kpi").body
    assert kpi["layer_origins"] == {"YouBike": "live", "Parking": "live", "AirBox": "live"}
    assert kpi["citywide_open_parking"] == 6242
    assert kpi["citywide_avg_pm25"] == pytest.approx(47 / 24)
    assert kpi["degraded_layers"] == ["Parking", "AirBox"]
    assert kpi["layer_tags"] == {
        "YouBike": None,
        "Parking": "old 2026-10-19",
        "AirBox": "old 2026-09-01",
    }


def test_parking_lot_metadata_is_refetched_once_an_hour_has_elapsed(feeds: TaipeiFeeds) -> None:
    elapsed = 0.0
    source = HttpxTaipeiSource(monotonic=lambda: elapsed)

    for elapsed, fetches in ((0.0, 1), (3599.0, 1), (3600.0, 2), (7199.0, 2), (7200.0, 3)):
        payload = source.fetch_layer("Parking")
        assert payload.secondary == feeds.bodies[TCMSV_DESC_URL]
        assert feeds.requests[TCMSV_DESC_URL] == fetches

    assert feeds.requests[TCMSV_AVAILABLE_URL] == 5


@pytest.fixture(params=[-8, 8], ids=["back", "ahead"])
def wall_after_jump(request: pytest.FixtureRequest) -> datetime:
    return T0 + timedelta(hours=request.param)


@pytest.mark.parametrize("copies", [1, 20], ids=["fixture", "live-scale"])
def test_parking_metadata_ages_through_suspend_and_wall_clock_changes(
    feeds: TaipeiFeeds, monkeypatch: pytest.MonkeyPatch, copies: int, wall_after_jump: datetime
) -> None:
    if copies > 1:
        metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
        metadata["data"]["park"] = [
            dict(lot, id=f"{copy}-{lot['id']}")
            for copy in range(copies)
            for lot in metadata["data"]["park"]
        ]
        feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata).encode()

    # The source's own clock. On Linux only CLOCK_BOOTTIME counts a suspend and can't be set.
    wall, since_boot = T0, 0.0
    monkeypatch.setattr("analytics.engine.utc_now", lambda: wall)
    read_clock = time.clock_gettime
    monkeypatch.setattr(time, "CLOCK_BOOTTIME", 7, raising=False)  # macOS has none
    monkeypatch.setattr(
        time,
        "clock_gettime",
        lambda clock: since_boot if clock == time.CLOCK_BOOTTIME else read_clock(clock),
    )
    source = HttpxTaipeiSource()

    source.fetch_layer("Parking")
    for since_boot, fetches in ((3599.0, 1), (3600.0, 2)):
        wall = wall_after_jump + timedelta(seconds=since_boot)
        source.fetch_layer("Parking")
        assert feeds.requests[TCMSV_DESC_URL] == fetches, "Age metadata by elapsed time"


def test_setting_the_wall_clock_does_not_change_when_parking_lots_are_refetched(
    feeds: TaipeiFeeds, tmp_path: Path, wall_after_jump: datetime
) -> None:
    wall, elapsed = T0, 0.0
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(monotonic=lambda: elapsed),
        clock=lambda: wall,
    )
    assert engine.capture_snapshot().entity_counts["Parking"] == 47
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    metadata["data"]["park"] = [
        lot for lot in metadata["data"]["park"] if lot["id"] != "TPE0011"
    ]  # TCMSV retires a lot within the hour
    feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata, ensure_ascii=False).encode("utf-8")

    for elapsed, lots in ((3599.0, 47), (3600.0, 46)):
        wall = wall_after_jump + timedelta(seconds=elapsed)
        report = engine.capture_snapshot()
        assert report.captured_at == wall
        assert report.origins["Parking"] == "live"
        assert report.entity_counts["Parking"] == lots


def test_live_source_raises_on_a_non_200_response(feeds: TaipeiFeeds) -> None:
    feeds.status = 503
    source = HttpxTaipeiSource()

    with pytest.raises(httpx.HTTPStatusError) as error:
        source.fetch_layer("YouBike")
    assert error.value.response.status_code == 503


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
                        {
                            "id": "TPE0011",
                            "area": "中正區",
                            "name": "lot",
                            "tw97x": "1",
                            "tw97y": "2",
                        }
                    ]
                }
            }
        ).encode(),
        json.dumps(
            {
                "data": {
                    "park": [
                        {"id": "A", "area": "中正區", "name": "a", "tw97x": "1", "tw97y": "2"},
                        {
                            "id": "B",
                            "area": "中正區",
                            "name": "b",
                            "tw97x": "1",
                            "tw97y": "2",
                            "totalcar": 0,
                        },
                        {
                            "id": "C",
                            "area": "中正區",
                            "name": "c",
                            "tw97x": "1",
                            "tw97y": "2",
                            "totalcar": -9,
                        },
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
def test_unusable_parking_lot_metadata_is_not_cached(feeds: TaipeiFeeds, body: bytes) -> None:
    good = feeds.bodies[TCMSV_DESC_URL]
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(monotonic=lambda: 0.0)

    with pytest.raises(ValueError):
        source.fetch_layer("Parking")
    feeds.bodies[TCMSV_DESC_URL] = good  # the endpoint recovers within the hour

    assert source.fetch_layer("Parking").secondary == good
    assert feeds.requests[TCMSV_DESC_URL] == 2


def test_a_lot_missing_a_car_count_leaves_the_live_parking_layer_live(
    feeds: TaipeiFeeds, tmp_path: Path
) -> None:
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
        clock=lambda: T0,
    )

    report = engine.capture_snapshot()

    assert report.origins["Parking"] == "live"
    assert report.entity_counts["Parking"] == 45  # the fixture's 47 kept lots, less those two


@pytest.mark.parametrize("field", ["id", "area", "name", "tw97x", "tw97y", "totalcar"])
def test_metadata_with_one_malformed_lot_is_still_served_and_cached(
    feeds: TaipeiFeeds, field: str
) -> None:
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    del metadata["data"]["park"][0][field]
    metadata["data"]["park"].append(None)
    body = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(monotonic=lambda: 0.0)

    assert source.fetch_layer("Parking").secondary == body
    assert source.fetch_layer("Parking").secondary == body
    assert feeds.requests[TCMSV_DESC_URL] == 1


def test_metadata_with_an_oversized_integer_is_still_served_and_cached(feeds: TaipeiFeeds) -> None:
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    metadata["data"]["park"][0]["totalcar"] = OVERSIZED
    body = oversize(json.dumps(metadata, ensure_ascii=False).encode("utf-8"))
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(monotonic=lambda: 0.0)

    assert source.fetch_layer("Parking").secondary == body
    assert source.fetch_layer("Parking").secondary == body
    assert feeds.requests[TCMSV_DESC_URL] == 1


def test_metadata_with_a_deeply_nested_value_is_still_served_and_cached(feeds: TaipeiFeeds) -> None:
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    metadata["data"]["park"][0]["extra"] = NESTED
    body = nest(json.dumps(metadata, ensure_ascii=False).encode("utf-8"), 100_000)
    feeds.bodies[TCMSV_DESC_URL] = body
    source = HttpxTaipeiSource(monotonic=lambda: 0.0)

    assert source.fetch_layer("Parking").secondary == body
    assert source.fetch_layer("Parking").secondary == body
    assert feeds.requests[TCMSV_DESC_URL] == 1


def test_metadata_with_half_its_lots_deeply_nested_is_refused(feeds: TaipeiFeeds) -> None:
    metadata = json.loads(feeds.bodies[TCMSV_DESC_URL])
    for lot in metadata["data"]["park"][:24]:
        lot["extra"] = NESTED
    body = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    feeds.bodies[TCMSV_DESC_URL] = nest(body, 100)

    with pytest.raises(ValueError, match="24 of 48"):
        HttpxTaipeiSource(monotonic=lambda: 0.0).fetch_layer("Parking")


def test_metadata_with_mostly_malformed_lots_is_refused_and_not_cached(feeds: TaipeiFeeds) -> None:
    good = feeds.bodies[TCMSV_DESC_URL]
    metadata = json.loads(good)
    for lot in metadata["data"]["park"][1:]:
        del lot["tw97x"]
    feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    source = HttpxTaipeiSource(monotonic=lambda: 0.0)

    with pytest.raises(ValueError, match="1 of 48"):
        source.fetch_layer("Parking")
    feeds.bodies[TCMSV_DESC_URL] = good

    assert source.fetch_layer("Parking").secondary == good


def test_parking_lot_metadata_that_joins_no_live_lot_is_refetched_next_capture(
    feeds: TaipeiFeeds, tmp_path: Path
) -> None:
    good = feeds.bodies[TCMSV_DESC_URL]
    # The check inside the source passes, but no lot in the metadata has an availability.
    metadata = json.loads(good)
    for lot in metadata["data"]["park"]:
        lot["id"] = f"NOT-IN-AVAILABILITY-{lot['id']}"
    feeds.bodies[TCMSV_DESC_URL] = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    elapsed = 0.0
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(monotonic=lambda: elapsed),
        clock=lambda: T0 + timedelta(seconds=elapsed),
    )

    first = engine.capture_snapshot()
    feeds.bodies[TCMSV_DESC_URL] = good  # TCMSV corrects its metadata within the hour
    elapsed = 300.0
    second = engine.capture_snapshot()

    assert first.origins["Parking"] == "fixture"
    assert second.origins["Parking"] == "live"
    assert second.entity_counts["Parking"] == 47


def test_parking_lot_metadata_that_yields_live_lots_stays_cached_for_the_hour(
    feeds: TaipeiFeeds, tmp_path: Path
) -> None:
    elapsed = 0.0
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        source=HttpxTaipeiSource(monotonic=lambda: elapsed),
        clock=lambda: T0 + timedelta(seconds=elapsed),
    )

    for elapsed in (0.0, 3599.0):
        assert engine.capture_snapshot().origins["Parking"] == "live"

    assert feeds.requests[TCMSV_AVAILABLE_URL] == 2
    assert feeds.requests[TCMSV_DESC_URL] == 1


@pytest.mark.parametrize("headers", [False, True], ids=["body", "headers"])
def test_trickling_feed_is_disconnected_at_the_total_deadline(
    trickle: TaipeiFeeds, headers: bool
) -> None:
    trickle.slow_headers = headers
    started = time.monotonic()
    with pytest.raises(httpx.TimeoutException):
        HttpxTaipeiSource().fetch_layer("YouBike")
    assert BUDGET <= time.monotonic() - started < BUDGET + 1
    assert trickle.disconnected.wait(1), "the Feed kept sending after fetch_layer returned"


def test_only_the_slow_layer_falls_back_and_it_recovers_next_capture(
    trickle: TaipeiFeeds, tmp_path: Path
) -> None:
    with closing(PulseEngine.open(config=PulseConfig(data_dir=tmp_path))) as writer:
        for minute, origin, bikes in [
            (0, "fixture", 936),
            (1, "live", trickle.bikes),
            (2, "last_good", trickle.bikes),
        ]:
            trickle.slow = origin != "live"
            writer.capture_snapshot(now=T0 + timedelta(minutes=minute))
            hud = writer.hud_readout()
            assert hud.layer_origins == {"YouBike": origin, "Parking": "live", "AirBox": "live"}
            assert hud.citywide_bikes == bikes
            assert hud.snapshot_count == minute + 1


@contextmanager
def running_writer(feeds: TaipeiFeeds, tmp_path: Path) -> Iterator[subprocess.Popen[bytes]]:
    with subprocess.Popen(
        [
            sys.executable,
            __file__,
            str(feeds.port),
            "--serve",
            "--port",
            str(free_port()),
            "--data-dir",
            str(tmp_path),
        ],
        cwd=tmp_path,
        start_new_session=True,
    ) as writer:
        try:
            yield writer
            assert writer.wait(timeout=BUDGET + 2) == 0
        finally:
            feeds.release.set()
            # A crashed Writer may have left download processes behind.
            if writer.returncode != 0:
                with suppress(ProcessLookupError):
                    os.killpg(writer.pid, signal.SIGKILL)


def saved_snapshot(tmp_path: Path) -> HudReadout:
    with closing(PulseEngine.open(config=PulseConfig(data_dir=tmp_path), read_only=True)) as reader:
        hud = reader.hud_readout()
        assert hud.snapshot_count == 1
        return hud


def test_group_stop_finishes_healthy_downloads(scaled_feeds: TaipeiFeeds, tmp_path: Path) -> None:
    feeds = scaled_feeds
    feeds.pending = {url: Event() for url in (YOUBIKE_URL, TCMSV_AVAILABLE_URL, AIRBOX_URL)}
    with running_writer(feeds, tmp_path) as writer:
        for url, pending in feeds.pending.items():
            assert pending.wait(10), f"the Writer never reached {url}"
        os.killpg(writer.pid, signal.SIGTERM)
        feeds.release.set()
    hud = saved_snapshot(tmp_path)
    assert hud.layer_origins == {"YouBike": "live", "Parking": "live", "AirBox": "live"}
    assert hud.citywide_bikes == feeds.bikes


@pytest.mark.parametrize("group", [False, True], ids=["parent", "group"])
def test_writer_stops_during_a_trickling_download(
    trickle: TaipeiFeeds, tmp_path: Path, capfd: pytest.CaptureFixture[str], group: bool
) -> None:
    with running_writer(trickle, tmp_path) as writer:
        assert trickle.sending.wait(10), "the Writer never reached the Feed"
        if group:
            os.killpg(writer.pid, signal.SIGTERM)
        else:
            writer.terminate()
    assert trickle.disconnected.wait(1), "the download outlived the Writer"
    assert f"exceeded {BUDGET}s" in capfd.readouterr().err
    hud = saved_snapshot(tmp_path)
    assert hud.layer_origins == {"YouBike": "fixture", "Parking": "live", "AirBox": "live"}


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as patch:
        use_loopback(int(sys.argv[1]), patch)
        _feed.FEED_DEADLINE_SECONDS = BUDGET
        raise SystemExit(poller.main(sys.argv[2:]))
