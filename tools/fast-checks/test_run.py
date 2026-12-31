"""run.py as an agent or GitHub Actions calls it: in a throwaway Git repository, where
stand-ins on PATH and at the suites' own paths note that they ran."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUN = Path(__file__).with_name("run.py")
SCRIPTS = (
    "infra/gcp/test/run.sh",
    "omarchy/test/run.sh",
    "exact-app/test/run.sh",
    "tools/shell/test/run.sh",
    "tools/cloud/test/run.sh",
    "tools/shell/shell-lint",
    "tools/pr-analysis/test.sh",
)
# Notes the call, then fails if $BREAK is in it.
STAND_IN = """#!/bin/sh
echo "$0 $*" >> "$CALLS"
[ -z "$BREAK" ] || case "$0 $*" in *"$BREAK"*) echo "stand-in broke"; exit 7 ;; esac
"""
ALL = {
    "workflows", "review-checks", "fast-checks", "pr-analysis", "shell-standards", "exact-app",
    "infra", "analytics", "omarchy", "git-hooks",
}


# A Git hook sets GIT_DIR, which would point these tests at the real repository.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


class FastChecks(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name, "repo")
        self.bin = Path(scratch.name, "bin")
        self.calls = Path(scratch.name, "calls")
        self.pid = Path(scratch.name, "calls.pid")  # from hang()
        for path in SCRIPTS:
            self.write(path, STAND_IN).chmod(0o755)
        for tool in ("uv", "uvx", "python3"):
            self.write(self.bin / tool, STAND_IN).chmod(0o755)
        self.write("tools/fast-checks/run.py", RUN.read_text())
        docs_only = RUN.parents[1] / "evidence/docs_only.py"
        self.write("tools/evidence/docs_only.py", docs_only.read_text())
        self.write("analytics/uv.lock", "old\n")
        self.git("init", "-q", "-b", "main")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def git(self, *args):
        config = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        done = subprocess.run(
            ["git", *config, *args],
            cwd=self.repo, env=ENV, check=True, capture_output=True, text=True,
        )
        return done.stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def start(self, *args, breaks="", **env):
        self.calls.write_text("")
        env = ENV | env | {
            "PATH": f"{self.bin}:{ENV['PATH']}", "CALLS": str(self.calls), "BREAK": breaks,
        }
        return subprocess.Popen(
            [sys.executable, "-B", str(self.repo / "tools/fast-checks/run.py"), *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )

    def run_checks(self, *args, **options):
        with self.start(*args, **options) as checks:
            self.out = checks.communicate(timeout=60)[0]
        return checks.returncode

    def hang(self):
        """Makes the first shell-standards command hang. Its child ignores SIGTERM, and
        doesn't hold the output open, which would hide it until it ends."""
        hanging = """#!/bin/sh
(trap "" TERM; exec sleep 50) > /dev/null 2>&1 &
echo $! > "$CALLS.pid"
wait
"""
        self.write("tools/shell/shell-lint", hanging)

    def assert_stopped(self):
        pid = int(self.pid.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                if Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
                    return
            except (FileNotFoundError, ProcessLookupError):
                return
            time.sleep(0.05)
        self.fail(f"process {pid} still runs")

    def suites(self, label):
        """The suites the summary lists as passed, FAILED or skipped."""
        lines = self.out.split("Fast checks:\n")[-1].splitlines()
        return {words[1] for words in map(str.split, lines) if words[:1] == [label]}

    def test_a_locked_dependency_change_also_runs_the_omarchy_setup_tests(self):
        self.write("analytics/uv.lock", "new\n")
        self.commit()

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"analytics", "omarchy", "exact-app"})
        self.assertIn("omarchy/test/run.sh", self.calls.read_text())
        self.assertIn("uv sync --locked", self.calls.read_text())
        self.assertIn("uv run ruff check .", self.calls.read_text())
        self.assertIn("uv run pytest", self.calls.read_text())
        self.assertNotIn("infra/gcp/test/run.sh", self.calls.read_text())

    def test_a_docs_only_change_runs_nothing_and_says_why(self):
        for path in ("docs/agents/sdlc.md", "docs/evidence/m5/hud.png", "omarchy/README.md"):
            self.write(path, "text\n")
        self.commit()

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("skipped"), ALL)
        self.assertEqual(self.calls.read_text(), "")
        self.assertRegex(self.out, r"skipped +omarchy +no change it checks under .*analytics/")

    def test_frozen_evidence_runs_the_suites_that_read_it(self):
        cases = (
            ("tools/evidence/frozen.py", {"review-checks", "git-hooks", "analytics"}),
            ("tools/evidence/rebuild.py", {"review-checks", "git-hooks", "analytics"}),
            ("docs/reviews/m4/pr-147.jsonl", {"review-checks", "git-hooks", "analytics"}),
            ("docs/reviews/m5/pr-313.attempts.jsonl", {"review-checks", "git-hooks", "analytics"}),
            ("docs/evidence/m6/inventory.md", {"review-checks", "git-hooks", "analytics"}),
        )
        for path, expected in cases:
            with self.subTest(path):
                self.write(path, "text\n")

                self.assertEqual(self.run_checks(), 0, self.out)
                self.assertEqual(self.suites("passed"), expected)
                (self.repo / path).unlink()

    def test_archive_staging_checks_use_the_repository_ignore_rules(self):
        self.write(".gitignore", "new-rule/\n")
        self.commit()

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"review-checks"})

    def test_trial_snapshots_and_guides_select_review_checks(self):
        for path, suites in (
            ("docs/reviews/m6/diff-cover-trial/cohort.json", {"review-checks"}),
            ("docs/reviews/README.md", {"review-checks"}),
            ("tools/evidence/diff-cover-trial.md", {"review-checks", "git-hooks"}),
        ):
            with self.subTest(path):
                self.write(path, "text\n")
                self.assertEqual(self.run_checks(), 0, self.out)
                self.assertEqual(self.suites("passed"), suites)
                (self.repo / path).unlink()

    def test_m7_trace_capabilities_select_review_checks(self):
        for path in (
            "docs/evidence/m7/trace-capabilities.md",
            "docs/evidence/m7/trace-capabilities/antigravity_remote_agent.json",
        ):
            with self.subTest(path):
                self.write(path, "text\n")
                self.assertEqual(self.run_checks(), 0, self.out)
                self.assertEqual(self.suites("passed"), {"review-checks"})
                (self.repo / path).unlink()

    def test_a_path_no_suite_claims_runs_everything(self):
        self.write("somewhere/new.sh", "true\n")
        self.commit()

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), ALL)
        self.assertIn("somewhere/new.sh", self.out)

    def test_an_unreadable_change_list_runs_everything(self):
        self.assertEqual(self.run_checks("--base", "no-such-commit"), 0, self.out)
        self.assertEqual(self.suites("passed"), ALL)
        self.assertIn("no-such-commit", self.out)

    def test_a_failure_exits_1_and_the_other_suites_still_run(self):
        self.write("analytics/uv.lock", "new\n")

        self.assertEqual(self.run_checks(breaks="exact-app/scripts"), 1)
        self.assertEqual(self.suites("FAILED"), {"exact-app"})
        self.assertEqual(self.suites("passed"), {"analytics", "omarchy"})
        self.assertRegex(self.out, r"FAILED +exact-app .*exact-app/scripts.* exits 7")

    def test_a_suite_that_changes_the_callers_repository_fails(self):
        # A fixture repository made without clearing GIT_DIR first (#363).
        self.write("infra/gcp/test/run.sh", """#!/bin/sh
mkdir "$CALLS.fixture" && cd "$CALLS.fixture" && git init -q && git config user.name fixture
exit 7
""")

        self.assertEqual(self.run_checks(), 1, self.out)
        self.assertEqual(self.suites("FAILED"), {"infra"})
        self.assertEqual(self.suites("passed"), {"shell-standards"})
        self.assertRegex(self.out, r"FAILED +infra .*infra/gcp/test/run.sh` exits 7, .*caller's Git")

    def test_clearing_only_git_dir_is_not_enough(self):
        self.write("infra/gcp/test/run.sh", """#!/bin/sh
unset GIT_DIR
mkdir "$CALLS.fixture" && cd "$CALLS.fixture" && git init -q && touch new && git add new
""")

        self.assertEqual(self.run_checks(), 1, self.out)
        self.assertRegex(self.out, r"FAILED +infra .*caller's Git")

    def test_from_a_git_hook_no_suite_can_reach_the_real_repository(self):
        real = {
            "GIT_DIR": str(self.repo / ".git"),
            "GIT_INDEX_FILE": str(self.repo / ".git/index"),
            "GIT_WORK_TREE": str(self.repo),
        }
        self.write("infra/gcp/test/run.sh", """#!/bin/sh
mkdir "$CALLS.fixture" && cd "$CALLS.fixture" && touch fixture && git add fixture
[ -z "$GIT_WORK_TREE" ]
""")

        self.assertEqual(self.run_checks(**real), 1, self.out)
        self.assertRegex(self.out, r"FAILED +infra .*run.sh` passes, but .*caller's Git")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_the_lint_reads_the_real_repository(self):
        self.write("tools/shell/shell-lint", """#!/bin/sh
git ls-files --error-unmatch analytics/uv.lock
""")

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertIn("shell-standards", self.suites("passed"))

    def test_without_a_working_git_each_suite_fails_and_says_why(self):
        self.write(self.bin / "git", "#!/bin/sh\necho no space left >&2\nexit 1\n").chmod(0o755)

        self.assertEqual(self.run_checks(), 1)
        self.assertEqual(self.suites("FAILED"), ALL, self.out)
        self.assertRegex(self.out, r"FAILED +omarchy .*no space left")

    def test_work_not_committed_yet_counts(self):
        for name, change in {
            "edited": lambda: self.write("infra/gcp/test/run.sh", STAND_IN + "\n"),
            "staged": lambda: (self.write("infra/gcp/a b.sh", ""), self.git("add", "-A")),
            "untracked": lambda: self.write("infra/gcp/\u00e9.sh", ""),
        }.items():
            with self.subTest(name):
                change()
                self.run_checks()
                self.assertEqual(self.suites("passed"), {"infra", "shell-standards"}, self.out)
                self.git("reset", "-q", "--hard")
                self.git("clean", "-qfd")

    def test_the_image_pin_also_runs_the_omarchy_tests_that_read_it(self):
        self.write("infra/gcp/arch-boxes.pin", "ARCH_BOXES_BUILD=1\n")

        self.run_checks()
        self.assertEqual(self.suites("passed"), {"infra", "shell-standards", "omarchy"}, self.out)

    def test_moving_a_file_away_runs_the_suite_it_left(self):
        self.write("omarchy/bin/tool", "a tool with enough text for Git to see a rename\n" * 9)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        (self.repo / "docs").mkdir()
        self.git("mv", "omarchy/bin/tool", "docs/tool")

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"omarchy", "shell-standards"})

    def test_what_main_gained_since_the_branch_does_not_count(self):
        self.git("switch", "-qc", "branch")
        self.write("infra/gcp/a.sh", "")
        self.commit()
        self.git("switch", "-q", "main")
        self.write("analytics/uv.lock", "newer\n")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-q", "branch")

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"infra", "shell-standards"})

    def test_a_workflow_change_is_linted_and_runs_the_suites_that_read_it(self):
        self.write(".github/workflows/claude.yml", "on: push\n")

        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"workflows", "review-checks"})
        self.assertIn("actionlint", self.calls.read_text())

    def test_only_gnu_parallel_runs_test_files_side_by_side(self):
        self.write("omarchy/bin/tool", "")
        for version, side_by_side in (("GNU parallel 20240222", True), ("moreutils", False)):
            with self.subTest(version):
                self.write(self.bin / "parallel", f"#!/bin/sh\necho {version}\n").chmod(0o755)
                self.run_checks()
                self.assertEqual("--jobs" in self.calls.read_text(), side_by_side)

    def test_a_suite_that_hangs_is_stopped_and_fails(self):
        self.hang()

        self.assertEqual(self.run_checks(FAST_CHECKS_SECONDS="1"), 1, self.out)
        self.assertRegex(self.out, r"FAILED +shell-standards .* still running after 1 seconds")
        self.assert_stopped()

    def test_stopping_the_command_stops_the_suite_it_runs(self):
        for sent, status in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
            with self.subTest(sent):
                self.pid.unlink(missing_ok=True)
                self.hang()
                with self.start() as checks:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        if self.pid.exists() and self.pid.read_text():
                            break
                        time.sleep(0.05)
                    checks.send_signal(sent)
                    time.sleep(1)
                    checks.send_signal(sent)  # an impatient second Ctrl-C changes nothing
                    checks.communicate(timeout=30)
                self.assertEqual(checks.returncode, status)
                self.assert_stopped()

    def test_hook_change_runs_the_offline_push_suite(self):
        self.write("tools/git-hooks/pre-push", "true\n")
        self.assertEqual(self.run_checks(), 0, self.out)
        self.assertEqual(self.suites("passed"), {"git-hooks"})
        self.assertIn("unittest discover -s tools/git-hooks", self.calls.read_text())

    def test_list_shows_the_choice_and_runs_nothing(self):
        self.write("analytics/uv.lock", "new\n")

        self.assertEqual(self.run_checks("--list"), 0, self.out)
        self.assertEqual(self.suites("selected"), {"analytics", "omarchy", "exact-app"})
        self.assertEqual(self.calls.read_text(), "")


if __name__ == "__main__":
    unittest.main()
