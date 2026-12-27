"""Exercise the PR workflow contract without a hosted runner."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/analytics-ci.yml"
CI = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
# A Git hook sets GIT_DIR, which would point these tests at the caller's repository.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


class Workflow(unittest.TestCase):
    def run_tests(self, root, collect, **extra):
        step = next(s for s in CI["jobs"]["analytics"]["steps"] if "pytest" in s.get("run", ""))
        self.assertNotIn("continue-on-error", step)
        return subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            cwd=root,
            check=False,
            text=True,
            capture_output=True,
            env=dict(
                ENV,
                COLLECT=collect,
                RUNNER_TEMP=str(root),
                GITHUB_WORKSPACE=extra.pop("workspace", str(WORKFLOW.parents[2])),
                **extra,
            ),
        )

    def test_read_only_pr_job_runs_even_when_required_job_fails(self):
        self.assertEqual(CI["permissions"], {"contents": "read"})
        self.assertNotIn("pull_request_target", CI["on"])
        self.assertEqual(CI["on"]["pull_request"], "")  # opened, synchronize, reopened
        job = CI["jobs"]["pr-analysis"]
        self.assertEqual(job["needs"], "analytics")
        self.assertEqual(job["continue-on-error"], "true")
        self.assertIn("github.event_name == 'pull_request'", job["if"])
        self.assertIn("!cancelled()", job["if"])
        self.assertNotIn("secrets.", WORKFLOW.read_text())
        self.assertNotIn("pytest", str(job))

    def test_failed_checkout_only_reports_missing_history(self):
        steps = CI["jobs"]["pr-analysis"]["steps"]
        fallback = next(s for s in steps if "PR history unavailable" in s.get("run", ""))
        download = next(s for s in steps if s.get("id") == "download")
        install = next(s for s in steps if "pip install" in s.get("run", ""))
        summary = next(s for s in steps if "summary.py" in s.get("run", ""))

        self.assertEqual(fallback["if"], "steps.checkout.outcome == 'failure'")
        checked_out = "steps.checkout.outcome == 'success'"
        # The summary still runs without a coverage artifact.
        self.assertEqual(summary["if"], checked_out)
        self.assertEqual(
            download["if"],
            checked_out + " && needs.analytics.outputs.coverage == 'success'",
        )
        self.assertEqual(install["if"], "steps.download.outcome == 'success'")

    def test_diff_cover_install_only_uses_pinned_wheels(self):
        steps = CI["jobs"]["pr-analysis"]["steps"]
        install = next(s["run"] for s in steps if "pip install" in s.get("run", ""))
        self.assertIn("--only-binary=:all:", install.split())
        self.assertIn("--no-deps", install.split())
        self.assertIn("-r tools/pr-analysis/requirements.txt", install)

    def test_advisory_python_installs_require_hashes(self):
        for job, lock in (("analytics", "coverage.lock"), ("pr-analysis", "requirements.txt")):
            with self.subTest(job=job):
                steps = CI["jobs"][job]["steps"]
                install = next(s["run"] for s in steps if lock in s.get("run", ""))
                self.assertIn("--require-hashes", install.split())

    def test_pytest_failure_is_preserved_with_and_without_coverage(self):
        job = CI["jobs"]["analytics"]
        self.assertNotIn("continue-on-error", job)
        for collect in ("true", "false"):
            with self.subTest(collect=collect), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "src/analytics").mkdir(parents=True)
                (root / "test_pr.py").write_text(
                    'def test_failure():\n    with open("runs", "a") as f:\n'
                    '        f.write("ran")\n    assert False\n'
                )
                result = self.run_tests(root, collect)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual((root / "runs").read_text(), "ran")

    def test_docs_and_missing_history_do_not_install_coverage(self):
        steps = CI["jobs"]["analytics"]["steps"]
        prepare = next(s for s in steps if s.get("id") == "prepare")
        self.assertEqual(prepare["continue-on-error"], "true")
        with tempfile.TemporaryDirectory() as tmp:

            def run(*args):
                subprocess.run(args, cwd=tmp, env=ENV, check=True, capture_output=True)

            run("git", "init", "-q")
            script = prepare["run"]
            output = Path(tmp) / "output"
            for expected in (1, 0):
                run(
                    "git",
                    "-c",
                    "user.name=CI",
                    "-c",
                    "user.email=ci@example.org",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "--allow-empty",
                    "-qm",
                    "docs only",
                )
                result = subprocess.run(
                    ["bash", "-e", "-c", script],
                    check=False,
                    cwd=tmp,
                    capture_output=True,
                    env=dict(ENV, GITHUB_OUTPUT=str(output), UV_OFFLINE="1"),
                )
                self.assertEqual(bool(result.returncode), bool(expected))
                self.assertFalse(output.exists())

    def test_coverage_failure_cannot_prevent_or_fail_passing_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src/analytics").mkdir(parents=True)
            (root / "src/analytics/example.py").write_text("value = 1")
            (root / "test_pr.py").write_text("def test_ok(): pass")
            (root / "pytest.ini").write_text("[pytest]\naddopts = -s\n")
            result = self.run_tests(root, "true", COVERAGE_FILE=str(root / "test_pr.py/data"))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("1 passed", result.stdout)
            self.assertIn("Coverage unavailable:", result.stdout)
            self.assertFalse((root / "coverage.xml").exists())

            # Fail on flush after the file has been opened and partially written.
            (root / "conftest.py").write_text(
                "import resource\n"
                "def pytest_sessionfinish():\n"
                "    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)\n"
                "    resource.setrlimit(resource.RLIMIT_FSIZE, (128, hard))\n"
            )
            result = self.run_tests(root, "true")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("1 passed", result.stdout)
            self.assertIn("Coverage XML unavailable", result.stdout)
            self.assertFalse((root / "coverage.xml").exists())

    def test_coverage_xml_uses_package_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "src/analytics"
            package.mkdir(parents=True)
            (package / "example.py").write_text("a = 1\n")
            (package / "nested").mkdir()
            (package / "nested/untested.py").write_text("b = 2\n")
            (root / "conftest.py").write_text("from src.analytics import example")
            (root / "test_pr.py").write_text("def test_ok(): pass")
            result = self.run_tests(root, "true")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            xml = (root / "coverage.xml").read_text()
            self.assertIn('filename="example.py"', xml)
            self.assertIn('hits="1"', xml)
            self.assertIn('filename="nested/untested.py"', xml)
            self.assertIn('hits="0"', xml)

    def test_missing_optional_plugin_still_runs_pytest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_pr.py").write_text("def test_ok(): pass")
            result = self.run_tests(root, "true", workspace=tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 passed", result.stdout)
