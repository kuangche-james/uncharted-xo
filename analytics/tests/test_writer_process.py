"""`python -m analytics.poller --serve`: the Writer process, over a real socket and real signals."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

STARTUP_SECONDS = 30
SNAPSHOT_LINE = re.compile(r"Pulse Snapshot (\S+): (\{.*\})$", re.MULTILINE)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def request(port: int, method: str, path: str, body: dict[str, object] | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)


class Writer:
    def __init__(self, process: subprocess.Popen[str], port: int, data: Path) -> None:
        self.process, self.port, self.data = process, port, data

    def first_snapshot(self) -> dict:
        """GET /kpi once the HTTP API answers and the first capture has landed."""
        deadline = time.monotonic() + STARTUP_SECONDS
        while time.monotonic() < deadline:
            assert self.process.poll() is None, self.process.communicate()
            try:
                kpi = request(self.port, "GET", "/kpi")
            except OSError:
                kpi = {"captured_at": None}
            if kpi["captured_at"] is not None:
                return kpi
            time.sleep(0.1)
        raise AssertionError("the Writer never served a captured Pulse Snapshot")

    def stop(self, signum: int) -> tuple[int, str]:
        self.process.send_signal(signum)
        _, journal = self.process.communicate(timeout=15)
        return self.process.returncode, journal


@pytest.fixture
def writer(tmp_path: Path, home: Path) -> Iterator[Writer]:
    port = free_port()
    data = tmp_path / "data"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "analytics.poller",
            "--serve",
            "--fixtures",
            "--port",
            str(port),
            "--interval",
            "600",
            "--data-dir",
            str(data),
        ],
        cwd=tmp_path,
        env={**os.environ, "HOME": str(home)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    yield Writer(process, port, data)
    if process.poll() is None:
        process.kill()
        process.communicate()


def test_a_capture_and_a_filter_land_through_the_one_writer(writer: Writer) -> None:
    kpi = writer.first_snapshot()
    assert (kpi["snapshot_count"], kpi["citywide_bikes"]) == (1, 936)

    request(writer.port, "POST", "/filter", {"district": "大安區", "layer": "AirBox"})

    kpi = request(writer.port, "GET", "/kpi")
    assert (kpi["state"]["district"], kpi["state"]["layer"]) == ("大安區", "AirBox")
    saved = json.loads((writer.data / "surface_state.json").read_text(encoding="utf-8"))
    assert (saved["district"], saved["layer"]) == ("大安區", "AirBox")


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_a_stop_signal_shuts_down_the_poller_and_the_http_api(writer: Writer, signum: int) -> None:
    writer.first_snapshot()

    exit_code, journal = writer.stop(signum)

    assert exit_code == 0, journal
    with pytest.raises(OSError):
        request(writer.port, "GET", "/kpi")


def test_each_capture_logs_one_pulse_snapshot_line_for_the_gate_report(writer: Writer) -> None:
    kpi = writer.first_snapshot()

    _, journal = writer.stop(signal.SIGTERM)

    lines = SNAPSHOT_LINE.findall(journal)
    assert lines == [
        (kpi["captured_at"], "{'YouBike': 'fixture', 'Parking': 'fixture', 'AirBox': 'fixture'}")
    ]


def test_a_trickling_client_cannot_hold_up_a_stop(writer: Writer) -> None:
    writer.first_snapshot()
    stop_trickling = threading.Event()
    client = socket.create_connection(("127.0.0.1", writer.port))
    client.sendall(b"POST /filter HTTP/1.1\r\nHost: x\r\nContent-Length: 16384\r\n\r\n{")

    def trickle() -> None:
        # One byte a second stays under the 5 s socket timeout and never finishes the body.
        while not stop_trickling.wait(1):
            try:
                client.sendall(b" ")
            except OSError:
                return

    trickler = threading.Thread(target=trickle)
    trickler.start()
    # Let the server accept the connection (its loop polls every 0.5 s) and block on the body.
    time.sleep(1.5)
    try:
        started = time.monotonic()
        exit_code, journal = writer.stop(signal.SIGTERM)
        assert exit_code == 0, journal
        assert time.monotonic() - started < 10
    finally:
        stop_trickling.set()
        trickler.join()
        client.close()
