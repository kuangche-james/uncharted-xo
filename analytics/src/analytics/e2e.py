"""`python -m analytics.e2e`: M4's end-to-end driver test (#134, decided on #123).

    python -m analytics.e2e [--out-dir DIR] [--session-id ID]

Drives the HUD through Exact's agent drive (`bun exact.mjs agent linux --stdin --json`)
against the live Writer and the Console's Workbench Session: 4 District taps and a Layer
switch and back. After each tap it checks that the HUD's `state k` and `tree` show the new
selection, that `data/surface_state.json` holds it under the harness's own `state_id`, and
that ADR-0006's Commit Verdict for that commit comes to confirmed (late or missing fails,
superseded never does).

Prints `- PASS|FAIL end-to-end <check>: <detail>` and `- RECORD end-to-end <name>: <detail>` lines for
`omarchy/gate-report.sh`'s `copy_gate_lines`, and exits 1 if any check failed. It saves
the Surface State's selection first and puts it back on any exit.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import httpx

from analytics.surface_log import (
    SURFACE_LOG_FILENAME,
    WAIT_POLL_SECONDS,
    WAIT_TIMEOUT_SECONDS,
    commit_verdicts,
    read_lines,
)

NAME = "end-to-end"
DEFAULT_WRITER_URL = "http://127.0.0.1:8787"
APP_DIR = Path(__file__).resolve().parents[3] / "exact-app"
SIZE = "960x1080"
FIRST_OP_TIMEOUT = 600.0  # the drive builds a stale app before it launches it
OP_TIMEOUT = 60.0
CLOSE_TIMEOUT = 30.0  # for the drive to close the app once its input ends
TERMINATE_TIMEOUT = 10.0  # and then to exit on SIGTERM
COMMIT_TIMEOUT = 5.0  # for the tap's commit to reach surface_state.json
TRAPPED_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # HUP: a dropped SSH session


class Selection(NamedTuple):
    """The part of the Surface State the HUD's taps change."""

    district: str | None
    layer: str

    def __str__(self) -> str:
        return f"{self.layer} · {self.district or 'All Taipei'}"  # as the HUD's title reads


BASELINE = Selection(None, "YouBike")


@dataclass(frozen=True, slots=True)
class Step:
    tap: str
    selection: Selection
    screenshot: str | None = None  # the HUD's picture once the step passes


STEPS = (
    Step("district-中正區", Selection("中正區", "YouBike"), "e2e-district.png"),
    Step("district-all", BASELINE),
    Step("district-大安區", Selection("大安區", "YouBike")),
    Step("district-all", BASELINE),
    Step("layer-Parking", Selection(None, "Parking"), "e2e-layer-Parking.png"),
    Step("layer-YouBike", BASELINE),
)


class Interrupted(BaseException):
    """SIGINT, SIGTERM or SIGHUP arrived; the harness still puts the Surface State back."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _interrupt(signum: int, _frame: object) -> None:
    raise Interrupted(signum)


class CheckFailed(Exception):
    """One check failed; its message is the FAIL line's detail."""


class Agent:
    """Exact's agent drive: one op line in, one JSON line out."""

    def __init__(self, command: list[str], cwd: Path, env: dict[str, str]) -> None:
        self._process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            start_new_session=True,  # its own process group, so close() reaches a build too
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._timeout = FIRST_OP_TIMEOUT

    def _read(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def op(self, line: str) -> dict:
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()
        except OSError as error:
            raise CheckFailed(f"agent drive closed before `{line}`: {error}") from error
        try:
            raw = self._lines.get(timeout=self._timeout)
        except queue.Empty:
            raise CheckFailed(f"agent drive gave no answer to `{line}` in {self._timeout:g} s")
        self._timeout = OP_TIMEOUT
        if raw is None:
            raise CheckFailed(f"agent drive exited before answering `{line}`")
        try:
            reply = json.loads(raw)
        except ValueError as error:
            raise CheckFailed(f"agent drive answered `{line}` with {raw[:200]!r}") from error
        if not isinstance(reply, dict):
            raise CheckFailed(f"agent drive answered `{line}` with {raw[:200]!r}")
        if "error" in reply:
            raise CheckFailed(f"agent drive refused `{line}`: {reply['error']}")
        return reply

    def close(self) -> None:
        if self._process.stdin is not None:
            try:
                self._process.stdin.close()  # end of input: the drive closes the app and exits
            except OSError:
                pass  # it is gone already, with a line still buffered
        try:
            self._process.wait(timeout=CLOSE_TIMEOUT)
            return
        except subprocess.TimeoutExpired:
            pass  # still building, say: a build does not end with the input
        os.killpg(self._process.pid, signal.SIGTERM)
        try:
            self._process.wait(timeout=TERMINATE_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(self._process.pid, signal.SIGKILL)
            self._process.wait()


class Harness:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.state_path: Path = args.data_dir / "surface_state.json"
        self.log_path: Path = args.data_dir / SURFACE_LOG_FILENAME
        self.http = httpx.Client(base_url=args.writer_url, timeout=5.0, trust_env=False)
        self.failed = False
        self.commits: list[str] = []  # the harness's own Surface Commits, baseline and taps
        self.sessions: set[str] = set()  # every session that acknowledged one of them
        self.steps: list[dict[str, object]] = []
        self.perf: dict | None = None
        self.http_timings: list[str] = []

    def line(self, kind: str, name: str, detail: str) -> None:
        """One gate line. Control characters in `detail` (a drive's error, a session_id any
        loopback caller chose) are escaped, so it can't start a forged line of its own."""
        self.failed |= kind == "FAIL"
        safe = "".join(c if c.isprintable() else repr(c)[1:-1] for c in detail)
        print(f"- {kind} {NAME} {name}: {safe}", flush=True)

    def published(self) -> tuple[Selection, str]:
        """The published Surface State's selection and state_id."""
        try:
            doc = json.loads(self.state_path.read_text(encoding="utf-8"))
            return Selection(doc["district"], doc["layer"]), doc.get("state_id", "")
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CheckFailed(f"can't read {self.state_path}: {error!r}") from error

    def post_filter(self, selection: Selection) -> str:
        """Set the Surface State on the Writer, as the HUD would; the new state_id."""
        body = {"district": selection.district, "layer": selection.layer}
        try:
            response = self.http.post("/filter", json=body)
            response.raise_for_status()
            return str(response.json()["state"]["state_id"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise CheckFailed(
                f"POST /filter to {self.args.writer_url} failed: {error!r}"
            ) from error

    def drive(self, agent: Agent, shots: Path) -> None:
        try:
            agent.op("clock data")  # a drive does not wait for the first data (#116)
        except CheckFailed as error:
            self.line("FAIL", "agent drive", str(error))
            return
        try:
            self.baseline(agent)
        except CheckFailed as error:
            self.line("FAIL", "baseline", str(error))
            return
        for step in STEPS:
            try:
                self.run_step(agent, step)
                if step.screenshot:
                    screenshot(agent, shots / step.screenshot)
            except CheckFailed as error:
                self.line("FAIL", f"tap {step.tap}", str(error))
                return
        try:
            self.perf = agent.op("perf")
            journal = agent.op("logs").get("lines") or []
            self.http_timings = [  # the journal's lines that time an HTTP request
                line
                for line in journal
                if isinstance(line, str) and "HTTP" in line and "wall" in line
            ]
        except CheckFailed as error:
            self.line("FAIL", "driver ops", str(error))
            return
        self.line("PASS", "driver ops", "tree, tap, state, screenshot, perf and logs answered")

    def baseline(self, agent: Agent) -> None:
        """Start from YouBike / All Taipei: reset the Writer if it is elsewhere, wait for
        that filter commit's verdict (late or missing fails, as for a tap), then let the
        HUD's 5 s poll fetch it."""
        before, _ = self.published()
        if before == BASELINE:
            self.line("PASS", "baseline", f"already on {BASELINE}")
            return
        state_id = self.post_filter(BASELINE)
        verdict = self.settle(state_id, {}, time.monotonic())
        agent.op("clock +5000")  # the HUD's poll; the drive's clock is virtual
        agent.op("clock data")
        check_hud(agent, BASELINE)
        self.line("PASS", "baseline", f"reset from {before} ({state_id}, Commit Verdict {verdict})")

    def run_step(self, agent: Agent, step: Step) -> None:
        before = sum(1 for _ in read_lines(self.log_path))
        record: dict[str, object] = {"tap": step.tap, **step.selection._asdict()}
        self.steps.append(record)
        t0 = time.monotonic()
        agent.op(f"tap {step.tap}")
        record["tap_ms"] = elapsed_ms(t0)
        t1 = time.monotonic()
        agent.op("clock data")
        record["clock_data_ms"] = elapsed_ms(t1)
        state_id = self.wait_for_commit(before)
        record.update(state_id=state_id, commit_seen_ms=elapsed_ms(t0))
        on_disk, on_disk_id = self.published()
        if (on_disk, on_disk_id) != (step.selection, state_id):
            raise CheckFailed(
                f"surface_state.json holds {on_disk} under {on_disk_id}, "
                f"not {step.selection} under {state_id}"
            )
        verdict = self.settle(state_id, record, t0)  # before the HUD reads, so ack_seen_ms holds
        check_hud(agent, step.selection)
        self.line(
            "PASS",
            f"tap {step.tap}",
            f"HUD and surface_state.json show {step.selection} ({state_id}); "
            f"Commit Verdict {verdict}",
        )

    def wait_for_commit(self, before: int) -> str:
        """The state_id of the first filter commit logged after line `before`."""
        deadline = time.monotonic() + COMMIT_TIMEOUT
        while True:
            for position, line in enumerate(read_lines(self.log_path)):
                if position >= before and (line.get("kind"), line.get("cause")) == (
                    "commit",
                    "filter",
                ):
                    return str(line["state_id"])
            if time.monotonic() >= deadline:
                raise CheckFailed(
                    f"no filter commit reached the Surface Log in {COMMIT_TIMEOUT:g} s"
                )
            time.sleep(WAIT_POLL_SECONDS)

    def settle(self, state_id: str, record: dict[str, object], t0: float) -> str:
        """Poll the Surface Log until `state_id` has a Commit Verdict, and fail on late or
        missing. Notes every session that acknowledged it, and in `record` the verdict,
        the first counted session and when the harness saw it (ms after `t0`)."""
        self.commits.append(state_id)
        record.update(session_id=None, ack_seen_ms=None, verdict=None)
        deadline = time.monotonic() + WAIT_TIMEOUT_SECONDS
        while True:
            # The verdict first: the log only grows, so the scan after it sees every
            # Acknowledgement the verdict counted.
            results = commit_verdicts(self.log_path, session_id=self.args.session_id)
            for session in self.acknowledging_sessions({state_id}):
                counted = self.args.session_id in (None, session)
                if counted and record["session_id"] is None:
                    record.update(session_id=session, ack_seen_ms=elapsed_ms(t0))
            result = next((r for r in results if r.state_id == state_id), None)
            if result is None:
                raise CheckFailed(f"the Surface Log holds no readable commit {state_id}")
            if result.verdict in ("late", "missing"):
                record["verdict"] = result.verdict
                raise CheckFailed(f"Commit Verdict for {state_id} is {result.verdict}")
            if result.verdict is not None:
                record["verdict"] = result.verdict
                return result.verdict
            if time.monotonic() >= deadline:
                raise CheckFailed(
                    f"Commit Verdict for {state_id} still pending after {WAIT_TIMEOUT_SECONDS:g} s"
                )
            time.sleep(WAIT_POLL_SECONDS)

    def acknowledging_sessions(self, state_ids: set[str]) -> list[str]:
        """Each session_id that acknowledged one of `state_ids`, in log order; also noted
        in self.sessions."""
        sessions = [
            line["session_id"]
            for line in read_lines(self.log_path)
            if line.get("kind") == "ack"
            and line.get("state_id") in state_ids
            and isinstance(line.get("session_id"), str)
        ]
        self.sessions.update(sessions)
        return sessions

    def write_summary(self, out_dir: Path) -> None:
        path = out_dir / "e2e-summary.json"
        summary = {
            "steps": self.steps,
            "acknowledging_session_ids": sorted(self.sessions),
            "perf": self.perf,
            "http_timings": self.http_timings,
        }
        text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as error:
            self.line("FAIL", "out-dir", f"can't write {path}: {error}")
            return
        self.line("RECORD", "summary", str(path))

    def restore(self, saved: Selection) -> None:
        """Always POSTs: a commit of the harness's own may still be landing, so what
        surface_state.json holds now proves nothing. The Writer commits in turn, so this
        one lands after it."""
        try:
            self.post_filter(saved)
        except CheckFailed as error:
            self.line("FAIL", "restore", f"{saved} not put back: {error}")
            return
        self.line("PASS", "restore", f"the Surface State is back on {saved}")


def elapsed_ms(since: float) -> int:
    return round((time.monotonic() - since) * 1000)


def screenshot(agent: Agent, path: Path) -> None:
    agent.op(f'screenshot "{path}"')
    if not path.is_file():
        raise CheckFailed(f"the agent drive wrote no screenshot at {path}")


def remove_store(storage: str) -> None:
    """Delete the drive's named scratch store and its lock, which Exact keeps on Linux at
    $XDG_CACHE_HOME/exact/<app>/agent/<name> (host/painted/src/picker.rs at the pin) and
    ~/.cache/exact/agent-store-locks/linux/<device>/<app>/<name> (scripts/agent-launch.mjs)."""
    cache = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(cache) if os.path.isabs(cache) else Path.home() / ".cache"
    locks = Path.home() / ".cache" / "exact" / "agent-store-locks"
    for store in [*base.glob(f"exact/*/agent/{storage}"), *locks.glob(f"*/*/*/{storage}")]:
        shutil.rmtree(store, ignore_errors=True)


def check_hud(agent: Agent, expected: Selection) -> None:
    """The HUD's `state k` (its /kpi resource) and its tree's title show `expected`."""
    state = agent.op("state k").get("state") or {}
    shown = Selection(state.get("district"), state.get("layer"))
    if shown != expected:
        raise CheckFailed(f"HUD state k shows {shown}, not {expected}")
    titles = [
        (node.get("props") or {}).get("text")
        for node in agent.op("tree").get("nodes", [])
        if (node.get("props") or {}).get("testId") == "title"
    ]
    if titles != [str(expected)]:
        raise CheckFailed(f"HUD tree title reads {titles}, not {str(expected)!r}")


def agent_command(args: argparse.Namespace, storage: str) -> list[str]:
    base = shlex.split(args.agent_cmd) if args.agent_cmd else ["bun", "exact.mjs", "agent", "linux"]
    return [*base, "--stdin", "--json", "--size", SIZE, "--storage", storage, "--reset-storage"]


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.e2e", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--exact-dir", type=Path, help="Exact's checkout (default: the app's .exact/checkout)"
    )
    parser.add_argument(
        "--app-dir", type=Path, default=APP_DIR, help=f"the HUD app (default: {APP_DIR})"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("TAIPEI_PULSE_DATA_DIR") or "data"),
        help="the Writer's data folder, read only (default: $TAIPEI_PULSE_DATA_DIR, else data)",
    )
    parser.add_argument(
        "--writer-url", default=DEFAULT_WRITER_URL, help=f"default: {DEFAULT_WRITER_URL}"
    )
    parser.add_argument("--session-id", help="count only this Workbench Session's Acknowledgements")
    parser.add_argument("--out-dir", type=Path, help="write screenshots and e2e-summary.json here")
    parser.add_argument(
        "--agent-cmd", help="run this instead of `bun exact.mjs agent linux` (tests)"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    # The drive runs in --app-dir and resolves paths there, so pass it absolute ones.
    args.out_dir = args.out_dir and args.out_dir.resolve()
    args.exact_dir = args.exact_dir and args.exact_dir.resolve()
    harness = Harness(args)
    try:
        saved, _ = harness.published()
    except CheckFailed as error:
        harness.line("FAIL", "baseline", str(error))
        return 1
    if args.out_dir is not None:
        try:
            args.out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            harness.line("FAIL", "out-dir", f"can't make {args.out_dir}: {error}")
            return 1
    env = dict(os.environ)
    if args.exact_dir is not None:
        env["EXACT"] = str(args.exact_dir)
    storage = f"e2e-{uuid.uuid4().hex[:12]}"  # isolated, so --reset-storage empties only it
    command = agent_command(args, storage)
    code: int | None = None
    agent: Agent | None = None
    trapped = {signum: signal.signal(signum, _interrupt) for signum in TRAPPED_SIGNALS}
    try:
        try:
            agent = Agent(command, args.app_dir, env)
        except OSError as error:
            harness.line("FAIL", "agent drive", f"could not start {shlex.join(command)}: {error}")
        else:
            with tempfile.TemporaryDirectory(prefix="e2e-shots-") as scratch:
                harness.drive(agent, args.out_dir or Path(scratch))
    except Interrupted as stop:
        harness.line("FAIL", "run", f"interrupted by {signal.Signals(stop.signum).name}")
        code = 128 + stop.signum
    finally:
        for signum in trapped:  # a second Ctrl-C must not cut the restore short
            signal.signal(signum, signal.SIG_IGN)
        try:
            if agent is not None:
                agent.close()
                remove_store(storage)
            harness.restore(saved)
        finally:
            harness.http.close()
            for signum, handler in trapped.items():
                signal.signal(signum, handler)
    harness.acknowledging_sessions(set(harness.commits))  # also those that answered late
    harness.line("RECORD", "acknowledging sessions", ", ".join(sorted(harness.sessions)) or "none")
    if args.out_dir is not None:
        harness.write_summary(args.out_dir)
    if code is not None:
        return code
    return 1 if harness.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
