"""One writer per data folder: the Writer process, its lock, and its startup chores."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from analytics.engine import (
    PulseConfig,
    PulseEngine,
    WriterLockedError,
    dispatch_http,
    run_poller,
)
from analytics.poller import main
from conftest import GRUVBOX_TOML, T0


def test_a_second_writer_on_the_same_folder_is_refused_naming_the_holder(tmp_path: Path) -> None:
    data = tmp_path / "data"
    holder = PulseEngine.from_fixtures(data)

    with pytest.raises(WriterLockedError) as refused:
        PulseEngine.open(config=PulseConfig(data_dir=data))

    message = str(refused.value)
    assert f"PID {os.getpid()}" in message
    assert "stop the writer unit" in message
    assert holder.watch_paths[1].exists()
    holder.close()


def test_a_writer_that_fails_to_open_leaves_the_folder_unlocked(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    state = data / "surface_state.json"
    state.mkdir()  # it can't be read at all, like a file the Writer has no permission for
    with pytest.raises(OSError):
        PulseEngine.from_fixtures(data)

    state.rmdir()
    writer = PulseEngine.from_fixtures(data)

    assert state.exists()
    writer.close()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_a_writer_without_permission_to_read_the_state_file_stops(tmp_path: Path) -> None:
    writer = PulseEngine.from_fixtures(tmp_path / "data")
    writer.close()
    _, state = writer.watch_paths
    state.chmod(0)

    with pytest.raises(PermissionError):
        PulseEngine.from_fixtures(tmp_path / "data")

    assert not list(state.parent.glob("*.damaged"))


def saved_state(**changes: object) -> bytes:
    """surface_state.json as an earlier Writer left it, with `changes`; None drops the key."""
    doc = {
        "district": "大安區",
        "layer": "Parking",
        "theme_version": 3,
        "updated_at": T0.isoformat(),
        "state_id": "s",
    } | changes
    kept = {key: value for key, value in doc.items() if value is not None}
    return json.dumps(kept, ensure_ascii=False).encode()


@pytest.mark.parametrize(
    "damaged",
    [
        b"not json",
        b"",
        b"[" * 100_000,  # RecursionError, not ValueError
        b"[1, 2]",
        saved_state(theme_version=[3]),
        saved_state(theme_version="3"),
        saved_state(theme_version=int("9" * 4300)),  # one more digit can't be written as JSON
        saved_state(state_id=["s"]),
        saved_state(updated_at="x" * 100_000),
        saved_state(layer=None),
        saved_state().replace("大".encode(), b"\xff" * 1000),
        saved_state(layer="Weather"),
        saved_state(layer=["Parking"]),
        saved_state(district="板橋區"),
        saved_state(district=["大安區"] * 1000),
    ],
    ids=[
        "invalid-json", "empty", "nested-too-deeply", "not-an-object", "version-list", "version-text", "huge-version",
        "state-id-list", "long-text", "missing-key", "invalid-utf-8", "unknown-layer", "layer-list", "unknown-district",
        "district-list",
    ],
)  # fmt: skip
def test_a_writer_starts_on_the_default_state_when_the_saved_one_is_damaged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, damaged: bytes
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    state = data / "surface_state.json"
    state.write_bytes(damaged)

    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)

    assert (data / "surface_state.json.damaged").read_bytes() == damaged
    warnings = [r for r in caplog.records if "surface_state.json" in r.message]
    assert [r.levelname for r in warnings] == ["WARNING"]
    assert len(warnings[0].message) < 500  # the reason, never the whole file
    writer.capture_snapshot()
    readout = writer.hud_readout()
    assert (readout.state.district, readout.state.layer) == (None, "YouBike")
    assert readout.citywide_bikes == 936
    workbench = PulseEngine.open(config=PulseConfig(data_dir=data), read_only=True)
    view = workbench.workbench_view()
    assert (view.state, view.entities.height) == (readout.state, 72)
    writer.set_state(district="中正區", layer="AirBox")
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert (saved["district"], saved["layer"]) == ("中正區", "AirBox")
    writer.close()


def test_only_the_newest_damaged_state_file_is_kept(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    for damaged in (b"first", b"second"):
        (data / "surface_state.json").write_bytes(damaged)
        PulseEngine.from_fixtures(data).close()

    kept = [path.read_bytes() for path in data.iterdir() if "damaged" in path.name]
    assert kept == [b"second"]


@pytest.mark.parametrize("starts", [1, 2], ids=["reader-on-version-0", "reader-on-version-1"])
def test_an_open_workbench_restyles_after_a_damaged_state_file(tmp_path: Path, starts: int) -> None:
    data = tmp_path / "data"
    theme_file = tmp_path / "theme" / "colors.toml"
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")
    for _ in range(starts):
        PulseEngine.from_fixtures(data, theme_path=theme_file).close()
    workbench = PulseEngine.open(
        config=PulseConfig(data_dir=data, theme_path=theme_file), read_only=True
    )
    assert workbench.workbench_view().palette.background == "#282828"

    # The theme changes while the Writer is down, and the saved state is damaged.
    theme_file.write_text(GRUVBOX_TOML.replace("#282828", "#1d2021"), encoding="utf-8")
    (data / "surface_state.json").write_bytes(b"")
    writer = PulseEngine.from_fixtures(data, theme_path=theme_file)

    view = workbench.workbench_view()
    assert view.state == writer.hud_readout().state
    assert view.palette == writer.theme()
    assert view.palette.background == "#1d2021"
    writer.close()


def test_a_one_off_capture_while_the_writer_runs_exits_with_the_steps(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    data = tmp_path / "data"
    writer = PulseEngine.from_fixtures(data)  # the running Writer

    exit_code = main(["--fixtures", "--once", "--data-dir", str(data)])

    assert exit_code == 1
    assert f"PID {os.getpid()}" in caplog.text
    assert "run once" in caplog.text
    writer.close()


def test_the_poller_reads_its_data_folder_from_taipei_pulse_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAIPEI_PULSE_DATA_DIR", str(tmp_path / "shared"))

    assert main(["--fixtures", "--once"]) == 0
    assert main(["--fixtures", "--once", "--data-dir", str(tmp_path / "override")]) == 0

    assert (tmp_path / "shared" / "taipei_pulse.parquet").exists()
    assert (tmp_path / "override" / "taipei_pulse.parquet").exists()


def test_a_writer_clears_temp_files_a_power_off_left_behind(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    stray = [data / ".taipei_pulse.parquet.k3j9.tmp", data / ".surface_state.json.x81q.tmp"]
    for path in stray:
        path.write_bytes(b"torn")
    keep = data / "notes.tmp"
    keep.write_text("not ours", encoding="utf-8")

    writer = PulseEngine.from_fixtures(data)

    assert not any(path.exists() for path in stray)
    assert keep.exists()
    writer.close()


def test_a_reader_leaves_temp_files_alone(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    in_flight = data / ".surface_state.json.x81q.tmp"  # maybe the Writer's publish in progress
    in_flight.write_bytes(b"half")

    PulseEngine.open(config=PulseConfig(data_dir=data), read_only=True)

    assert in_flight.exists()


class ThemeArrivesTicks(threading.Event):
    """Halts after `limit` waits; Omarchy writes colors.toml during the first one."""

    def __init__(self, theme_file: Path, limit: int) -> None:
        super().__init__()
        self.theme_file = theme_file
        self.limit = limit
        self.waits = 0

    def wait(self, timeout: float | None = None) -> bool:
        self.waits += 1
        if self.waits == 1:
            self.theme_file.parent.mkdir()
            self.theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")
        if self.waits >= self.limit:
            self.set()
        return self.is_set()


def test_the_writer_leaves_the_fallback_palette_once_colors_toml_is_readable(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    theme_file = tmp_path / "theme" / "colors.toml"  # unreadable when the Writer opens
    writer = PulseEngine.from_fixtures(data, theme_path=theme_file, clock=lambda: T0)
    workbench = PulseEngine.open(
        config=PulseConfig(data_dir=data, theme_path=theme_file), read_only=True
    )
    assert dispatch_http(writer, "GET", "/theme").body["is_fallback"] is True

    run_poller(writer, interval_seconds=60, halt=ThemeArrivesTicks(theme_file, limit=2))

    theme = dispatch_http(writer, "GET", "/theme").body
    assert (theme["background"], theme["is_fallback"]) == ("#282828", False)
    view = workbench.workbench_view()
    assert view.state.theme_version == writer.hud_readout().state.theme_version == 1
    assert view.palette.background == "#282828"
    writer.close()


def test_a_closed_writer_refuses_to_write(tmp_path: Path) -> None:
    writer = PulseEngine.from_fixtures(tmp_path / "data")
    writer.close()

    with pytest.raises(RuntimeError, match="closed"):
        writer.set_state(district="大安區")
    with pytest.raises(RuntimeError, match="closed"):
        writer.capture_snapshot()
    with pytest.raises(RuntimeError, match="closed"):
        writer.acknowledge("any", "s-1", T0)
