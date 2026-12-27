"""Run with the pinned tools on PATH. No network or GitHub account needed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# A Git hook sets GIT_DIR, which would point these tests at the caller's repository.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


class Summary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.source = self.root / "analytics/src/analytics"
        self.source.mkdir(parents=True)
        self.report = self.root / "coverage.xml"
        self.base = self.commit("README.md", "Original\n")
        self.target = self.commit("other.py", "unrelated = 1\n")
        self.git("checkout", "-q", self.base)

    def git(self, *args):
        user = ("-c", "user.name=CI", "-c", "user.email=ci@example.org")
        command = ["git", *user, "-c", "commit.gpgsign=false", *args]
        return subprocess.check_output(command, cwd=self.root, env=ENV, text=True).strip()

    def commit(self, name, text):
        (self.root / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-qm", "change")
        return self.git("rev-parse", "HEAD")

    def summary(self):
        return self.run_summary().stdout

    def run_summary(self, env=ENV):
        return subprocess.run(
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
            check=True,
            capture_output=True,
        )

    def measure_example(self):
        for args in (["run", "--source=.", "example.py"], ["xml", "-o", self.report]):
            subprocess.run(["coverage", *args], cwd=self.source, env=ENV, check=True)

    def test_docs_only_uses_merge_base_without_requiring_coverage(self):
        head = self.commit("README.md", "Original\nMore docs\n")
        summary = self.summary()
        self.assertIn(self.base, summary)
        self.assertIn(head, summary)
        self.assertIn("No applicable", summary)

    def test_partial_coverage_ignores_uncommitted_lines(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\nb = 2\nif a > b:\n    print(a)\n")
        self.measure_example()
        # Neither staged nor unstaged lines are part of the tested commit.
        (self.source / "example.py").write_text("changed = True\n")
        summary = self.summary()
        self.assertIn("3 of 4", summary)
        self.assertIn("75%", summary)
        self.assertIn("example.py (75.0%): Missing lines 4", summary)

    def test_missing_report_is_not_an_empty_change(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        summary = self.summary()
        self.assertIn("Coverage XML unavailable", summary)
        self.assertNotIn("No applicable", summary)

    def test_missing_history(self):
        self.target = "0" * 40
        result = self.run_summary()
        self.assertEqual(result.stdout, "PR history unavailable. Report skipped.\n")
        self.assertIn("PR history: git exited with status", result.stderr)

    def test_broken_xml_is_an_error(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.report.write_text("<coverage>")
        result = self.run_summary()
        self.assertIn("diff-cover error", result.stdout)
        self.assertIn("diff-cover: ParseError at line 1, column 10", result.stderr)
        self.assertNotIn("ParseError", result.stdout)

    def test_whole_report_needs_only_git_and_diff_cover(self):
        head = self.commit(
            "analytics/src/analytics/example.py", "a = 1\nb = 2\nif a > b:\n    print(a)\n"
        )
        self.measure_example()
        for name in ("git", "diff-cover"):
            (self.root / name).symlink_to(shutil.which(name))
        result = self.run_summary(env={"PATH": str(self.root)})
        self.assertEqual(result.stderr, "")
        before, output = result.stdout.split("<pre>")
        self.assertEqual(
            before,
            f"## Advisory PR analysis\n\nMerge base `{self.base}` → tested `{head}`\n\n"
            "### diff-cover\n\n3 of 4 measurable changed lines covered.\n\n",
        )
        self.assertIn("example.py (75.0%): Missing lines 4", output)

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

    def test_changed_file_absent_from_the_report_is_missing_evidence(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.measure_example()
        self.commit("analytics/src/analytics/unmeasured.py", "b = 2\n")
        summary = self.summary()
        self.assertIn("Coverage XML has no data for:", summary)
        self.assertIn("unmeasured.py", summary)
        self.assertNotIn("measurable changed lines", summary)
        self.assertNotIn("100%", summary)

    def test_deleted_file_is_not_missing_evidence(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.base = self.target = self.commit("analytics/src/analytics/gone.py", "b = 2\n")
        self.git("rm", "-q", "analytics/src/analytics/gone.py")
        self.git("commit", "-qm", "delete")
        self.measure_example()
        summary = self.summary()
        self.assertIn("No measurable changed lines", summary)
        self.assertNotIn("no data for", summary)

    def test_shallow_history_skips_the_report(self):
        self.target = self.base
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.measure_example()
        full = self.root
        self.root = full / "shallow"
        self.root.mkdir()
        self.git("clone", "-q", "--depth=1", full.as_uri(), ".")
        result = self.run_summary()
        self.assertEqual(result.stdout, "PR history unavailable. Report skipped.\n")
        self.assertIn("PR history: git exited with status", result.stderr)

    def test_diff_cover_failure_logs_status_without_replaying_untrusted_output(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.measure_example()
        (self.root / "git").symlink_to(shutil.which("git"))
        tool = self.root / "diff-cover"
        for script, expected in (
            (None, "FileNotFoundError"),
            ("echo '::warning::private input' >&2; exit 3", "diff-cover exited with status 3"),
        ):
            with self.subTest(script=script):
                if script:
                    tool.write_text(f"#!/bin/sh\n{script}\n")
                    tool.chmod(0o755)
                result = self.run_summary(env={"PATH": str(self.root)})
                self.assertIn("diff-cover error", result.stdout)
                self.assertNotIn("measurable", result.stdout)
                self.assertNotIn("private input", result.stdout)
                self.assertEqual(result.stderr, f"diff-cover: {expected}\n")
