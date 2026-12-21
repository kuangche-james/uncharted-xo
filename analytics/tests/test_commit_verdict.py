"""The shared Commit Verdict function (ADR-0006), fed hand-written Surface Logs."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analytics.engine import PulseEngine
from analytics.surface_log import commit_verdicts, main
from conftest import T0

LATER = T0 + timedelta(hours=1)  # a `now` long after every commit below


def at(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).isoformat()


def commit(state_id: str, seconds: float, cause: str = "filter") -> dict[str, object]:
    state = {
        "district": None,
        "layer": "YouBike",
        "theme_version": 0,
        "updated_at": at(seconds),
        "state_id": state_id,
    }
    return {"kind": "commit", "state_id": state_id, "cause": cause, "state": state}


def landed(state_id: str, seconds: float, cause: str = "filter") -> list[dict[str, object]]:
    """A commit and the `published` line the Writer appends once its publish succeeds."""
    return [commit(state_id, seconds, cause), {"kind": "published", "state_id": state_id}]


def ack(state_id: str, seconds: float, session_id: str = "s-1") -> dict[str, object]:
    return {
        "kind": "ack",
        "state_id": state_id,
        "session_id": session_id,
        "applied_at": at(seconds - 0.1),
        "received_at": at(seconds),
    }


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    return tmp_path / "surface_log.jsonl"


def write_log(path: Path, *lines: dict[str, object]) -> Path:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def verdicts(path: Path, **kwargs: object) -> dict[str, str | None]:
    return {result.state_id: result.verdict for result in commit_verdicts(path, **kwargs)}


def test_a_commit_acknowledged_within_5_seconds_is_confirmed(log_path: Path) -> None:
    write_log(log_path, commit("a", 0), ack("a", 5))

    [result] = commit_verdicts(log_path, now=LATER)

    assert (result.state_id, result.cause, result.verdict) == ("a", "filter", "confirmed")
    assert result.updated_at.isoformat() == at(0)
    assert result.first_ack_at is not None
    assert result.first_ack_at.isoformat() == at(5)


def test_a_commit_first_acknowledged_after_5_seconds_is_late(log_path: Path) -> None:
    write_log(log_path, commit("a", 0), ack("a", 5.5), ack("a", 6, session_id="s-2"))

    assert verdicts(log_path, now=LATER) == {"a": "late"}


def test_a_commit_never_acknowledged_is_missing_once_5_seconds_have_passed(
    log_path: Path,
) -> None:
    write_log(log_path, commit("a", 0))

    assert verdicts(log_path, now=T0 + timedelta(seconds=4.9)) == {"a": None}
    assert verdicts(log_path, now=T0 + timedelta(seconds=5)) == {"a": None}
    assert verdicts(log_path, now=T0 + timedelta(seconds=5.1)) == {"a": "missing"}


def test_a_newer_commit_within_5_seconds_and_before_any_ack_supersedes(log_path: Path) -> None:
    write_log(
        log_path,
        *landed("tapped-twice", 0),
        *landed("acked-first", 0.4),
        ack("acked-first", 0.6),
        *landed("newest", 0.8),
        ack("tapped-twice", 1.0),
        ack("newest", 1.2),
        *landed("lone", 10),
        *landed("just-in-time", 15.5),
        *landed("too-late-to-supersede", 20.5),
    )

    assert verdicts(log_path, now=LATER) == {
        "tapped-twice": "superseded",  # acknowledged only after a newer commit landed
        "acked-first": "confirmed",  # acknowledged before the newer commit
        "newest": "confirmed",
        "lone": "missing",  # the next commit came 5.5 s later
        "just-in-time": "superseded",  # the next commit came exactly 5 s later
        "too-late-to-supersede": "missing",
    }


def test_supersession_never_reaches_back_across_a_writer_start(log_path: Path) -> None:
    write_log(
        log_path,
        *landed("lost-to-restart", 0),
        *landed("boot", 1, cause="writer_start"),
        *landed("first-tap", 2),
        ack("first-tap", 2.5),
    )

    assert verdicts(log_path, now=LATER) == {
        "lost-to-restart": "missing",  # neither the restart nor the tap after it supersedes it
        "boot": "superseded",  # a writer_start commit can itself be superseded
        "first-tap": "confirmed",
    }


def test_an_unpublished_commit_is_missing_and_supersedes_nothing(log_path: Path) -> None:
    write_log(
        log_path,
        *landed("before", 0),
        commit("never-shown", 0.5),
        {"kind": "unpublished", "state_id": "never-shown"},
        *landed("retried", 1),
        ack("retried", 1.5),
        *landed("alone", 20),
        commit("failed-after", 21),
        {"kind": "unpublished", "state_id": "failed-after"},
    )

    assert verdicts(log_path, now=T0 + timedelta(seconds=21.5)) == {
        "before": "superseded",  # by "retried", not by the unpublished commit
        "never-shown": "missing",  # at once: its state never reached a screen
        "retried": "confirmed",
        "alone": None,  # still pending: the unpublished commit after it doesn't supersede
        "failed-after": "missing",
    }


def test_a_session_id_counts_only_that_sessions_acknowledgements(log_path: Path) -> None:
    write_log(
        log_path,
        commit("a", 0),
        ack("a", 1, session_id="ghost"),  # a closed page's kernel, still alive
        ack("a", 6, session_id="tile"),
        commit("b", 30),
        ack("b", 31, session_id="ghost"),
    )

    assert verdicts(log_path, now=LATER) == {"a": "confirmed", "b": "confirmed"}
    assert verdicts(log_path, now=LATER, session_id="tile") == {"a": "late", "b": "missing"}
    [a, _] = commit_verdicts(log_path, now=LATER, session_id="tile")
    assert a.first_ack_at is not None
    assert a.first_ack_at.isoformat() == at(6)


def test_a_reader_skips_a_torn_last_line(log_path: Path) -> None:
    write_log(log_path, commit("a", 0), ack("a", 1))
    with log_path.open("a", encoding="utf-8") as log:
        log.write('{"kind": "commit", "state_id": "b", "ca')  # the Writer is mid-append

    assert verdicts(log_path, now=LATER) == {"a": "confirmed"}


def test_no_surface_log_yet_means_no_verdicts(log_path: Path) -> None:
    assert commit_verdicts(log_path, now=LATER) == []


def wait(data: Path, state_id: str, *extra: str) -> int:
    return main(["wait", "--data-dir", str(data), "--state-id", state_id, *extra])


@pytest.mark.parametrize(
    ("lines", "exit_code", "printed"),
    [
        ([commit("a", 0), ack("a", 1)], 0, "confirmed"),
        ([*landed("a", 0), *landed("b", 1), ack("a", 2)], 0, "superseded"),
        ([commit("a", 0), ack("a", 6)], 1, "late"),
        ([commit("a", 0)], 1, "missing"),
    ],
    ids=["confirmed", "superseded", "late", "missing"],
)
def test_the_cli_waits_for_a_verdict_and_fails_only_late_or_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    lines: list[dict[str, object]],
    exit_code: int,
    printed: str,
) -> None:
    write_log(tmp_path / "surface_log.jsonl", *lines)

    assert wait(tmp_path, "a") == exit_code
    assert capsys.readouterr().out.strip() == printed


def test_the_cli_keeps_waiting_while_the_verdict_is_pending(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "surface_log.jsonl"
    now = datetime.now(UTC)
    elapsed = (now - T0).total_seconds()  # commit() and ack() count seconds from T0
    write_log(log_path, commit("a", elapsed))

    def workbench_acknowledges() -> None:
        time.sleep(0.5)
        with log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(ack("a", elapsed + 0.5)) + "\n")

    acknowledging = threading.Thread(target=workbench_acknowledges)
    acknowledging.start()
    exit_code = wait(tmp_path, "a")
    acknowledging.join()

    assert (exit_code, capsys.readouterr().out.strip()) == (0, "confirmed")


def test_the_cli_fails_at_once_for_a_state_id_never_committed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_log(tmp_path / "surface_log.jsonl", commit("a", 0), ack("a", 1))

    assert wait(tmp_path, "b") == 4  # argparse keeps 2 for a usage error
    assert "b" in capsys.readouterr().err


def test_the_cli_passes_the_session_id_on(tmp_path: Path) -> None:
    write_log(tmp_path / "surface_log.jsonl", commit("a", 0), ack("a", 1, session_id="ghost"))

    assert wait(tmp_path, "a", "--session-id", "tile") == 1


def test_a_reader_skips_a_line_it_cannot_read(log_path: Path) -> None:
    write_log(
        log_path,
        commit("a", 0),
        {"kind": "commit", "state_id": "b"},
        {"kind": "ack", "state_id": "a"},
        ack("a", 1),
    )

    assert verdicts(log_path, now=LATER) == {"a": "confirmed"}


def test_a_reader_skips_a_timestamp_with_no_utc_offset(log_path: Path) -> None:
    naive = T0.replace(tzinfo=None).isoformat()
    naive_commit = commit("b", 0)
    naive_commit["state"]["updated_at"] = naive  # type: ignore[index]
    write_log(log_path, commit("a", 0), naive_commit, {**ack("a", 1), "received_at": naive})

    assert verdicts(log_path, now=LATER) == {"a": "missing"}


def test_the_cli_gives_up_at_its_deadline_naming_what_it_saw(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ahead = (datetime.now(UTC) - T0).total_seconds() + 3600  # a Writer clock an hour ahead
    write_log(tmp_path / "surface_log.jsonl", commit("a", ahead))

    assert wait(tmp_path, "a", "--timeout", "0.3") == 3
    assert "still pending" in capsys.readouterr().err


def test_only_a_commit_known_to_have_landed_supersedes(log_path: Path) -> None:
    a = landed("a", 0)

    write_log(log_path, *a, commit("b", 1))  # b is still publishing
    assert verdicts(log_path, now=T0 + timedelta(seconds=6))["a"] is None
    # 5 s on, b's outcome was lost (its publish and its unpublished append both failed)
    assert verdicts(log_path, now=LATER) == {"a": "missing", "b": "missing"}

    write_log(log_path, *a, *landed("b", 1))  # nothing else happens after b lands
    assert verdicts(log_path, now=LATER) == {"a": "superseded", "b": "missing"}

    write_log(log_path, *a, commit("b", 1), {"kind": "unpublished", "state_id": "b"})
    assert verdicts(log_path, now=LATER)["a"] == "missing"

    write_log(log_path, *a, commit("b", 1), *landed("boot", 2, cause="writer_start"))
    assert verdicts(log_path, now=LATER)["a"] == "missing"  # the Writer died mid-publish

    # b's publish failed and so did logging it unpublished; c came too late to supersede
    write_log(log_path, *a, commit("b", 1), *landed("c", 9))
    assert verdicts(log_path, now=LATER)["a"] == "missing"


def test_the_writer_reloads_only_the_first_ack_per_session(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    write_log(data / "surface_log.jsonl", commit("a", 0), ack("a", 1), ack("a", 2))

    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)

    assert [ack["received_at"] for ack in writer.acknowledgements()] == [at(1)]
    writer.close()


def test_a_successor_still_publishing_keeps_only_a_verdict_it_could_change_pending(
    log_path: Path,
) -> None:
    write_log(log_path, *landed("a", 0), ack("a", 1), commit("b", 2))
    assert verdicts(log_path, now=T0 + timedelta(seconds=3))["a"] == "confirmed"

    write_log(log_path, *landed("a", 0), commit("b", 10))  # b is outside a's 5 s
    assert verdicts(log_path, now=T0 + timedelta(seconds=11))["a"] == "missing"


def test_a_commit_that_never_landed_is_never_superseded(log_path: Path) -> None:
    # a's publish failed and so did logging it unpublished; b replaced it a second later
    write_log(log_path, commit("a", 0), *landed("b", 1))

    assert verdicts(log_path, now=LATER)["a"] == "missing"
