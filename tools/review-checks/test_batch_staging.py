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
ARCHIVE = Path("docs/reviews/m6")


def repository():
    return Repository(development(300, finding()))


def interrupt(before):
    """Exit without Python cleanup just before the selected hard link."""

    def stop(event, args):
        if event == "os.link" and Path(args[1]).name == before:
            os._exit(77)

    sys.addaudithook(stop)
    collect(repository(), ARCHIVE, write=True)


class InterruptedBatch(unittest.TestCase):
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
        self.folder = self.root / ARCHIVE
        self.folder.mkdir(parents=True)
        (self.root / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
        self.git("init", "-q")
        (self.folder / "pr-299.jsonl").write_text("prior record\n")
        self.git("add", ".")

    def stop_before(self, name):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import sys, test_batch_staging as t; t.interrupt(sys.argv[1])",
                name,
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
        self.assertEqual(collect(repository(), self.folder, auditing=True)["audit"], "INCOMPLETE")
        report = collect(repository(), self.folder, write=True)
        self.assertEqual(report["results"][0]["state"], "archived", report)
        self.assertEqual(collect(repository(), self.folder, auditing=True)["audit"], "PASS")
        self.assertEqual(
            self.git("ls-files", "--others", "--exclude-standard").splitlines(),
            ["docs/reviews/m6/pr-300.attempts.jsonl", "docs/reviews/m6/pr-300.jsonl"],
        )

    def test_between_links_exposes_only_the_partial_pair_and_blocks_retry(self):
        self.stop_before("pr-300.jsonl")
        partial = self.folder / "pr-300.attempts.jsonl"
        self.assertEqual(
            self.git("add", "--dry-run", "docs/reviews"),
            "add 'docs/reviews/m6/pr-300.attempts.jsonl'",
        )
        original = partial.stat().st_ino
        for options in ({"write": True}, {"auditing": True}):
            report = collect(repository(), self.folder, **options)
            self.assertEqual(report["audit"], "INCOMPLETE", report)
            self.assertIn("incomplete", str(report["results"][0]["problems"]))
            self.assertEqual(partial.stat().st_ino, original)
            self.assertFalse((self.folder / "pr-300.jsonl").exists())
        self.assertEqual(self.git("diff", "--name-only"), "")
