"""A readout never mixes two published versions of the Pulse file.

The writer replaces taipei_pulse.parquet whole by atomic rename while readers query it. Each
readout reads the file several times (newest time, newest snapshot, history), so every one of
those reads must see the same published version. These tests race a publisher against the
readouts; a mixed readout shows up as fields that belong to different versions.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread

import pytest

from analytics.engine import PulseConfig, PulseEngine
from analytics.scale import build_scale_folder
from conftest import FIXTURES_DIR, T0

READOUTS = 150


@pytest.fixture
def versions(tmp_path: Path) -> tuple[Path, Path]:
    """Two Pulse files that differ in snapshot count, newest time and Entity count."""
    live = tmp_path / "live"
    PulseEngine.from_fixtures(live, fixtures_dir=FIXTURES_DIR, clock=lambda: T0).capture_snapshot()
    PulseEngine.from_fixtures(
        tmp_path / "later", fixtures_dir=FIXTURES_DIR, clock=lambda: T0 + timedelta(hours=1)
    ).capture_snapshot()
    a = build_scale_folder(live / "taipei_pulse.parquet", tmp_path / "a", snapshots=3)
    b = build_scale_folder(
        tmp_path / "later" / "taipei_pulse.parquet", tmp_path / "b", snapshots=40, entity_multiplier=2
    )
    return a, b


@contextmanager
def publishing(versions: tuple[Path, Path], target: Path) -> Iterator[Callable[[], None]]:
    """Keep replacing `target` with each version in turn, by atomic rename, like the writer.

    Yields `await_replacement`: the body calls it mid-run to block until the publisher lands
    a fresh replacement, so the publisher provably runs while the body does, however the
    threads are scheduled.
    """
    halt = Event()
    racing = Event()  # set after each replacement lands
    staging = target.with_name(".staging.parquet")
    published = 0
    errors: list[BaseException] = []

    def publish() -> None:
        nonlocal published
        try:
            while not halt.is_set():
                for version in versions:
                    shutil.copyfile(version, staging)
                    os.replace(staging, target)
                    published += 1
                    racing.set()
        except BaseException as error:  # noqa: BLE001 - re-raised on the test's thread
            errors.append(error)
            racing.set()

    thread = Thread(target=publish, daemon=True)
    thread.start()
    assert racing.wait(timeout=10), "the publisher never replaced the file"
    before = published

    def await_replacement() -> None:
        racing.clear()
        assert racing.wait(timeout=10), "the publisher stopped while the body ran"

    try:
        yield await_replacement
        after = published  # before halt, so replacements during shutdown don't count
    finally:
        halt.set()
        thread.join()
    if errors:
        raise errors[0]
    # Overlap, not throughput: the publisher was still replacing the file during the body.
    assert after > before, "the publisher stopped before the body ran"


def reader_on(data_dir: Path, version: Path) -> PulseEngine:
    data_dir.mkdir(exist_ok=True)
    shutil.copyfile(version, data_dir / "taipei_pulse.parquet")
    return PulseEngine.open(config=PulseConfig(data_dir=data_dir), read_only=True)


def assert_never_mixed(
    versions: tuple[Path, Path], data_dir: Path, fingerprint: Callable[[PulseEngine], object]
) -> None:
    engine = reader_on(data_dir, versions[0])
    expected = {fingerprint(engine)}
    shutil.copyfile(versions[1], data_dir / "taipei_pulse.parquet")
    expected.add(fingerprint(engine))
    assert len(expected) == 2  # the two versions are told apart

    with publishing(versions, data_dir / "taipei_pulse.parquet") as await_replacement:
        seen = [fingerprint(engine) for _ in range(READOUTS // 2)]
        await_replacement()
        seen += [fingerprint(engine) for _ in range(READOUTS // 2)]

    assert set(seen) <= expected


def test_a_hud_readout_never_mixes_two_published_versions(
    versions: tuple[Path, Path], tmp_path: Path
) -> None:
    def fingerprint(engine: PulseEngine) -> object:
        readout = engine.hud_readout()
        return (
            readout.snapshot_count,
            readout.captured_at,
            len(readout.sparkline),
            readout.citywide_bikes,
        )

    assert_never_mixed(versions, tmp_path / "data", fingerprint)


def test_a_workbench_view_never_mixes_two_published_versions(
    versions: tuple[Path, Path], tmp_path: Path
) -> None:
    def fingerprint(engine: PulseEngine) -> object:
        view = engine.workbench_view()
        return (
            view.snapshot_count,
            view.captured_at,
            None if view.history is None else view.history.height,
            tuple(view.entities["captured_at"].unique()),
            view.entities.height,
            int(view.district_pulses["active_entities"].sum()),
        )

    assert_never_mixed(versions, tmp_path / "data", fingerprint)


def test_the_scale_builder_reads_one_published_version_of_live_data(
    versions: tuple[Path, Path], tmp_path: Path
) -> None:
    live = tmp_path / "data"
    live.mkdir()
    source = live / "taipei_pulse.parquet"
    shutil.copyfile(versions[0], source)

    with publishing(versions, source) as await_replacement:
        for run in range(READOUTS // 5):
            if run == READOUTS // 10:
                await_replacement()
            build_scale_folder(source, tmp_path / f"scratch-{run}", snapshots=2)
