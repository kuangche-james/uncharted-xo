"""The Writer's Surface Log and the state_id of each Surface Commit (ADR-0006), seen through
its data folder."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from analytics import surface_log
from analytics.engine import PulseEngine, dispatch_http
from analytics.surface_log import read_lines
from conftest import GRUVBOX_TOML, T0


def read_state(data: Path) -> dict[str, object]:
    return json.loads((data / "surface_state.json").read_text(encoding="utf-8"))


def read_log(data: Path) -> list[dict[str, object]]:
    text = (data / "surface_log.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_a_writer_starting_on_an_older_state_file_gives_it_a_state_id(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "surface_state.json").write_text(
        json.dumps(
            {
                "district": "大安區",
                "layer": "Parking",
                "theme_version": 3,
                "updated_at": (T0 - timedelta(hours=1)).isoformat(),
            }
        ),
        encoding="utf-8",
    )

    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)

    state = read_state(data)
    assert (state["district"], state["layer"], state["theme_version"]) == ("大安區", "Parking", 4)
    assert state["state_id"]
    assert state["updated_at"] == T0.isoformat()
    writer.close()


def test_every_surface_commit_is_logged_with_its_cause_and_published_state(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    theme_file = tmp_path / "theme" / "colors.toml"  # unreadable at start: the fallback
    writer = PulseEngine.from_fixtures(data, theme_path=theme_file, clock=lambda: T0)
    dispatch_http(writer, "POST", "/filter", json.dumps({"district": "大安區"}).encode())
    dispatch_http(writer, "POST", "/theme/reload")
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")
    writer.retry_fallback_theme()

    log = read_log(data)
    commits = log[0::2]

    assert [(line["kind"], line["cause"]) for line in commits] == [
        ("commit", "writer_start"),
        ("commit", "filter"),
        ("commit", "theme"),
        ("commit", "theme_recovered"),
    ]
    assert log[1::2] == [{"kind": "published", "state_id": c["state_id"]} for c in commits]
    assert len({line["state_id"] for line in commits}) == 4
    assert commits[-1]["state"] == read_state(data)
    assert commits[-1]["state"]["state_id"] == commits[-1]["state_id"]
    assert commits[1]["state"]["district"] == "大安區"
    assert commits[1]["state"]["updated_at"] == T0.isoformat()
    writer.close()


def test_a_commit_that_fails_to_publish_is_logged_as_unpublished(tmp_path: Path) -> None:
    data = tmp_path / "data"
    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)
    published = read_state(data)
    (data / "surface_state.json").unlink()
    (data / "surface_state.json").mkdir()  # no file can be renamed over a folder

    with pytest.raises(OSError):
        writer.set_state(district="大安區")

    commit, unpublished = read_log(data)[-2:]
    assert (commit["kind"], commit["cause"]) == ("commit", "filter")
    assert unpublished == {"kind": "unpublished", "state_id": commit["state_id"]}
    assert writer.hud_readout().state.state_id == published["state_id"]
    writer.close()


def ack(state_id: object, session_id: str = "s-1") -> bytes:
    applied_at = (T0 + timedelta(seconds=1)).isoformat()
    body = {"state_id": state_id, "session_id": session_id, "applied_at": applied_at}
    return json.dumps(body).encode()


def test_a_restarted_writer_cuts_a_torn_tail_and_reloads_commits_and_acks(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)
    state_id = dispatch_http(writer, "POST", "/filter", b'{"layer": "AirBox"}').body["state"][
        "state_id"
    ]
    dispatch_http(writer, "POST", "/ack", ack(state_id))
    acks = dispatch_http(writer, "GET", "/acks").body
    writer.close()
    with (data / "surface_log.jsonl").open("a", encoding="utf-8") as log:
        log.write('{"kind": "ack", "state_id": "')  # a power-off mid-append

    restarted = PulseEngine.from_fixtures(data, clock=lambda: T0 + timedelta(minutes=1))

    assert dispatch_http(restarted, "GET", "/acks").body == acks
    assert dispatch_http(restarted, "POST", "/ack", ack(state_id)).body["first"] is False
    assert dispatch_http(restarted, "POST", "/ack", ack(state_id, "s-2")).body["first"] is True
    kinds = [(line["kind"], line.get("cause")) for line in read_log(data)]  # every line whole
    assert kinds == [
        ("commit", "writer_start"),
        ("published", None),
        ("commit", "filter"),
        ("published", None),
        ("ack", None),
        ("commit", "writer_start"),
        ("published", None),
        ("ack", None),
    ]
    restarted.close()


def test_a_writer_still_starts_past_a_surface_log_line_it_cannot_read(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "surface_log.jsonl").write_text(
        '{"kind": "ack", "state_id": "x"}\n["not", "an", "object"]\n{"kind": "commit"}\n',
        encoding="utf-8",
    )

    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)

    assert dispatch_http(writer, "GET", "/acks").body == {"acks": []}
    assert [line.get("cause") for line in read_log(data)[-2:]] == ["writer_start", None]
    writer.close()


def test_a_short_append_leaves_no_part_of_a_line_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    writer = PulseEngine.from_fixtures(data, clock=lambda: T0)
    real_write = surface_log.os.write
    monkeypatch.setattr(surface_log.os, "write", lambda fd, data: real_write(fd, data[:10]))

    with pytest.raises(OSError):
        writer.set_state(district="大安區")  # the disk filled mid-line

    monkeypatch.setattr(surface_log.os, "write", real_write)
    writer.set_state(district="信義區")
    log = read_log(data)  # every line whole JSON
    assert [(line["kind"], line.get("cause")) for line in log] == [
        ("commit", "writer_start"),
        ("published", None),
        ("commit", "filter"),
        ("published", None),
    ]
    assert log[-2]["state"]["district"] == "信義區"
    writer.close()


@pytest.mark.parametrize(
    "bad_line",
    [
        pytest.param(b"[" * 10_000 + b"]" * 10_000, id="deep-array"),
        pytest.param(b'{"a":' * 10_000 + b"1" + b"}" * 10_000, id="deep-object"),
        pytest.param(b'{"kind":', id="invalid-json"),
        pytest.param(b'{"kind":"\xff"}', id="invalid-utf8"),
        pytest.param(b'["commit"]', id="not-an-object"),
    ],
)
def test_an_unreadable_surface_log_line_costs_only_itself(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bad_line: bytes
) -> None:
    path = tmp_path / "surface_log.jsonl"
    text = b'{"kind": "first"}\n' + bad_line + b'\n{"kind": "last"}\n'
    path.write_bytes(text)

    assert list(read_lines(path)) == [{"kind": "first"}, {"kind": "last"}]

    assert path.read_bytes() == text
    [warning] = caplog.messages
    assert "skipped" in warning
    assert len(warning) < 200
