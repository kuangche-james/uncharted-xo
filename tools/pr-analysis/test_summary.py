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

    def summary(self):
        return self.run_summary().stdout

    def run_summary(self, env=None):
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
        result = self.run_summary()
        self.assertIn("history unavailable", result.stdout)
        self.assertIn("PR history: git exited with status", result.stderr)

    def test_broken_xml_keeps_churn(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.report.write_text("<coverage>")
        result = self.run_summary()
        self.assertIn("+1 / -0 prod", result.stdout)
        self.assertIn("diff-cover error", result.stdout)
        self.assertIn("diff-cover: ParseError at line 1, column 10", result.stderr)
        self.assertNotIn("ParseError", result.stdout)

    def test_unavailable_groma_keeps_coverage(self):
        self.commit("analytics/src/analytics/example.py", "value = 1\n")
        self.measure_example()
        for name in ("git", "diff-cover"):
            (self.root / name).symlink_to(shutil.which(name))
        result = self.run_summary(env={"PATH": str(self.root)})
        self.assertIn("Groma error", result.stdout)
        self.assertIn("1 of 1", result.stdout)
        self.assertIn("Groma: FileNotFoundError", result.stderr)
        self.assertNotIn("FileNotFoundError", result.stdout)

    def test_tool_failure_logs_status_without_replaying_untrusted_output(self):
        (self.root / "git").symlink_to(shutil.which("git"))
        groma = self.root / "groma"
        for script, expected in (
            ("echo '::warning::private input' >&2; exit 7", "groma exited with status 7"),
            ("echo '::warning::private version'", "expected groma 0.8.0"),
        ):
            with self.subTest(script=script):
                groma.write_text(f"#!/bin/sh\n{script}\n")
                groma.chmod(0o755)
                result = self.run_summary(env={"PATH": str(self.root)})
                self.assertEqual(result.stderr, f"Groma: {expected}\n")
                self.assertIn("No applicable", result.stdout)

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

    def test_shallow_history_skips_both_reports(self):
        self.target = self.base
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.measure_example()
        full = self.root
        self.root = full / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth=1", full.as_uri(), self.root], check=True)
        result = self.run_summary()
        self.assertIn("history unavailable", result.stdout)
        self.assertNotIn("measurable", result.stdout)
        self.assertIn("PR history: git exited with status", result.stderr)

    def test_diff_cover_failure_is_an_error_and_keeps_groma(self):
        self.commit("analytics/src/analytics/example.py", "a = 1\n")
        self.measure_example()
        for name in ("git", "groma"):
            (self.root / name).symlink_to(shutil.which(name))
        tool = self.root / "diff-cover"
        for script, expected in (
            (None, "FileNotFoundError"),
            ("exit 3", "diff-cover exited with status 3"),
        ):
            with self.subTest(script=script):
                if script:
                    tool.write_text(f"#!/bin/sh\n{script}\n")
                    tool.chmod(0o755)
                result = self.run_summary(env={"PATH": str(self.root)})
                self.assertIn("+1 / -0 prod", result.stdout)
                self.assertIn("diff-cover error", result.stdout)
                self.assertNotIn("measurable", result.stdout)
                self.assertEqual(result.stderr, f"diff-cover: {expected}\n")

    def test_missing_tests_warning_controls(self):
        # What Groma 0.8.0 does with this repo's kinds of file, right or wrong (#305).
        python, shell = "analytics/src/analytics/example.py", "omarchy/bin/tool"
        contract, contract_test = "exact-app/app.contract", "exact-app/app.test.contract"
        for files, warned in (
            ((python,), True),
            ((shell,), True),
            ((contract,), True),
            ((shell, "omarchy/test/tool.bats"), False),
            ((shell, "analytics/tests/test_unrelated.py"), False),  # a miss
            ((contract, contract_test), True),  # a false alarm
            ((contract_test,), True),  # a false alarm
        ):
            with self.subTest(files=files):
                self.git("checkout", "-q", self.base)
                for name in files:
                    (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                    self.commit(name, "value = 1\n")
                self.assertEqual("WARN [missing-tests]" in self.summary(), warned)
