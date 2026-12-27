"""The Python half of the M2 gate report (#48): live capture and readout timings on the VM."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from analytics.engine import FixtureLayerSource, PulseConfig, PulseEngine, RawLayerPayload
from analytics.gate import (
    live_capture_check,
    main,
    readout_timing_checks,
    run_gate,
    synthetic_day_checks,
)
from analytics.transforms import Layer
from conftest import FIXTURES_DIR, T0


def test_live_capture_passes_when_youbike_arrives_live(tmp_path: Path) -> None:
    live_feeds = FixtureLayerSource(FIXTURES_DIR)  # stands in for the Taipei hosts

    check = live_capture_check(tmp_path / "scratch", source=live_feeds)

    assert check.passed
    assert "'YouBike': 'live'" in check.detail


class YouBikeDown:
    """The live feeds, with the YouBike host unreachable."""

    def __init__(self) -> None:
        self._fixtures = FixtureLayerSource(FIXTURES_DIR)

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        if layer == "YouBike":
            raise OSError("YouBike feed is down")
        return self._fixtures.fetch_layer(layer)

    def reject(self, layer: Layer) -> None:
        pass


def test_live_capture_fails_when_youbike_falls_back(tmp_path: Path) -> None:
    check = live_capture_check(tmp_path / "scratch", source=YouBikeDown())

    assert not check.passed
    assert "'YouBike': 'fixture'" in check.detail


@pytest.fixture
def live_data(tmp_path: Path) -> Path:
    """The Writer's data folder, holding one captured Pulse Snapshot at T0."""
    data_dir = tmp_path / "data"
    PulseEngine.from_fixtures(
        data_dir, fixtures_dir=FIXTURES_DIR, clock=lambda: T0
    ).capture_snapshot()
    return data_dir


def test_both_readouts_pass_on_the_real_window_within_budget(live_data: Path) -> None:
    checks = readout_timing_checks(live_data, label="real window")

    assert [check.name for check in checks] == [
        "hud_readout under 100 ms (real window)",
        "workbench_view under 100 ms (real window)",
    ]
    assert all(check.passed for check in checks)
    assert all("1 Pulse Snapshot" in check.detail for check in checks)


def test_a_readout_over_budget_fails(live_data: Path) -> None:
    checks = readout_timing_checks(live_data, label="real window", budget_ms=0)

    assert not any(check.passed for check in checks)


def test_synthetic_day_times_both_readouts_over_1440_snapshots(
    live_data: Path, tmp_path: Path
) -> None:
    checks = synthetic_day_checks(live_data, tmp_path / "scratch")

    assert [check.name for check in checks] == [
        "hud_readout under 100 ms (synthetic 24h history)",
        "workbench_view under 100 ms (synthetic 24h history)",
    ]
    assert all("1440 Pulse Snapshots" in check.detail for check in checks)


def test_synthetic_day_leaves_the_real_data_folder_untouched(
    live_data: Path, tmp_path: Path
) -> None:
    before = {path.name: path.read_bytes() for path in live_data.iterdir() if path.is_file()}

    synthetic_day_checks(live_data, tmp_path / "scratch")

    after = {path.name: path.read_bytes() for path in live_data.iterdir() if path.is_file()}
    assert after == before


def test_run_gate_runs_every_check_in_report_order(live_data: Path) -> None:
    checks = run_gate(live_data, source=FixtureLayerSource(FIXTURES_DIR))

    assert [check.name for check in checks] == [
        "live YouBike capture (scratch folder)",
        "hud_readout under 100 ms (synthetic 24h history)",
        "workbench_view under 100 ms (synthetic 24h history)",
        "hud_readout under 100 ms (real window)",
        "workbench_view under 100 ms (real window)",
    ]
    assert all(check.passed for check in checks)


def test_a_check_that_raises_fails_and_the_rest_still_run(tmp_path: Path) -> None:
    no_capture_yet = tmp_path / "data"
    no_capture_yet.mkdir()

    checks = run_gate(no_capture_yet, source=FixtureLayerSource(FIXTURES_DIR))

    by_name = {check.name: check for check in checks}
    synthetic = by_name["synthetic 24h history"]
    assert not synthetic.passed
    assert "Error" in synthetic.detail
    assert by_name["live YouBike capture (scratch folder)"].passed
    assert "hud_readout under 100 ms (real window)" in by_name


def test_timing_an_empty_window_fails_instead_of_passing_trivially(tmp_path: Path) -> None:
    empty = tmp_path / "data"
    empty.mkdir()

    checks = readout_timing_checks(empty, label="real window")

    assert not any(check.passed for check in checks)
    assert all("no Pulse Snapshot" in check.detail for check in checks)


def test_the_cli_prints_one_markdown_line_per_check_and_exits_non_zero_on_a_fail(
    live_data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # --fixtures captures from the committed fixtures, so the live check must FAIL.
    exit_code = main(["--data-dir", str(live_data), "--fixtures"])

    lines = capsys.readouterr().out.splitlines()
    assert exit_code == 1
    assert len(lines) == 5
    assert lines[0].startswith(
        "- FAIL live YouBike capture (scratch folder): origins {'YouBike': 'fixture'"
    )
    assert lines[1].startswith(
        "- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: "
    )


def test_synthetic_day_fails_when_the_newest_snapshot_has_no_live_youbike(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    writer = PulseEngine.open(config=PulseConfig(data_dir=data_dir), source=YouBikeDown())
    writer.capture_snapshot()
    writer.close()

    checks = synthetic_day_checks(data_dir, tmp_path / "scratch")

    assert not any(check.passed for check in checks)
    assert all("YouBike is not live" in check.detail for check in checks)


def test_a_readout_that_raises_still_reports_one_line_per_readout(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "taipei_pulse.parquet").write_bytes(b"not parquet")

    checks = readout_timing_checks(data_dir, label="real window")

    assert [check.name for check in checks] == [
        "hud_readout under 100 ms (real window)",
        "workbench_view under 100 ms (real window)",
    ]
    assert not any(check.passed for check in checks)
    assert all("Error" in check.detail for check in checks)


def test_old_live_youbike_still_qualifies_for_synthetic_day_timings(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    config = PulseConfig(data_dir=data_dir)
    with closing(PulseEngine.open(config=config, source=FixtureLayerSource(FIXTURES_DIR))) as writer:
        writer.capture_snapshot(now=T0)

    checks = synthetic_day_checks(data_dir, tmp_path / "scratch")
    assert all("1440 Pulse Snapshots" in check.detail for check in checks)
