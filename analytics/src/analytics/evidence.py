"""`python -m analytics.evidence`: assembles M4's evidence folder (#136, decided on #124 and #125).

    python -m analytics.evidence DIR --scripted-window FILE [--owner-window FILE]
        [--cold-start FILE] [--steady-state FILE] [--painter-bench FILE] [--bringup FILE]

DIR holds what `omarchy/capture-evidence.sh` (#138) captured, under the names in REQUIRED. This
adds `sessions.json`, `verdicts.json`, `timings.json` and, last, `manifest.json`.

Exits 1, naming each problem on stderr, in two cases. A file is missing or corrupt: none of the
four is written. Or the evidence is whole but fails, by a late or missing Commit Verdict, say:
all four are written, so the owner can read them and defer the failure (#126 Q5). A flag left
out is recorded as null, so a second run needs the first one's flags again; a flag whose file
is absent is an error.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import statistics
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from analytics.engine import publish_text
from analytics.gate import READOUTS, REAL_WINDOW, SYNTHETIC_DAY
from analytics.surface_log import (
    SURFACE_LOG_FILENAME,
    UNREADABLE_LINE,
    Cause,
    CommitVerdict,
    commit_verdicts,
    read_ack,
    read_lines,
)

SCRIPTED = "scripted"
OWNER_OPERATED = "owner-operated"
UNASSIGNED = "unassigned"  # a commit in neither session's window
LABELS = (SCRIPTED, OWNER_OPERATED, UNASSIGNED)
USER_CAUSES = ("filter", "theme")  # the commits a person or a script asks for
CAUSES: tuple[str, ...] = get_args(Cause.__value__)
OPTIONAL_FLAGS = {
    "--owner-window": "started_at and ended_at of the owner-operated session",
    "--cold-start": "the cold_start probe's JSON object (#135)",
    "--steady-state": "the steady_state probe's JSON object (#135)",
    "--painter-bench": "the painter_bench probe's JSON object (#135)",
    "--bringup": "the bring-up's started_at and ended_at, maybe active_minutes_estimate",
}
REQUIRED = (  # what omarchy/capture-evidence.sh (#138) puts in the evidence folder
    SURFACE_LOG_FILENAME,
    "e2e-summary.json",
    "gate.md",
    "packages-pacman.txt",
    "baseline.json",
    "rebuild.json",
    "expected/kpi.json",
    "expected/theme.json",
    "expected/surface_state.json",
    "screenshots/console-baseline-tokyo-night.png",
    "screenshots/console-filtered-district.png",
    "screenshots/console-theme-switched.png",
    "screenshots/e2e-district.png",
    "screenshots/e2e-layer-Parking.png",
)
PNG_START = b"\x89PNG\r\n\x1a\n"
PNG_END = b"IEND\xaeB`\x82"  # the last chunk's type and checksum
MANIFEST = "manifest.json"
OUTPUTS = (MANIFEST, "sessions.json", "verdicts.json", "timings.json")  # as a new run deletes them
REVIEWS = "docs/reviews/m4/"  # where the repo keeps every M4 review finding; no copy here
INDEPENDENT_NOTE = (
    "No independent session in M4: only the owner can reach this single-owner VM (over IAP). "
    "Deferred to M5+."
)

# A timing line of analytics.gate, as gate.md holds it.
READOUT_LINE = re.compile(
    r"^- (?P<status>PASS|FAIL) (?P<name>\w+) under \S+ ms "
    rf"\((?P<window>{SYNTHETIC_DAY}|{REAL_WINDOW})\): "
    r"best of (?P<runs>\d+): (?P<ms>\d+(?:\.\d+)?) ms over (?P<snapshots>\d+) Pulse Snapshots?$",
    re.MULTILINE,
)


class UnusableInput(Exception):
    """Captured files, or files named by a flag, are missing or make no sense; one message each."""


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise UnusableInput(f"can't read {path}: {error}") from error


def read_object(path: Path) -> dict:
    try:
        document = json.loads(read_text(path))
        # Python also takes NaN and half a surrogate pair, which the outputs could not hold.
        json.dumps(document, ensure_ascii=False, allow_nan=False).encode()
    except ValueError as error:
        raise UnusableInput(f"{path} is not JSON: {error}") from error
    if not isinstance(document, dict):
        raise UnusableInput(f"{path} holds no JSON object")
    return document


def read_window(path: Path, document: dict) -> tuple[datetime, datetime]:
    """`started_at` and `ended_at` of the JSON object read from `path`, in UTC."""
    try:
        started_at, ended_at = (
            datetime.fromisoformat(document[key]) for key in ("started_at", "ended_at")
        )
    except (KeyError, TypeError, ValueError) as error:
        raise UnusableInput(f"{path} has no usable started_at and ended_at: {error!r}") from error
    if started_at.tzinfo is None or ended_at.tzinfo is None:
        raise UnusableInput(f"{path}: started_at and ended_at need a UTC offset")
    if ended_at < started_at:
        raise UnusableInput(f"{path}: ended_at is before started_at")
    return started_at.astimezone(UTC), ended_at.astimezone(UTC)


def check_captured(folder: Path) -> None:
    """Every required file is there, and none is empty or cut short."""
    problems = []
    for name in REQUIRED:
        path = folder / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif path.stat().st_size == 0:
            problems.append(f"{name} is empty")
        elif path.suffix == ".json":
            try:
                read_object(path)
            except UnusableInput as error:
                problems.extend(error.args)
        elif path.suffix == ".png":
            image = path.read_bytes()
            if not (image.startswith(PNG_START) and image.endswith(PNG_END)):
                problems.append(f"{name} is not a whole PNG")
    if problems:
        raise UnusableInput(*problems)


@dataclass(frozen=True, slots=True)
class Session:
    """One labelled stretch of time on the Console."""

    label: str
    started_at: datetime
    ended_at: datetime
    notes: str

    def holds(self, commit: CommitVerdict) -> bool:
        return self.started_at <= commit.updated_at <= self.ended_at


type Labelled = tuple[str, CommitVerdict]


def read_session(label: str, path: Path) -> Session:
    window = read_object(path)
    if label == SCRIPTED:
        notes = (
            "omarchy/gate-report.sh's scripted checks: a live filter, a theme switch to "
            f"{window.get('alt_theme', 'another theme')} and back, then analytics.e2e; "
            "gate.md says how each went"
        )
    else:
        notes = "The owner's walkthrough in noVNC"
    return Session(label, *read_window(path, window), notes)


def label_commits(sessions: list[Session], commits: list[CommitVerdict]) -> list[Labelled]:
    """Each Surface Commit with the label of the session it was committed in."""
    return [
        (next((s.label for s in sessions if s.holds(commit)), UNASSIGNED), commit)
        for commit in commits
    ]


def answers(log_path: Path) -> Iterator[tuple[str, datetime, object]]:
    """`state_id`, `received_at` and `session_id` (unchecked) of each Acknowledgement that
    commit_verdicts counts."""
    for line in read_lines(log_path):
        if line.get("kind") != "ack":
            continue
        try:
            state_id, received_at = read_ack(line)
        except UNREADABLE_LINE:
            continue
        yield state_id, received_at, line.get("session_id")


def sessions_document(
    sessions: list[Session], labelled: list[Labelled], log_path: Path
) -> dict[str, object]:
    answered = list(answers(log_path))
    described: dict[str, object] = {SCRIPTED: None, OWNER_OPERATED: None}
    for session in sessions:
        state_ids = [commit.state_id for label, commit in labelled if label == session.label]
        session_ids = [
            session_id
            for state_id, _, session_id in answered
            if state_id in state_ids and isinstance(session_id, str)
        ]
        described[session.label] = {
            "started_at": session.started_at.isoformat(),
            "ended_at": session.ended_at.isoformat(),
            "state_ids": state_ids,
            "workbench_session_ids": list(dict.fromkeys(session_ids)),
            "notes": session.notes,
        }
    return {"sessions": described, "independent": 0, "independent_note": INDEPENDENT_NOTE}


def verdicts_document(labelled: list[Labelled]) -> dict[str, object]:
    totals = {label: {cause: Counter() for cause in CAUSES} for label in LABELS}
    listed = []
    for label, commit in labelled:
        totals[label].setdefault(commit.cause, Counter())[commit.verdict or "pending"] += 1
        listed.append(
            {
                "state_id": commit.state_id,
                "session": label,
                "cause": commit.cause,
                "updated_at": commit.updated_at.isoformat(),
                "first_ack_at": commit.first_ack_at and commit.first_ack_at.isoformat(),
                "verdict": commit.verdict,
            }
        )
    return {"totals": totals, "commits": listed}


def failed_verdicts(labelled: list[Labelled]) -> list[str]:
    """Why the verdicts fail the evidence, one line per commit (ADR-0006): in either session,
    late, missing or no verdict yet. A writer_start commit is only recorded."""
    failures = []
    for label, commit in labelled:
        if label == UNASSIGNED or commit.cause == "writer_start":
            continue
        name = f"Surface Commit {commit.state_id} ({commit.cause}, {label})"
        if commit.verdict is None:
            failures.append(f"{name} has no verdict yet")
        elif commit.verdict in ("late", "missing"):
            failures.append(f"{name} is {commit.verdict}")
    return failures


def unreadable_lines(log_path: Path, commits: list[CommitVerdict]) -> int:
    """Whole lines of the Surface Log that could hide a Surface Commit: every reader skips a
    line that is not a JSON object, and a commit line without its fields."""
    lines = list(read_lines(log_path))
    commit_lines = sum(line.get("kind") == "commit" for line in lines)
    return log_path.read_bytes().count(b"\n") - len(lines) + commit_lines - len(commits)


def cut_off(log_path: Path, sessions: list[Session], commits: list[CommitVerdict]) -> bool:
    """The Surface Log ends mid-line, and no commit or Acknowledgement in it is later than the
    sessions, so the copy may have lost a session's last lines. After the sessions a torn line is
    fine: the Writer was appending it."""
    if log_path.read_bytes().endswith(b"\n"):
        return False
    times = [commit.updated_at for commit in commits]
    times += [received_at for _, received_at, _ in answers(log_path)]
    last_end = max(session.ended_at for session in sessions)
    return all(time <= last_end for time in times)


def commit_to_ack(labelled: list[Labelled]) -> dict[str, dict[str, dict[str, float | None]]]:
    """Milliseconds from a Surface Commit to its first Acknowledgement, on the Writer's clock,
    by session and cause. Only confirmed and late commits count: a superseded one's answer
    measures the commit that replaced it."""
    waits: dict[str, dict[str, list[float]]] = {
        label: {cause: [] for cause in USER_CAUSES} for label in LABELS
    }
    for label, commit in labelled:
        if commit.cause in USER_CAUSES and commit.verdict in ("confirmed", "late"):
            assert commit.first_ack_at is not None
            wait = commit.first_ack_at - commit.updated_at
            waits[label][commit.cause].append(wait.total_seconds() * 1000)
    return {
        label: {cause: latency_stats(ms) for cause, ms in causes.items()}
        for label, causes in waits.items()
    }


def latency_stats(ms: list[float]) -> dict[str, float | None]:
    ranked = sorted(ms)
    if not ranked:
        return {"count": 0, "min_ms": None, "median_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "count": len(ranked),
        "min_ms": round(ranked[0], 1),
        "median_ms": round(statistics.median(ranked), 1),
        "p95_ms": round(ranked[(95 * len(ranked) + 99) // 100 - 1], 1),  # nearest rank
        "max_ms": round(ranked[-1], 1),
    }


def bringup_minutes(path: Path) -> dict[str, object]:
    """The bring-up's wall clock (#124 Q6), from up.sh to stop.sh."""
    given = read_object(path)
    started_at, ended_at = read_window(path, given)
    minutes: dict[str, object] = {
        "started_at": started_at.isoformat(),
        "ended_at": ended_at.isoformat(),
        "wall_minutes": round((ended_at - started_at).total_seconds() / 60, 1),
    }
    if "active_minutes_estimate" in given:
        minutes["active_minutes_estimate"] = given["active_minutes_estimate"]
    return minutes


def polars_timings(gate_md: str) -> dict[str, dict[str, dict[str, object] | None]]:
    """The gate's Polars readouts, by window; None for one the gate failed untimed. gate.md
    repeats each line in its raw output."""
    timings: dict[str, dict[str, dict[str, object] | None]] = {
        window: dict.fromkeys(READOUTS) for window in (SYNTHETIC_DAY, REAL_WINDOW)
    }
    for line in READOUT_LINE.finditer(gate_md):
        timings[line["window"]][line["name"]] = {
            "best_ms": float(line["ms"]),
            "runs": int(line["runs"]),
            "snapshots": int(line["snapshots"]),
            "passed": line["status"] == "PASS",
        }
    return timings


def every_file(folder: Path) -> Iterator[Path]:
    """Every file under `folder`. Raises for a folder it can't list, and for a link, a pipe and
    the like: #138 packs the folder with tar, which keeps a link but not what it points to."""

    def refuse(error: OSError) -> None:
        raise error

    for parent, _, names in folder.walk(on_error=refuse):  # links to folders are among names
        for path in (parent / name for name in names):
            if not stat.S_ISREG(path.lstat().st_mode):
                raise OSError(f"{path} is not a regular file; put a copy of the file there")
            yield path


def manifest_document(folder: Path) -> dict[str, object]:
    """Every file under `folder`, with its SHA256 and size."""
    files = []
    for path in sorted(every_file(folder)):
        data = path.read_bytes()
        files.append(
            {
                "path": path.relative_to(folder).as_posix(),
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return {"reviews": REVIEWS, "files": files}


def write_json(path: Path, document: object) -> None:
    publish_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", path)


@contextmanager
def locked_folder(folder: Path) -> Iterator[int]:
    """`folder`'s open descriptor, held by this run alone, so two runs can't mix their outputs.
    Fsync it to make the names in it survive a power-off: publish_text syncs only contents."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UnusableInput(f"another run is assembling {folder}") from error
        yield fd
    finally:
        os.close(fd)  # drops the lock too


def delete_outputs(folder: Path, folder_fd: int) -> None:
    for name in OUTPUTS:
        for path in (folder / name, *folder.glob(f".{name}.*.tmp")):  # publish_text's, if killed
            path.unlink(missing_ok=True)
    os.fsync(folder_fd)


def assemble(args: argparse.Namespace, folder_fd: int) -> list[str]:
    """Write the evidence folder's four outputs; what fails the evidence, one line each."""
    folder: Path = args.evidence_dir
    delete_outputs(folder, folder_fd)  # a run that fails must not leave an earlier run's manifest
    check_captured(folder)
    log_path = folder / SURFACE_LOG_FILENAME
    sessions = [read_session(SCRIPTED, args.scripted_window)]
    if args.owner_window is not None:
        sessions.append(read_session(OWNER_OPERATED, args.owner_window))
        first, second = sorted(sessions, key=lambda session: session.started_at)
        if second.started_at <= first.ended_at:
            raise UnusableInput("the scripted and owner-operated sessions overlap")
    commits = commit_verdicts(log_path)
    labelled = label_commits(sessions, commits)
    polars = polars_timings(read_text(folder / "gate.md"))
    timings = {
        "polars": polars,
        "commit_to_ack": commit_to_ack(labelled),
        "e2e": read_object(folder / "e2e-summary.json"),
        "cold_start": args.cold_start and read_object(args.cold_start),
        "steady_state": args.steady_state and read_object(args.steady_state),
        "painter_bench": args.painter_bench and read_object(args.painter_bench),
        "rebuild": read_object(folder / "rebuild.json"),
        "bringup_wall_minutes": args.bringup and bringup_minutes(args.bringup),
    }
    try:
        write_json(folder / "sessions.json", sessions_document(sessions, labelled, log_path))
        write_json(folder / "verdicts.json", verdicts_document(labelled))
        write_json(folder / "timings.json", timings)
        os.fsync(folder_fd)
        write_json(folder / MANIFEST, manifest_document(folder))  # last: it hashes the others
        os.fsync(folder_fd)
    except (OSError, UnicodeEncodeError) as error:  # a file it can't hash, a full disk
        delete_outputs(folder, folder_fd)
        raise UnusableInput(f"can't write the evidence: {error}") from error

    failures = failed_verdicts(labelled)
    if unreadable := unreadable_lines(log_path, commits):
        lines = "line" if unreadable == 1 else "lines"
        failures.append(f"{SURFACE_LOG_FILENAME} has {unreadable} {lines} that can't be read")
    if cut_off(log_path, sessions, commits):
        failures.append(
            f"{SURFACE_LOG_FILENAME} is cut off before the last session ends; copy it again"
        )
    exercised = {label for label, commit in labelled if commit.cause in USER_CAUSES}
    failures += [
        f"no filter or theme in the {session.label} session"
        for session in sessions
        if session.label not in exercised
    ]
    failures += [
        f"gate.md has no timing for {name} ({window})"
        for window, readouts in polars.items()
        for name, timing in readouts.items()
        if timing is None
    ]
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.evidence", description="Assemble M4's evidence folder."
    )
    parser.add_argument("evidence_dir", type=Path, help="the folder of captured files")
    parser.add_argument(
        "--scripted-window",
        type=Path,
        required=True,
        help="gate-report.sh's scripted-window.json",
    )
    optional = [
        parser.add_argument(flag, type=Path, help=text) for flag, text in OPTIONAL_FLAGS.items()
    ]
    args = parser.parse_args(argv)
    try:
        with locked_folder(args.evidence_dir) as folder_fd:
            failures = assemble(args, folder_fd)
    except UnusableInput as error:
        failures = list(error.args)
    except OSError as error:
        failures = [str(error)]
    skipped = [flag.option_strings[0] for flag in optional if getattr(args, flag.dest) is None]
    if skipped:
        print(f"evidence: not given, so recorded as null: {', '.join(skipped)}")
    for failure in failures:
        print(f"evidence: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
