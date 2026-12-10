"""One writer per data folder: the Writer process, its lock, and its startup chores."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from analytics.engine import PulseConfig, PulseEngine, WriterLockedError


def test_a_second_writer_on_the_same_folder_is_refused_naming_the_holder(tmp_path: Path) -> None:
    data = tmp_path / "data"
    holder = PulseEngine.from_fixtures(data)

    with pytest.raises(WriterLockedError) as refused:
        PulseEngine.open(config=PulseConfig(data_dir=data))

    message = str(refused.value)
    assert f"PID {os.getpid()}" in message
    assert "stop the writer unit" in message
    assert holder.watch_paths[1].exists()
