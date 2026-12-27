"""Audit who reviewed whom on the merge revision, on a fake GitHub (#242)."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from assign import REVIEWERS
from attempts import record_of
from audit import audit, main, uncovered
from publisher import seal
from test_archive import begin, merged
from test_publisher import HEAD, PUSHED, assigned, check, comment, keep, release, result
from test_push import push
from test_receipts import finding_receipt, finish


def review(hub, reviewer, *priorities):
    """One completed review, with the first event of its attempt kept."""
    attempt = begin(hub, f"/start-review {reviewer}")
    keep(hub, reviewer, attempt, seal(hub, 300, reviewer, attempt, result(*priorities)))
    release(hub, 300, attempt["head_sha"])


DIFFERENT = (
    "PR 300: pr-300.attempts.jsonl differs from the attempts on GitHub.",
    "PR 300: pr-300.jsonl lacks or changed 1 published finding(s).",
)


class Audit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def archived(self, hub):
        """Merge the PR and archive it, with the verdicts filled in."""
        files = merged(hub)
        rows = [json.loads(line) for line in files.findings.splitlines()]
        self.save(files.attempts, [{**row, "verdict": "nit"} for row in rows])
        return hub

    def save(self, attempts, rows):
        (self.folder / "pr-300.attempts.jsonl").write_text(attempts)
        text = "".join(json.dumps(row) + "\n" for row in rows)
        (self.folder / "pr-300.jsonl").write_text(text)

    def test_both_directions_are_listed_on_the_full_merge_revision(self):
        hub = assigned("codex", author="claude")
        late = begin(hub, "/start-review antigravity")
        hub.clock += timedelta(minutes=16)
        finish(hub, "antigravity", late)
        review(hub, "codex", "P3")
        review(hub, "antigravity")
        pairs, problems = audit(self.archived(hub), self.folder, 300)
        self.assertEqual(problems, [])
        self.assertEqual(
            [
                (p.author, p.reviewer, p.pull_request, p.head_sha, p.check, p.attempts)
                for p in pairs
            ],
            [
                ("claude", "codex", 300, HEAD, "neutral", ["completed"]),
                ("claude", "antigravity", 300, HEAD, "success", ["timed_out", "completed"]),
            ],
        )
        self.assertEqual([p.findings for p in pairs], [(0, 0, 1), (0, 0, 0)])
        self.assertTrue(all(p.reviewed for p in pairs))

    def test_a_pr_with_one_reviewer_is_complete(self):
        hub = assigned(author="codex")
        review(hub, "claude", "P2")
        pairs, problems = audit(self.archived(hub), self.folder, 300)
        self.assertEqual([(p.reviewer, p.reviewed) for p in pairs], [("claude", True)])
        self.assertEqual(problems, [])

    def test_a_reviewer_named_after_the_merge_is_not_expected(self):
        hub = assigned(author="codex")
        review(hub, "claude")
        self.archived(hub)
        hub.pull["merged_at"] = "2030-01-01T13:00:00Z"
        late = "2030-01-01T13:00:01Z"
        hub.comments.append(comment("/add-reviewer codex", created_at=late, updated_at=late))
        hub.comments.append(comment("/add-reviewer antigravity", created_at=late, updated_at=late))
        self.assertEqual(audit(hub, self.folder, 300)[1], [])

    def test_an_m5_pr_keeps_the_two_reviewers_its_checks_name(self):
        """M5 assigned two by rule, so no comment of the owner names them."""
        for author in (*REVIEWERS, "human"):
            with self.subTest(author):
                others = [agent for agent in REVIEWERS if agent != author][:2]
                hub = assigned(*others, author=author)
                for reviewer in others:
                    review(hub, reviewer)
                hub.comments = [c for c in hub.comments if "/add-reviewer" not in c["body"]]
                pairs, problems = audit(self.archived(hub), self.folder, 300)
                self.assertEqual(
                    [(p.reviewer, p.reviewed) for p in pairs],
                    [(reviewer, True) for reviewer in others],
                )
                self.assertEqual(problems, [])

    def test_a_missing_m5_review_shows_after_github_marks_its_check_stale(self):
        hub = assigned("codex", author="claude")
        review(hub, "antigravity")
        hub.comments = [c for c in hub.comments if "/add-reviewer" not in c["body"]]
        check(hub, "Codex").update(status="completed", conclusion="stale")
        problems = audit(self.archived(hub), self.folder, 300)[1]
        self.assertIn(f"PR 300, codex: no completed review of {HEAD}.", problems)

    def test_a_pr_that_never_got_a_reviewer_is_reported(self):
        hub = assigned(author="human")
        problems = self.run_main(self.archived(hub))[1]
        self.assertIn("PR 300: No agent is set to review a PR by Human.", problems)

    def test_a_held_pr_is_reported_when_only_its_authors_check_is_left(self):
        """The disclosure was corrected after Antigravity got its waiting check."""
        hub = assigned(author="claude")
        hub.pull["body"] = assigned(author="antigravity").pull["body"]
        problems = self.run_main(self.archived(hub))[1]
        self.assertIn("PR 300: No agent is set to review a PR by Antigravity.", problems)

    def test_a_docs_only_pr_needs_no_review_and_no_archive(self):
        hub = assigned()
        hub.files = [{"filename": "README.md"}]
        hub.comments.clear()
        hub.runs.clear()
        hub.pull.update(state="closed", merged=True, body="no disclosure")
        self.assertEqual(audit(hub, self.folder, 300), ([], []))

    def problems(self, hub):
        pairs, problems = audit(hub, self.folder, 300)
        self.assertEqual([p.reviewer for p in pairs if not p.reviewed], ["claude"])
        return problems

    def test_a_review_of_an_earlier_commit_is_stale(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude")
        push(hub)
        hub.commits.append({**hub.commits[0], "sha": PUSHED})
        hub.pull["commits"] = 2
        review(hub, "codex")
        # Codex's new review stays sealed, because Claude never saw the new commit.
        pairs, problems = audit(self.archived(hub), self.folder, 300)
        self.assertEqual([p.reviewed for p in pairs], [False, False])
        self.assertEqual(
            problems,
            [
                f"PR 300, codex: no completed review of {PUSHED}. It completed {HEAD}, now stale.",
                f"PR 300, claude: no completed review of {PUSHED}. It completed {HEAD}, now stale.",
            ],
        )

    def test_a_review_of_a_commit_that_was_force_pushed_away_is_stale(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude")
        push(hub)
        hub.commits = [{**hub.commits[0], "sha": PUSHED}]
        _, problems = audit(self.archived(hub), self.folder, 300)
        self.assertEqual([HEAD in problem for problem in problems], [True, True])

    def test_a_completed_review_without_counts_does_not_count(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude")
        output = check(hub, "Claude")["output"]
        output["text"] = output["text"].replace('"major_findings":0', '"major_findings":null')
        self.assertIn(
            f"PR 300, claude: no completed review of {HEAD}.", self.problems(self.archived(hub))
        )

    def test_a_review_that_skipped_a_level_counts_and_shows_it(self):
        """Only the levels it didn't assess are unknown (#344)."""
        hub = assigned("codex", author="claude")
        codex = begin(hub, "@codex review")
        hub.reviews.append(finding_receipt("P2"))
        finish(hub, "codex", codex)
        review(hub, "antigravity")
        printed, problems = self.run_main(self.archived(hub))
        self.assertNotIn("PR 300", problems)
        self.assertNotIn("claude's work by codex", problems)
        self.assertIn(f"| claude | codex | #300 | `{HEAD}` | neutral | 0 / 1 / ? |", printed)

    def test_a_review_that_never_finished_is_missing(self):
        hub = assigned()
        late = begin(hub, "/start-review claude")
        hub.clock += timedelta(minutes=16)
        finish(hub, "claude", late)
        review(hub, "codex")
        pairs, problems = audit(self.archived(hub), self.folder, 300)
        self.assertEqual([p.attempts for p in pairs], [["completed"], ["timed_out"]])
        self.assertIn(f"PR 300, claude: no completed review of {HEAD}.", problems)

    def test_a_check_that_is_gone_is_missing(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude")
        self.archived(hub)
        hub.runs = [run for run in hub.runs if run["name"] != "Review: Claude"]
        self.assertIn(f"PR 300, claude: no completed review of {HEAD}.", self.problems(hub))

    def test_a_check_that_contradicts_its_own_record_does_not_count(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude", "P1")
        self.archived(hub)
        check(hub, "Claude")["conclusion"] = "success"
        self.assertEqual(
            self.problems(hub),
            ["PR 300, claude: the check says success, but its record says failure."],
        )

    def test_a_record_of_another_review_does_not_count(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude")
        self.archived(hub)
        check(hub, "Claude")["output"] = check(hub, "Codex")["output"]
        self.assertIn(f"PR 300, claude: no completed review of {HEAD}.", self.problems(hub))

    def test_a_review_assigned_for_another_author_does_not_count(self):
        hub = self.reviewed()
        hub.pull["body"] = hub.pull["body"].replace("antigravity", "codex")
        [claude] = audit(hub, self.folder, 300)[0]
        self.assertEqual((claude.reviewer, claude.reviewed), ("claude", False))

    def reviewed(self):
        hub = assigned()
        review(hub, "codex")
        review(hub, "claude", "P2")
        return self.archived(hub)

    def test_the_archive_can_hold_verdicts_and_other_reviews(self):
        hub = self.reviewed()
        [row] = [json.loads(line) for line in (self.folder / "pr-300.jsonl").open()]
        own = {**row, "reviewer": "ponytail-review", "stage": "self-review", "summary": "Own"}
        judged = {**row, "id": "pr300-2", "round": 2, "resolution": "fixed"}
        # A review posted outside the checks, as on PR 316.
        prose = {**row, "id": "pr300-3", "reviewer": "claude", "summary": "Prose"}
        self.save((self.folder / "pr-300.attempts.jsonl").read_text(), [own, judged, prose])
        self.assertEqual(audit(hub, self.folder, 300)[1], [])

    def test_an_archive_that_is_missing_or_was_changed_is_reported(self):
        for name, change in {
            "pr-300.jsonl": lambda text: text.replace("Bug", "Fine"),
            "pr-300.attempts.jsonl": lambda text: "".join(text.splitlines(True)[1:]),
        }.items():
            with self.subTest(name):
                hub = self.reviewed()
                file = self.folder / name
                file.write_text(change(file.read_text()))
                [problem] = audit(hub, self.folder, 300)[1]
                self.assertIn(problem, DIFFERENT)
                file.unlink()
                self.assertEqual(
                    audit(hub, self.folder, 300)[1], [f"PR 300: {name} is not archived."]
                )

    def test_a_finding_without_a_verdict_is_reported(self):
        hub = self.reviewed()
        file = self.folder / "pr-300.jsonl"
        judged = file.read_text()
        for verdict in ("null", '""', '"TODO"'):
            with self.subTest(verdict):
                file.write_text(judged.replace('"nit"', verdict))
                self.assertEqual(
                    audit(hub, self.folder, 300)[1],
                    ["PR 300: pr300-1 has no verdict in pr-300.jsonl."],
                )

    def test_a_damaged_archive_is_reported(self):
        hub = self.reviewed()
        file = self.folder / "pr-300.jsonl"
        judged = file.read_text()
        for name, text in {
            "a blank line": judged + "\n",
            "a line cut off": judged[:-9],
            "a field left out": judged.replace('"verdict": "nit", ', ""),
            "no object": "[]\n",
        }.items():
            with self.subTest(name):
                file.write_text(text)
                self.assertEqual(
                    audit(hub, self.folder, 300)[1], ["PR 300: pr-300.jsonl can't be read."]
                )

    def test_findings_that_are_gone_from_github_are_reported(self):
        hub = self.reviewed()
        hub.artifacts = [a for a in hub.artifacts if not a["name"].endswith("-claude")]
        lost = record_of(check(hub, "Claude"))["attempt_id"]
        self.assertIn(
            f"PR 300: The findings of attempt {lost} are gone.", audit(hub, self.folder, 300)[1]
        )

    def test_all_six_pairings_are_covered_by_one_pr_of_each_agent(self):
        pairs = []
        for author in REVIEWERS:
            others = [agent for agent in REVIEWERS if agent != author]
            hub = assigned(*others, author=author)
            for reviewer in others:
                review(hub, reviewer)
            pairs += audit(self.archived(hub), self.folder, 300)[0]
        self.assertEqual(uncovered(pairs), [])
        self.assertEqual(uncovered(pairs[1:]), ["No completed review of codex's work by claude."])

    def test_the_command_asks_for_all_six_pairings_only_when_told_to(self):
        hub = assigned(author="codex")
        review(hub, "claude")
        with contextlib.redirect_stdout(io.StringIO()):
            main(self.archived(hub), self.folder, ["300"])  # exits 0

    def run_main(self, hub):
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown), self.assertRaises(SystemExit) as stopped:
            main(hub, self.folder, ["--all-pairings", "300"])
        return shown.getvalue(), stopped.exception.code

    def test_the_command_prints_the_pairings_and_fails_on_a_gap(self):
        shown, problems = self.run_main(self.reviewed())
        self.assertIn(
            f"| antigravity | claude | #300 | `{HEAD}` | neutral | 0 / 1 / 0 | completed |", shown
        )
        self.assertEqual(len(problems.splitlines()), 4)
        self.assertIn("No completed review of claude's work by codex.", problems)

    def test_the_command_says_why_a_pr_cannot_be_audited(self):
        hub = self.reviewed()
        hub.pull["merged"] = False
        problems = self.run_main(hub)[1].splitlines()
        # The PRs after it are still audited, so the uncovered pairings are named too.
        self.assertEqual((problems[0], len(problems)), ("PR 300: The PR is not merged yet.", 7))
        with mock.patch.object(hub, "issue_comments", side_effect=OSError("no answer")):
            hub.pull["merged"] = True
            self.assertIn("PR 300: no answer", self.run_main(hub)[1])
        hub.pull["body"] = "No disclosure"
        self.assertIn("PR 300: The AI Disclosure needs", self.run_main(hub)[1])


if __name__ == "__main__":
    unittest.main()
