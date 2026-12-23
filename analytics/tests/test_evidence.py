"""`python -m analytics.evidence` (#136), run as `omarchy/capture-evidence.sh` will: on an evidence
folder holding the captured files, with the session windows and probe results given by flag."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics.engine import PulseEngine
from analytics.evidence import main
from analytics.gate import readout_timing_checks
from conftest import T0, ack, at, landed, write_log

# As omarchy/gate-report.sh writes it: the gate's lines, then the same lines again as raw output.
GATE_LINES = """\
- PASS live YouBike capture (scratch folder): origins {'YouBike': 'live'}
- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: 41.7 ms over 1440 Pulse Snapshots
- PASS workbench_view under 100 ms (synthetic 24h history): best of 5: 63.2 ms over 1440 Pulse Snapshots
- PASS hud_readout under 100 ms (real window): best of 5: 9.8 ms over 212 Pulse Snapshots
- PASS workbench_view under 100 ms (real window): best of 5: 14.0 ms over 1 Pulse Snapshot
"""
GATE_MD = f"## Gate report\n\n{GATE_LINES}\n### Raw output\n\n```\n{GATE_LINES}```\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" + b"\x00\x00\x00\x00IEND\xaeB`\x82"
SCREENSHOTS = (
    "console-baseline-tokyo-night.png",
    "console-filtered-district.png",
    "console-theme-switched.png",
    "e2e-district.png",
    "e2e-layer-Parking.png",
)

# The scripted session runs from 10 s to 60 s after T0, the owner's from 100 s to 160 s.
SURFACE_LOG = [
    *landed("boot", 0, cause="writer_start"),
    *landed("s-filter", 12),
    ack("s-filter", 12.4, session_id="tile"),
    *landed("s-theme", 30, cause="theme"),
    ack("s-theme", 31.2, session_id="tile"),
    *landed("gate-restore", 61),
    ack("gate-restore", 61.3, session_id="tile"),
    *landed("o-filter", 110),
    ack("o-filter", 110.2, session_id="tile"),
    ack("o-filter", 110.9, session_id="phone"),
]


@dataclass
class Capture:
    """What `omarchy/capture-evidence.sh` holds when it calls the assembler."""

    evidence: Path
    inputs: Path
    flags: dict[str, Path] = field(default_factory=dict)

    def put(self, name: str, content: object) -> Path:
        """A captured file in the evidence folder: bytes and text as they are, else JSON."""
        return _put(self.evidence / name, content)

    def give(self, flag: str, content: object) -> None:
        """A file outside the evidence folder, named by `flag`."""
        self.flags[flag] = _put(self.inputs / f"{flag.strip('-')}.json", content)

    def log(self, *lines: dict[str, object]) -> None:
        write_log(self.evidence / "surface_log.jsonl", *lines)

    def assemble(self) -> int:
        flags = [str(part) for pair in self.flags.items() for part in pair]
        return main([str(self.evidence), *flags])

    def read(self, name: str) -> dict:
        return json.loads((self.evidence / name).read_text(encoding="utf-8"))


def _put(path: Path, content: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        text = content if isinstance(content, str) else json.dumps(content)
        path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def capture(tmp_path: Path) -> Capture:
    capture = Capture(tmp_path / "evidence", tmp_path / "inputs")
    capture.evidence.mkdir()
    capture.put("gate.md", GATE_MD)
    capture.log(*SURFACE_LOG)
    capture.put("e2e-summary.json", {"steps": [{"tap": "district-中正區", "tap_ms": 48}]})
    capture.put("packages-pacman.txt", "bun 1.3.4-1\nhyprland 0.57.0-2\n")
    capture.put("baseline.json", {"hyprland": "0.57.0-2"})
    capture.put("rebuild.json", {"mode": "rerun", "total_s": 74, "result": "READY"})
    for name in ("kpi", "theme", "surface_state"):
        capture.put(f"expected/{name}.json", {"captured": name})
    for name in SCREENSHOTS:
        capture.put(f"screenshots/{name}", PNG)
    capture.give(
        "--scripted-window",
        {"started_at": at(10), "ended_at": at(60), "alt_theme": "catppuccin-latte"},
    )
    capture.give("--owner-window", {"started_at": at(100), "ended_at": at(160)})
    return capture


def test_sessions_json_maps_each_session_to_its_commits_and_workbench_sessions(
    capture: Capture,
) -> None:
    assert capture.assemble() == 0

    sessions = capture.read("sessions.json")
    scripted = sessions["sessions"]["scripted"]
    assert scripted["started_at"] == "2026-12-06T08:00:10+00:00"
    assert scripted["ended_at"] == "2026-12-06T08:01:00+00:00"
    assert scripted["state_ids"] == ["s-filter", "s-theme"]
    assert scripted["workbench_session_ids"] == ["tile"]
    assert "catppuccin-latte" in scripted["notes"]
    owner = sessions["sessions"]["owner-operated"]
    assert owner["state_ids"] == ["o-filter"]
    assert owner["workbench_session_ids"] == ["tile", "phone"]
    assert sessions["independent"] == 0
    assert "M5" in sessions["independent_note"]


def test_verdicts_json_judges_every_commit_and_totals_them_by_session_and_cause(
    capture: Capture,
) -> None:
    assert capture.assemble() == 0

    verdicts = capture.read("verdicts.json")
    assert [
        (c["state_id"], c["session"], c["cause"], c["verdict"]) for c in verdicts["commits"]
    ] == [
        ("boot", "unassigned", "writer_start", "missing"),
        ("s-filter", "scripted", "filter", "confirmed"),
        ("s-theme", "scripted", "theme", "confirmed"),
        ("gate-restore", "unassigned", "filter", "confirmed"),
        ("o-filter", "owner-operated", "filter", "confirmed"),
    ]
    assert verdicts["commits"][1]["updated_at"] == "2026-12-06T08:00:12+00:00"
    assert verdicts["commits"][1]["first_ack_at"] == "2026-12-06T08:00:12.400000+00:00"
    assert verdicts["totals"] == {
        "scripted": {
            "filter": {"confirmed": 1},
            "theme": {"confirmed": 1},
            "theme_recovered": {},
            "writer_start": {},
        },
        "owner-operated": {
            "filter": {"confirmed": 1},
            "theme": {},
            "theme_recovered": {},
            "writer_start": {},
        },
        "unassigned": {
            "filter": {"confirmed": 1},
            "theme": {},
            "theme_recovered": {},
            "writer_start": {"missing": 1},
        },
    }


@pytest.mark.parametrize("cause", ["filter", "theme", "theme_recovered", "a_cause_added_later"])
@pytest.mark.parametrize(
    ("verdict", "acks"), [("late", [ack("bad", 26)]), ("missing", [])], ids=["late", "missing"]
)
def test_a_late_or_missing_verdict_in_a_session_fails_but_still_leaves_the_evidence(
    capture: Capture,
    capsys: pytest.CaptureFixture[str],
    cause: str,
    verdict: str,
    acks: list[dict[str, object]],
) -> None:
    capture.log(*SURFACE_LOG, *landed("bad", 20, cause=cause), *acks)

    assert capture.assemble() == 1

    assert f"bad ({cause}, scripted) is {verdict}" in capsys.readouterr().err
    assert capture.read("verdicts.json")["totals"]["scripted"][cause][verdict] == 1


def test_a_failing_owner_operated_commit_fails_too(capture: Capture) -> None:
    capture.log(*SURFACE_LOG, *landed("bad", 120))

    assert capture.assemble() == 1


def test_superseded_and_writer_start_commits_never_fail(capture: Capture) -> None:
    capture.log(
        *SURFACE_LOG,
        *landed("restart", 20, cause="writer_start"),  # nobody answers a Writer start in time
        *landed("double-tap", 40),
        *landed("landed", 40.5),
        ack("landed", 41),
    )

    assert capture.assemble() == 0

    totals = capture.read("verdicts.json")["totals"]["scripted"]
    assert totals["writer_start"] == {"missing": 1}
    assert totals["filter"] == {"confirmed": 2, "superseded": 1}


def test_a_late_or_missing_commit_outside_both_sessions_is_only_recorded(
    capture: Capture,
) -> None:
    capture.log(*SURFACE_LOG, *landed("between", 80), *landed("after", 500))

    assert capture.assemble() == 0

    assert capture.read("verdicts.json")["totals"]["unassigned"]["filter"]["missing"] == 2


def test_a_commit_still_waiting_for_its_verdict_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    tomorrow = (datetime.now(UTC) - T0).total_seconds() + 86_400  # a Writer clock ahead of ours
    capture.log(*SURFACE_LOG, *landed("pending", tomorrow))
    capture.give("--owner-window", {"started_at": at(100), "ended_at": at(tomorrow + 1)})

    assert capture.assemble() == 1

    assert "pending (filter, owner-operated) has no verdict yet" in capsys.readouterr().err


def test_timings_json_holds_the_gates_polars_readouts(capture: Capture) -> None:
    assert capture.assemble() == 0

    assert capture.read("timings.json")["polars"] == {
        "synthetic 24h history": {
            "hud_readout": {"best_ms": 41.7, "runs": 5, "snapshots": 1440, "passed": True},
            "workbench_view": {"best_ms": 63.2, "runs": 5, "snapshots": 1440, "passed": True},
        },
        "real window": {
            "hud_readout": {"best_ms": 9.8, "runs": 5, "snapshots": 212, "passed": True},
            "workbench_view": {"best_ms": 14.0, "runs": 5, "snapshots": 1, "passed": True},
        },
    }


def test_the_polars_readouts_are_read_as_analytics_gate_prints_them(
    capture: Capture, tmp_path: Path
) -> None:
    writer = PulseEngine.from_fixtures(tmp_path / "data", clock=lambda: T0)
    writer.capture_snapshot()
    writer.close()
    printed = readout_timing_checks(tmp_path / "data", label="synthetic 24h history", runs=2)
    over_budget = readout_timing_checks(tmp_path / "data", label="real window", budget_ms=0)
    capture.put("gate.md", "\n".join(check.markdown() for check in [*printed, *over_budget]))

    assert capture.assemble() == 0

    polars = capture.read("timings.json")["polars"]
    day, real = polars["synthetic 24h history"], polars["real window"]
    for name in ("hud_readout", "workbench_view"):
        assert (day[name]["runs"], day[name]["snapshots"], day[name]["passed"]) == (2, 1, True)
        assert real[name]["best_ms"] > 0
        assert not real[name]["passed"]


@pytest.mark.parametrize(
    "readout", ["no Pulse Snapshot to time", "best of 5: 9.8.1 ms over 212 Pulse Snapshots"]
)
def test_a_gate_report_without_a_readout_timing_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str], readout: str
) -> None:
    capture.put("gate.md", GATE_MD.replace("best of 5: 9.8 ms over 212 Pulse Snapshots", readout))

    assert capture.assemble() == 1

    assert "gate.md has no timing for hud_readout (real window)" in capsys.readouterr().err
    real_window = capture.read("timings.json")["polars"]["real window"]
    assert real_window["hud_readout"] is None
    assert real_window["workbench_view"]["best_ms"] == 14.0


def test_timings_json_holds_commit_to_ack_latency_by_session_and_cause(capture: Capture) -> None:
    # Answers after 100, 200, 300 ... ms: 20 filters (p95 is the 19th), 30 themes (the 29th)
    taps = [
        line
        for cause, count, start in (("filter", 20, 200), ("theme", 30, 500))
        for n in range(1, count + 1)
        for line in (
            *landed(f"{cause}-{n}", start + 10 * n, cause=cause),
            ack(f"{cause}-{n}", start + 10 * n + n / 10),
        )
    ]
    capture.log(*SURFACE_LOG, *taps)
    capture.give("--owner-window", {"started_at": at(200), "ended_at": at(900)})

    assert capture.assemble() == 0

    latency = capture.read("timings.json")["commit_to_ack"]
    assert latency["owner-operated"]["filter"] == {
        "count": 20,
        "min_ms": 100.0,
        "median_ms": 1050.0,
        "p95_ms": 1900.0,
        "max_ms": 2000.0,
    }
    assert latency["scripted"]["filter"]["median_ms"] == 400.0
    assert latency["scripted"]["theme"]["median_ms"] == 1200.0
    assert latency["owner-operated"]["theme"]["p95_ms"] == 2900.0
    assert latency["unassigned"]["theme"] == {
        "count": 0,
        "min_ms": None,
        "median_ms": None,
        "p95_ms": None,
        "max_ms": None,
    }
    assert latency["unassigned"]["filter"]["count"] == 2


def test_latency_counts_late_answers_but_not_superseded_ones(capture: Capture) -> None:
    capture.log(
        *SURFACE_LOG,
        *landed("late", 20),
        ack("late", 26),
        *landed("double-tap", 40),
        *landed("landed", 40.5),
        ack("landed", 41),
        ack("double-tap", 41.1),
    )

    assert capture.assemble() == 1

    latency = capture.read("timings.json")["commit_to_ack"]["scripted"]["filter"]
    assert (latency["count"], latency["max_ms"]) == (3, 6000.0)


def test_timings_json_merges_the_other_measurements(capture: Capture) -> None:
    capture.give("--cold-start", {"boot_to_console_s": 41.2})
    capture.give("--steady-state", {"units": {"writer": {"rss_kb": 180_000}}})
    capture.give("--painter-bench", {"tiny-skia": {"cold": {"window_ms": 900}}})
    capture.give("--bringup", {"started_at": at(0), "ended_at": at(5430)})

    assert capture.assemble() == 0

    timings = capture.read("timings.json")
    assert timings["e2e"] == {"steps": [{"tap": "district-中正區", "tap_ms": 48}]}
    assert timings["rebuild"] == {"mode": "rerun", "total_s": 74, "result": "READY"}
    assert timings["cold_start"] == {"boot_to_console_s": 41.2}
    assert timings["steady_state"] == {"units": {"writer": {"rss_kb": 180_000}}}
    assert timings["painter_bench"] == {"tiny-skia": {"cold": {"window_ms": 900}}}
    assert timings["bringup_wall_minutes"] == {
        "started_at": "2026-12-06T08:00:00+00:00",
        "ended_at": "2026-12-06T09:30:30+00:00",
        "wall_minutes": 90.5,
    }


def test_a_bringup_file_gives_only_its_wall_clock(capture: Capture) -> None:
    """The owner's active time is not recorded, even when the file holds an estimate (#140)."""
    capture.give(
        "--bringup", {"started_at": at(0), "ended_at": at(90), "active_minutes_estimate": 35}
    )

    assert capture.assemble() == 0

    assert capture.read("timings.json")["bringup_wall_minutes"] == {
        "started_at": "2026-12-06T08:00:00+00:00",
        "ended_at": "2026-12-06T08:01:30+00:00",
        "wall_minutes": 1.5,
    }


def test_a_skipped_measurement_is_null_and_said_so(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    capture.give("--cold-start", {"boot_to_console_s": 41.2})
    del capture.flags["--owner-window"]

    assert capture.assemble() == 0

    timings = capture.read("timings.json")
    assert timings["steady_state"] is None
    assert timings["painter_bench"] is None
    assert timings["bringup_wall_minutes"] is None
    assert capture.read("sessions.json")["sessions"]["owner-operated"] is None
    skipped = capsys.readouterr().out
    assert "--owner-window, --steady-state, --painter-bench, --bringup" in skipped


def test_manifest_json_lists_every_file_with_its_sha256_and_size(capture: Capture) -> None:
    capture.put("packages-pacman.txt", "abc")

    assert capture.assemble() == 0

    manifest = capture.read("manifest.json")
    assert [file["path"] for file in manifest["files"]] == [
        "baseline.json",
        "e2e-summary.json",
        "expected/kpi.json",
        "expected/surface_state.json",
        "expected/theme.json",
        "gate.md",
        "packages-pacman.txt",
        "rebuild.json",
        "screenshots/console-baseline-tokyo-night.png",
        "screenshots/console-filtered-district.png",
        "screenshots/console-theme-switched.png",
        "screenshots/e2e-district.png",
        "screenshots/e2e-layer-Parking.png",
        "sessions.json",
        "surface_log.jsonl",
        "timings.json",
        "verdicts.json",
    ]
    packages = manifest["files"][6]
    assert packages["bytes"] == 3
    # FIPS 180-2's test vector for "abc"
    assert packages["sha256"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert manifest["reviews"] == "docs/reviews/m4/"


def test_sha256sum_accepts_the_manifest(capture: Capture) -> None:
    assert capture.assemble() == 0

    files = capture.read("manifest.json")["files"]
    listing = "".join(f"{file['sha256']}  {file['path']}\n" for file in files)
    subprocess.run(
        ["sha256sum", "--check", "--strict"],
        cwd=capture.evidence,
        input=listing,
        text=True,
        check=True,
        capture_output=True,
    )


def test_assembling_again_gives_the_same_evidence(capture: Capture) -> None:
    assert capture.assemble() == 0
    first = capture.read("manifest.json")

    assert capture.assemble() == 0

    assert capture.read("manifest.json") == first


REQUIRED = (
    "surface_log.jsonl",
    "e2e-summary.json",
    "gate.md",
    "packages-pacman.txt",
    "baseline.json",
    "rebuild.json",
    "expected/kpi.json",
    "expected/theme.json",
    "expected/surface_state.json",
    *(f"screenshots/{name}" for name in SCREENSHOTS),
)


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_or_empty_required_file_fails_and_writes_nothing(
    capture: Capture, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    for spoil, problem in (
        (lambda path: path.write_bytes(b""), "is empty"),
        (lambda path: path.unlink(), "is missing"),
    ):
        spoil(capture.evidence / name)

        assert capture.assemble() == 1

        assert f"{name} {problem}" in capsys.readouterr().err
        for output in ("sessions.json", "verdicts.json", "timings.json", "manifest.json"):
            assert not (capture.evidence / output).exists()


def test_a_killed_runs_temp_file_is_no_evidence(capture: Capture) -> None:
    capture.put(".timings.json.vjgh2j1_.tmp", "{")

    assert capture.assemble() == 0

    listed = [file["path"] for file in capture.read("manifest.json")["files"]]
    assert not [path for path in listed if path.endswith(".tmp")]


def test_a_power_off_never_keeps_a_manifest_without_the_files_it_lists(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert capture.assemble() == 0
    outputs = {"sessions.json", "verdicts.json", "timings.json", "manifest.json"}
    durable: list[set[str]] = []  # the outputs whose names each fsync of the folder made safe
    fsync = os.fsync

    def recording_fsync(fd: int) -> None:
        fsync(fd)
        if os.path.samestat(os.fstat(fd), capture.evidence.stat()):
            durable.append(outputs & set(os.listdir(capture.evidence)))

    monkeypatch.setattr(os, "fsync", recording_fsync)

    assert capture.assemble() == 0

    assert durable == [set(), outputs - {"manifest.json"}, outputs]


def test_a_second_run_on_the_same_folder_is_refused_and_touches_nothing(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    assert capture.assemble() == 0
    before = capture.read("manifest.json")
    other_run = os.open(capture.evidence, os.O_RDONLY)
    fcntl.flock(other_run, fcntl.LOCK_EX)

    assert capture.assemble() == 1

    assert "another run is assembling" in capsys.readouterr().err
    assert capture.read("manifest.json") == before
    os.close(other_run)
    assert capture.assemble() == 0


def test_every_missing_file_is_named_at_once(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    (capture.evidence / "baseline.json").unlink()
    (capture.evidence / "gate.md").unlink()

    assert capture.assemble() == 1

    err = capsys.readouterr().err
    assert "baseline.json is missing" in err
    assert "gate.md is missing" in err


def test_a_failed_run_leaves_no_earlier_runs_outputs(capture: Capture) -> None:
    assert capture.assemble() == 0
    (capture.evidence / "gate.md").unlink()

    assert capture.assemble() == 1

    for output in ("sessions.json", "verdicts.json", "timings.json", "manifest.json"):
        assert not (capture.evidence / output).exists()


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("expected/kpi.json", '{"district": '),
        ("expected/theme.json", "[]"),
        ("baseline.json", b"\xff\xfe"),
        ("gate.md", b"\xff\xfe"),
        ("screenshots/e2e-district.png", PNG[:-4]),  # cut off while saving
        ("screenshots/e2e-district.png", b"<html>404</html>" + PNG[-8:]),
    ],
)
def test_a_corrupt_required_file_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str], name: str, content: object
) -> None:
    capture.put(name, content)

    assert capture.assemble() == 1

    assert name in capsys.readouterr().err
    assert not (capture.evidence / "manifest.json").exists()


@pytest.mark.parametrize(
    "flag",
    [
        "--scripted-window",
        "--owner-window",
        "--cold-start",
        "--steady-state",
        "--painter-bench",
        "--bringup",
    ],
)
def test_a_given_file_that_is_absent_or_unreadable_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    for content in ("", "[1]", None):
        capture.give(flag, content or "")
        if content is None:
            capture.flags[flag].unlink()

        assert capture.assemble() == 1

        assert str(capture.flags[flag]) in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--scripted-window", "--owner-window", "--bringup"])
@pytest.mark.parametrize(
    "window",
    [
        {"started_at": at(10)},
        {"started_at": at(10), "ended_at": "soon"},
        {"started_at": at(10), "ended_at": 60},
        {"started_at": at(10), "ended_at": "2026-12-06T08:01:00"},  # no UTC offset
        {"started_at": at(60), "ended_at": at(10)},
    ],
    ids=["no-end", "not-a-time", "a-number", "no-offset", "ends-first"],
)
def test_an_unusable_time_window_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str], flag: str, window: dict[str, object]
) -> None:
    capture.give(flag, window)

    assert capture.assemble() == 1

    assert str(capture.flags[flag]) in capsys.readouterr().err


def test_overlapping_sessions_fail_rather_than_label_a_commit_twice(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    capture.give("--owner-window", {"started_at": at(50), "ended_at": at(160)})

    assert capture.assemble() == 1

    assert "overlap" in capsys.readouterr().err


def test_a_session_without_a_commit_fails_rather_than_pass_on_nothing(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    capture.give("--owner-window", {"started_at": at(600), "ended_at": at(700)})

    assert capture.assemble() == 1

    assert "no filter or theme in the owner-operated session" in capsys.readouterr().err
    assert capture.read("sessions.json")["sessions"]["owner-operated"]["state_ids"] == []
    assert (capture.evidence / "manifest.json").exists()  # the owner may defer it


@pytest.mark.parametrize("cause", ["writer_start", "theme_recovered"])
def test_commits_the_writer_makes_by_itself_do_not_fill_a_session(
    capture: Capture, capsys: pytest.CaptureFixture[str], cause: str
) -> None:
    capture.log(*SURFACE_LOG, *landed("by-itself", 650, cause=cause), ack("by-itself", 651))
    capture.give("--owner-window", {"started_at": at(600), "ended_at": at(700)})

    assert capture.assemble() == 1

    assert "no filter or theme in the owner-operated session" in capsys.readouterr().err


def test_a_session_holds_the_commits_at_both_ends_of_its_window(capture: Capture) -> None:
    # 12 s and 30 s after T0, in Taipei's offset
    window = {"started_at": "2026-12-06T16:00:12+08:00", "ended_at": "2026-12-06T16:00:30+08:00"}
    capture.give("--scripted-window", window)

    assert capture.assemble() == 0

    scripted = capture.read("sessions.json")["sessions"]["scripted"]
    assert scripted["state_ids"] == ["s-filter", "s-theme"]
    assert scripted["started_at"] == "2026-12-06T08:00:12+00:00"


def test_the_owner_operated_session_may_come_first(capture: Capture) -> None:
    windows = capture.flags
    windows["--scripted-window"], windows["--owner-window"] = (
        windows["--owner-window"],
        windows["--scripted-window"],
    )

    assert capture.assemble() == 0

    sessions = capture.read("sessions.json")["sessions"]
    assert sessions["owner-operated"]["state_ids"] == ["s-filter", "s-theme"]


@pytest.mark.parametrize(
    "spoiled",
    ['{"kind": "commit", "state_id": "s-th', '{"kind": "commit", "state_id": "s-theme"}'],
    ids=["cut-off", "no-state"],
)
def test_a_surface_log_line_that_could_hide_a_commit_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str], spoiled: str
) -> None:
    log = capture.evidence / "surface_log.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines()
    log.write_text("\n".join([*lines[:5], spoiled, *lines[6:]]) + "\n", encoding="utf-8")

    assert capture.assemble() == 1

    assert "surface_log.jsonl has 1 line that can't be read" in capsys.readouterr().err


def test_a_surface_log_line_torn_after_the_sessions_is_no_corruption(capture: Capture) -> None:
    capture.log(*SURFACE_LOG, *landed("later", 200))
    with (capture.evidence / "surface_log.jsonl").open("a", encoding="utf-8") as log:
        log.write('{"kind": "commit", "sta')  # copied while the Writer was appending

    assert capture.assemble() == 0


def test_any_later_acknowledgement_shows_a_torn_surface_log_covers_the_sessions(
    capture: Capture,
) -> None:
    capture.log(*SURFACE_LOG, ack("s-filter", 200, session_id="k_later"))
    with (capture.evidence / "surface_log.jsonl").open("a", encoding="utf-8") as log:
        log.write('{"kind": "commit", "sta')

    assert capture.assemble() == 0


def test_a_surface_log_cut_off_inside_a_session_fails(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    del capture.flags["--owner-window"]
    log = capture.evidence / "surface_log.jsonl"
    whole = log.read_text(encoding="utf-8")
    log.write_text(whole[: whole.index("s-theme") + 3], encoding="utf-8")

    assert capture.assemble() == 1

    assert "surface_log.jsonl is cut off before the last session ends" in capsys.readouterr().err
    assert capture.read("sessions.json")["sessions"]["scripted"]["state_ids"] == ["s-filter"]


@pytest.mark.parametrize("value", ["NaN", "1e999", '"\\ud83d"'], ids=["nan", "inf", "surrogate"])
def test_a_value_the_outputs_cannot_hold_fails_and_names_its_file(
    capture: Capture, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    capture.give("--cold-start", f'{{"boot_to_console_s": {value}}}')

    assert capture.assemble() == 1

    assert "cold-start.json is not JSON" in capsys.readouterr().err
    assert not (capture.evidence / "sessions.json").exists()


def test_text_from_the_surface_log_that_cannot_be_written_leaves_no_outputs(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    capture.log(*SURFACE_LOG, ack("s-filter", 13, session_id="\ud83d"))

    assert capture.assemble() == 1

    assert "surrogates not allowed" in capsys.readouterr().err
    assert not (capture.evidence / "sessions.json").exists()


@pytest.mark.parametrize(
    "spoil",
    [
        lambda path, target: path.symlink_to(target),
        lambda path, target: path.symlink_to(target.parent),
        lambda path, target: path.symlink_to(target.parent / "gone"),
        lambda path, target: os.mkfifo(path),
    ],
    ids=["linked-file", "linked-folder", "broken-link", "named-pipe"],
)
def test_what_a_copy_of_the_folder_would_not_carry_leaves_no_outputs(
    capture: Capture, capsys: pytest.CaptureFixture[str], spoil: Callable[[Path, Path], None]
) -> None:
    spoil(capture.evidence / "journal", capture.flags["--scripted-window"])

    assert capture.assemble() == 1

    assert "journal is not a regular file" in capsys.readouterr().err
    for output in ("sessions.json", "verdicts.json", "timings.json", "manifest.json"):
        assert not (capture.evidence / output).exists()


def test_a_folder_that_cannot_be_written_fails_without_a_traceback(
    capture: Capture, capsys: pytest.CaptureFixture[str]
) -> None:
    capture.evidence = capture.evidence / "gate.md"

    assert capture.assemble() == 1

    assert "gate.md" in capsys.readouterr().err


def test_an_acknowledgement_line_that_cannot_be_read_is_skipped(capture: Capture) -> None:
    ghost = {"kind": "ack", "state_id": "s-filter", "session_id": "ghost"}
    capture.log(
        *SURFACE_LOG,
        ghost,
        {**ghost, "received_at": "2026-12-06T08:00:13"},  # no UTC offset
        {"kind": "ack", "state_id": "s-filter", "received_at": at(13)},
        {"kind": "ack"},
    )

    assert capture.assemble() == 0

    scripted = capture.read("sessions.json")["sessions"]["scripted"]
    assert scripted["workbench_session_ids"] == ["tile"]
