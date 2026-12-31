"""Interrupt a real batch write in a disposable Git worktree (#380)."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from archive_batch import collect
from test_archive_batch import Repository, development, finding

ROOT = Path(__file__).resolve().parents[2]
REVIEWS = Path("docs/reviews")


def run_batch(root, milestone, **options):
    source = development(300, finding(), milestone={"number": milestone})
    repo = Repository(source)
    if milestone == 7:
        repo = Repository(development(436, merged_at="2030-01-01T13:59:59Z"), source)
    return collect(repo, root / REVIEWS / f"m{milestone}", milestone=milestone, **options)


def interrupt(before, milestone):
    """Exit without Python cleanup just before the selected hard link."""

    def stop(event, args):
        if event == "os.link" and Path(args[1]).name == before:
            os._exit(77)

    sys.addaudithook(stop)
    run_batch(Path.cwd(), milestone, write=True)


class InterruptedBatch(unittest.TestCase):
    milestone = 6

    def git(self, *args):
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.env,
            timeout=30,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Keep hook variables and the caller's global excludes out of the test.
        self.env = {"HOME": tmp.name, "PATH": os.environ["PATH"], "LC_ALL": "C"}
        self.folder = self.root / REVIEWS / f"m{self.milestone}"
        m6 = self.root / REVIEWS / "m6"
        m6.mkdir(parents=True)
        (self.root / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
        self.git("init", "-q")
        (m6 / "pr-299.jsonl").write_text("prior record\n")
        self.git("add", ".")

    def stop_before(self, name):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import sys, test_batch_staging as t; t.interrupt(sys.argv[1], int(sys.argv[2]))",
                name,
                str(self.milestone),
            ],
            cwd=self.root,
            check=False,
            env=dict(self.env, PYTHONPATH=str(Path(__file__).resolve().parent)),
            timeout=30,
        )
        self.assertEqual(result.returncode, 77)

    def test_before_first_link_can_retry_without_staging_crash_debris(self):
        self.stop_before("pr-300.attempts.jsonl")
        self.assertEqual(self.git("add", "--dry-run", "docs/reviews"), "")
        self.assertEqual(run_batch(self.root, self.milestone, auditing=True)["audit"], "INCOMPLETE")
        report = run_batch(self.root, self.milestone, write=True)
        self.assertEqual(report["results"][0]["state"], "archived", report)
        self.assertEqual(run_batch(self.root, self.milestone, auditing=True)["audit"], "PASS")
        self.assertEqual(
            self.git("ls-files", "--others", "--exclude-standard").splitlines(),
            [
                f"docs/reviews/m{self.milestone}/pr-300.attempts.jsonl",
                f"docs/reviews/m{self.milestone}/pr-300.jsonl",
            ],
        )

    def test_between_links_exposes_only_the_partial_pair_and_blocks_retry(self):
        self.stop_before("pr-300.jsonl")
        partial = self.folder / "pr-300.attempts.jsonl"
        self.assertEqual(
            self.git("add", "--dry-run", "docs/reviews"),
            f"add 'docs/reviews/m{self.milestone}/pr-300.attempts.jsonl'",
        )
        original = partial.stat().st_ino
        for options in ({"write": True}, {"auditing": True}):
            report = run_batch(self.root, self.milestone, **options)
            self.assertEqual(report["audit"], "INCOMPLETE", report)
            self.assertIn("incomplete", str(report["results"][0]["problems"]))
            self.assertEqual(partial.stat().st_ino, original)
            self.assertFalse((self.folder / "pr-300.jsonl").exists())
        self.assertEqual(self.git("diff", "--name-only"), "")


class InterruptedFirstM7Batch(InterruptedBatch):
    milestone = 7
