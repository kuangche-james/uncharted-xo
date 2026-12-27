"""One definition of a docs-only change, seen through each tool that asks (#346)."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from production_sample import select_sample

TOOLS = Path(__file__).resolve().parents[1]
sys.path.append(str(TOOLS / "review-checks"))

from assign import assign
from test_assign import github, rows

# A Git hook sets GIT_DIR, which would point these tests at the caller's repository.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
# The files of one change, and whether it is docs-only.
CHANGES = {
    ("README.md", "tools/evidence/README.md"): True,
    ("docs/reviews/m6/pr-1.jsonl",): True,
    ("docs/reviews/m6/pr-1.jsonl", "AGENTS.md"): True,
    (".agents/skills/correct/SKILL.md",): True,
    ("docs/evidence/m5/hud.png", "README.md"): False,
    ("docs/reviews-old/a.jsonl",): False,
    ("docs/reviews",): False,
    ("analytics/README.md", "analytics/uv.lock"): False,
    ("README.md.py",): False,
}


class EveryToolAgrees(unittest.TestCase):
    def each(self, answer):
        for files, expected in CHANGES.items():
            with self.subTest(files):
                self.assertEqual(answer(files), expected)

    def test_the_reviewer_assignment(self):
        def answer(files):
            hub = github(files=[{"filename": path} for path in files])
            assign(hub, 300)
            return rows(hub) == {"Review assignment": ("completed", "skipped")}

        self.each(answer)

    def test_the_production_sample(self):
        def answer(files):
            merges = [
                {"pull_request": 1, "merged_at": "2030-01-01T12:00:00Z", "files": ["a.py"]},
                {"pull_request": 2, "merged_at": "2030-01-01T12:01:00Z", "files": list(files)},
            ]
            return select_sample(merges, 1)["excluded"].get(2) == "docs_only"

        self.each(answer)

    def test_the_fast_checks(self):
        def answer(files):
            with tempfile.TemporaryDirectory() as repo:
                for path in ("fast-checks/run.py", "evidence/docs_only.py"):
                    copy = Path(repo, "tools", path)
                    copy.parent.mkdir(parents=True)
                    copy.write_text((TOOLS / path).read_text())
                user = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
                git = ["git", *user, "-c", "commit.gpgsign=false"]
                subprocess.run([*git, "init", "-q"], cwd=repo, env=ENV, check=True)
                subprocess.run([*git, "add", "-A"], cwd=repo, env=ENV, check=True)
                subprocess.run([*git, "commit", "-qm", "old"], cwd=repo, env=ENV, check=True)
                for path in files:
                    file = Path(repo, path)
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text("new\n")
                run = [sys.executable, "-B", "tools/fast-checks/run.py", "--base", "HEAD", "--list"]
                done = subprocess.run(
                    run, cwd=repo, env=ENV, check=True, capture_output=True, text=True
                )
            return "This change is docs-only" in done.stdout

        self.each(answer)


if __name__ == "__main__":
    unittest.main()
