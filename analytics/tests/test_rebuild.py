"""Exercise the offline recovery command on copies of the frozen inputs and references."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EVIDENCE = Path("docs/evidence/m6")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for folder in (EVIDENCE, Path("docs/reviews/m4"), Path("docs/reviews/m5")):
        source = REPO / folder
        assert source.resolve() == source
        copy = shutil.copytree(source, tmp_path / folder, symlinks=True)
        # Never follow links outside the checkout, including on a later fixture write.
        for path in copy.rglob("*"):
            assert not path.is_symlink(), path
    return tmp_path


def rebuild(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", REPO / "tools/evidence/rebuild.py", root],
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize("missing", [False, True])
def test_bad_record_stops_before_report_comparison(root: Path, missing: bool) -> None:
    record = root / "docs/reviews/m4/pr-147.jsonl"
    if missing:
        record.unlink()
    else:
        record.write_bytes(record.read_bytes() + b"\n")
    (root / EVIDENCE / "report.json").unlink()
    run = rebuild(root)
    assert run.returncode == 1
    assert "docs/reviews/m4/pr-147.jsonl" in run.stderr
    assert "report.json" not in run.stderr


def test_rebuild_checks_both_report_pairs() -> None:
    run = rebuild(REPO)
    assert run.returncode == 0, run.stderr
    assert run.stdout.startswith("Network denied")
    for name in ("report.json", "report.md", "production-sample.json", "production-sample.md"):
        assert name in run.stdout
    assert "WARNING:" in run.stderr  # Known gaps in optional evidence remain visible.


@pytest.mark.parametrize(
    "name,before,after",
    [
        ("report.json", b'"merged_to_main": 112', b'"merged_to_main": 111'),
        ("report.md", b"| merged_to_main | 112 |", b"| merged_to_main | 111 |"),
        ("production-sample.json", b'"required": 10', b'"required": 11'),
        ("production-sample.md", b"10/10 required", b"10/11 required"),
    ],
)
def test_denominator_drift_fails_without_repair(
    root: Path, name: str, before: bytes, after: bytes
) -> None:
    target = root / EVIDENCE / name
    original = target.read_bytes()
    assert original.count(before) == 1
    changed = original.replace(before, after)
    target.write_bytes(changed)
    run = rebuild(root)
    assert run.returncode == 1
    assert name in run.stderr
    assert target.read_bytes() == changed


def test_normalized_reference_drift_fails_even_when_report_totals_match(root: Path) -> None:
    reference = root / EVIDENCE / "normalized.sha256"
    rows = reference.read_text().splitlines()
    rows[0] = "0" * 64 + "  merges"
    reference.write_text("\n".join(rows) + "\n")
    run = rebuild(root)
    assert run.returncode == 1
    assert "normalized.sha256" in run.stderr
    assert "merges" in run.stderr


def test_network_is_denied_at_the_first_manifest_read() -> None:
    # Observe the real command in a child. An audit hook runs before the open,
    # even for os.open relative to a directory descriptor. No connection is made.
    probe = """
import runpy, socket, sys
from pathlib import Path

def check(event, args):
    if event != "open" or not str(args[0]).endswith("manifest.json"):
        return
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family):
                raise AssertionError(f"socket allowed for {family.name}")
        except PermissionError:
            pass
    print("verified socket denial")

sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
sys.addaudithook(check)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    run = subprocess.run(
        [sys.executable, "-B", "-c", probe, REPO / "tools/evidence/rebuild.py"],
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert "verified socket denial" in run.stdout
