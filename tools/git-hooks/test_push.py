"""Push to a local bare repository. Only gh and downloaded lints are stand-ins."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Push(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=tmp.name, PATH=f"{tmp.name}:{self.env['PATH']}",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q", "-b", "main")
        self.git("init", "--bare", "-q", "../remote")
        self.git("remote", "add", "origin", str(self.home / "remote"))
        for name in ("git-hooks", "fast-checks", "evidence"):
            shutil.copytree(ROOT / "tools" / name, self.repo / "tools" / name)
        self.write("docs/note.md", "base")
        self.commit()
        self.git("push", "origin", "main")
        self.git("config", "core.hooksPath", "tools/git-hooks")
        self.fake("gh", "echo '[]'")
        self.fake("uvx", 'echo "$*"')
        self.env.pop("ALLOW_STALE_REVIEW", None)

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def fake(self, name, body):
        self.write(self.home / name, "#!/bin/sh\n" + body + "\n").chmod(0o755)

    def git(self, *args, cwd=None, blocked=False, **env):
        result = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", *args], cwd=cwd or self.repo, env=self.env | env,
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode != 0, blocked, result.stderr)
        return result.stderr if args[0] == "push" else result.stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def test_workflow_finding_stops_a_new_branch_from_a_subfolder(self):
        self.write(".github/workflows/test.yml", "broken")
        self.commit()
        self.fake("uvx", 'echo "$* test.yml:1:1: invalid"; exit 1')
        out = self.git("push", "origin", "HEAD:refs/heads/topic", cwd=self.repo / "docs",
                       blocked=True, ALLOW_STALE_REVIEW="1")
        self.assertIn("actionlint", out)
        self.assertIn("test.yml:1:1", out)

    def test_missing_tool_is_named_and_other_lints_still_run(self):
        self.write("analytics/new.py", "pass")
        self.commit()
        self.fake("uvx", "echo 'error: offline' >&2; exit 1")
        out = self.git("push", "origin", "main")
        self.assertRegex(out, "skipped .*shellcheck")
        self.assertRegex(out, "skipped .*ruff")
        self.assertNotIn("pytest", out)
        self.assertNotIn("sync --locked", out)

    def test_frozen_refusal_even_with_review_override_and_a_deletion(self):
        self.git("push", "origin", "HEAD:refs/heads/old")
        for folder in ("docs/reviews/m4", "docs/reviews/m5", "docs/evidence/m6"):
            shutil.copytree(ROOT / folder, self.repo / folder)
        self.commit()
        out = self.git("push", "origin", "main")
        self.assertNotIn("skipped", out)
        self.write("docs/reviews/m5/surprise.jsonl", "{}")
        self.commit()
        out = self.git("push", "origin", ":old", "main", blocked=True, ALLOW_STALE_REVIEW="1")
        self.assertIn("surprise.jsonl: not in the manifest", out)
        self.assertIn("frozen.py", out)

    def test_dirty_checkout_does_not_judge_the_wrong_contents(self):
        self.write("analytics/new.py", "pass")
        self.commit()
        self.write("analytics/new.py", "invalid")
        self.fake("uvx", "echo finding; exit 1")
        out = self.git("push", "origin", "main")
        self.assertIn("skipped", out)
        self.assertIn("working tree", out)
        self.assertNotIn("passed", out)

    def reviews(self, checks):
        data = [{"headRefOid": self.git("rev-parse", "origin/main"), "statusCheckRollup": checks}]
        self.fake("gh", 'echo "$*" >> "$HOME/query"\n' + "echo '" + json.dumps(data) + "'")

    def test_checks_the_remote_branch_and_current_pr_head_even_when_dirty(self):
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "new")
        self.commit()
        self.write("other", "untracked")
        out = self.git("push", "origin", "HEAD:main", blocked=True)
        self.assertIn("Review: Claude", out)
        self.assertIn("ALLOW_STALE_REVIEW=1", out)
        self.assertIn("main", (self.home / "query").read_text())
        self.git("push", "origin", "HEAD:main", ALLOW_STALE_REVIEW="1")

    def test_bad_check_rows_cannot_hide_a_running_review(self):
        self.reviews([None, {}, {"name": ["Review: Claude"]}, {"name": "Review: A", "status": 42},
                      {"name": "Review: Codex", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("Review: Codex", out)
        self.assertIn("skipped", out)

    def test_push_in_a_linked_worktree_uses_its_ruff_without_syncing(self):
        linked = self.home / "linked"
        self.git("worktree", "add", "-qb", "topic", str(linked))
        self.repo = linked
        self.write("analytics/new.py", "pass")
        self.commit()
        self.write("analytics/.venv/bin/ruff",
                   '#!/bin/sh\necho "new.py:1:1: E999"; exit 1\n').chmod(0o755)
        (linked / ".gitignore").write_text("analytics/.venv/\n")
        self.commit()
        out = self.git("push", "origin", "topic", blocked=True)
        self.assertIn("new.py:1:1", out)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_deleted_ref_never_queries_github(self):
        self.git("push", "origin", "HEAD:refs/heads/topic")
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}])
        self.git("push", "origin", ":topic")
        self.assertFalse((self.home / "query").exists())

    def test_only_an_active_review_blocks_an_update(self):
        self.reviews([{"name": "Review: Claude", "status": "QUEUED"},
                      {"name": "Review: Codex", "status": "COMPLETED"},
                      {"name": "Review record", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "ok")
        self.commit()
        out = self.git("push", "origin", "main")
        self.assertNotIn("skipped", out)
        self.assertTrue((self.home / "query").exists())

    def test_unavailable_github_does_not_hide_a_lint_finding(self):
        self.fake("gh", "exit 1")
        self.fake("uvx", "echo 'script.sh:1:1: SC2086'; exit 1")
        self.write("infra/gcp/script.sh", "echo $name")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("skipped review", out)
        self.assertIn("SC2086", out)

    def test_failed_github_query_does_not_stop_a_clean_push(self):
        self.fake("gh", "exit 1")
        self.write("docs/note.md", "ok")
        self.commit()
        self.assertIn("skipped review", self.git("push", "origin", "main"))

    def test_bounded_even_when_github_hangs(self):
        self.fake("gh", "sleep 60")
        self.write("docs/note.md", "ok")
        self.commit()
        start = time.monotonic()
        out = self.git("push", "origin", "main")
        self.assertLess(time.monotonic() - start, 15)
        self.assertIn("gh timed out", out)

    def test_non_checked_out_tip_cannot_lint_the_current_branch(self):
        self.write(".github/workflows/test.yml", "oops")
        self.commit()
        self.fake("uvx", 'echo finding; exit 1')
        out = self.git("push", "origin", "HEAD~:refs/heads/other")
        self.assertIn("working tree differs", out)

    def test_cached_checks_fit_the_budget_at_fixture_and_twenty_times_scale(self):
        self.fake("uvx", 'echo "$*" >> "$HOME/lints"')
        for count in (1, 20):
            for i in range(count):
                self.write(f".github/workflows/test{i}.yml", f"name: {count}")
            self.commit()
            start = time.monotonic()
            out = self.git("push", "origin", "main")
            self.assertLess(time.monotonic() - start, 15)
            self.assertNotIn("skipped", out)
            self.assertIn("actionlint", (self.home / "lints").read_text())
            (self.home / "lints").unlink()
