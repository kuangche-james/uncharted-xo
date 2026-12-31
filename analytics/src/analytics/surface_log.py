"""The Surface Log (ADR-0006): the Writer's append-only record of every Surface Commit and
every first Acknowledgement, `data/surface_log.jsonl`, never trimmed, and the one Commit
Verdict function every reader shares.

    python -m analytics.surface_log wait --state-id ID   # for shell callers like gate-report.sh

`wait` prints the commit's verdict once it has one: exit 0 for confirmed or superseded, 1 for
late or missing, 3 if it is still pending at the deadline (`--timeout`, default 30 s; a
verdict is due 5 s after the commit on a shared clock), 4 if the Surface Log holds no such
commit. 2 stays argparse's, for a usage error.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Literal, NamedTuple

LOG = logging.getLogger(__name__)
SURFACE_LOG_FILENAME = "surface_log.jsonl"

LATE_BUDGET = timedelta(seconds=5)
WAIT_POLL_SECONDS = 0.2
WAIT_TIMEOUT_SECONDS = 30.0
UNREADABLE_LINE = (KeyError, TypeError, ValueError)  # what a line without its fields raises
ACK_FIELDS = ("state_id", "session_id", "applied_at", "received_at")  # of an ack line, after kind

type Cause = Literal["filter", "theme", "writer_start", "theme_recovered"]
type Verdict = Literal["confirmed", "late", "superseded", "missing"]


@dataclass(frozen=True, slots=True)
class CommitVerdict:
    """What one Surface Commit came to."""

    state_id: str
    cause: Cause
    updated_at: datetime  # the commit's time, on the Writer's clock
    verdict: Verdict | None  # None: pending, unacknowledged and not yet 5 s old
    first_ack_at: datetime | None  # received_at of the first counted Acknowledgement


class UnknownStateIdError(LookupError):
    """The Acknowledgement names a state_id this Writer never committed."""


class SurfaceLog:
    """The Writer's handle on the Surface Log. Only the Writer opens one; every append is
    one whole JSON line, serialized by this handle's lock."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._committed: set[str] = set()
        self._acks: list[dict[str, str]] = []
        self._acked: set[tuple[str, str]] = set()  # (state_id, session_id) of every first ack
        self._folder_synced = False  # the file's name is durable once this process fsyncs it

    @classmethod
    def open(cls, path: Path) -> SurfaceLog:
        """The Writer's handle on the Surface Log at `path`, which it may create. First cuts
        a torn last line (a power-off mid-append) back to the last newline, then reloads
        the committed state_ids and first Acknowledgements."""
        log = cls(path)
        if path.exists():
            with path.open("r+b") as handle:
                text = handle.read()
                whole = text.rfind(b"\n") + 1
                if whole < len(text):
                    LOG.warning("Surface Log: cut a torn last line of %d bytes", len(text) - whole)
                    handle.truncate(whole)
                    os.fsync(handle.fileno())
        for line in read_lines(path):
            try:
                log._reload(line)
            except (KeyError, TypeError) as error:
                # A Writer that can't start would stall every Surface; the line stays on disk.
                LOG.warning("Surface Log: skipped a %s line missing %s", line.get("kind"), error)
        return log

    def _reload(self, line: dict[str, object]) -> None:
        if line.get("kind") == "commit":
            self._committed.add(_require_str(line["state_id"]))
        elif line.get("kind") == "ack":
            ack = {key: _require_str(line[key]) for key in ACK_FIELDS}
            pair = (ack["state_id"], ack["session_id"])
            if pair not in self._acked:  # only the first per pair counts, as when recording
                self._acked.add(pair)
                self._acks.append(ack)

    def append_commit(self, state_id: str, cause: Cause, state: dict[str, object]) -> None:
        line = {"kind": "commit", "state_id": state_id, "cause": cause, "state": state}
        with self._lock:
            self._write(line)
            self._committed.add(state_id)

    def append_published(self, state_id: str) -> None:
        """Not fsynced, to keep set_state inside its 5 ms budget: a power-off can only lose
        it, which makes that commit supersede nothing (the safe side), and the next
        fsynced line flushes it anyway."""
        with self._lock:
            self._write({"kind": "published", "state_id": state_id}, sync=False)

    def append_unpublished(self, state_id: str) -> None:
        with self._lock:
            self._write({"kind": "unpublished", "state_id": state_id})

    def record_ack(
        self, state_id: str, session_id: str, applied_at: datetime, received_at: datetime
    ) -> bool:
        """Record a Workbench Session's Acknowledgement of `state_id`, if it is the first for
        that session; False, writing nothing, for a repeat. Raises UnknownStateIdError,
        writing nothing, if this Writer never committed `state_id`."""
        ack = {
            "state_id": state_id,
            "session_id": session_id,
            "applied_at": applied_at.isoformat(),
            "received_at": received_at.isoformat(),
        }
        with self._lock:
            if state_id not in self._committed:
                raise UnknownStateIdError(state_id)
            if (state_id, session_id) in self._acked:
                return False
            self._write({"kind": "ack"} | ack)
            self._acked.add((state_id, session_id))
            self._acks.append(ack)
        return True

    def acks(self) -> list[dict[str, str]]:
        """Every first Acknowledgement, in the order the Writer received them."""
        with self._lock:
            return list(self._acks)

    def _write(self, line: dict[str, object], *, sync: bool = True) -> None:
        """Append one whole JSON line, fsynced unless `sync` is False; the caller holds
        _lock."""
        data = (json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            size = os.fstat(fd).st_size  # only this lock holder appends, so this stays the end
            try:
                written = os.write(fd, data)
                if written != len(data):
                    raise OSError(f"Surface Log: wrote {written} of {len(data)} bytes")
                if sync:
                    os.fsync(fd)
            except BaseException:
                os.ftruncate(fd, size)  # never leave part of a line for the next one to join
                raise
        finally:
            os.close(fd)
        if not self._folder_synced:
            # Once per process, not only on create: an earlier process may have created the
            # file and died before its own folder fsync, so its name may not be durable yet.
            folder = os.open(self._path.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
            self._folder_synced = True


def _aware_time(value: object) -> datetime:
    """A timestamp from the log; one with no UTC offset can't be compared with the others,
    so it makes the line unreadable rather than stopping every verdict."""
    parsed = datetime.fromisoformat(_require_str(value))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp {value!r} has no UTC offset")
    return parsed


def _require_str(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected a string, got {type(value).__name__}")
    return value


def read_lines(path: Path) -> Iterator[dict[str, object]]:
    """Each whole line of the Surface Log at `path`, oldest first; none if it is missing. A
    torn last line (no newline yet) is skipped, as is any line that can't be decoded (not
    JSON, or nested too deeply) or is not a JSON object."""
    try:
        text = path.read_bytes()
    except FileNotFoundError:
        return
    for raw in text[: text.rfind(b"\n") + 1].splitlines():
        try:
            line = json.loads(raw)
        except (ValueError, RecursionError):  # not JSON, or nested too deeply to decode
            LOG.warning("Surface Log: skipped a line that can't be decoded: %r", raw[:80])
            continue
        if not isinstance(line, dict):
            LOG.warning("Surface Log: skipped a line that is not a JSON object: %r", raw[:80])
            continue
        yield line


def read_ack(line: dict[str, object]) -> tuple[str, datetime]:
    """`state_id` and `received_at` of an ack line; raises one of UNREADABLE_LINE if it can't
    count towards a Commit Verdict."""
    return _require_str(line["state_id"]), _aware_time(line["received_at"])


def commit_verdicts(
    log_path: Path, *, now: datetime | None = None, session_id: str | None = None
) -> list[CommitVerdict]:
    """The Commit Verdict of every Surface Commit in the Surface Log at `log_path`, in log order,
    judged at `now` on the Writer's clock (default: the current time). With `session_id`,
    only that Workbench Session's Acknowledgements count, so a closed page's lingering kernel
    can't stand in for it."""
    now = now or datetime.now(UTC)
    commits: list[_Commit] = []
    first_acks: dict[str, tuple[int, datetime]] = {}  # state_id: (log position, received_at)
    published: set[str] = set()
    unpublished: set[str] = set()
    line_count = 0
    for position, line in enumerate(read_lines(log_path)):
        line_count = position + 1
        kind = line.get("kind")
        try:
            if kind == "commit":
                commits.append(_Commit.of(position, line))
            elif kind == "ack" and session_id in (None, line.get("session_id")):
                state_id, received_at = read_ack(line)
                first_acks.setdefault(state_id, (position, received_at))
            elif kind == "published":
                published.add(_require_str(line["state_id"]))
            elif kind == "unpublished":
                unpublished.add(_require_str(line["state_id"]))
        except UNREADABLE_LINE as error:
            LOG.warning("Surface Log: skipped a %s line it can't read: %r", kind, error)
    log = _Log(commits, published, line_count, now)
    results = []
    for index, commit in enumerate(commits):
        first_ack = first_acks.get(commit.state_id)
        acked_at_position = first_ack[0] if first_ack else None
        verdict: Verdict | None = None
        superseded = _superseded(log, index, acked_at_position)
        if commit.state_id in unpublished:
            verdict = "missing"  # its state never reached a screen
        elif superseded is None:
            pass  # pending: the next commit may supersede it, once its publish is known
        elif superseded:
            verdict = "superseded"
        elif first_ack is not None:
            late = first_ack[1] - commit.updated_at > LATE_BUDGET
            verdict = "late" if late else "confirmed"
        elif now - commit.updated_at > LATE_BUDGET:
            verdict = "missing"
        results.append(
            CommitVerdict(
                commit.state_id,
                commit.cause,
                commit.updated_at,
                verdict,
                first_ack[1] if first_ack else None,
            )
        )
    return results


class _Log(NamedTuple):
    commits: list[_Commit]
    published: set[str]  # state_ids the Writer logged as published
    line_count: int
    now: datetime


def _superseded(log: _Log, index: int, acked_at_position: int | None) -> bool | None:
    """True if `log.commits[index]` was published and the next commit after it that was
    published came within 5 s of it and earlier in the log than its first Acknowledgement,
    with no writer_start between them; None while a commit that could still do so has no
    outcome logged yet.

    The Writer logs a commit, publishes it, then logs `published` or `unpublished`, all under
    its state lock, which every other append also takes. So a commit's next line is its
    outcome, unless the Writer could not log one (it died, or the append failed). A commit
    with no `published` line supersedes nothing and is never superseded: only a published
    state replaces one on a screen, or is replaced. A publish takes milliseconds, so an
    outcome still missing 5 s after the commit was lost, even if nothing has been logged
    since. Commits are logged in time order, so once one comes after the Acknowledgement or
    too late, every later one does too."""
    commit = log.commits[index]
    if commit.state_id not in log.published:
        return False
    for after in range(index + 1, len(log.commits)):  # by index: a slice would copy the rest
        later = log.commits[after]
        if later.cause == "writer_start":
            return False  # a request lost to a Writer restart stays missing
        if acked_at_position is not None and later.position > acked_at_position:
            return False  # acknowledged before anything newer landed
        if later.updated_at - commit.updated_at > LATE_BUDGET:
            return False
        if later.state_id in log.published:
            return True
        if later.position + 1 == log.line_count and log.now - later.updated_at <= LATE_BUDGET:
            return None  # its outcome is not logged yet
        # otherwise its state never reached a screen, or no one can say it did
    return False


@dataclass(frozen=True, slots=True)
class _Commit:
    position: int  # its line's place in the Surface Log
    state_id: str
    cause: Cause
    updated_at: datetime

    @classmethod
    def of(cls, position: int, line: dict[str, object]) -> _Commit:
        state = line["state"]
        if not isinstance(state, dict):
            raise TypeError("a commit line's state must be an object")
        updated_at = _aware_time(state["updated_at"])
        return cls(
            position, _require_str(line["state_id"]), _require_str(line["cause"]), updated_at
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.surface_log", description="Commit Verdicts of the Surface Log."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    wait = commands.add_parser("wait", help="wait for one Surface Commit's verdict")
    wait.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("TAIPEI_PULSE_DATA_DIR") or "data"),
        help="the Writer's data folder, read only (default: $TAIPEI_PULSE_DATA_DIR, else data)",
    )
    wait.add_argument("--state-id", required=True, help="the Surface Commit to wait for")
    wait.add_argument("--session-id", help="count only this Workbench Session's Acknowledgements")
    wait.add_argument(
        "--timeout",
        type=float,
        default=WAIT_TIMEOUT_SECONDS,
        help=f"give up after this many seconds (default: {WAIT_TIMEOUT_SECONDS:g})",
    )
    args = parser.parse_args(argv)
    log_path = args.data_dir / SURFACE_LOG_FILENAME
    deadline = time.monotonic() + args.timeout
    while True:
        results = commit_verdicts(log_path, session_id=args.session_id)
        result = next((r for r in results if r.state_id == args.state_id), None)
        if result is None:
            print(f"{log_path} holds no Surface Commit {args.state_id}", file=sys.stderr)
            return 4
        if result.verdict is not None:
            print(result.verdict, flush=True)
            return 0 if result.verdict in ("confirmed", "superseded") else 1
        if time.monotonic() >= deadline:
            print(
                f"Surface Commit {args.state_id} ({result.cause}, updated_at "
                f"{result.updated_at.isoformat()}) is still pending after {args.timeout:g} s; "
                "are the Writer's and this clock apart?",
                file=sys.stderr,
            )
            return 3
        time.sleep(WAIT_POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
