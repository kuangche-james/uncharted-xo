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
from http.client import HTTPConnection, HTTPResponse
from pathlib import Path

import pytest

from conftest import free_port

STARTUP_SECONDS = 30
SNAPSHOT_LINE = re.compile(r"Pulse Snapshot (\S+): (\{.*\})$", re.MULTILINE)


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
def writer(
    tmp_path: Path, home: Path, request: pytest.FixtureRequest
) -> Iterator[Writer]:
    """The Writer process; an indirect parameter is the surface_state.json it starts on."""
    port = free_port()
    data = tmp_path / "data"
    if hasattr(request, "param"):
        data.mkdir()
        (data / "surface_state.json").write_bytes(request.param)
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


@pytest.mark.parametrize("writer", [b'{"district": nul'], indirect=True, ids=["damaged"])
def test_the_writer_process_starts_on_a_damaged_state_file(writer: Writer) -> None:
    assert writer.first_snapshot()["state"]["layer"] == "YouBike"

    request(writer.port, "POST", "/filter", {"layer": "AirBox"})

    assert request(writer.port, "GET", "/kpi")["state"]["layer"] == "AirBox"
    exit_code, journal = writer.stop(signal.SIGTERM)
    assert exit_code == 0, journal
    assert journal.count("surface_state.json") == 1  # one warning, with the reason
    assert "Expecting value" in journal


def raw_post(
    port: int, path: str, headers: tuple[str, ...], body: bytes = b"", *, eof: bool = False
) -> tuple[int, dict]:
    """Send exactly these headers and bytes. A short body needs EOF to end the read."""
    head = "\r\n".join((f"POST {path} HTTP/1.1", "Host: 127.0.0.1", *headers, "", ""))
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(head.encode("ascii") + body)
        if eof:
            client.shutdown(socket.SHUT_WR)
        with HTTPResponse(client) as response:
            response.begin()
            return response.status, json.load(response)


@pytest.mark.parametrize(
    ("headers", "body", "error"),
    [
        (("Content-Length: 30",), b"", "incomplete"),
        (("Content-Length: 30",), b'{"layer":"Parking"}', "incomplete"),
        (
            ("Transfer-Encoding: chunked",),
            b'13\r\n{"layer":"Parking"}\r\n0\r\n\r\n',
            "Transfer-Encoding is not supported",
        ),
        (
            ("transfer-encoding: gzip", "Content-Length: 16385"),
            b"",
            "Transfer-Encoding is not supported",
        ),
    ],
    ids=["missing", "valid-json", "chunked", "both-headers"],
)
def test_rejected_body_changes_neither_state_nor_log(
    writer: Writer, headers: tuple[str, ...], body: bytes, error: str
) -> None:
    before = writer.first_snapshot()["state"]
    state = writer.data / "surface_state.json"
    log = writer.data / "surface_log.jsonl"
    saved, logged = state.read_bytes(), log.read_bytes()

    for path in ("/filter", "/theme/reload", "/ack"):
        status, reply = raw_post(writer.port, path, headers, body, eof=True)

        assert status == 400, path
        assert error in reply["error"], path
        assert request(writer.port, "GET", "/kpi")["state"] == before, path
        assert state.read_bytes() == saved, path
        assert log.read_bytes() == logged, path


def raw_exchange(port: int, method: str, path: str, body: bytes = b"") -> tuple[int, bytes]:
    """The status and the response body's exact bytes."""
    client = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request(method, path, body)
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def test_an_unknown_state_id_with_half_a_surrogate_pair_is_404(writer: Writer) -> None:
    writer.first_snapshot()
    log = writer.data / "surface_log.jsonl"
    logged = log.read_bytes()
    ack = b'{"state_id":"%s","session_id":"s","applied_at":"2026-12-06T08:00:00+00:00"}'

    status, body = raw_exchange(writer.port, "POST", "/ack", ack % rb"\ud800")

    assert (status, body) == (404, rb'{"error": "no Surface Commit has state_id \ud800"}')
    assert json.loads(body.decode("utf-8"))["error"].endswith("\ud800")
    status, body = raw_exchange(writer.port, "POST", "/ack", ack % b"gone")
    assert (status, body) == (404, b'{"error": "no Surface Commit has state_id gone"}')
    assert log.read_bytes() == logged
    status, body = raw_exchange(writer.port, "GET", "/kpi")
    assert status == 200
    assert "中正區".encode() in body
    assert b"\\u" not in body


@pytest.mark.parametrize(("path", "theme_bump"), [("/filter", 0), ("/theme/reload", 1)])
@pytest.mark.parametrize("headers", [(), ("Content-Length: 0",)], ids=["no-length", "zero"])
def test_an_intentionally_empty_body_logs_one_surface_commit(
    writer: Writer, path: str, theme_bump: int, headers: tuple[str, ...]
) -> None:
    before = writer.first_snapshot()["state"]
    log = writer.data / "surface_log.jsonl"
    start = log.stat().st_size

    status, reply = raw_post(writer.port, path, headers)

    assert status == 200
    state = reply["state"]
    assert state["state_id"] != before["state_id"]
    assert state["theme_version"] == before["theme_version"] + theme_bump
    entries = [json.loads(line) for line in log.read_bytes()[start:].splitlines()]
    assert [e["state_id"] for e in entries if e["kind"] == "commit"] == [state["state_id"]]


def test_the_writer_accepts_up_to_16_kib(writer: Writer) -> None:
    writer.first_snapshot()
    body = b"{}".ljust(16384)

    assert raw_post(writer.port, "/filter", ("Content-Length: 16384",), body)[0] == 200
    assert raw_post(writer.port, "/filter", ("Content-Length: 16385",), body + b" ")[0] == 413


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
