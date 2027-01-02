"""Match each route's evidence to one owner-started attempt, on a fake GitHub (#239)."""

import io
import json
import time
import unittest
from contextlib import redirect_stderr
from datetime import UTC, datetime, timedelta
from unittest import mock

from attempts import record_of
from publisher import Refused, collect, release, seal, start
from receipts import SUBMISSION
from review_attempts import read_jsonl, write_jsonl
from test_publisher import (
    HEAD,
    PUSHED,
    assigned,
    check,
    comment,
    keep,
    posted,
    request,
    result,
    submit,
)

CODEX = {"login": "chatgpt-codex-connector[bot]", "type": "Bot"}
# GitHub's performed_via_github_app on PR #308, issue_comment/8110322782.
ANTIGRAVITY = {"id": 5080568, "slug": "antigravity-for-github"}
AFTER = "2030-01-01T12:05:00Z"  # requests are made at 12:00:00
MARKER = "<!-- codex-review-receipt:v1 -->\n\n"


def clean_receipt(number=71, sha=HEAD, at=AFTER, **changes):
    """What Codex posts when it finds nothing, as on PR 303."""
    return {
        "id": number,
        "html_url": f"https://example.invalid/c{number}",
        "body": f"{MARKER}Codex Review: Didn't find any major issues. :rocket:\n\n"
        f"**Reviewed commit:** `{sha[:10]}`\n",
        "user": CODEX,
        "author_association": "NONE",
        "created_at": at,
        "updated_at": at,
        **changes,
    }


def finding_receipt(*priorities, number=81, sha=HEAD, at=AFTER, **changes):
    """A Codex review with inline comments, as on PR 178."""
    comments = [
        {
            "path": "analytics/gate.py",
            "line": 7,
            "original_line": 7,
            "body": f"**<sub><sub>![{p} Badge](https://img.shields.io/badge/{p}-yellow?style=flat)"
            f"</sub></sub>  Close the file**\n\nIt stays open.",
        }
        for p in priorities
    ]
    return {
        "id": number,
        "html_url": f"https://example.invalid/r{number}",
        "body": f"{MARKER}### Codex Review\n\n**Reviewed commit:** `{sha[:10]}`\n",
        "user": CODEX,
        "commit_id": sha,
        "submitted_at": at,
        "comments": comments,
        **changes,
    }


def session_result(attempt, *priorities, sha=HEAD, **extra):
    given = {"head_sha": sha, **json.loads(result(*priorities)), **extra}
    return f"/submit-review {attempt['attempt']}\n```json\n{json.dumps(given)}\n```"


def finish(hub, reviewer, attempt):
    """What the workflow does once collect() has an answer."""
    text = collect(hub, 300, reviewer, attempt)
    sealed = seal(hub, 300, reviewer, attempt, text)
    if sealed:
        keep(hub, reviewer, attempt, sealed)
        release(hub, 300, attempt["head_sha"])
    return record_of(check(hub, reviewer.capitalize()))


class Codex(unittest.TestCase):
    def ask(self, hub=None):
        """Claude's review is in, and the owner has asked Codex."""
        hub = hub or assigned()
        submit(hub, "claude", result())
        return hub, start(hub, request(body="@codex review this PR"))

    def test_unreadable_comments_do_not_mask_a_receipt_or_interrupt_release(self):
        hub, attempt = self.ask()
        hub.comments[:0] = [
            {},
            clean_receipt(number=True),
            clean_receipt(author_association="bogus"),
            clean_receipt(html_url=None),
            clean_receipt(html_url="https://?/x"),
            clean_receipt(html_url="https://[invalid/x"),
            clean_receipt(at="2030-02-30T12:05:00Z"),
            clean_receipt(user=dict(CODEX, type="User")),
            clean_receipt(updated_at="2029-01-01T00:00:00Z"),
            clean_receipt(html_url="https://example.invalid/c71\nextra text"),
        ]
        with redirect_stderr(io.StringIO()) as warnings:
            self.assertIsNone(collect(hub, 300, "codex", attempt))
            self.assertIn(
                "unreadable issue comments at positions 1, 2, 3, 4, 5, 6, 7, 8, 9, 10", warnings.getvalue()
            )
            hub.comments.extend([clean_receipt(72, sha=PUSHED), clean_receipt(73)])
            record = finish(hub, "codex", attempt)
        self.assertEqual(record["execution_ref"], "issue_comment/73")
        self.assertEqual(record["status"], "completed")
        self.assertEqual(len(posted(hub)), 1)

    def test_noncanonical_github_times_cannot_shift_a_receipt_over_the_deadline(self):
        hub, attempt = self.ask()
        hub.comments[:0] = [
            clean_receipt(71, at="2030-01-01T12:00:00.100Z"),
            clean_receipt(72, at="2030-01-01T12:15:00.100Z"),
        ]
        with redirect_stderr(io.StringIO()) as warnings:
            self.assertIsNone(collect(hub, 300, "codex", attempt))
            self.assertIn("unreadable issue comments at positions 1, 2", warnings.getvalue())
            hub.comments.append(clean_receipt(73, at="2030-01-01T12:15:00Z"))
            self.assertEqual(finish(hub, "codex", attempt)["execution_ref"], "issue_comment/73")

    def test_a_clean_receipt_completes_the_attempt(self):
        hub, attempt = self.ask()
        self.assertIsNone(collect(hub, 300, "codex", attempt))
        hub.comments.append(clean_receipt())
        record = finish(hub, "codex", attempt)
        self.assertEqual(check(hub, "Codex")["conclusion"], "success")
        self.assertEqual(record["attempt_id"], attempt["attempt"])
        # Its receipt says "no major issues", and it never reported a P3 here (#344).
        counts = [record[f"{level}_findings"] for level in ("major", "minor", "trivial")]
        self.assertEqual((record["status"], counts), ("completed", [0, 0, None]))
        self.assertEqual(record["execution_ref"], "issue_comment/71")
        self.assertEqual(record["provenance"]["status"]["method"], "provider_receipt")

    def test_a_review_with_findings_is_counted_by_priority(self):
        hub, attempt = self.ask()
        hub.reviews.append(finding_receipt("P1", "P2", "P3", "P3"))
        record = finish(hub, "codex", attempt)
        counts = [record[f"{level}_findings"] for level in ("major", "minor", "trivial")]
        self.assertEqual(counts, [1, 1, 2])
        self.assertEqual(record["execution_ref"], "pull_request_review/81")
        self.assertEqual(check(hub, "Codex")["conclusion"], "failure")
        # Codex already posted it, so only Claude's review becomes a comment.
        self.assertEqual(len(posted(hub)), 1)
        self.assertIn("https://example.invalid/r81", check(hub, "Codex")["output"]["summary"])

    def test_what_is_not_this_attempts_receipt_is_left_out_with_a_reason(self):
        working = {**clean_receipt(), "body": "Codex is working on it."}
        for name, receipt, reason in (
            ("another revision", clean_receipt(sha=PUSHED), "another revision"),
            ("an old receipt", clean_receipt(at="2030-01-01T11:59:59Z"), "before this attempt"),
            ("a forged author", clean_receipt(user={"login": "x", "type": "User"}), None),
            ("no revision", {**clean_receipt(), "body": MARKER + "All good"}, "no revision"),
            ("a working comment", working, None),
        ):
            with self.subTest(name):
                hub, attempt = self.ask()
                hub.comments.append(receipt)
                self.assertIsNone(collect(hub, 300, "codex", attempt))
                hub.comments.append(clean_receipt(72))
                self.assertEqual(finish(hub, "codex", attempt)["status"], "completed")
                summary = check(hub, "Codex")["output"]["summary"]
                self.assertEqual("- Left out: `issue_comment/71`" in summary, bool(reason))
                self.assertIn(reason or "", summary)

    def test_only_a_review_whose_own_commit_is_the_head_completes_the_attempt(self):
        """Its body names the head every time, which proves nothing by itself (#499)."""
        link = "https://example.invalid/r81"
        for name, commit, reason in (
            ("null", {"commit_id": None}, "GitHub gives no usable commit ID for it"),
            ("missing", {}, "GitHub gives no usable commit ID for it"),
            ("malformed", {"commit_id": HEAD[:10]}, "GitHub gives no usable commit ID for it"),
            ("not text", {"commit_id": [HEAD]}, "GitHub gives no usable commit ID for it"),
            ("different", {"commit_id": PUSHED}, "GitHub's commit ID for it is another revision"),
            ("matching", {"commit_id": HEAD}, None),
        ):
            with self.subTest(name):
                hub, attempt = self.ask()
                receipt = finding_receipt("P1")
                del receipt["commit_id"]
                hub.reviews.append({**receipt, **commit})
                if reason:
                    self.assertIsNone(collect(hub, 300, "codex", attempt))
                    hub.clock += timedelta(minutes=15)
                record = finish(hub, "codex", attempt)
                summary = check(hub, "Codex")["output"]["summary"]
                if reason:
                    self.assertEqual((record["status"], record["major_findings"]), ("timed_out", None))
                    self.assertIn(
                        f"- Left out: `pull_request_review/81`: {reason}. See {link}", summary
                    )
                else:
                    self.assertEqual((record["status"], record["major_findings"]), ("completed", 1))
                    self.assertNotIn("Left out", summary)

    def test_an_unreadable_review_does_not_hide_the_receipts_around_it(self):
        bad = finding_receipt("P1", number=82)
        for name, item, warned in (
            ("deleted account", {**bad, "user": None}, False),
            ("another account", {**bad, "user": {"login": "x"}, "body": None}, False),
            ("no body", {**bad, "body": None}, True),
            ("missing field", {k: v for k, v in bad.items() if k != "submitted_at"}, True),
            ("missing user", {k: v for k, v in bad.items() if k != "user"}, True),
            ("no ID", {**bad, "id": None}, True),
            ("NaN ID", {**bad, "id": float("nan")}, True),
            ("huge ID", {**bad, "id": 2**63}, True),
            ("no link", {**bad, "html_url": None}, True),
            ("odd time", {**bad, "submitted_at": "2030-01-01T12:05:00.100Z"}, True),
            ("not an object", "review", True),
            ("nothing", None, True),
        ):
            with self.subTest(name):
                hub, attempt = self.ask()
                first = finding_receipt("P2")
                hub.reviews += [first, item, {**first, "id": 83}]
                with redirect_stderr(io.StringIO()) as warnings:
                    record = finish(hub, "codex", attempt)
                self.assertEqual(record["status"], "completed")
                self.assertEqual(record["execution_ref"], "pull_request_review/81")
                # The other valid one was read too.
                summary = check(hub, "Codex")["output"]["summary"]
                self.assertIn("`pull_request_review/83`: a repeat", summary)
                told = "unreadable reviews at positions 2\n" in warnings.getvalue()
                self.assertEqual(told, warned)
                # The check says so as well, when it is known to be Codex's.
                by_codex = isinstance(item, dict) and item.get("user") == first["user"]
                self.assertEqual("position 2 on the PR can't be read" in summary, by_codex)

    def test_a_clean_receipt_is_held_beside_a_review_without_a_usable_commit(self):
        for name, review, status in (
            ("none", {"commit_id": None}, "ambiguous"),
            ("malformed", {"commit_id": HEAD[:10]}, "ambiguous"),
            ("another revision", {"commit_id": PUSHED}, "completed"),
            ("before the request", {"commit_id": None, "at": "2030-01-01T11:59:00Z"}, "completed"),
        ):
            with self.subTest(name):
                hub, attempt = self.ask()
                hub.reviews.append(finding_receipt("P1", **review))
                hub.comments.append(clean_receipt())
                self.assertEqual(finish(hub, "codex", attempt)["status"], status)
                if status == "ambiguous":
                    summary = check(hub, "Codex")["output"]["summary"]
                    self.assertIn("`pull_request_review/81`: GitHub gives no usable", summary)
                    self.assertIn("`issue_comment/71`: held for the owner", summary)
                    attempt = start(hub, request(body="/accept-review codex issue_comment/71"))
                    self.assertEqual(finish(hub, "codex", attempt)["status"], "completed")

    def test_a_clean_receipt_is_held_beside_a_review_that_cannot_be_read(self):
        other = {"sha": PUSHED}
        for name, changes, status in (
            ("no link", {"html_url": None}, "ambiguous"),
            ("no body", {"body": None}, "ambiguous"),
            ("no time", {"submitted_at": None}, "ambiguous"),
            ("another revision", {**other, "html_url": None}, "completed"),
            ("another commit", {**other, "body": None}, "completed"),
            ("not a receipt", {"body": "Hello", "html_url": None}, "completed"),
            ("before the request", {"at": "2030-01-01T11:59:00Z", "body": None}, "completed"),
        ):
            with self.subTest(name), redirect_stderr(io.StringIO()):
                hub, attempt = self.ask()
                hub.reviews.append(finding_receipt("P1", **changes))
                hub.comments.append(clean_receipt())
                self.assertEqual(finish(hub, "codex", attempt)["status"], status)
                told = "position 1 on the PR can't be read" in check(hub, "Codex")["output"]["summary"]
                self.assertEqual(told, status == "ambiguous")

    def test_the_owner_sees_why_an_accepted_review_gave_nothing(self):
        for name, number, changes in (
            ("no body", 81, {"body": None}),
            ("no link", 81, {"html_url": None}),
            ("not on the PR", 82, {}),
        ):
            with self.subTest(name), redirect_stderr(io.StringIO()):
                hub = assigned()
                hub.reviews.append(finding_receipt("P1", at="2030-01-01T11:59:00Z", **changes))
                chosen = f"pull_request_review/{number}"
                attempt = start(hub, request(body=f"/accept-review codex {chosen}"))
                self.assertEqual(finish(hub, "codex", attempt)["status"], "failed")
                self.assertIn(
                    f"`{chosen}`: it can't be read or isn't on the PR",
                    check(hub, "Codex")["output"]["summary"],
                )

    def test_the_owner_cannot_accept_a_review_without_its_commit_but_sees_why(self):
        hub = assigned()
        hub.reviews.append(finding_receipt("P1", at="2030-01-01T11:59:00Z", commit_id=None))
        attempt = start(hub, request(body="/accept-review codex pull_request_review/81"))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "failed")
        self.assertIn(
            "`pull_request_review/81`: GitHub gives no usable commit ID",
            check(hub, "Codex")["output"]["summary"],
        )

    def test_a_review_whose_findings_cannot_be_read_is_never_clean(self):
        for name, receipt in {
            "no inline comments": finding_receipt(),
            "no priority": finding_receipt("P1"),
        }.items():
            with self.subTest(name):
                for each in receipt["comments"]:
                    each["body"] = "Something is off."
                hub, attempt = self.ask()
                hub.reviews.append(receipt)
                record = finish(hub, "codex", attempt)
                self.assertEqual(record["status"], "ambiguous")
                self.assertIsNone(record["major_findings"])
                self.assertEqual(check(hub, "Codex")["conclusion"], "failure")

    def test_an_exact_repeat_counts_once(self):
        hub, attempt = self.ask()
        hub.comments += [clean_receipt(71), clean_receipt(72)]
        self.assertEqual(finish(hub, "codex", attempt)["execution_ref"], "issue_comment/71")
        self.assertIn("`issue_comment/72`: a repeat", check(hub, "Codex")["output"]["summary"])
        hub.writes.clear()
        with self.assertRaises(Refused):
            finish(hub, "codex", attempt)
        release(hub, 300, HEAD)
        self.assertEqual(hub.writes, [])

    def test_conflicting_receipts_are_held_for_the_owner(self):
        hub, attempt = self.ask()
        hub.comments.append(clean_receipt())
        hub.reviews.append(finding_receipt("P1"))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "ambiguous")
        run = check(hub, "Codex")
        self.assertEqual(run["conclusion"], "failure")
        for part in ("issue_comment/71", "pull_request_review/81", "/accept-review codex"):
            self.assertIn(part, run["output"]["summary"])

    def unanswered_then_retried(self):
        hub, first = self.ask()
        hub.clock += timedelta(minutes=16)
        self.assertEqual(finish(hub, "codex", first)["status"], "timed_out")
        later = "2030-01-01T12:20:00Z"
        again = request(body="@codex review", created_at=later, updated_at=later)
        return hub, start(hub, again)

    def test_a_receipt_that_could_answer_either_request_is_held(self):
        hub, attempt = self.unanswered_then_retried()
        hub.comments.append(clean_receipt(at="2030-01-01T12:21:00Z"))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "ambiguous")

    def test_a_late_answer_to_the_first_request_frees_the_retry(self):
        hub, attempt = self.unanswered_then_retried()
        hub.comments.append(clean_receipt(71, at="2030-01-01T12:17:00Z"))
        hub.comments.append(clean_receipt(72, at="2030-01-01T12:21:00Z"))
        self.assertEqual(finish(hub, "codex", attempt)["execution_ref"], "issue_comment/72")

    def test_the_owner_can_settle_a_held_receipt(self):
        hub, held = self.ask()
        hub.comments.append(clean_receipt())
        hub.reviews.append(finding_receipt("P2"))
        finish(hub, "codex", held)
        ruling = request(body="/accept-review codex pull_request_review/81")
        attempt = start(hub, ruling)
        record = finish(hub, "codex", attempt)
        self.assertEqual(record["execution_ref"], "pull_request_review/81")
        self.assertEqual((record["minor_findings"], record["attempt_number"]), (1, 2))
        self.assertEqual(record["retry_of"], held["attempt"])
        self.assertEqual(record["provenance"]["status"]["method"], "owner_attestation")

    def test_a_repeated_answer_does_not_cover_a_second_request(self):
        hub = assigned()
        for minute in (0, 20, 40):
            hub.clock = datetime(2030, 1, 1, 12, minute, 5, tzinfo=UTC)
            ask = request(body="@codex review", created_at=f"2030-01-01T12:{minute:02}:00Z")
            attempt = start(hub, ask)
            if minute == 0:
                hub.comments += [clean_receipt(n, at=f"2030-01-01T12:16:0{n}Z") for n in (1, 2)]
            if minute < 40:
                hub.clock += timedelta(minutes=16)
                finish(hub, "codex", attempt)
        hub.comments.append(clean_receipt(73, at="2030-01-01T12:41:00Z"))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "ambiguous")

    def test_accepting_a_review_that_cannot_be_read_ends_the_attempt(self):
        hub, attempt = self.ask()
        receipt = finding_receipt("P1")
        receipt["comments"][0]["body"] = "no badge"
        hub.reviews.append(receipt)
        self.assertEqual(finish(hub, "codex", attempt)["status"], "ambiguous")
        accept = start(hub, request(body="/accept-review codex pull_request_review/81"))
        self.assertEqual(finish(hub, "codex", accept)["status"], "failed")
        self.assertIn("can't be read", check(hub, "Codex")["output"]["summary"])

    def test_the_owner_cannot_accept_a_receipt_of_another_revision(self):
        hub = assigned()
        hub.comments.append(clean_receipt(sha=PUSHED))
        attempt = start(hub, request(body="/accept-review codex issue_comment/71"))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "failed")


class Session(unittest.TestCase):
    def ask(self, *named, author="claude", reviewer="antigravity"):
        hub = assigned(*named, author=author)
        return hub, start(hub, request(body=f"/start-review {reviewer}"))

    def test_invalid_rows_cannot_supply_a_session_result_or_hide_the_owner(self):
        hub, attempt = self.ask()
        body = session_result(attempt, "P1")
        hub.comments = [
            comment(session_result(attempt, sha=PUSHED), id=61),
            {},
            comment(body, id=63, user={}),
            comment(body, id=64, performed_via_github_app={"id": float(ANTIGRAVITY["id"])}),
            comment(body, id=65, created_at=[], updated_at=[]),
        ]
        expected = "::warning::unreadable issue comments at positions 2, 3, 4, 5"
        with redirect_stderr(io.StringIO()) as warnings:
            self.assertIsNone(collect(hub, 300, "antigravity", attempt))
        self.assertEqual(warnings.getvalue().splitlines(), [expected])

        hub.comments.append(comment(session_result(attempt, "P2"), id=66))
        with redirect_stderr(io.StringIO()) as warnings:
            record = finish(hub, "antigravity", attempt)
        # Collection and release can each read the same comments.
        self.assertEqual(set(warnings.getvalue().splitlines()), {expected})
        self.assertEqual((record["execution_ref"], record["minor_findings"]), ("issue_comment/66", 1))
        summary = check(hub, "Antigravity")["output"]["summary"]
        self.assertIn("`issue_comment/61`: it is for another revision", summary)

    def test_antigravity_can_submit_once_through_its_app(self):
        hub, attempt = self.ask("codex")
        codex = start(hub, request(body="@codex review"))
        hub.comments.append(clean_receipt())
        finish(hub, "codex", codex)
        url = "https://example.invalid/c61"
        hub.comments.append(
            comment(
                session_result(attempt, "P2"),
                id=61,
                html_url=url,
                performed_via_github_app=ANTIGRAVITY,
            )
        )
        self.assertIsNotNone(collect(hub, 300, "antigravity", attempt))
        record = finish(hub, "antigravity", attempt)
        self.assertEqual(check(hub, "Antigravity")["conclusion"], "neutral")
        self.assertIn(url, check(hub, "Antigravity")["output"]["summary"])
        self.assertEqual(check(hub, "Codex")["conclusion"], "success")
        self.assertEqual(record["minor_findings"], 1)
        self.assertEqual(record["execution_ref"], "issue_comment/61")
        for claim in ("status", "reviewer", "head_sha"):
            self.assertEqual(record["provenance"][claim]["method"], "provider_receipt")
        self.assertEqual(posted(hub), [])

    def test_an_owner_submission_cannot_hide_an_app_conflict_before_sealing(self):
        hub, attempt = self.ask()
        hub.comments.append(comment(session_result(attempt)))
        text = collect(hub, 300, "antigravity", attempt)
        hub.comments.append(
            comment(session_result(attempt, "P1"), id=61, performed_via_github_app=ANTIGRAVITY)
        )
        self.assertIsNone(seal(hub, 300, "antigravity", attempt, text))
        self.assertEqual(record_of(check(hub, "Antigravity"))["status"], "ambiguous")

    def test_the_app_receipt_must_still_match_when_sealed(self):
        for change in ("edited", "deleted", "conflict", "repeat"):
            with self.subTest(change):
                hub, attempt = self.ask()
                receipt = comment(session_result(attempt), performed_via_github_app=ANTIGRAVITY)
                hub.comments.append(receipt)
                text = collect(hub, 300, "antigravity", attempt)
                if change == "edited":
                    receipt.update(body=session_result(attempt, "P1"), updated_at=AFTER)
                elif change == "deleted":
                    hub.comments.clear()
                elif change == "conflict":
                    hub.comments.append(comment(session_result(attempt, "P1"), id=62))
                else:
                    hub.comments.append({**receipt, "id": 62})
                sealed = seal(hub, 300, "antigravity", attempt, text)
                if change == "repeat":
                    self.assertIsNotNone(sealed)
                else:
                    self.assertIsNone(sealed)
                    expected = "ambiguous" if change == "conflict" else "failed"
                    self.assertEqual(record_of(check(hub, "Antigravity"))["status"], expected)

    def test_the_owner_attests_a_session_result(self):
        hub, attempt = self.ask("codex")
        self.assertIsNone(collect(hub, 300, "antigravity", attempt))
        extra = {"model": "gemini-3-pro", "environment": "local"}
        hub.comments.append(comment(session_result(attempt, "P2", **extra), id=61))
        finish(hub, "antigravity", attempt)
        codex = start(hub, request(body="@codex review"))
        hub.comments.append(clean_receipt())
        finish(hub, "codex", codex)
        record = record_of(check(hub, "Antigravity"))
        self.assertEqual((record["status"], record["minor_findings"]), ("completed", 1))
        self.assertEqual((record["model"], record["environment"]), ("gemini-3-pro", "local"))
        self.assertEqual(record["execution_ref"], "issue_comment/61")
        self.assertEqual(record["provenance"]["status"]["method"], "owner_attestation")
        self.assertEqual(record["provenance"]["model"]["assurance"], "declared")

    def test_only_an_eligible_antigravity_comment_can_answer_this_attempt(self):
        hub, attempt = self.ask()
        text = session_result(attempt)
        receipt = comment(text, performed_via_github_app=ANTIGRAVITY)
        earlier = "2030-01-01T11:59:59Z"
        late = "2030-01-01T12:15:01Z"
        for name, changes in {
            "before the start": {"created_at": earlier, "updated_at": earlier},
            "late": {"created_at": late, "updated_at": late},
            "edited": {"updated_at": AFTER},
            "different app": {"performed_via_github_app": {**ANTIGRAVITY, "id": 1}},
            "missing app identity": {"performed_via_github_app": "antigravity-for-github"},
            "empty app": {"performed_via_github_app": {}},
            "different user": {"author_association": "NONE"},
            "bot": {"user": {"login": "other[bot]", "type": "Bot"}},
            "other attempt": {"body": text.replace(attempt["attempt"], "0" * 36)},
            "other head": {"body": session_result(attempt, sha=PUSHED)},
            "prose only": {"body": f"## Antigravity — Advisory Review\n{HEAD}\nNo P0–P2 findings"},
            "bad finding": {"body": session_result(attempt, "P4")},
            "forged provenance": {"body": session_result(attempt, via_antigravity=True)},
        }.items():
            with self.subTest(name):
                hub.comments = [{**receipt, **changes}]
                self.assertIsNone(collect(hub, 300, "antigravity", attempt))

    def test_the_app_cannot_start_or_answer_another_reviewers_session(self):
        hub, attempt = self.ask(author="codex", reviewer="claude")
        with self.assertRaises(Refused):
            start(
                hub, request(body="/start-review antigravity", performed_via_github_app=ANTIGRAVITY)
            )
        hub.comments.append(comment(session_result(attempt), performed_via_github_app=ANTIGRAVITY))
        self.assertIsNone(collect(hub, 300, "claude", attempt))

    def test_a_session_needs_the_owners_start(self):
        hub = assigned(author="claude")
        with self.assertRaises(Refused):
            start(hub, request(body="/submit-review " + "0" * 36))

    def test_a_manual_copy_does_not_duplicate_or_replace_the_app_receipt(self):
        for priorities, expected in [((), "completed"), (("P1",), "ambiguous")]:
            with self.subTest(priorities):
                hub, attempt = self.ask("antigravity", author="codex")
                submit(hub, "claude", result())
                hub.comments += [
                    comment(session_result(attempt), id=61, performed_via_github_app=ANTIGRAVITY),
                    comment(session_result(attempt, *priorities), id=62),
                ]
                record = finish(hub, "antigravity", attempt)
                self.assertEqual(record["status"], expected)
                if expected == "completed":
                    self.assertEqual(record["execution_ref"], "issue_comment/61")
                    self.assertEqual(check(hub, "Antigravity")["conclusion"], "success")

    def test_what_does_not_match_the_attempt_is_left_out_with_a_reason(self):
        for name, change, reason in (
            ("an agent as the owner", {"performed_via_github_app": {"id": 1}}, "not typed by"),
            ("someone else", {"author_association": "NONE"}, "not typed by"),
            ("edited", {"updated_at": "2030-01-01T12:01:00Z"}, "edited"),
            ("another revision", {"sha": PUSHED}, "another revision"),
            ("missing fields", {"findings": None}, "agreed form"),
            ("an extra field", {"approved": True}, "agreed form"),
            ("its own end", {"ended_at": AFTER}, "agreed form"),
            ("a bad model", {"model": "My Secret Model"}, "agreed form"),
        ):
            with self.subTest(name):
                hub, attempt = self.ask()
                mine = {k: v for k, v in change.items() if k in comment()}
                rest = {k: v for k, v in change.items() if k not in comment()}
                if name in ("an agent as the owner", "someone else", "edited"):
                    mine, rest = change, {}
                hub.comments.append(comment(session_result(attempt, **rest), id=61, **mine))
                self.assertIsNone(collect(hub, 300, "antigravity", attempt))
                hub.comments.append(comment(session_result(attempt), id=62))
                self.assertIsNotNone(collect(hub, 300, "antigravity", attempt))
                finish(hub, "antigravity", attempt)
                summary = check(hub, "Antigravity")["output"]["summary"]
                self.assertRegex(summary, f"`issue_comment/61`: .*{reason}")

    def test_the_order_of_the_levels_makes_no_other_result(self):
        hub, attempt = self.ask()
        for number, levels in ((61, ["P0", "P1", "P2"]), (62, ["P2", "P1", "P0", "P0"])):
            hub.comments.append(comment(session_result(attempt, assessed=levels), id=number))
        self.assertEqual(finish(hub, "antigravity", attempt)["status"], "completed")
        self.assertIn("a repeat", check(hub, "Antigravity")["output"]["summary"])

    def test_two_different_results_are_held(self):
        hub, attempt = self.ask()
        hub.comments += [
            comment(session_result(attempt), id=61),
            comment(session_result(attempt, "P1"), id=62),
        ]
        self.assertEqual(finish(hub, "antigravity", attempt)["status"], "ambiguous")

    def test_paid_use_never_counts(self):
        hub, attempt = self.ask()
        text = session_result(attempt, subscription_basis="not_included")
        hub.comments.append(comment(text, id=61))
        record = finish(hub, "antigravity", attempt)
        self.assertEqual((record["status"], record["major_findings"]), ("failed", None))
        self.assertEqual(record["subscription_basis"], "not_included")
        self.assertEqual(check(hub, "Antigravity")["conclusion"], "failure")


class OneComment(unittest.TestCase):
    """The owner hands in an Antigravity review without starting it first (#346)."""

    def hand_in(self, hub, *priorities, body=None, **changes):
        text = body or session_result({"attempt": "antigravity"}, *priorities)
        given = comment(text, **{"id": 70 + len(hub.comments), **changes})
        hub.comments.append(given)
        return start(hub, {**request(), "comment": given})

    def test_only_the_original_integer_submission_id_can_answer(self):
        hub = assigned(author="claude")
        attempt = self.hand_in(hub, "P2", id=71)
        original = hub.comments.pop()
        hub.comments = [dict(original, id="71"), dict(original, id=72)]
        with redirect_stderr(io.StringIO()) as warnings:
            self.assertIsNone(collect(hub, 300, "antigravity", attempt))
            self.assertIn("unreadable issue comments at positions 1", warnings.getvalue())
            hub.comments.append(original)
            record = finish(hub, "antigravity", attempt)
        self.assertEqual(record["execution_ref"], "issue_comment/71")

    def test_it_opens_and_completes_the_review(self):
        hub = assigned(author="claude")
        record = finish(hub, "antigravity", self.hand_in(hub, "P2"))
        self.assertEqual(check(hub, "Antigravity")["conclusion"], "neutral")
        self.assertEqual((record["status"], record["minor_findings"]), ("completed", 1))
        self.assertEqual(record["execution_ref"], "issue_comment/70")
        self.assertEqual(record["provenance"]["status"]["method"], "owner_attestation")
        # Nobody saw the review begin, so its record doesn't claim a time.
        self.assertIsNone(record["started_at"])
        self.assertEqual(read_jsonl(write_jsonl([record])), [record])

    def test_a_level_the_review_skipped_is_unknown_and_not_zero(self):
        """PR 328's review skipped P3, and its record said 0 trivial findings (#344)."""
        hub = assigned(author="claude")
        body = session_result({"attempt": "antigravity"}, assessed=["P0", "P1", "P2"])
        record = finish(hub, "antigravity", self.hand_in(hub, body=body))
        counts = [record[f"{level}_findings"] for level in ("major", "minor", "trivial")]
        self.assertEqual(counts, [0, 0, None])
        shown = check(hub, "Antigravity")
        self.assertEqual(shown["conclusion"], "success")
        self.assertEqual(shown["output"]["title"], "No findings, P3 not assessed")

    def test_a_review_that_does_not_name_its_levels_is_refused_with_the_reason(self):
        for name, assessed, reason in (
            ("not named", None, "it doesn't say which levels it assessed"),
            ("no Majors", ["P2", "P3"], "it has to assess at least P0 and P1"),
            ("unlisted finding", ["P0", "P1"], "it has a finding at a level it didn't assess"),
            ("not a level", ["P0", "P1", "all"], "it is not in the agreed form"),
            ("not a list", "P0 P1", "it is not in the agreed form"),
        ):
            with self.subTest(name):
                hub = assigned(author="claude")
                given = {"head_sha": HEAD, **json.loads(result("P2")), "assessed": assessed}
                if assessed is None:
                    del given["assessed"]
                body = f"/submit-review antigravity\n```json\n{json.dumps(given)}\n```"
                record = finish(hub, "antigravity", self.hand_in(hub, body=body))
                self.assertEqual((record["status"], record["major_findings"]), ("failed", None))
                self.assertIn(reason, check(hub, "Antigravity")["output"]["summary"])
                corrected = finish(hub, "antigravity", self.hand_in(hub, "P2"))
                self.assertEqual(corrected["status"], "completed")

    def test_one_invalid_finding_invalidates_the_entire_submission(self):
        # Counting the readable subset would understate what the reviewer reported.
        hub = assigned(author="claude")
        attempt = self.hand_in(hub, "P1", "P9", "P2")
        record = finish(hub, "antigravity", attempt)

        self.assertEqual(record["status"], "failed")
        self.assertIsNone(record["major_findings"])
        self.assertIsNone(record["minor_findings"])
        self.assertIn("agreed form", check(hub, "Antigravity")["output"]["summary"])

    def test_a_result_that_cannot_count_ends_at_once_and_can_be_corrected(self):
        attempt = {"attempt": "antigravity"}
        for name, body, reason in (
            ("another revision", session_result(attempt, sha=PUSHED), "another revision"),
            ("a bad finding", session_result(attempt, "P9"), "agreed form"),
            # Only the Claude workflow's own step gives an end time (#422).
            ("its own end", session_result(attempt, ended_at="2030-01-01T12:00:00Z"), "agreed form"),
        ):
            with self.subTest(name):
                hub = assigned(author="claude")
                record = finish(hub, "antigravity", self.hand_in(hub, body=body))
                self.assertEqual(record["status"], "failed")
                self.assertRegex(check(hub, "Antigravity")["output"]["summary"], reason)
                record = finish(hub, "antigravity", self.hand_in(hub))
                self.assertEqual((record["status"], record["attempt_number"]), ("completed", 2))

    def test_a_comment_that_is_not_in_the_form_is_named(self):
        hub = assigned(author="claude")
        body = session_result({"attempt": "antigravity"}) + "\nDone!"
        record = finish(hub, "antigravity", self.hand_in(hub, body=body))
        self.assertEqual(record["status"], "failed")
        self.assertRegex(
            check(hub, "Antigravity")["output"]["summary"], "`issue_comment/70`: .*agreed form"
        )

    def test_a_wall_clock_jump_does_not_expire_a_submission_github_lists_late(self):
        hub = assigned(author="claude")
        attempt = self.hand_in(hub)
        late = hub.comments.pop()
        self.assertIsNone(collect(hub, 300, "antigravity", attempt))
        hub.clock += timedelta(minutes=16)
        self.assertIsNone(collect(hub, 300, "antigravity", attempt))
        hub.comments.append(late)
        record = finish(hub, "antigravity", attempt)
        self.assertEqual(record["status"], "completed")
        self.assertIsNone(record["started_at"])
        self.assertEqual(record["ended_at"], "2030-01-01T12:16:05Z")
        self.assertEqual(record["execution_ref"], "issue_comment/70")

    def test_a_separately_started_review_still_times_out_after_15_minutes(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        hub.clock += timedelta(minutes=15)
        self.assertEqual(finish(hub, "antigravity", attempt)["status"], "timed_out")

    def test_a_quick_correction_replaces_the_result_that_is_not_sealed_yet(self):
        hub = assigned(author="claude")
        first = self.hand_in(hub, "P1")
        second = self.hand_in(hub, "P3")
        with self.assertRaises(Refused):
            seal(hub, 300, "antigravity", first, result("P1"))
        record = finish(hub, "antigravity", second)
        self.assertEqual((record["status"], record["trivial_findings"]), ("completed", 1))
        self.assertEqual(
            [record_of(run)["status"] for run in hub.runs], ["superseded", "completed"]
        )

    def test_an_older_comment_never_replaces_a_newer_one(self):
        hub = assigned(author="claude")
        self.hand_in(hub, id=71)
        with self.assertRaisesRegex(Refused, "newer"):
            self.hand_in(hub, "P1", id=70)

    def test_a_correction_that_github_refuses_leaves_a_review_that_can_be_tried_again(self):
        hub = assigned(author="claude")
        self.hand_in(hub, "P1")
        with mock.patch.object(hub, "create_check_run", side_effect=OSError("502")):
            with self.assertRaises(OSError):
                self.hand_in(hub, "P3")
        record = finish(hub, "antigravity", self.hand_in(hub, "P3"))
        self.assertEqual((record["status"], record["trivial_findings"]), ("completed", 1))

    def test_a_replaced_result_is_not_sealed_when_its_check_could_not_be_closed(self):
        hub = assigned(author="claude")
        first = self.hand_in(hub, "P1")
        text = collect(hub, 300, "antigravity", first)
        with mock.patch("publisher.supersede", side_effect=OSError("502")):
            with self.assertRaises(OSError):
                self.hand_in(hub, "P3")
        self.assertIsNone(seal(hub, 300, "antigravity", first, text))
        self.assertEqual(
            [(run["status"], run["conclusion"]) for run in hub.runs],
            [("completed", "cancelled"), ("in_progress", None)],
        )

    def test_a_comment_edited_to_name_another_attempt_fails_at_once(self):
        hub = assigned(author="claude")
        attempt = self.hand_in(hub)
        hub.comments[-1].update(body=session_result({"attempt": "0" * 36}), updated_at=AFTER)
        self.assertIn("failed", collect(hub, 300, "antigravity", attempt) or "still waiting")

    def test_only_the_owner_can_hand_one_in(self):
        for changes in (
            {"author_association": "CONTRIBUTOR"},
            {"performed_via_github_app": ANTIGRAVITY},  # the app can't start a review
        ):
            with self.subTest(changes):
                hub = assigned(author="claude")
                with self.assertRaises(Refused):
                    self.hand_in(hub, **changes)
                self.assertEqual(hub.writes, [])

    def test_a_comment_changed_before_sealing_does_not_count(self):
        hub = assigned(author="claude")
        attempt = self.hand_in(hub)
        text = collect(hub, 300, "antigravity", attempt)
        hub.comments[-1].update(updated_at=AFTER)
        self.assertIsNone(seal(hub, 300, "antigravity", attempt, text))
        self.assertEqual(record_of(check(hub, "Antigravity"))["status"], "failed")

    def test_it_answers_a_review_the_owner_already_started(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        self.assertEqual(self.hand_in(hub, "P2"), {})
        record = finish(hub, "antigravity", attempt)
        self.assertEqual((record["status"], record["attempt_number"]), ("completed", 1))

    def test_it_answers_a_started_review_when_only_the_runner_was_late(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        hub.clock += timedelta(minutes=16)
        on_time = "2030-01-01T12:14:00Z"
        self.assertEqual(self.hand_in(hub, created_at=on_time, updated_at=on_time), {})
        self.assertEqual(finish(hub, "antigravity", attempt)["status"], "completed")

    def test_a_completed_review_is_not_replaced(self):
        hub = assigned(author="claude")
        finish(hub, "antigravity", self.hand_in(hub))
        with self.assertRaises(Refused):
            self.hand_in(hub, "P1")

    def test_a_publish_job_that_died_can_be_replaced_after_25_minutes(self):
        hub = assigned(author="claude")
        self.hand_in(hub)
        hub.clock += timedelta(minutes=26)
        record = finish(hub, "antigravity", self.hand_in(hub, "P3"))
        self.assertEqual((record["status"], record["attempt_number"]), ("completed", 2))


class ClaudeWorkflow(unittest.TestCase):
    def finished(self, **extra):
        hub = assigned()
        submit(hub, "claude", json.dumps({**json.loads(result("P3")), **extra}))
        submit(hub, "codex", result())
        return hub, record_of(check(hub, "Claude"))

    def test_its_record_has_the_run_and_the_usage(self):
        hub, record = self.finished(
            model="claude-opus-5-6", input_tokens=10, cached_tokens=0, output_tokens=5
        )
        self.assertEqual((record["status"], record["trivial_findings"]), ("completed", 1))
        self.assertEqual(record["execution_ref"], f"workflow_run/{hub.run_id}")
        self.assertEqual(record["provenance"]["status"]["method"], "github_api")
        self.assertEqual(record["environment"], "github_actions")
        self.assertEqual(record["subscription_basis"], "included")
        self.assertEqual((record["input_tokens"], record["cached_tokens"]), (10, 0))
        self.assertIsNone(record["requests"])

    def test_its_result_cannot_claim_what_only_the_publisher_knows(self):
        for claim in ({"reference": "issue_comment/1"}, {"left_out": []}, {"status": "completed"}):
            with self.subTest(claim):
                _, record = self.finished(**claim)
                self.assertEqual(record["status"], "failed")


class SubscriptionCover(unittest.TestCase):
    """The owner confirms the cover before each start, so the start declares it (#344)."""

    DECLARED = {
        "assurance": "declared",
        "declared": "included",
        "method": None,
        "reference": None,
        "verified_at": None,
    }

    def cover(self, record):
        return record["subscription_basis"], record["provenance"]["subscription_basis"]

    def test_every_review_the_owner_starts_is_declared_included(self):
        for body in ("@codex review", "@claude review", "/start-review codex"):
            with self.subTest(body):
                hub = assigned("codex", "claude")
                start(hub, request(body=body))
                record = record_of(check(hub, "Claude" if "claude" in body else "Codex"))
                self.assertEqual(self.cover(record), ("included", self.DECLARED))

    def test_a_review_handed_in_without_a_start_is_declared_included(self):
        hub = assigned(author="claude")
        given = comment(session_result({"attempt": "antigravity"}), id=70)
        hub.comments.append(given)
        record = finish(hub, "antigravity", start(hub, {**request(), "comment": given}))
        self.assertEqual(record["status"], "completed")
        self.assertEqual(self.cover(record), ("included", self.DECLARED))

    def test_a_result_that_does_not_count_can_still_report_paid_use(self):
        paid = {"subscription_basis": "not_included"}
        for name, change in (
            ("no levels", {"assessed": []}),
            ("no findings", {"findings": None}),
            ("another revision", {"sha": PUSHED}),
        ):
            with self.subTest(name):
                hub = assigned(author="claude")
                body = session_result({"attempt": "antigravity"}, **paid, **change)
                given = comment(body, id=70)
                hub.comments.append(given)
                record = finish(hub, "antigravity", start(hub, {**request(), "comment": given}))
                self.assertEqual(
                    (record["status"], self.cover(record)[0]), ("failed", "not_included")
                )
                title = check(hub, "Antigravity")["output"]["title"]
                self.assertEqual(title, "Paid use is not allowed")

    def test_a_missing_link_cannot_hide_paid_use_or_supply_a_result(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        given = comment(session_result(attempt), id=61, html_url=None)
        hub.comments.append(given)
        self.assertIsNone(collect(hub, 300, "antigravity", attempt))
        given["body"] = session_result(attempt, subscription_basis="not_included")
        hub.comments.append(comment(session_result(attempt), id=62))
        record = finish(hub, "antigravity", attempt)
        self.assertEqual((record["status"], record["subscription_basis"]), ("failed", "not_included"))

    def test_a_later_result_cannot_hide_paid_use(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        paid = session_result(attempt, assessed=["P0"], subscription_basis="not_included")
        hub.comments += [comment(paid, id=61), comment(session_result(attempt), id=62)]
        record = finish(hub, "antigravity", attempt)
        self.assertEqual((record["status"], self.cover(record)[0]), ("failed", "not_included"))

    def test_paid_use_reported_just_before_sealing_is_kept(self):
        paid = {"subscription_basis": "not_included"}
        for name in ("a second comment reports it", "the report is deleted"):
            with self.subTest(name):
                hub = assigned(author="claude")
                attempt = start(hub, request(body="/start-review antigravity"))
                deleted = name == "the report is deleted"
                first = session_result(attempt, **(paid if deleted else {}))
                hub.comments.append(comment(first, id=61))
                text = collect(hub, 300, "antigravity", attempt)
                if deleted:
                    hub.comments.pop()
                else:
                    unusable = session_result(attempt, assessed=[], **paid)
                    hub.comments.append(comment(unusable, id=62))
                self.assertIsNone(seal(hub, 300, "antigravity", attempt, text))
                shown = check(hub, "Antigravity")
                self.assertEqual(self.cover(record_of(shown))[0], "not_included")
                self.assertEqual(shown["output"]["title"], "Paid use is not allowed")

    def test_an_unusable_report_of_paid_use_ends_a_started_attempt_at_once(self):
        hub = assigned(author="claude")
        attempt = start(hub, request(body="/start-review antigravity"))
        text = session_result(attempt, assessed=[], subscription_basis="not_included")
        hub.comments.append(comment(text, id=61))
        self.assertIsNotNone(collect(hub, 300, "antigravity", attempt))
        self.assertEqual(self.cover(finish(hub, "antigravity", attempt))[0], "not_included")

    def test_a_result_that_leaves_the_cover_open_does_not_withdraw_it(self):
        hub = assigned(author="codex")
        submit(hub, "claude", json.dumps({**json.loads(result()), "subscription_basis": None}))
        record = record_of(check(hub, "Claude"))
        self.assertEqual(record["status"], "completed")
        self.assertEqual(self.cover(record), ("included", self.DECLARED))

    def test_a_stop_for_unclear_cover_withdraws_it(self):
        for started in (True, False):
            with self.subTest(started=started):
                hub = assigned()
                if started:
                    start(hub, request(body="/start-review codex"))
                start(hub, request(body="/stop-review codex unclear"))
                basis, claim = self.cover(record_of(check(hub, "Codex")))
                self.assertEqual((basis, claim["assurance"]), (None, "unknown"))


class OneCompletionPerAssignment(unittest.TestCase):
    def test_a_completed_review_is_not_started_again_on_the_same_commit(self):
        hub = assigned()
        submit(hub, "claude", result())
        codex = start(hub, request(body="@codex review"))
        hub.comments.append(clean_receipt())
        finish(hub, "codex", codex)
        hub.writes.clear()
        for body in ("@claude review", "/accept-review codex issue_comment/71"):
            with self.subTest(body), self.assertRaises(Refused):
                start(hub, request(body=body))
        self.assertEqual(hub.writes, [])


class LongComment(unittest.TestCase):
    def test_a_strangers_crafted_comment_cannot_stall_the_search(self):
        """The pattern once took minutes on this, and anyone can comment."""
        words = f"/submit-review {'0' * 36} ```json" + "\n" * 60_000 + "x"
        started = time.monotonic()
        self.assertIsNone(SUBMISSION.fullmatch(words))
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
