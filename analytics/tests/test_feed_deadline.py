"""Exercise live downloads against a loopback Feed that never goes idle."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest

from analytics import engine, poller
from analytics.engine import HttpxTaipeiSource, PulseConfig, PulseEngine
from analytics.transforms import LAYER_TABLE
from conftest import FIXTURES_DIR, T0, free_port

BUDGET = 1.5


class Feeds:
    def __init__(self, scale: int):
        rows = json.loads((FIXTURES_DIR / "youbike_immediate.json").read_bytes())
        self.stations = json.dumps(
            [
                dict(row, sno=f"{copy}-{row['sno']}", available_rent_bikes=1)
                for copy in range(scale)
                for row in rows
            ]
        ).encode()
        self.bikes = 72 * scale
        self.slow = True
        self.sending = Event()
        self.disconnected = Event()


def use_loopback(port: int, patch: pytest.MonkeyPatch) -> None:
    root = f"http://127.0.0.1:{port}/"
    patch.setenv("NO_PROXY", "127.0.0.1")
    patch.setattr(engine, "FEED_DEADLINE_SECONDS", BUDGET)
    for layer, spec in LAYER_TABLE.items():
        secondary = root + spec.secondary_fixture if spec.secondary_fixture else None
        patch.setitem(
            LAYER_TABLE, layer, replace(spec, url=root + spec.fixture, secondary_url=secondary)
        )


@pytest.fixture(params=[1, 20], ids=["fixture", "live-scale"])
def feeds(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[Feeds]:
    feeds = Feeds(request.param)
    bodies = {path.name: path.read_bytes() for path in FIXTURES_DIR.iterdir() if path.is_file()}

    class Feed(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            if self.path != "/youbike_immediate.json":
                self.wfile.write(bodies[self.path[1:]])
                return
            self.wfile.write(feeds.stations)
            if not feeds.slow:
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


def test_trickling_feed_is_disconnected_at_the_total_deadline(feeds: Feeds) -> None:
    started = time.monotonic()
    with pytest.raises(httpx.TimeoutException):
        HttpxTaipeiSource().fetch_layer("YouBike")
    assert BUDGET <= time.monotonic() - started < BUDGET + 1
    assert feeds.disconnected.wait(1), "the Feed kept sending after fetch_layer returned"


def test_only_the_slow_layer_falls_back_and_it_recovers_next_capture(
    feeds: Feeds, tmp_path: Path
) -> None:
    with closing(PulseEngine.open(config=PulseConfig(data_dir=tmp_path))) as writer:
        for minute, origin, bikes in [
            (0, "fixture", 936),
            (1, "live", feeds.bikes),
            (2, "last_good", feeds.bikes),
        ]:
            feeds.slow = origin != "live"
            writer.capture_snapshot(now=T0 + timedelta(minutes=minute))
            hud = writer.hud_readout()
            assert hud.layer_origins == {"YouBike": origin, "Parking": "live", "AirBox": "live"}
            assert hud.citywide_bikes == bikes
            assert hud.snapshot_count == minute + 1


def test_writer_stops_during_a_trickling_download(feeds: Feeds, tmp_path: Path) -> None:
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
    ) as writer:
        try:
            assert feeds.sending.wait(10), "the Writer never reached the Feed"
            writer.terminate()
            assert writer.wait(timeout=BUDGET + 2) == 0
            assert feeds.disconnected.wait(1), "the download outlived the Writer"
        finally:
            if writer.poll() is None:
                writer.kill()
    reader = PulseEngine.open(config=PulseConfig(data_dir=tmp_path), read_only=True)
    assert reader.hud_readout().layer_origins["YouBike"] == "fixture"


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as patch:
        use_loopback(int(sys.argv[1]), patch)
        raise SystemExit(poller.main(sys.argv[2:]))
