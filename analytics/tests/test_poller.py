"""The 60s poller loop and its `python -m analytics.poller` command line."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import (
    FixtureLayerSource,
    PulseConfig,
    PulseEngine,
    RawLayerPayload,
    run_poller,
)
from analytics.poller import main
from analytics.transforms import Layer
from conftest import FIXTURES_DIR, T0


class Ticks(threading.Event):
    """A halt Event whose waits advance a fake clock, and that halts after `limit` waits."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit
        self.waited: list[float | None] = []
        self.now = T0

    def wait(self, timeout: float | None = None) -> bool:
        self.waited.append(timeout)
        self.now += timedelta(seconds=timeout or 0)
        if len(self.waited) >= self.limit:
            self.set()
        return self.is_set()


def snapshot_times(engine: PulseEngine) -> list[datetime]:
    pulse = pl.scan_parquet(engine.watch_paths[0]).collect(engine="streaming")
    return sorted(pulse["captured_at"].unique())


def test_the_poller_captures_once_per_interval_until_halted(tmp_path: Path) -> None:
    ticks = Ticks(limit=3)
    engine = PulseEngine.from_fixtures(tmp_path / "data", clock=lambda: ticks.now)

    run_poller(engine, interval_seconds=60, halt=ticks)

    assert ticks.waited == [60, 60, 60]
    assert snapshot_times(engine) == [T0 + timedelta(minutes=m) for m in (0, 1, 2)]


class OutageSource:
    """Every Layer is down until `outage` is cleared."""

    def __init__(self) -> None:
        self.outage = True
        self._fixtures = FixtureLayerSource(FIXTURES_DIR)

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        if self.outage:
            raise OSError("Taipei open data is down")
        return self._fixtures.fetch_layer(layer)

    def reject(self, layer: Layer) -> None:
        pass


class RecoveryTicks(Ticks):
    """Ends the outage during the first wait."""

    def __init__(self, source: OutageSource, limit: int) -> None:
        super().__init__(limit)
        self.source = source

    def wait(self, timeout: float | None = None) -> bool:
        self.source.outage = False
        return super().wait(timeout)


def test_the_poller_keeps_polling_through_a_total_outage(tmp_path: Path) -> None:
    source = OutageSource()
    ticks = RecoveryTicks(source, limit=2)
    config = PulseConfig(
        data_dir=tmp_path / "data",
        fixtures_dir=tmp_path / "no-fixtures",
    )
    engine = PulseEngine.open(config=config, source=source, clock=lambda: ticks.now)

    run_poller(engine, interval_seconds=60, halt=ticks)

    assert snapshot_times(engine) == [T0 + timedelta(minutes=1)]


def test_cli_once_with_fixtures_and_demo_backfill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        ["--fixtures", "--once", "--backfill-demo", "3", "--data-dir", str(tmp_path / "data")]
    )

    assert exit_code == 0
    pulse = pl.scan_parquet(tmp_path / "data" / "taipei_pulse.parquet").collect(engine="streaming")
    assert pulse["captured_at"].n_unique() == 4
    assert pulse["is_synthetic"].sum() == 3 * 143  # three synthetic copies of 143 entities
    assert "snapshots=4" in capsys.readouterr().out


def test_cli_rejects_a_negative_backfill(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["--fixtures", "--once", "--backfill-demo", "-1", "--data-dir", str(tmp_path)])

    assert exited.value.code == 2


def test_an_already_halted_poller_captures_nothing(tmp_path: Path) -> None:
    halt = threading.Event()
    halt.set()
    engine = PulseEngine.from_fixtures(tmp_path / "data")

    run_poller(engine, interval_seconds=60, halt=halt)

    assert not engine.watch_paths[0].exists()


@pytest.mark.parametrize("interval", ["0", "-1", "nan", "inf"])
def test_cli_rejects_an_interval_that_is_not_a_positive_number(
    tmp_path: Path, interval: str
) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["--fixtures", "--interval", interval, "--data-dir", str(tmp_path)])

    assert exited.value.code == 2


@pytest.mark.parametrize("damage", ["missing", "empty-ring"])
def test_a_damaged_city_boundary_cannot_erase_existing_history(tmp_path: Path, damage: str) -> None:
    data = tmp_path / "data"
    args = ["--fixtures", "--once", "--data-dir", str(data)]
    assert main(args) == 0
    path = data / "taipei_pulse.parquet"
    pl.read_parquet(path).write_parquet(path)  # no boundary metadata in a pre-#325 file
    original = path.read_bytes()

    # Start a fresh Writer from a copy of the package missing its boundary resource.
    src = tmp_path / "src"
    shutil.copytree(
        FIXTURES_DIR.parent / "src" / "analytics",
        src / "analytics",
        ignore=shutil.ignore_patterns("*.geojson", "__pycache__"),
    )
    if damage == "empty-ring":
        (src / "analytics" / "taipei.geojson").write_text(
            '{"features":[{"geometry":{"coordinates":[[]]}}]}', encoding="utf-8"
        )
    (tmp_path / "fixtures").symlink_to(FIXTURES_DIR)
    run = subprocess.run(
        [sys.executable, "-m", "analytics.poller", *args],
        cwd=src,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert run.returncode != 0
    assert "taipei.geojson" in run.stderr
    assert path.read_bytes() == original
