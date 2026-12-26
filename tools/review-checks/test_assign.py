"""Give assign() a pull request on a fake GitHub and read the requests it sends back."""

import json
import unittest
from datetime import timedelta

from assign import assign
from attempts import record_of
from fake_github import FakeGitHub
from publisher import Refused, release, seal, start
from test_publisher import assigned, check, comment, keep, request, result, submit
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


class PrimaryAuthor(unittest.TestCase):
    def test_the_two_agents_that_did_not_write_the_pr_review_it(self):
        for author, reviewers in {
            "codex": {"Review: Claude", "Review: Antigravity"},
            "claude": {"Review: Codex", "Review: Antigravity"},
            "antigravity": {"Review: Codex", "Review: Claude"},
        }.items():
            with self.subTest(author):
                hub = github(body=disclosure(author))
                assign(hub, 300)
                self.assertEqual(rows(hub), dict.fromkeys(reviewers, WAITING))
                self.assertEqual({run["head_sha"] for run in hub.runs}, {SHA})


class HumanAuthor(unittest.TestCase):
    def test_the_pr_number_rotates_the_reviewers(self):
        for number, reviewers in {
            300: {"Review: Codex", "Review: Claude"},
            301: {"Review: Claude", "Review: Antigravity"},
            302: {"Review: Antigravity", "Review: Codex"},
        }.items():
            with self.subTest(number):
                hub = github(number, disclosure("human"))
                assign(hub, number)
                self.assertEqual(rows(hub), dict.fromkeys(reviewers, WAITING))


class NoReview(unittest.TestCase):
    def test_a_draft_gets_nothing_until_it_is_ready(self):
        hub = github(draft=True)
        assign(hub, 300)
        self.assertEqual(hub.writes, [])

        hub.pull["draft"] = False
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING})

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

    def test_a_mixed_change_still_gets_both_checks(self):
        moved_out_of_the_code = {
            "filename": "docs/reviews/tool.py",
            "previous_filename": "tools/evidence/first_capture.py",
            "status": "renamed",
        }
        lookalike = {"filename": "docs/reviews-old/a.md", "status": "added"}
        for name, files in {
            "code": [RECORD, CODE],
            "rename": [RECORD, moved_out_of_the_code],
            "lookalike": [RECORD, lookalike],
        }.items():
            with self.subTest(name):
                hub = github(files=files)
                assign(hub, 300)
                self.assertEqual(
                    rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING}
                )

    def test_a_file_list_that_github_cut_short_is_not_exempt(self):
        hub = github(files=[RECORD], changed_files=3001)
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING})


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
        self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING})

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
        for number, name, words in (
            (302, "Review: Codex", "`@codex review this PR`"),
            (301, "Review: Claude", "`@claude review this PR`"),
            (301, "Review: Antigravity", "`/start-review antigravity`"),
        ):
            with self.subTest(name):
                text = self.summaries(number=number, body=disclosure("human"))[name]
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
        self.assertIn("Claude (verified", verified["Review: Codex"])
        self.assertIn("Codex (declared", declared["Review: Claude"])
        self.assertIn("did not write", declared["Review: Claude"])

    def test_the_reason_for_a_human_pr_gives_the_rotation(self):
        text = self.summaries(number=301, body=disclosure("human"))["Review: Claude"]
        self.assertIn("301 modulo 3 is 1", text)

    def test_a_reviewer_who_also_contributed_is_flagged(self):
        found = self.summaries(
            body=disclosure("codex", "claude"), commits=[commit(), commit(CLAUDE)]
        )
        self.assertIn("Claude also contributed", found["Review: Claude"])
        self.assertIn("Claude (verified", found["Review: Antigravity"])
        self.assertNotIn("also contributed", found["Review: Antigravity"])


class RunAgainOnTheSameCommit(unittest.TestCase):
    def test_a_retry_keeps_the_checks_and_what_they_already_say(self):
        hub = github()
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
        assign(hub, 300)
        del hub.runs[1]
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING})
        self.assertEqual(len(hub.runs), 2)

    def test_the_owner_settles_a_held_pr_by_correcting_the_disclosure(self):
        hub = github(body=disclosure("copilot"))
        assign(hub, 300)
        assign(hub, 300)
        self.assertEqual(len(hub.runs), 1)

        hub.pull["body"] = disclosure("codex")
        assign(hub, 300)
        self.assertEqual(
            rows(hub),
            {
                "Review assignment": ("completed", "success"),
                "Review: Claude": WAITING,
                "Review: Antigravity": WAITING,
            },
        )

    def test_a_corrected_author_cancels_the_check_of_their_own_agent(self):
        hub = github()
        assign(hub, 300)
        hub.pull["body"] = disclosure("claude")
        assign(hub, 300)
        expected = {
            "Review: Claude": ("completed", "cancelled"),
            "Review: Codex": WAITING,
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
            {**expected, "Review: Claude": WAITING, "Review: Codex": ("completed", "cancelled")},
        )

    def test_a_contributor_disclosed_later_is_flagged_on_the_waiting_check(self):
        hub = github()
        assign(hub, 300)
        hub.pull["body"] = disclosure("codex", "claude")
        assign(hub, 300)
        self.assertEqual(len(hub.runs), 2)
        self.assertIn("Claude also contributed", hub.runs[0]["output"]["summary"])

    def test_a_check_that_github_marked_stale_is_replaced(self):
        hub = github()
        assign(hub, 300)
        hub.runs[0].update(status="completed", conclusion="stale")
        assign(hub, 300)
        self.assertEqual(rows(hub), {"Review: Claude": WAITING, "Review: Antigravity": WAITING})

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
    def test_opening_and_marking_ready_only_create_two_waiting_checks(self):
        hub = github(draft=True)
        assign(hub, 300)
        hub.pull["draft"] = False
        assign(hub, 300)
        # The fake raises on a comment, a review request or any other write.
        self.assertEqual([method for method, _ in hub.writes], ["create_check_run"] * 2)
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
                self.assertEqual(hub.comments, [])

    def test_no_earlier_attempt_of_the_excluded_reviewer_counts_again(self):
        hub = assigned()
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
