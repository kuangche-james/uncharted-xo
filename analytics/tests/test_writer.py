"""One writer per data folder: the Writer process, its lock, and its startup chores."""

from __future__ import annotations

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
    state.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError):
        PulseEngine.from_fixtures(data)

    state.unlink()
    writer = PulseEngine.from_fixtures(data)

    assert state.exists()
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
