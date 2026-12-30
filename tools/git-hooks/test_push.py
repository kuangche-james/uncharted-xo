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
        self.create_repository(ROOT)

    def create_repository(self, source):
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
        # Route a GitHub-shaped URL to our bare repo without contacting any host.
        self.fake("ssh", 'exec git-receive-pack "$HOME/remote"')
        self.git("config", "core.sshCommand", str(self.home / "ssh"))
        self.git("config", "ssh.variant", "simple")
        self.git("remote", "add", "origin", "git@github.com:owner/project.git")
        # Copy only the hook, its lint selector and the frozen-evidence checker with its imports.
        for name in (
            "git-hooks/pre-push", "git-hooks/check_push.py", "fast-checks/run.py",
            "evidence/frozen.py", "evidence/docs_only.py", "evidence/production_sample.py",
            "evidence/review_attempts.py",
        ):
            target = self.repo / "tools" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / "tools" / name, target)
        self.write("docs/note.md", "base")
        self.commit()
        self.git("push", "origin", "main")
        self.git("config", "core.hooksPath", "tools/git-hooks")
        self.fake("gh", """[ "$1" = api ] || echo '[]'""")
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

    def test_local_promptfoo_dependencies_stay_out_of_the_fixture(self):
        marker = "tools/evidence/promptfoo/node_modules/local/marker"
        original = self.write(marker, "local only")

        # Use the first temporary checkout as the source, leaving the real install alone.
        self.create_repository(self.repo)

        self.assertFalse((self.repo / marker).exists())
        self.assertEqual(self.git("ls-tree", "-r", "HEAD", "--", marker), "")
        self.assertEqual(original.read_text(), "local only")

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

    def frozen_tree(self):
        for folder in ("docs/reviews/m4", "docs/reviews/m5", "docs/evidence/m6"):
            shutil.copytree(ROOT / folder, self.repo / folder)
        self.commit()
        out = self.git("push", "origin", "main")
        self.assertNotIn("skipped", out)

    def test_frozen_refusal_even_with_review_override_and_a_deletion(self):
        self.git("push", "origin", "HEAD:refs/heads/old")
        self.frozen_tree()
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

    def reviews(self, checks, *other_prs, exclude=""):
        data = [*other_prs, {"headRefOid": self.git("rev-parse", "origin/main"),
                             "isCrossRepository": False, "statusCheckRollup": checks}]
        script = '[ "$1" = api ] && exit 0\necho "$*" >> "$HOME/query"\n'
        if exclude:
            script += f"""case "$*" in *{exclude}*) echo '[]'; exit 0;; esac\n"""
        self.fake("gh", script + "printf '%s\\n' '" + json.dumps(data) + "'")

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
                      {"name": "Review: Codex", "status": "IN_PROGRESS"}],
                     None, {}, {"headRefOid": 4}, {"headRefOid": "bad", "statusCheckRollup": 1})
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("Review: Codex", out)
        self.assertIn("skipped unreadable PR", out)
        self.assertIn("skipped unreadable check", out)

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

    def test_unicode_spaces_in_a_ref_do_not_bypass_reviews(self):
        self.git("push", "origin", "HEAD:refs/heads/a\u00a0b")
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "HEAD:refs/heads/a\u00a0b", blocked=True)
        self.assertIn("Review: Claude", out)
        self.assertNotIn("Traceback", out)

    def test_unreadable_script_does_not_hide_another_scripts_finding(self):
        shutil.copytree(ROOT / "tools/shell", self.repo / "tools/shell")
        self.write("infra/gcp/bad.sh", "#!/bin/bash\ncurl https://example.invalid\n")
        self.write("infra/gcp/unreadable.sh", "").write_bytes(b"\xff")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("bad.sh:2", out)
        self.assertIn("unreadable.sh", out)

    def test_deleting_a_whole_frozen_directory_still_refuses_the_push(self):
        self.frozen_tree()
        self.git("rm", "-qr", "docs/reviews/m5")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("docs/reviews/m5", out)
        self.assertNotIn("Traceback", out)

    def test_ignored_local_file_cannot_turn_a_valid_freeze_into_a_refusal(self):
        self.write(".gitignore", ".DS_Store\n")
        self.write("docs/reviews/m4/.DS_Store", "local only")
        for folder in ("docs/reviews/m4", "docs/reviews/m5", "docs/evidence/m6"):
            shutil.copytree(ROOT / folder, self.repo / folder, dirs_exist_ok=True)
        self.commit()
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_review_on_the_same_branch_in_another_repository_does_not_block(self):
        self.git("remote", "add", "mirror", "git@github.com:owner/mirror.git")
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}], exclude="owner/mirror")
        self.write("docs/note.md", "new")
        self.commit()
        self.git("push", "mirror", "main")
        self.assertIn("owner/mirror", (self.home / "query").read_text())

    def test_review_names_are_printed_as_plain_text(self):
        self.reviews([{"name": "Review: Test\nmisleading line", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertNotIn("\nmisleading line", out)
        self.assertIn("Review: Test", out)

    def test_source_revision_can_contain_spaces(self):
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}])
        self.write("docs/note.md", "new")
        self.git("commit", "-qam", "subject with spaces")
        out = self.git("push", "origin", "HEAD^{/subject with spaces}:refs/heads/main", blocked=True)
        self.assertIn("Review: Claude", out)

    def test_ruff_cannot_fix_the_checkout_or_redirect_findings(self):
        self.write(".gitignore", ".venv/\n")
        self.write("analytics/test.py", "import os\n")
        self.write("analytics/ruff.toml", "fix = true\n")
        self.write("analytics/.venv/bin/ruff", r"""#!/bin/sh
case "$*" in
  *--no-fix\ *--no-fix-only*) [ -z "$RUFF_OUTPUT_FILE" ] && echo F401 && exit 1 ;;
esac
echo changed > test.py
""").chmod(0o755)
        self.commit()
        out = self.git("push", "origin", "main", blocked=True, RUFF_OUTPUT_FILE="test.py")
        self.assertIn("F401", out)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_shellcheck_mixed_error_keeps_the_finding(self):
        self.write("infra/gcp/unsafe.sh", "echo $x")
        self.commit()
        self.fake("uvx", "echo 'SC2086'; echo 'missing script' >&2; exit 2")
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("SC2086", out)
        self.fake("uvx", "echo 'missing script' >&2; exit 2")
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_unverifiable_worktree_cannot_block_a_valid_push(self):
        self.write(".github/workflows/test.yml", "name: ok")
        self.commit()
        self.fake("uvx", "echo 'local finding'; exit 1")
        self.git("update-index", "--assume-unchanged", ".github/workflows/test.yml")
        self.write(".github/workflows/test.yml", "local edits")
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_a_local_empty_folder_cannot_block_a_valid_freeze(self):
        self.frozen_tree()
        (self.repo / "docs/reviews/m4/pr-141.jsonl").chmod(0o755)
        self.commit()
        (self.repo / "docs/reviews/m4/local").mkdir()
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_an_edit_during_lint_invalidates_the_result(self):
        self.write(".github/workflows/test.yml", "name: ok")
        self.commit()
        self.fake("uvx", "echo edited > docs/note.md; echo 'finding'; exit 1")
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_unreadable_pr_does_not_hide_a_running_review(self):
        self.reviews([{"name": "Review: Claude", "status": "IN_PROGRESS"}],
                     {"headRefOid": "overflow"}, {"headRefOid": "bad", "statusCheckRollup": [],
                                                  "isCrossRepository": "false"})
        gh = self.home / "gh"
        gh.write_text(gh.read_text().replace('"overflow"', '1' * 4500))
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("skipped unreadable PR 2", out)
        self.assertIn("Review: Claude", out)

    def test_interrupt_stops_the_github_query(self):
        self.fake("gh", 'kill -TERM "$PPID"; sleep 0.5; touch "$HOME/leaked"')
        self.write("docs/note.md", "new")
        self.commit()
        self.git("push", "origin", "main")
        time.sleep(0.7)
        self.assertFalse((self.home / "leaked").exists())

    def test_ignored_ruff_configuration_cannot_block_a_valid_push(self):
        self.write("analytics/ok.py", "pass")
        self.write(".gitignore", ".venv/\n.ruff.toml\n")
        self.write("analytics/.ruff.toml", "select = ['D100']")
        self.write("analytics/.venv/bin/ruff", "#!/bin/sh\necho D100; exit 1\n").chmod(0o755)
        self.commit()
        self.assertIn("skipped", self.git("push", "origin", "main"))

    def test_fork_push_checks_matching_head_in_parent(self):
        pr = {"headRefOid": self.git("rev-parse", "origin/main"), "isCrossRepository": True,
              "headRepositoryOwner": {"login": "owner"}, "headRepository": {"name": "project"},
              "statusCheckRollup": [{"name": "Review: Claude", "status": "IN_PROGRESS"}]}
        self.fake("gh", f"""
case "$*" in
  api*) echo upstream/project ;;
  *upstream/project*--head=main*) echo '{json.dumps([pr])}' ;;
  *) echo '[]' ;;
esac""")
        self.write("docs/note.md", "new")
        self.commit()
        out = self.git("push", "origin", "main", blocked=True)
        self.assertIn("Review: Claude", out)
