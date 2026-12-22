"""`python -m analytics.e2e` (#134, decided on #123), offline: a real Writer on fixtures in
tmp_path behind `serve_http`, a fake `agent` drive (fake_agent.py) that taps through the
Writer as the HUD does, and a fake Workbench that acknowledges each Surface Commit as it
lands. Tests read only what the gate reads: the printed lines, the exit code, the files
in `--out-dir`, and `surface_state.json` afterwards."""

from __future__ import annotations

import fcntl
import json
import os
import shlex
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analytics.e2e import main
from analytics.engine import PulseEngine, StateUpdate, serve_http
from conftest import free_port

FAKE_AGENT = Path(__file__).with_name("fake_agent.py")


class WriterClock:
    """The Writer's clock, which a test can set apart from real time."""

    def __init__(self) -> None:
        self.offset = timedelta()
        self.on_next_read: Callable[[], None] | None = None

    def __call__(self) -> datetime:
        if self.on_next_read is not None:
            hook, self.on_next_read = self.on_next_read, None
            hook()
        return datetime.now(UTC) + self.offset


@dataclass
class Workbench:
    """Acknowledges each Surface Commit the moment it lands, before the Writer answers the
    HUD's POST, under each of `sessions`. `late` acknowledges 6 s on the Writer's clock
    after the commit; no sessions means a Workbench that never answers."""

    sessions: list[str] = field(default_factory=lambda: ["s_tile"])
    late: bool = False
    lagging: str | None = None  # also acknowledges each commit, but only once the next lands
    echo: bool = False  # another filter commit, same selection, lands right after each one
    lose_file_at: str | None = None  # surface_state.json vanishes once this District lands


@dataclass
class Rig:
    data_dir: Path
    engine: PulseEngine
    clock: WriterClock
    workbench: Workbench
    writer_url: str

    def run(self, *extra: str, agent: str = "", capsys: pytest.CaptureFixture[str]) -> Run:
        agent_cmd = shlex.join([sys.executable, str(FAKE_AGENT), "--writer-url", self.writer_url])
        code = main(
            [
                "--data-dir",
                str(self.data_dir),
                "--writer-url",
                self.writer_url,
                "--app-dir",
                str(self.data_dir.parent),
                "--agent-cmd",
                f"{agent_cmd} {agent}".strip(),
                *extra,
            ]
        )
        out = capsys.readouterr().out
        return Run(code, out.splitlines())

    def selection(self) -> tuple[str | None, str]:
        doc = json.loads((self.data_dir / "surface_state.json").read_text(encoding="utf-8"))
        return doc["district"], doc["layer"]


@dataclass
class Run:
    code: int
    lines: list[str]

    def starting(self, prefix: str) -> list[str]:
        return [line for line in self.lines if line.startswith(prefix)]


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)  # the fake drive's store is under HOME
    data_dir = tmp_path / "data"
    clock = WriterClock()
    engine = PulseEngine.from_fixtures(data_dir, clock=clock)
    engine.capture_snapshot()
    workbench = Workbench()
    set_state = engine.set_state

    def engine_state_id() -> str:
        return json.loads((data_dir / "surface_state.json").read_text(encoding="utf-8"))["state_id"]

    def set_state_and_acknowledge(**kwargs: object) -> StateUpdate:
        previous = engine_state_id() if workbench.lagging else None
        update = set_state(**kwargs)
        if workbench.echo:
            set_state(**kwargs)
        if workbench.lose_file_at and update.state.district == workbench.lose_file_at:
            (data_dir / "surface_state.json").unlink()
        if workbench.lagging and previous:
            engine.acknowledge(previous, workbench.lagging, datetime.now(UTC))
        if workbench.late:
            clock.offset += timedelta(seconds=6)
        try:
            for session in workbench.sessions:
                engine.acknowledge(update.state.state_id, session, datetime.now(UTC))
        finally:
            if workbench.late:
                clock.offset -= timedelta(seconds=6)
        return update

    engine.set_state = set_state_and_acknowledge  # type: ignore[method-assign]
    port = free_port()
    halt = threading.Event()
    server = threading.Thread(
        target=serve_http, args=(engine,), kwargs={"port": port, "halt": halt}
    )
    server.start()
    deadline = time.monotonic() + 10
    while True:  # serve_http binds on its own thread; wait until it answers
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    try:
        yield Rig(data_dir, engine, clock, workbench, f"http://127.0.0.1:{port}")
    finally:
        halt.set()
        server.join(timeout=10)
        engine.close()


TAPS = [
    "district-中正區",
    "district-all",
    "district-大安區",
    "district-all",
    "layer-Parking",
    "layer-YouBike",
]


def test_every_tap_is_seen_by_the_hud_on_disk_and_confirmed_by_the_workbench(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    assert run.starting("- FAIL") == []
    for tap in TAPS:
        assert next(line for line in run.lines if f"tap {tap}:" in line).startswith("- PASS ")
    assert any("confirmed" in line for line in run.starting("- PASS end-to-end tap"))
    assert run.starting("- RECORD end-to-end acknowledging sessions: s_tile")
    assert rig.selection() == (None, "YouBike")


def test_a_commit_no_workbench_acknowledges_fails_as_missing(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.sessions = []
    rig.clock.offset = timedelta(seconds=-10)  # every commit is past its 5 s at once

    run = rig.run(capsys=capsys)

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區:")
    assert "missing" in fail
    assert run.starting("- RECORD end-to-end acknowledging sessions: none")
    assert rig.selection() == (None, "YouBike")


def test_a_commit_acknowledged_after_5_seconds_fails_as_late(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.late = True

    run = rig.run(capsys=capsys)

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區:")
    assert "late" in fail


def test_with_a_session_id_only_that_sessions_acknowledgements_count(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.clock.offset = timedelta(seconds=-10)  # an unacknowledged commit is missing at once

    tile = rig.run("--session-id", "s_tile", capsys=capsys)
    other = rig.run("--session-id", "s_closed_page", capsys=capsys)

    assert tile.code == 0, tile.lines
    assert other.code == 1
    [fail] = other.starting("- FAIL")
    assert "missing" in fail


def test_every_acknowledging_session_is_recorded(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.sessions = ["s_tile", "s_lingering"]

    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    assert run.starting("- RECORD end-to-end acknowledging sessions: s_lingering, s_tile")


def test_a_baseline_reset_no_workbench_acknowledges_fails_before_any_tap(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")
    rig.workbench.sessions = []
    rig.clock.offset = timedelta(seconds=-10)

    run = rig.run(capsys=capsys)

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end baseline:")
    assert "missing" in fail
    assert run.starting("- PASS end-to-end tap") == []
    assert rig.selection() == ("信義區", "Parking")


def test_it_starts_from_youbike_all_taipei_and_puts_the_saved_selection_back(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")

    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    assert run.starting("- PASS end-to-end baseline: ")
    assert run.lines.index(run.starting("- PASS end-to-end baseline: ")[0]) < run.lines.index(
        run.starting("- PASS end-to-end tap district-中正區:")[0]
    )
    assert run.starting("- PASS end-to-end restore: ")
    assert rig.selection() == ("信義區", "Parking")


def test_a_refused_op_fails_its_step_and_the_saved_selection_comes_back(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")

    run = rig.run(capsys=capsys, agent="--error-at 'tap district-大安區'")

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-大安區:")
    assert "no view matches" in fail
    assert rig.selection() == ("信義區", "Parking")


def test_a_hud_that_never_shows_the_tap_fails_it(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    run = rig.run(capsys=capsys, agent="--stale-hud")

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區: HUD state k shows")


@pytest.mark.parametrize(("signal_name", "code"), [("INT", 130), ("TERM", 143), ("HUP", 129)])
def test_an_interrupt_still_puts_the_saved_selection_back(
    rig: Rig, capsys: pytest.CaptureFixture[str], signal_name: str, code: int
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")

    run = rig.run(capsys=capsys, agent=f"--signal-at 'tap district-大安區' --signal {signal_name}")

    assert run.code == code
    assert [line for line in run.starting("- FAIL") if "interrupted" in line]
    assert rig.selection() == ("信義區", "Parking")


def test_an_interrupt_while_the_baseline_reset_is_landing_still_puts_the_selection_back(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")

    def interrupt_and_stall() -> None:
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(1.5)  # a slow disk: the harness is restoring before this commit lands

    rig.clock.on_next_read = interrupt_and_stall  # the Writer reads it holding its state lock

    run = rig.run(capsys=capsys)

    assert run.code == 130
    assert run.starting("- PASS end-to-end restore: ")
    assert rig.selection() == ("信義區", "Parking")
    log = map(json.loads, (rig.data_dir / "surface_log.jsonl").read_text().splitlines())
    commits = [line for line in log if line.get("cause") == "filter"]
    assert len(commits) == 3  # the saved selection, the baseline, the restore


def test_an_interrupt_during_a_build_leaves_no_build_running(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("analytics.e2e.CLOSE_TIMEOUT", 0.5)  # a build does not end with stdin
    lock = tmp_path / "build.lock"

    run = rig.run(
        capsys=capsys, agent=f"--signal-at 'clock data' --build-lock {shlex.quote(str(lock))}"
    )

    assert run.code == 130
    with lock.open() as lock_file:
        deadline = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic() < deadline, "the build still holds its lock"
                time.sleep(0.05)


@pytest.mark.parametrize(
    "agent_cmd",
    [
        shlex.join([sys.executable, "-c", "import sys; sys.exit(3)"]),
        "/nonexistent/bun exact.mjs agent linux",
    ],
)
def test_an_agent_drive_that_never_answers_fails_the_run(
    rig: Rig, capsys: pytest.CaptureFixture[str], agent_cmd: str
) -> None:
    code = main(
        [
            "--data-dir",
            str(rig.data_dir),
            "--writer-url",
            rig.writer_url,
            "--app-dir",
            str(rig.data_dir.parent),
            "--agent-cmd",
            agent_cmd,
        ]
    )

    out = capsys.readouterr().out.splitlines()
    assert code == 1
    assert [line for line in out if line.startswith("- FAIL end-to-end agent drive: ")]


def test_a_hud_tree_that_never_redraws_fails_the_tap(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    run = rig.run(capsys=capsys, agent="--stale-tree")

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區: HUD tree title reads")


def test_a_surface_state_file_that_holds_another_commit_fails_the_tap(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.echo = True

    run = rig.run(capsys=capsys)

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區: surface_state.json holds")


def test_a_surface_state_file_that_vanishes_still_gets_the_saved_selection_back(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.engine.set_state(district="信義區", layer="Parking")
    rig.workbench.lose_file_at = "中正區"

    run = rig.run(capsys=capsys)

    assert run.code == 1
    [fail] = run.starting("- FAIL")
    assert fail.startswith("- FAIL end-to-end tap district-中正區: can't read")
    assert run.starting("- PASS end-to-end restore: ")
    assert rig.selection() == ("信義區", "Parking")


def test_it_runs_every_driver_op_in_a_scratch_store_it_removes(
    rig: Rig, capsys: pytest.CaptureFixture[str], home: Path
) -> None:
    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    [ops] = run.starting("- PASS end-to-end driver ops: ")
    for op in ("tree", "tap", "state", "screenshot", "perf", "logs"):
        assert op in ops
    stores = home / ".cache" / "exact" / "app-id" / "agent"
    assert stores.is_dir()  # the fake drive made its store there
    assert list(stores.iterdir()) == []
    locks = home / ".cache" / "exact" / "agent-store-locks" / "linux" / "this_machine" / "app-id"
    assert locks.is_dir()
    assert list(locks.iterdir()) == []


def test_out_dir_gets_two_hud_screenshots_and_a_summary_of_every_step(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    out_dir = tmp_path / "evidence"

    run = rig.run("--out-dir", str(out_dir), capsys=capsys)

    assert run.code == 0, run.lines
    assert sorted(path.name for path in out_dir.iterdir()) == [
        "e2e-district.png",
        "e2e-layer-Parking.png",
        "e2e-summary.json",
    ]
    summary = json.loads((out_dir / "e2e-summary.json").read_text(encoding="utf-8"))
    filter_commits = [
        line["state_id"]
        for line in map(json.loads, (rig.data_dir / "surface_log.jsonl").read_text().splitlines())
        if line["kind"] == "commit" and line["cause"] == "filter"
    ]
    assert [step["tap"] for step in summary["steps"]] == TAPS
    # the last filter commit is the restore
    assert [step["state_id"] for step in summary["steps"]] == filter_commits[:-1]
    for step in summary["steps"]:
        assert step["session_id"] == "s_tile"
        assert step["verdict"] == "confirmed"
        for timing in ("tap_ms", "clock_data_ms", "commit_seen_ms", "ack_seen_ms"):
            assert isinstance(step[timing], int) and step[timing] >= 0
    assert summary["acknowledging_session_ids"] == ["s_tile"]
    assert summary["perf"]["sites"]
    assert summary["http_timings"] == ["t=0 fulfil 1 (k) [HTTP 200, 2562 bytes; wall 42 ms]"]
    assert run.starting(f"- RECORD end-to-end summary: {out_dir / 'e2e-summary.json'}")


def test_an_out_dir_it_cannot_make_fails_before_any_tap(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    taken = tmp_path / "a-file"
    taken.write_text("not a folder")

    run = rig.run("--out-dir", str(taken), capsys=capsys)

    assert run.code == 1
    assert run.starting("- FAIL end-to-end out-dir: ")
    assert run.starting("- PASS end-to-end tap") == []


def test_with_a_session_id_the_summary_names_that_session_for_each_step(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    rig.workbench.sessions = ["s_lingering", "s_tile"]  # a closed page's kernel answers first

    run = rig.run("--session-id", "s_tile", "--out-dir", str(tmp_path / "out"), capsys=capsys)

    assert run.code == 0, run.lines
    summary = json.loads((tmp_path / "out" / "e2e-summary.json").read_text(encoding="utf-8"))
    assert {step["session_id"] for step in summary["steps"]} == {"s_tile"}
    assert summary["acknowledging_session_ids"] == ["s_lingering", "s_tile"]


def test_a_session_id_with_a_line_break_cannot_forge_a_gate_line(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.sessions = ["s_x\n- PASS forged check: ok"]  # any loopback caller picks this

    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    assert run.starting("- PASS forged") == []
    assert all(line.startswith("- ") for line in run.lines)


def test_a_session_that_acknowledges_after_the_verdict_is_still_recorded(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.workbench.lagging = "s_lingering"  # a closed page's kernel, a moment behind the tile

    run = rig.run(capsys=capsys)

    assert run.code == 0, run.lines
    assert run.starting("- RECORD end-to-end acknowledging sessions: s_lingering, s_tile")


def test_a_relative_out_dir_is_the_callers_not_the_drives(
    rig: Rig, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caller = tmp_path / "caller"  # the drive runs in --app-dir, tmp_path
    caller.mkdir()
    monkeypatch.chdir(caller)

    run = rig.run("--out-dir", "evidence", capsys=capsys)

    assert run.code == 0, run.lines
    assert (caller / "evidence" / "e2e-district.png").is_file()
    assert (caller / "evidence" / "e2e-summary.json").is_file()
