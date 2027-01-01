"""Give assign() a pull request on a fake GitHub and read the requests it sends back."""

import io
import json
import unittest
from contextlib import redirect_stderr
from datetime import timedelta

from assign import assign
from attempts import record_of
from fake_github import FakeGitHub
from publisher import Refused, release, seal, start
from test_publisher import assigned, check, comment, keep, posted, request, result, submit
from test_receipts import clean_receipt, finish, session_result

SHA = "a" * 40
OWNER = "2222119+kuangche-james@users.noreply.github.com"
CLAUDE = "noreply@anthropic.com"
CLAUDE_TRAILER = "\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"


def disclosure(primary="codex", contributors="none"):
    return (
        "## Summary\n\nCloses #1\n\n## AI Disclosure\n\n"
        f"- **Primary author:** {primary}\n"
        f"- **Contributors:** {contributors}\n"
        "- **Execution environment:** cloud_session\n"
    )


def commit(email=OWNER, message="feat: change"):
    return {
        "sha": "b" * 40,
        "commit": {"author": {"name": "x", "email": email}, "message": message},
    }


def github(number=300, body=None, commits=None, files=None, **pull):
    files = files or [{"filename": "analytics/src/analytics/gate.py", "status": "modified"}]
    commits = commits or [commit()]
    return FakeGitHub(
        {
            "number": number,
            "state": "open",
            "draft": False,
            "body": disclosure() if body is None else body,
            "head": {"sha": SHA, "repo": {"id": 1}},
            "base": {"repo": {"id": 1}},
            "changed_files": len(files),
            "commits": len(commits),
            **pull,
        },
        files,
        commits,
    )


def rows(hub):
    """The check rows now on the head commit: name -> (status, conclusion)."""
    return {run["name"]: (run["status"], run["conclusion"]) for run in hub.runs}


WAITING = ("queued", None)
# What a PR by Codex gets, which is what github() makes.
CLAUDE_WAITS = {"Review: Claude": WAITING}


class PrimaryAuthor(unittest.TestCase):
    def test_the_author_decides_who_reviews(self):
        for author, reviewer in {"claude": "Antigravity", "codex": "Claude"}.items():
            with self.subTest(author):
                hub = github(body=disclosure(author))
                assign(hub, 300)
                self.assertEqual(rows(hub), {f"Review: {reviewer}": WAITING})
                self.assertEqual({run["head_sha"] for run in hub.runs}, {SHA})


def names(reviewer, **changes):
    """The owner's comment that adds a reviewer."""
    return comment(f"/add-reviewer {reviewer}", **changes)


class NamedByTheOwner(unittest.TestCase):
    def test_bad_rows_cannot_add_a_reviewer_or_hide_later_owner_commands(self):
        bad = names("antigravity", id=2)
        for case, row in {
            "empty": {},
            "not an object": None,
            "body": dict(bad, body=[]),
            "author": dict(bad, user=None),
            "time": dict(bad, created_at=None, updated_at=None),
            "boolean ID": dict(bad, id=True),
            "NaN ID": dict(bad, id=float("nan")),
            "huge ID": dict(bad, id=10**100),
            "missing app": {k: v for k, v in bad.items() if k != "performed_via_github_app"},
        }.items():
            with self.subTest(case):
                hub = github(body=disclosure("human"))
                hub.comments = [names("claude", id=1), row, names("codex", id=3)]
                with redirect_stderr(io.StringIO()) as warnings:
                    assign(hub, 300)
                self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Codex": WAITING})
                self.assertIn("unreadable issue comments at positions 2", warnings.getvalue())
                self.assertNotIn("/add-reviewer", warnings.getvalue())

    def test_a_pr_the_table_does_not_cover_waits_until_the_owner_names_a_reviewer(self):
        for case, body in {
            "a human wrote it": disclosure("human"),
            "Antigravity wrote it": disclosure("antigravity"),
            "its usual reviewer contributed": disclosure("claude", "antigravity"),
        }.items():
            with self.subTest(case):
                hub = github(body=body)
                assign(hub, 300)
                self.assertEqual(rows(hub), {"Review assignment": ("completed", "failure")})
                self.assertIn("/add-reviewer", hub.runs[0]["output"]["summary"])

                hub.comments.append(names("codex"))
                assign(hub, 300)
                self.assertEqual(
                    rows(hub),
                    {"Review assignment": ("completed", "success"), "Review: Codex": WAITING},
                )

    def test_the_owner_can_name_a_contributor_who_is_then_flagged(self):
        hub = github(body=disclosure("claude", "antigravity"))
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review: Antigravity": WAITING})
        self.assertIn("Antigravity also contributed", hub.runs[0]["output"]["summary"])


class SameAnswerAgain(unittest.TestCase):
    def test_a_named_reviewer_stays_after_a_push(self):
        hub = github()
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        hub.pull["head"]["sha"] = "c" * 40
        assign(hub, 300, SHA)
        waiting = {(run["name"], run["head_sha"]) for run in hub.runs if run["status"] == "queued"}
        self.assertEqual(waiting, {("Review: Claude", "c" * 40), ("Review: Antigravity", "c" * 40)})

    def test_nobody_else_can_add_a_reviewer_and_an_author_never_reviews(self):
        for case, given in {
            "another person": names("codex", author_association="CONTRIBUTOR"),
            "an app posting as the owner": names("codex", performed_via_github_app={"id": 1}),
            "edited later": names("codex", updated_at="2030-01-01T12:00:01Z"),
            "quoted": comment("> /add-reviewer codex"),
            "the author": names("claude"),
        }.items():
            with self.subTest(case):
                hub = github(body=disclosure("claude"))
                hub.comments.append(given)
                assign(hub, 300)
                self.assertEqual(rows(hub), {"Review: Antigravity": WAITING})

    def test_a_withdrawn_reviewer_is_no_longer_assigned(self):
        hub = github()
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        hub.comments.clear()
        assign(hub, 300)
        self.assertEqual(
            rows(hub), {**CLAUDE_WAITS, "Review: Antigravity": ("completed", "cancelled")}
        )


class NoReview(unittest.TestCase):
    def test_a_draft_gets_nothing_until_it_is_ready(self):
        hub = github(draft=True)
        assign(hub, 300)
        self.assertEqual(hub.writes, [])

        hub.pull["draft"] = False
        assign(hub, 300)
        self.assertEqual(rows(hub), CLAUDE_WAITS)

    def test_a_closed_pr_gets_nothing(self):
        hub = github(state="closed")
        assign(hub, 300)
        self.assertEqual(hub.writes, [])


RECORD = {"filename": "docs/reviews/m5/pr-300.jsonl", "status": "added"}
CODE = {"filename": "tools/evidence/first_capture.py", "status": "modified"}


class ReviewRecords(unittest.TestCase):
    def test_a_pr_of_review_records_only_is_exempt_and_says_why(self):
        hub = github(files=[RECORD], body="no disclosure")
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review assignment": ("completed", "skipped")})
        self.assertIn("docs/reviews/", hub.runs[0]["output"]["summary"])

    def test_the_owner_can_still_ask_for_a_review_of_docs(self):
        hub = github(files=[{"filename": "README.md", "status": "modified"}])
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        # Only the one the owner named. The usual reviewer isn't needed.
        self.assertEqual(rows(hub), {"Review: Antigravity": WAITING})
        hub.comments.clear()
        assign(hub, 300)
        self.assertEqual(
            rows(hub),
            {
                "Review: Antigravity": ("completed", "cancelled"),
                "Review assignment": ("completed", "skipped"),
            },
        )

    def test_a_mixed_change_is_still_reviewed(self):
        moved_out_of_the_code = {
            "filename": "docs/reviews/tool.py",
            "previous_filename": "tools/evidence/first_capture.py",
            "status": "renamed",
        }
        lookalike = {"filename": "docs/reviews-old/a.jsonl", "status": "added"}
        for name, files in {
            "code": [RECORD, CODE],
            "rename": [RECORD, moved_out_of_the_code],
            "lookalike": [RECORD, lookalike],
        }.items():
            with self.subTest(name):
                hub = github(files=files)
                assign(hub, 300)
                self.assertEqual(rows(hub), CLAUDE_WAITS)

    def test_a_file_list_that_github_cut_short_is_not_exempt(self):
        hub = github(files=[RECORD], changed_files=3001)
        assign(hub, 300)
        self.assertEqual(rows(hub), CLAUDE_WAITS)


class Authorship(unittest.TestCase):
    def held(self, **pull):
        hub = github(**pull)
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review assignment": ("completed", "failure")})
        return hub.runs[0]["output"]["summary"]

    def test_an_unknown_author_is_held_for_the_owner(self):
        for name, body in {
            "no description": None,
            "no section": "## Summary\n\n- **Primary author:** codex\n",
            "prose only": "## AI Disclosure\n\n- **AI-assisted:** Claude Code wrote it.\n",
            "unknown name": disclosure("copilot"),
            "template comment": disclosure("<!-- codex, claude, antigravity or human -->"),
            "two names": disclosure("codex, claude"),
            "stated twice": disclosure("codex") + "- **Primary author:** claude\n",
            "no contributors line": "## AI Disclosure\n\n- **Primary author:** codex\n",
            "unknown contributor": disclosure("codex", "claude, copilot"),
        }.items():
            with self.subTest(name):
                hub = github()
                hub.pull["body"] = body
                assign(hub, 300)
                self.assertEqual(rows(hub), {"Review assignment": ("completed", "failure")})
                self.assertNotIn("copilot", hub.runs[0]["output"]["summary"])

    def test_a_disclosure_edited_on_the_github_site_is_read(self):
        # The site saves \r\n line ends, and people add capitals.
        hub = github(body=disclosure("Codex", "Human").replace("\n", "\r\n"))
        assign(hub, 300)
        self.assertEqual(rows(hub), CLAUDE_WAITS)

    def test_an_agent_in_the_commits_that_the_disclosure_leaves_out_is_held(self):
        for name, commits in {
            "author": [commit(), commit(CLAUDE)],
            "co-author": [commit(), commit(OWNER, "feat: x" + CLAUDE_TRAILER)],
        }.items():
            with self.subTest(name):
                self.assertIn("Claude", self.held(commits=commits))

    def test_an_author_who_wrote_none_of_the_commits_is_held(self):
        for primary in ("codex", "human"):
            with self.subTest(primary):
                body = disclosure(primary, "claude")
                self.assertIn("Claude", self.held(body=body, commits=[commit(CLAUDE)] * 2))

    def test_commits_that_github_did_not_list_are_held(self):
        hub = github(commits=[commit()] * 250)
        hub.pull["commits"] = 251
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review assignment": ("completed", "failure")})


class WhatTheOwnerReads(unittest.TestCase):
    def summaries(self, **pull):
        hub = github(**pull)
        assign(hub, hub.pull["number"])
        return {run["name"]: run["output"]["summary"] for run in hub.runs}

    def test_each_check_says_how_the_owner_starts_that_review(self):
        hub = github(body=disclosure("human"))
        hub.comments += [names("codex"), names("claude"), names("antigravity")]
        assign(hub, 300)
        texts = {run["name"]: run["output"]["summary"] for run in hub.runs}
        for name, words in (
            ("Review: Codex", "`@codex review this PR`"),
            ("Review: Claude", "`@claude review this PR`"),
            ("Review: Antigravity", "`/submit-review antigravity`"),
        ):
            with self.subTest(name):
                text = texts[name]
                self.assertIn(words, text)
                self.assertIn("Only the owner", text)
                self.assertIn("paid", text)
                self.assertIn(SHA, text)

    def test_every_check_of_a_fork_shows_the_words_that_allow_its_head(self):
        words = f"`/authorize-review {SHA}`"
        # A deleted fork has no repository.
        for name, repo in {"fork": {"id": 2}, "deleted fork": None}.items():
            with self.subTest(name):
                for text in self.summaries(head={"sha": SHA, "repo": repo}).values():
                    self.assertIn(words, text)
        for text in self.summaries().values():
            self.assertNotIn("/authorize-review", text)

    def test_the_reason_tells_a_verified_author_from_a_declared_one(self):
        verified = self.summaries(body=disclosure("claude"), commits=[commit(CLAUDE)])
        declared = self.summaries(body=disclosure("codex"))
        self.assertIn("Claude (verified", verified["Review: Antigravity"])
        self.assertIn("Codex (declared", declared["Review: Claude"])

    def test_the_reason_tells_the_usual_reviewer_from_one_the_owner_added(self):
        hub = github()
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        usual, added = (run["output"]["summary"] for run in hub.runs)
        self.assertIn("Why Claude: Claude reviews what Codex writes", usual)
        self.assertIn("Why Antigravity: the owner added", added)

    def test_only_a_reviewer_who_also_contributed_is_flagged(self):
        hub = github(body=disclosure("codex", "claude"), commits=[commit(), commit(CLAUDE)])
        hub.comments += [names("claude"), names("antigravity")]
        assign(hub, 300)
        claude, antigravity = (run["output"]["summary"] for run in hub.runs)
        self.assertIn("Claude also contributed", claude)
        self.assertIn("Claude (verified", antigravity)
        self.assertNotIn("also contributed", antigravity)


class RunAgainOnTheSameCommit(unittest.TestCase):
    def test_a_retry_keeps_the_checks_and_what_they_already_say(self):
        hub = github()
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        first = hub.check_runs(SHA)
        self.assertEqual(len({run["external_id"] for run in first}), 2)
        result = {"title": "Clean", "summary": "No findings"}
        hub.update_check_run(1, status="completed", conclusion="success", output=result)
        before, hub.writes = hub.check_runs(SHA), []

        assign(hub, 300)
        self.assertEqual(hub.writes, [])
        self.assertEqual(hub.check_runs(SHA), before)

    def test_a_run_that_died_halfway_is_completed(self):
        hub = github()
        hub.comments.append(names("antigravity"))
        assign(hub, 300)
        del hub.runs[1]
        assign(hub, 300)
        self.assertEqual(rows(hub), {**CLAUDE_WAITS, "Review: Antigravity": WAITING})

    def test_the_owner_settles_a_held_pr_by_correcting_the_disclosure(self):
        hub = github(body=disclosure("copilot"))
        assign(hub, 300)
        assign(hub, 300)
        self.assertEqual(len(hub.runs), 1)

        hub.pull["body"] = disclosure("codex")
        assign(hub, 300)
        self.assertEqual(
            rows(hub),
            {"Review assignment": ("completed", "success"), **CLAUDE_WAITS},
        )

    def test_a_corrected_author_cancels_the_check_of_their_own_agent(self):
        hub = github()
        assign(hub, 300)
        hub.pull["body"] = disclosure("claude")
        assign(hub, 300)
        expected = {
            "Review: Claude": ("completed", "cancelled"),
            "Review: Antigravity": WAITING,
        }
        self.assertEqual(rows(hub), expected)

        hub.writes = []
        assign(hub, 300)
        self.assertEqual(hub.writes, [])

        # Back again: the cancelled check isn't revived, a new one waits.
        hub.pull["body"] = disclosure("codex")
        assign(hub, 300)
        self.assertEqual(
            rows(hub),
            {**CLAUDE_WAITS, "Review: Antigravity": ("completed", "cancelled")},
        )

    def test_a_contributor_disclosed_later_is_flagged_on_the_waiting_check(self):
        hub = github()
        hub.comments.append(names("claude"))
        assign(hub, 300)
        hub.pull["body"] = disclosure("codex", "claude")
        assign(hub, 300)
        self.assertEqual(len(hub.runs), 1)
        self.assertIn("Claude also contributed", hub.runs[0]["output"]["summary"])

    def test_a_check_that_github_marked_stale_is_replaced(self):
        hub = github()
        assign(hub, 300)
        hub.runs[0].update(status="completed", conclusion="stale")
        assign(hub, 300)
        self.assertEqual(rows(hub), CLAUDE_WAITS)

    def test_a_check_of_another_app_with_the_same_name_does_not_count(self):
        hub = github()
        hub.create_check_run(
            name="Review: Claude",
            head_sha=SHA,
            status="completed",
            conclusion="success",
            external_id="",
        )
        assign(hub, 300)
        self.assertEqual(rows(hub)["Review: Claude"], WAITING)


class NoProviderCalls(unittest.TestCase):
    def test_opening_and_marking_ready_only_create_a_waiting_check(self):
        hub = github(draft=True)
        assign(hub, 300)
        hub.pull["draft"] = False
        assign(hub, 300)
        # The fake raises on a comment, a review request or any other write.
        self.assertEqual([method for method, _ in hub.writes], ["create_check_run"])
        for _, sent in hub.writes:
            self.assertEqual(sent["status"], "queued")
            self.assertNotIn("conclusion", sent)


class ChangedAuthor(unittest.TestCase):
    """The owner corrects the primary author after reviews began."""

    def correct(self, hub, author):
        hub.pull["body"] = disclosure(author)
        assign(hub, 300)

    def test_a_finished_review_keeps_its_outcome_on_record(self):
        hub = assigned()
        submit(hub, "claude", result("P1"))
        submit(hub, "codex", result())
        before = record_of(check(hub, "Claude"))
        hub.clock += timedelta(days=2)
        self.correct(hub, "claude")
        self.assertEqual(check(hub, "Claude")["conclusion"], "cancelled")
        self.assertEqual(record_of(check(hub, "Claude")), before)

    def test_an_unanswered_request_still_counts_after_two_corrections(self):
        hub = assigned()
        start(hub, request(body="@codex review"))
        self.correct(hub, "codex")
        self.correct(hub, "claude")
        again = request(body="@codex review", created_at="2030-01-01T12:02:00Z")
        attempt = start(hub, again)
        hub.comments.append(clean_receipt())
        self.assertEqual(finish(hub, "codex", attempt)["status"], "ambiguous")

    def test_a_correction_during_the_release_stops_it(self):
        for body in ("no disclosure", disclosure("claude")):
            with self.subTest(body):
                hub = assigned()
                submit(hub, "claude", result("P1"))
                attempt = start(hub, request(body="@codex review"))
                keep(hub, "codex", attempt, seal(hub, 300, "codex", attempt, result()))
                read = hub.artifact_texts

                def corrected_meanwhile(name, hub=hub, read=read, body=body):
                    hub.pull["body"] = body
                    assign(hub, 300)
                    return read(name)

                hub.artifact_texts = corrected_meanwhile
                with self.assertRaises(Refused):
                    release(hub, 300, SHA)
                self.assertEqual(posted(hub), [])

    def test_no_earlier_attempt_of_the_excluded_reviewer_counts_again(self):
        hub = assigned("codex", "claude", "antigravity")
        seal(hub, 300, "codex", start(hub, request(body="@codex review")), None)
        start(hub, request(body="@codex review"))  # still running
        self.correct(hub, "codex")
        submit(hub, "claude", result("P1"))
        attempt = start(hub, request(body="/start-review antigravity"))
        hub.comments.append(comment(session_result(attempt)))
        finish(hub, "antigravity", attempt)
        self.assertEqual(check(hub, "Claude")["conclusion"], "failure")
        self.assertEqual(check(hub, "Antigravity")["conclusion"], "success")


class SharedCommit(unittest.TestCase):
    def test_another_pr_on_the_same_commit_gets_its_own_checks(self):
        """Such as a new PR opened from the branch of a closed one."""
        hub = assigned()
        submit(hub, "claude", result())
        submit(hub, "codex", result())
        hub.pull["number"] = 303
        assign(hub, 303)
        new = hub.runs[-2:]
        self.assertEqual([run["status"] for run in new], ["queued", "queued"])
        attempt = start(hub, {**request(), "issue": {"number": 303, "pull_request": {}}})
        self.assertEqual(json.loads(attempt["record"])["attempt_number"], 1)


if __name__ == "__main__":
    unittest.main()
