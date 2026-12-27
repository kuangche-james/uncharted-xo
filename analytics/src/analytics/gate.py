"""`python -m analytics.gate`: the Python checks of the M2 gate report (#48, decided in #39).

    python -m analytics.gate              # live feeds; data from $TAIPEI_PULSE_DATA_DIR
    python -m analytics.gate --fixtures   # dry run offline: the live check FAILs by design

Prints one Markdown line per check, `- PASS <name>: <detail>` or `- FAIL ...`, and exits 1
if any check failed.

`omarchy/gate-report.sh` runs it on the VM. Every check works in scratch folders and never
writes the real `data/`, so the Writer keeps running.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from analytics.engine import (
    PULSE_FILENAME,
    LayerSource,
    PulseConfig,
    PulseEngine,
)
from analytics.scale import build_scale_folder

BUDGET_MS = 100.0
LIVE_CAPTURE = "live YouBike capture (scratch folder)"
SYNTHETIC_DAY = "synthetic 24h history"
REAL_WINDOW = "real window"
RUNS = 5


@dataclass(frozen=True, slots=True)
class GateCheck:
    name: str
    passed: bool
    detail: str

    def markdown(self) -> str:
        return f"- {'PASS' if self.passed else 'FAIL'} {self.name}: {self.detail}"


def live_capture_check(
    scratch_dir: Path, *, source: LayerSource | None = None, fixtures: bool = False
) -> GateCheck:
    """One `capture_snapshot()` from the live feeds into `scratch_dir`: PASS when YouBike is live.

    `source` replaces the live Taipei feeds (tests only); `fixtures` captures from the committed
    fixtures, labelled as such, for a dry run."""
    if fixtures:
        engine = PulseEngine.from_fixtures(scratch_dir)
    else:
        engine = PulseEngine.open(config=PulseConfig(data_dir=scratch_dir), source=source)
    try:
        report = engine.capture_snapshot()
    finally:
        engine.close()
    return GateCheck(
        LIVE_CAPTURE,
        report.origins["YouBike"] == "live",
        f"origins {report.origins}",
    )


def best_ms(action: Callable[[], object], runs: int = RUNS) -> float:
    """The fastest of `runs` calls, in milliseconds."""
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        action()
        timings.append((time.perf_counter() - started) * 1000)
    return min(timings)


READOUTS = ("hud_readout", "workbench_view")


def _error_detail(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


def _failed_readouts(label: str, budget_ms: float, detail: str) -> list[GateCheck]:
    return [
        GateCheck(f"{name} under {budget_ms:g} ms ({label})", False, detail) for name in READOUTS
    ]


def readout_timing_checks(
    data_dir: Path, *, label: str, budget_ms: float = BUDGET_MS, runs: int = RUNS
) -> list[GateCheck]:
    """Time `hud_readout` and `workbench_view` on a reader of `data_dir`, best of `runs`.
    Always one check per readout: a readout that raises FAILs with the error."""
    try:
        reader = PulseEngine.open(config=PulseConfig(data_dir=data_dir), read_only=True)
    except Exception as error:  # noqa: BLE001 - report it per readout, as below
        return _failed_readouts(label, budget_ms, _error_detail(error))
    try:
        try:
            snapshots = reader.hud_readout().snapshot_count
        except Exception as error:  # noqa: BLE001
            return _failed_readouts(label, budget_ms, _error_detail(error))
        if snapshots == 0:
            return _failed_readouts(label, budget_ms, "no Pulse Snapshot to time")
        plural = "" if snapshots == 1 else "s"
        checks = []
        for name in READOUTS:
            check_name = f"{name} under {budget_ms:g} ms ({label})"
            try:
                ms = best_ms(getattr(reader, name), runs)
            except Exception as error:  # noqa: BLE001 - the other readout still gets timed
                checks.append(GateCheck(check_name, False, _error_detail(error)))
                continue
            checks.append(
                GateCheck(
                    check_name,
                    ms < budget_ms,
                    f"best of {runs}: {ms:.1f} ms over {snapshots} Pulse Snapshot{plural}",
                )
            )
        return checks
    finally:
        reader.close()


def synthetic_day_checks(data_dir: Path, scratch_dir: Path) -> list[GateCheck]:
    """Time both readouts on a scratch copy of the newest Pulse Snapshot in `data_dir` plus
    1,439 copies at 60 s spacing (#39 Q2). Only `scratch_dir` is written.

    FAILs untimed unless the copied snapshot's YouBike came live: a copy of fallback rows
    would not stand for live station counts. The copy is checked, not `data_dir`, since the
    Writer may publish a new snapshot in between."""
    build_scale_folder(data_dir / PULSE_FILENAME, scratch_dir)
    reader = PulseEngine.open(config=PulseConfig(data_dir=scratch_dir), read_only=True)
    try:
        hud = reader.hud_readout()
    finally:
        reader.close()
    # Age warnings are advisory. This timing check only excludes missing or fallback rows.
    if "YouBike" in hud.degraded_layers and hud.layer_origins["YouBike"] != "live":
        return _failed_readouts(
            SYNTHETIC_DAY,
            BUDGET_MS,
            f"the newest Pulse Snapshot's YouBike is not live (degraded: {', '.join(hud.degraded_layers)})",
        )
    return readout_timing_checks(scratch_dir, label=SYNTHETIC_DAY)


def run_gate(
    data_dir: Path, *, source: LayerSource | None = None, fixtures: bool = False
) -> list[GateCheck]:
    """Every Python gate check, in report order. A check that raises becomes one FAIL and the
    rest still run. `source` and `fixtures` are as in `live_capture_check`."""
    with tempfile.TemporaryDirectory(prefix="gate-report-") as scratch:
        steps: list[tuple[str, Callable[[], list[GateCheck]]]] = [
            (
                LIVE_CAPTURE,
                lambda: [
                    live_capture_check(Path(scratch, "live"), source=source, fixtures=fixtures)
                ],
            ),
            (SYNTHETIC_DAY, lambda: synthetic_day_checks(data_dir, Path(scratch, "day"))),
            (REAL_WINDOW, lambda: readout_timing_checks(data_dir, label=REAL_WINDOW)),
        ]
        checks: list[GateCheck] = []
        for name, step in steps:
            try:
                checks.extend(step())
            except Exception as error:  # noqa: BLE001 - one broken check must not hide the rest
                checks.append(GateCheck(name, False, _error_detail(error)))
        return checks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.gate", description="The Python checks of the M2 gate report."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("TAIPEI_PULSE_DATA_DIR") or "data"),
        help="the Writer's data folder, read only (default: $TAIPEI_PULSE_DATA_DIR, else data)",
    )
    parser.add_argument(
        "--fixtures",
        action="store_true",
        help="capture from the committed fixtures instead of the live feeds (the live check FAILs)",
    )
    args = parser.parse_args(argv)
    checks = run_gate(args.data_dir, fixtures=args.fixtures)
    for check in checks:
        print(check.markdown(), flush=True)
    return 0 if all(check.passed for check in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
