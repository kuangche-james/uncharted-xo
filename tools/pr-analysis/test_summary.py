"""Run with the pinned tools on PATH. No network or GitHub account needed."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Summary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "ci@example.org")
        self.git("config", "user.name", "CI")
        self.source = self.root / "analytics/src/analytics"
        self.source.mkdir(parents=True)
        self.report = self.root / "coverage.xml"
        self.base = self.commit("README.md", "Original\n")
        self.target = self.commit("other.py", "unrelated = 1\n")
        self.git("checkout", "-q", self.base)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def commit(self, name, text):
        (self.root / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-qm", "change")
        return self.git("rev-parse", "HEAD")

    def summary(self, env=None):
        return subprocess.check_output(
            [
                sys.executable,
                HERE / "summary.py",
                self.target,
                self.git("rev-parse", "HEAD"),
                self.report,
            ],
            cwd=self.root,
            text=True,
            env=env,
        )

    def measure_example(self):
        subprocess.run(["coverage", "run", "--source=.", "example.py"], cwd=self.source, check=True)
        subprocess.run(["coverage", "xml", "-o", self.report], cwd=self.source, check=True)

    def test_docs_only_uses_merge_base_without_requiring_coverage(self):
        head = self.commit("README.md", "Original\nMore docs\n")
        summary = self.summary()
        self.assertIn(self.base, summary)
        self.assertIn(head, summary)
        self.assertIn("+0 / -0 prod | +0 / -0 tests | +1 / -0 docs", summary)
        self.assertIn("size/XS", summary)
        self.assertIn("No applicable", summary)

    def test_partial_coverage_and_missing_tests(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\nb = 2\nif a > b:\n    print(a)\n")
        self.measure_example()
        # Neither staged nor unstaged lines are part of the tested commit.
        (self.source / "example.py").write_text("changed = True\n")
        summary = self.summary()
        self.assertIn("missing-tests", summary)
        self.assertIn("3 of 4", summary)
        self.assertIn("75%", summary)
        self.assertIn("example.py (75.0%): Missing lines 4", summary)

    def test_missing_report_keeps_churn(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        summary = self.summary()
        self.assertIn("+1 / -0 prod", summary)
        self.assertIn("Coverage XML unavailable", summary)
        self.assertNotIn("No applicable", summary)

    def test_missing_history(self):
        self.target = "0" * 40
        self.assertIn("history unavailable", self.summary())

    def test_broken_xml_keeps_churn(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.report.write_text("<coverage>")
        summary = self.summary()
        self.assertIn("+1 / -0 prod", summary)
        self.assertIn("diff-cover error", summary)

    def test_unavailable_groma_keeps_coverage(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.measure_example()
        for name in ("git", "diff-cover"):
            (self.root / name).symlink_to(shutil.which(name))
        summary = self.summary(env={"PATH": str(self.root)})
        self.assertIn("Groma error", summary)
        self.assertIn("1 of 1", summary)

    def test_comment_only_is_not_perfect_coverage(self):
        self.commit("analytics/src/analytics/example.py", "# descriptive comment\n")
        self.measure_example()
        summary = self.summary()
        self.assertIn("No measurable changed lines", summary)
        self.assertNotIn("100%", summary)

    def test_empty_coverage_document_is_not_a_zero_line_diff(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.report.write_text("<coverage/>")
        self.assertIn("Coverage XML unavailable", self.summary())
