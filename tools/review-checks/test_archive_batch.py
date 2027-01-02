"""Run the batch against the same offline publisher as the single-PR archive."""

import io
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import archive_batch as batch
from archive import archive
from audit import audit
from publisher import collect, release, seal
from test_archive import begin
from test_audit import review
from test_publisher import HEAD, PUSHED, assigned, comment, keep, keep_start, request, result
from test_push import push
from test_receipts import clean_receipt, finding_receipt, finish, session_result

MERGE = "2030-01-01T14:00:00Z"


def finding(number=300, seq=1, **changes):
    return dict(
        {
            "id": f"pr{number}-{seq}",
            "stage": "self-review",
            "reviewer": "ponytail-review",
            "base_sha": "b" * 7,
            "reviewed_sha": HEAD[:7],
            "round": 1,
            "link": None,
            "summary": f"Problem {seq}",
            "location": "docs/change.md:12",
            "verdict": "real doc error",
            "verdict_by": "agent",
            "resolution": "answered",
            "severity": "minor",
            "severity_raw": "Should fix",
            "introduced": "this-pr",
            "same_as": None,
            "fixed_in": None,
        },
        **changes,
    )


def record(title, *rows, **changes):
    if title == "## Owner Decision":
        changes.setdefault("created_at", "2030-01-01T13:00:00Z")
        changes.setdefault("updated_at", changes["created_at"])
    lines = "\n".join(map(json.dumps, rows))
    return comment(f"{title}\n\n```jsonl\n{lines}\n```", **changes)


def disposition(key, verdict="nit"):
    return record(
        "## Review dispositions",
        {
            "id": key,
            "verdict": verdict,
            "resolution": "answered",
            "fixed_in": None,
            "same_as": None,
            "introduced": "this-pr",
        },
    )


def development(number, *rows, path="docs/change.md", **changes):
    h = assigned(author="codex")
    h.runs.clear()
    h.pull.update(
        number=number,
        merged=True,
        merged_at=MERGE,
        state="closed",
        milestone={"number": 6},
        user={"login": "dev"},
        title="Update",
    )
    h.pull.update(changes)
    h.files = [{"filename": path}]
    h.comments.append(record("Self-review findings", *rows))
    return h


def push_commit(h, sha=PUSHED):
    push(h, sha)
    h.commits.append(dict(h.commits[0], sha=sha))
    h.pull["commits"] = len(h.commits)


def merge_clean_revision(h):
    push_commit(h)
    review(h, "claude")
    review(h, "codex")
    mark_merged(h)


def fail_before_release(h, *priorities):
    """The artifact is unavailable when the second reviewer finishes."""
    attempt = begin(h, "@claude review")
    sealed = seal(h, 300, "claude", attempt, result(*priorities))
    keep(h, "claude", attempt, sealed)
    unavailable = h.artifacts.pop()
    review(h, "codex")
    return unavailable


def mark_merged(h):
    h.pull.update(
        merged=True,
        state="closed",
        merged_at=MERGE,
        milestone={"number": 6},
        user={"login": "dev"},
    )
    h.comments.append(record("Self-review findings"))


class Repository:
    """Route PR reads to separate fake histories. No network or write methods."""

    def __init__(self, *hubs):
        self.hubs = {h.pull["number"]: h for h in hubs}

    def pull_request(self, n):
        if n == 350:
            return {"merged_at": "2029-12-31T12:00:00Z"}
        if n == 436 and n not in self.hubs:
            return {"merged_at": "2030-01-01T13:59:59Z"}
        return self.hubs[n].pull_request(n)

    def pulls(self):
        return [h.pull for h in self.hubs.values()]

    def pull_request_files(self, n):
        return self.hubs[n].files

    def issue_comments(self, n):
        return self.hubs[n].comments

    def pull_request_reviews(self, n):
        return self.hubs[n].pull_request_reviews(n)

    def inline_comments(self, n):
        return self.hubs[n].inline_comments(n)

    def pull_request_commits(self, n):
        return self.hubs[n].commits

    def check_runs(self, sha):
        return [run for h in self.hubs.values() for run in h.check_runs(sha)]

    def artifact_names(self, prefix):
        return [name for h in self.hubs.values() for name in h.artifact_names(prefix)]

    def artifact_texts(self, name):
        return [t for h in self.hubs.values() for t in h.artifact_texts(name)]

    def artifacts(self):
        return [a for h in self.hubs.values() for a in h.artifacts]

    def now(self):
        return batch.instant(MERGE) + timedelta(days=1)

    def end(self, milestone):
        return None


class Batch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.one = development(300, finding())
        self.two = development(301)

    def collect(self, *hubs, **options):
        return batch.collect(Repository(*hubs), self.folder, **options)

    def run_cli(self, repo, *args):
        with (
            patch.dict(os.environ, GITHUB_REPOSITORY=batch.REPOSITORY),
            patch.object(batch, "REVIEWS", self.folder),
            patch.object(batch.BatchGitHub, "from_env", return_value=repo),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            code = batch.main(list(args))
        return code, output.getvalue()

    def assert_archivable(self, hub):
        preview = self.collect(hub)["results"][0]
        self.assertEqual(preview["state"], "ready", preview)
        written = self.collect(hub, write=True)["results"][0]
        self.assertEqual(written["state"], "archived", written)
        audit = self.collect(hub, auditing=True)
        self.assertEqual(audit["audit"], "PASS", audit)
        return written

    def test_dispositions_allow_only_the_known_footer(self):
        entry = record(
            "## Review dispositions",
            {
                "id": "pr300-1",
                "verdict": "real doc error",
                "resolution": "answered",
                "fixed_in": None,
                "same_as": None,
                "introduced": "this-pr",
            },
            id=66,
        )
        self.one.comments.append(entry)
        original = entry["body"]
        footer = "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
        for suffix in ("\n---", footer + " extra", "\nother" + footer):
            entry["body"] = original + suffix
            self.assertEqual(
                self.collect(self.one, write=True)["results"][0]["state"],
                "pending reconciliation",
            )
        entry["body"] = original + footer
        decision = record("## Owner Decision", {"ids": ["pr300-1"], "verdict": "nit"}, id=67)
        self.one.comments.append(decision)
        decision["body"] += footer
        self.assertIn("ambiguous ## Owner Decision", str(self.collect(self.one, write=True)))
        self.one.comments.pop()
        self.assert_archivable(self.one)

    def test_m7_uses_merge_time_after_436_through_the_cutoff(self):
        boundary = development(436, merged_at="2030-01-01T13:59:59Z")
        at_start = development(450, merged_at=boundary.pull["merged_at"])
        first = development(414, milestone={"number": 7})
        at_close = development(441, milestone=None, merged_at="2030-01-02T14:00:00Z")
        later = development(442, merged_at="2030-01-02T14:00:01Z")
        repo = Repository(later, first, boundary, at_close, at_start)
        preview = batch.collect(repo, self.folder, milestone=7)
        self.assertEqual([r["pr"] for r in preview["results"]], [414, 441])
        self.assertIn("no milestone", preview["results"][1]["warnings"][0])
        self.assertIn("Review Archive — M7", batch.markdown(preview))
        self.assertIn("2030-01-02T14:00:00+00:00", batch.markdown(preview))
        with patch.object(repo, "end", return_value=MERGE) as end:
            closed = batch.collect(repo, self.folder, milestone=7, prs=[414, 441])
        self.assertEqual(closed["triggers"], ["close"])
        self.assertEqual(closed["earliest_trigger"], {
            "reason": "close", "at": "2030-01-01T14:00:00+00:00",
        })
        end.assert_called_once_with(7)
        self.assertEqual([r["pr"] for r in closed["results"]], [414])
        self.assertIn("#441 outside the merged M7 window", str(closed["errors"]))

    def test_m7_discovery_tracks_only_its_own_open_work_and_batches(self):
        boundary = development(436, merged_at="2029-12-31T13:00:00Z")
        first = development(414, milestone=None, merged_at="2029-12-31T14:00:00Z")
        conflict = development(439)
        bot = development(440, user={"login": "dependabot[bot]"})
        previous = development(441, path="docs/reviews/m6/pr-414.jsonl", title="batch")
        opened = development(
            442, path="docs/reviews/m7/pr-414.attempts.jsonl", state="open", merged_at=None,
            merged=False,
        )
        repo = Repository(boundary, first, conflict, bot, previous, opened)
        with patch.object(repo, "now", return_value=batch.instant("2030-01-07T14:00:00Z")):
            report = batch.collect(repo, self.folder, milestone=7, write=True)
        self.assertEqual(set(report["excluded"]), {440, 441})
        self.assertEqual(report["triggers"], ["7 days"])
        pending, mismatch = report["results"]
        self.assertEqual(pending["state"], "in progress")
        self.assertIn("open archive PR #442", pending["problems"])
        self.assertIn("conflicts with M7", str(mismatch["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def test_dry_run_and_empty_batch(self):
        self.assertEqual(self.collect()["results"], [])
        report = self.collect(self.two, self.one)
        self.assertEqual([r["state"] for r in report["results"]], ["ready", "ready"])
        self.assertFalse(list(self.folder.iterdir()))

    def test_write_two_then_repeat(self):
        first = self.collect(self.one, self.two, write=True)
        self.assertEqual([r["state"] for r in first["results"]], ["archived"] * 2)
        self.assertEqual((self.folder / "pr-301.jsonl").read_bytes(), b"")
        saved = {p: p.stat().st_ino for p in self.folder.iterdir()}
        second = self.collect(self.one, self.two, write=True)
        self.assertEqual([r["state"] for r in second["results"]], ["existing"] * 2)
        self.assertEqual({p: p.stat().st_ino for p in self.folder.iterdir()}, saved)
        self.assertEqual(len(saved), 4)

    def test_discovery_uses_paths_and_dates(self):
        hubs = [
            development(302, milestone=None),
            development(303, user={"login": "dependabot[bot]"}),
            development(304, path="docs/reviews/m6/pr-300.jsonl"),
            development(308, path="docs/reviews/m6/diff-cover-trial/cohort.json"),
            development(305, merged_at="2029-12-31T12:00:00Z"),
            development(306, milestone={"number": 5}),
            development(
                307, path="docs/reviews/m6/pr-302.jsonl", state="open", merged_at=None, merged=False
            ),
        ]
        report = self.collect(*hubs, self.one)
        self.assertEqual(set(report["excluded"]), {303, 304, 308})
        self.assertEqual(
            [r["state"] for r in report["results"]],
            ["ready", "in progress", "pending reconciliation"],
        )
        self.assertIn("no milestone", report["results"][1]["warnings"][0])
        self.assertEqual(self.collect(*hubs, self.one, prs=[300])["results"][0]["pr"], 300)
        self.assertTrue(self.collect(*hubs, prs=[305])["errors"])

    def test_first_batch_thresholds(self):
        many = [development(n) for n in range(310, 320)]
        self.assertEqual(self.collect(*many)["triggers"], ["10 pending"])
        self.assertEqual(self.collect(*many[1:])["triggers"], [])
        self.one.pull["merged_at"] = "2029-12-31T14:00:00Z"
        with patch.object(Repository, "now", return_value=batch.instant("2030-01-07T14:00:00Z")):
            self.assertEqual(self.collect(self.one)["triggers"], ["7 days"])
            recent = development(310, path="docs/reviews/m6/pr-305.jsonl", title="M6 batch 2")
            self.assertEqual(
                self.collect(self.one, recent, trigger="halfway")["triggers"], ["halfway"]
            )
            self.assertFalse(self.collect(recent, trigger="close")["triggers"])

    def test_earliest_trigger_is_window_wide_even_with_explicit_selection(self):
        boundary = development(436, merged_at="2029-12-31T12:00:00Z")
        pending = [development(n, milestone={"number": 7}) for n in range(310, 320)]
        pending[-1].pull["merged_at"] = "2030-01-09T14:00:00Z"
        repo = Repository(boundary, *pending)
        week = "2030-01-08T14:00:00+00:00"
        first = batch.collect(repo, self.folder, milestone=7, prs=[310])
        self.assertEqual(first["triggers"], [])
        self.assertEqual(first["earliest_trigger"], {"reason": "7 days", "at": week})
        self.assertIn(week, batch.markdown(first))
        for reason in ("owner", "halfway", "close"):
            manual = batch.collect(repo, self.folder, milestone=7, trigger=reason)
            self.assertEqual(manual["earliest_trigger"]["reason"], reason)
        with patch.object(repo, "now", return_value=batch.instant("2030-01-10T14:00:00Z")):
            due = batch.collect(repo, self.folder, milestone=7, prs=[310], trigger="close")
            self.assertEqual(due["earliest_trigger"], {"reason": "7 days", "at": week})
            self.assertEqual(due["pending_before"], 10)
            pending[-1].pull["merged_at"] = "2030-01-03T14:00:00Z"
            earlier = batch.collect(repo, self.folder, milestone=7)
            self.assertEqual(earlier["earliest_trigger"], {
                "reason": "10 pending", "at": "2030-01-03T14:00:00+00:00",
            })
        empty = batch.collect(Repository(boundary), self.folder, milestone=7, trigger="owner")
        self.assertIsNone(empty["earliest_trigger"])

    def test_already_partial_or_invalid(self):
        target = self.folder / "pr-300.jsonl"
        target.write_text("old")
        self.assertIn("incomplete", str(self.collect(self.one, write=True)))
        self.assertEqual(list(self.folder.iterdir()), [target])
        (self.folder / "pr-300.attempts.jsonl").touch()
        self.assertIn("truncated", str(self.collect(self.one, write=True)))
        self.assertEqual(target.read_text(), "old")

    def test_failed_second_link_rolls_back_just_this_pair(self):
        real = batch.os.link

        def fail(src, dst, **options):
            if Path(dst).name == "pr-300.jsonl":
                raise OSError()
            real(src, dst, **options)

        with patch.object(batch.os, "link", fail):
            report = self.collect(self.one, self.two, write=True)
        self.assertEqual([r["state"] for r in report["results"]], ["failed collection", "archived"])
        self.assertEqual(
            sorted(p.name for p in self.folder.iterdir()), ["pr-301.attempts.jsonl", "pr-301.jsonl"]
        )

    def test_frozen_folders_are_not_cli_choices(self):
        for milestone in ("4", "5"):
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                batch.main(["--milestone", milestone, "--missing-only"])

    def test_duplicate_finding_ids_and_payloads(self):
        for second in (finding(), finding(seq=2, summary="Problem 1")):
            h = development(300, finding(), second)
            self.assertIn("duplicate", str(self.collect(h, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    def test_self_review_is_required_even_for_docs(self):
        self.one.comments.clear()
        self.assertIn("missing evidence", str(self.collect(self.one)))
        self.one.pull["body"] += "\nAll self-reviews found nothing."
        self.assertEqual(self.collect(self.one)["results"][0]["state"], "ready")

    def test_malformed_finding_does_not_hide_good_pr(self):
        for bad in (
            None,
            {},
            finding(round=[]),
            finding(round=float("nan")),
            finding(round=10**100),
            finding(verdict=None),
            finding(resolution="filed"),
        ):
            report = self.collect(development(300, bad), self.two)
            self.assertTrue(report["results"][0]["problems"])
            self.assertEqual(report["results"][1]["state"], "ready")
            self.assertEqual(report["audit"], "INCOMPLETE")

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_owner_decision_matches_same_major_but_leaves_unanswered_agent(self):
        h = development(
            300,
            finding(severity_raw="Must fix", severity="major"),
            finding(seq=2, severity_raw="Must fix", severity="major", same_as="pr300-1"),
            finding(seq=3),
        )
        h.comments.append(
            record("## Owner Decision", {"ids": ["pr300-2"], "verdict": "speculative"})
        )
        self.collect(h, write=True)
        rows = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual([r["verdict_by"] for r in rows], ["owner", "owner", "agent"])
        self.assertEqual(rows[0]["resolution"], "answered")
        self.assertEqual(rows[1]["verdict"], "speculative")
        self.assertEqual(self.collect(h, auditing=True)["audit"], "PASS")
        h.comments.pop()
        self.assertEqual(self.collect(h, auditing=True)["audit"], "INCOMPLETE")

    def test_unrelated_submissions_and_record_headings_only_warn(self):
        decision = {"ids": ["pr300-1"], "verdict": "nit"}
        unrelated = [
            record("## Owner Decision", decision),
            record("Self-review findings"),
            record("## Review dispositions"),
            comment("/submit-review antigravity\n```json\n{}\n```"),
        ]
        for number, item in enumerate(unrelated, 70):
            item.update(
                id=number,
                author_association="NONE",
                user={"login": "other", "type": "User"},
            )
        self.one.comments.extend(unrelated)
        result = self.assert_archivable(self.one)
        self.assertEqual(len(result["warnings"]), 4)
        for item in unrelated:
            self.assertIn(f"comment {item['id']}", str(result["warnings"]))
        [saved] = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual(saved["verdict_by"], "agent")
        self.one.comments.pop(0)
        self.assertIn("missing Self-review", str(self.collect(self.one, auditing=True)))

    def test_unknown_authorship_requires_reconciliation(self):
        decision = {"ids": ["pr300-1"], "verdict": "nit"}
        for changes in (
            {"author_association": None},
            {"author_association": []},
            {"user": {"type": None, "login": "kuangche-james"}},
        ):
            self.one.comments[1:] = [record("## Owner Decision", decision, id=74, **changes)]
            bad, good = self.collect(self.one, self.two)["results"]
            self.assertEqual(good["state"], "ready")
            self.assertIn("comment 74", str(bad["problems"]))

    def test_authorized_app_submission_on_started_session_counts(self):
        from test_receipts import ANTIGRAVITY, finish, session_result

        h = assigned(author="claude")
        attempt = begin(h, "/start-review antigravity")
        h.comments.append(
            comment(session_result(attempt), id=73, performed_via_github_app=ANTIGRAVITY)
        )
        finish(h, "antigravity", attempt)
        mark_merged(h)
        self.assertEqual(self.assert_archivable(h)["warnings"], [])

    def test_ambiguous_unauthorized_edited_late_or_unmatched(self):
        decision = {"ids": ["pr300-1"], "verdict": "nit"}
        for evidence in (
            comment("## Owner Decision\nI agree"),
            record("## Owner Decision", decision, performed_via_github_app={}),
            record("## Owner Decision", decision, performed_via_github_app={"id": 3}),
            record("## Owner Decision", decision, updated_at=MERGE),
            record("## Owner Decision", decision, created_at="2031", updated_at="2031"),
            record("## Owner Decision", dict(decision, ids=["pr300-99"])),
        ):
            self.one.comments[1:] = [evidence]
            r = self.collect(self.one, write=True)["results"][0]
            self.assertEqual(r["state"], "pending reconciliation")
            self.assertIn("comment 60", str(r))
        self.assertFalse(list(self.folder.iterdir()))

    def test_push_before_release_keeps_the_attempt_without_a_disposition(self):
        h = assigned()
        review(h, "claude", "P1")
        push_commit(h)
        review(h, "claude")
        review(h, "codex")
        mark_merged(h)

        self.assert_archivable(h)
        events = batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [e["status"] for e in events if e["head_sha"] == HEAD],
            ["pending", "superseded"],
        )
        self.assertEqual((self.folder / "pr-300.jsonl").read_text(), "")

    def interrupt_after_comment(self, *priorities):
        h = assigned(author="codex")
        attempt = begin(h, "@claude review")
        keep(h, "claude", attempt, seal(h, 300, "claude", attempt, result(*priorities)))
        with patch.object(h, "update_check_run", side_effect=ConnectionError):
            with self.assertRaises(ConnectionError):
                release(h, 300, HEAD)
        push_commit(h)
        review(h, "claude", "P3")
        return h

    def test_interrupted_bot_publication_identifies_the_public_finding(self):
        h = self.interrupt_after_comment("P1")
        mark_merged(h)
        for lost in (False, True):
            if lost:
                h.artifacts.pop(1)
            report = self.collect(h, write=True)["results"][0]
            self.assertIn(h.comments[0]["html_url"], str(report["problems"]))
            self.assertFalse(list(self.folder.iterdir()))

    def test_interrupted_clean_bot_comment_does_not_consume_a_round(self):
        self.check_published_round(self.interrupt_after_comment(), PUSHED, 1)

    def test_push_before_sealing_cannot_hide_a_public_codex_finding(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        receipt = json.loads(collect(h, 300, "codex", attempt))
        self.assertEqual(receipt["reference"], "pull_request_review/81")
        merge_clean_revision(h)

        # The version 1 format permits an end partway through the receipt's second.
        run = h.runs[0]
        ended = dict(batch.record_of(run), ended_at="2030-01-01T12:05:00.250Z")
        run["output"]["text"] = json.dumps(ended) + "\n"
        result = self.collect(h, write=True)["results"][0]
        self.assertIn("pull_request_review/81", str(result["problems"]))
        self.assertIn(attempt["attempt"], str(result["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def stopped_before_the_seal(self, *priorities, **receipt):
        """The artifact was uploaded, the seal never written, and the PR merged as it was (#478)."""
        h = assigned("codex", author="antigravity")
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt(*priorities))
        sealed = seal(h, 300, "codex", attempt, collect(h, 300, "codex", attempt))
        h.artifacts.append({"name": sealed.artifact, "text": sealed.text})
        h.reviews[0].update(receipt)
        return h, attempt["attempt"]

    def test_a_pending_attempt_points_to_its_public_review(self):
        h, attempt = self.stopped_before_the_seal("P1")
        mark_merged(h)
        told = f"Reconcile findings at pull_request_review/81 for attempt {attempt}, which has no outcome."

        files = archive(h, 300)
        self.assertEqual(files.problems, [told])
        # Nothing is made up: the attempt stays pending, without an end or a round.
        [event] = batch.rows(files.attempts)
        self.assertEqual((event["status"], event["ended_at"]), ("pending", None))
        self.assertEqual(files.findings, "")

        result = self.collect(h, write=True)["results"][0]
        self.assertEqual(result["state"], "missing evidence")
        self.assertIn(told, str(result["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

        _, problems = audit(h, self.folder, 300)
        self.assertIn(f"PR 300: {told}", problems)
        # Also when the pair was written before anyone saw the review.
        (self.folder / "pr-300.attempts.jsonl").write_text(files.attempts)
        (self.folder / "pr-300.jsonl").write_text("")
        problems = str(self.collect(h, auditing=True)["results"][0]["problems"])
        self.assertIn(told, problems)
        self.assertIn(f"no outcome for attempt {attempt}", problems)

    def test_a_pending_attempt_claims_no_review_of_another_request_or_revision(self):
        for name, change in {
            "before the request": {"submitted_at": "2030-01-01T11:59:59Z"},
            "after the deadline": {"submitted_at": "2030-01-01T12:15:01Z"},
            "another revision": {"commit_id": PUSHED},
            "another account": {"user": {"login": "other"}},
        }.items():
            with self.subTest(name):
                h, attempt = self.stopped_before_the_seal("P1", **change)
                mark_merged(h)
                self.assertEqual(archive(h, 300).problems, [])
                # It is still not archivable, because the attempt never ended.
                result = self.collect(h, write=True)["results"][0]
                self.assertEqual(result["state"], "pending reconciliation")
                self.assertEqual(result["problems"], [f"no outcome for attempt {attempt}"])

    def test_a_pending_acceptance_points_only_to_the_review_the_owner_chose(self):
        h = assigned("codex", author="antigravity")
        h.reviews += [finding_receipt("P1", number=n, at="2030-01-01T11:00:00Z") for n in (81, 82)]
        attempt = begin(h, "/accept-review codex pull_request_review/82")["attempt"]
        mark_merged(h)
        [problem] = archive(h, 300).problems
        self.assertIn("pull_request_review/82", problem)
        self.assertIn(attempt, problem)

    def test_a_retry_that_released_the_receipt_of_a_pending_attempt_reports_it_once(self):
        h, attempt = self.stopped_before_the_seal("P3")
        first = next(run for run in h.runs if run["name"] == "Review: Codex")
        stuck = {**first, "output": dict(first["output"])}
        h.clock += timedelta(minutes=25)
        finish(h, "codex", begin(h, "/accept-review codex pull_request_review/81"))
        # The old check could not be closed, so GitHub still shows it as it was.
        first.update(stuck)
        mark_merged(h)
        files = archive(h, 300)
        self.assertEqual(files.problems, [])
        [row] = batch.rows(files.findings)
        self.assertEqual((row["severity_raw"], row["round"]), ("P3", 1))
        h.comments.append(disposition(f"codex:{HEAD[:7]}:1:1"))
        result = self.collect(h, write=True)["results"][0]
        self.assertEqual(result["problems"], [f"no outcome for attempt {attempt}"])

    def test_cli_reconciles_unsealed_receipt_even_with_an_existing_archive(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        self.assertIsNotNone(collect(h, 300, "codex", attempt))
        push_commit(h)
        review(h, "claude")
        review(h, "codex", "P3")
        mark_merged(h)
        h.comments.append(disposition("codex:ccccccc:1:1"))
        folder = self.folder / "m6"
        folder.mkdir()
        h.reviews.append(finding_receipt("P1", number=82, user={"login": "other"}))

        repo = Repository(h)

        def assert_reconciliation(mode):
            code, output = self.run_cli(repo, "--milestone", "6", mode)
            self.assertEqual(code, 1, output)
            self.assertIn("| Audit | INCOMPLETE |", output)
            self.assertIn("pull_request_review/81", output)
            self.assertIn(attempt["attempt"], output)
            self.assertNotIn("pull_request_review/82", output)

        assert_reconciliation("--missing-only")
        receipt = h.reviews.pop(0)
        # Recreate an archive collected before the public finding was visible.
        code, output = self.run_cli(repo, "--milestone", "6", "--missing-only")
        self.assertEqual(code, 0, output)
        self.assertIn("| Archived | 1 |", output)
        [finding] = batch.rows((folder / "pr-300.jsonl").read_text())
        self.assertEqual((finding["reviewed_sha"], finding["round"]), (PUSHED[:7], 1))
        events = batch.rows((folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [e["status"] for e in events if e["attempt_id"] == attempt["attempt"]],
            ["pending", "superseded"],
        )
        h.reviews.append(receipt)
        assert_reconciliation("--audit")

    def test_audit_detects_a_public_finding_after_upload_before_check_update(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        sealed = seal(h, 300, "codex", attempt, collect(h, 300, "codex", attempt))
        h.artifacts.append({"name": sealed.artifact, "text": sealed.text})
        merge_clean_revision(h)

        # Recreate the old archive, which saw the checks but missed the public review.
        receipt = h.reviews.pop()
        self.assertEqual(self.collect(h, write=True)["results"][0]["state"], "archived")
        saved = {p: p.read_bytes() for p in self.folder.iterdir()}
        h.reviews.append(receipt)
        report = self.collect(h, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertIn("pull_request_review/81", str(report["results"][0]["problems"]))
        self.assertEqual({p: p.read_bytes() for p in self.folder.iterdir()}, saved)

    def accepted_retry(self, line=7):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        h.reviews[0]["comments"][0].update(line=line, original_line=line)
        self.assertIsNotNone(collect(h, 300, "codex", attempt))
        # A dead run times out when the owner explicitly accepts its receipt.
        h.clock += timedelta(minutes=25)
        retry = begin(h, "/accept-review codex pull_request_review/81")
        finish(h, "codex", retry)
        review(h, "claude")
        return h

    def test_retry_can_release_the_public_receipt_of_an_unsealed_attempt_once(self):
        h = self.accepted_retry()
        # GitHub moves the current line after a push. The reviewed line stays at 7.
        push_commit(h)
        h.reviews[0]["comments"][0]["line"] = 8
        review(h, "claude")
        review(h, "codex")
        self.check_published_round(h, HEAD, 1, reviewer="codex")

    def test_invalid_line_cannot_match_a_released_retry(self):
        h = self.accepted_retry(line=1)
        mark_merged(h)
        for field in ("line", "original_line"):
            with self.subTest(field=field):
                with patch.dict(h.reviews[0]["comments"][0], {field: True}):
                    problems = str(self.collect(h)["results"][0]["problems"])
                    self.assertIn("pull_request_review/81", problems)

    def test_unreadable_inline_comment_cannot_turn_a_native_finding_into_a_pass(self):
        h = assigned()
        begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        receipt = finding_receipt("P3")
        receipt["comments"].append({"body": "no badge"})
        h.reviews.append(receipt)
        merge_clean_revision(h)
        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("pull_request_review/81", problems)

    def test_different_receipt_on_retry_does_not_clear_unsealed_finding(self):
        h = assigned()
        begin(h, "@codex review")
        h.reviews.append(finding_receipt("P3"))
        h.clock += timedelta(minutes=26)
        h.reviews.append(finding_receipt("P3", number=82, at="2030-01-01T12:20:00Z"))
        retry = begin(h, "/accept-review codex pull_request_review/82")
        finish(h, "codex", retry)
        review(h, "claude")
        mark_merged(h)

        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("pull_request_review/81", problems)
        self.assertNotIn("pull_request_review/82", problems)

    def test_unanswered_request_leaves_retry_receipt_unattributed(self):
        h = assigned()
        first = begin(h, "@codex review")
        h.clock += timedelta(minutes=16)
        finish(h, "codex", first)
        later = "2030-01-01T12:20:00Z"
        retry = keep_start(h, request(body="@codex review", created_at=later, updated_at=later))
        h.clock += timedelta(minutes=6)
        h.reviews.append(finding_receipt("P3", at="2030-01-01T12:21:00Z"))
        self.assertEqual(json.loads(collect(h, 300, "codex", retry))["error"], "ambiguous")
        merge_clean_revision(h)
        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("pull_request_review/81", problems)
        self.assertIn(HEAD, problems)
        self.assertNotIn(retry["attempt"], problems)
        self.assertNotIn(first["attempt"], problems)

    def test_missing_start_does_not_hide_an_unsealed_review(self):
        h = assigned()
        begin(h, "@codex review")
        h.artifacts.clear()
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        merge_clean_revision(h)
        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("missing start artifact", problems)
        self.assertIn("pull_request_review/81", problems)

    def test_interrupted_acceptance_of_issue_comment_needs_no_native_reviews(self):
        h = assigned()
        begin(h, "/accept-review codex issue_comment/88")
        merge_clean_revision(h)
        with patch.object(h, "pull_request_reviews", side_effect=OSError):
            self.assert_archivable(h)

    def interrupted_finding(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        receipt = finding_receipt("P1")
        h.reviews.append(receipt)
        self.assertIsNotNone(collect(h, 300, "codex", attempt))
        merge_clean_revision(h)
        return h, attempt, receipt

    def test_interrupted_finding_with_unverifiable_commit_blocks_collection(self):
        h, _, receipt = self.interrupted_finding()
        for metadata in ({"commit_id": None}, {}, {"commit_id": "invalid"}, {"commit_id": []}):
            with self.subTest(metadata=metadata), tempfile.TemporaryDirectory() as folder:
                receipt.pop("commit_id", None)
                receipt.update(metadata)
                result = batch.collect(Repository(h), Path(folder), write=True)["results"][0]
                self.assertEqual(result["state"], "missing evidence", result)
                self.assertIn("unreadable reviews at positions 1", str(result["problems"]))
                self.assertFalse(list(Path(folder).iterdir()))

    def test_archive_and_audit_agree_with_the_live_result_on_every_commit_id(self):
        for commit in (None, "absent", "invalid", PUSHED, HEAD):
            with self.subTest(commit=commit), tempfile.TemporaryDirectory() as folder:
                h = assigned("codex", author="antigravity")
                attempt = begin(h, "@codex review")
                receipt = finding_receipt("P1", commit_id=commit)
                if commit == "absent":
                    del receipt["commit_id"]
                h.reviews.append(receipt)
                counts = commit == HEAD
                h.clock += timedelta(minutes=5 if counts else 15)
                live = finish(h, "codex", attempt)
                self.assertEqual(live["status"] == "completed", counts)
                mark_merged(h)

                files = archive(h, 300)
                self.assertIn(live, batch.rows(files.attempts))
                self.assertEqual(len(files.findings.splitlines()), int(counts))
                [pair], _ = audit(h, Path(folder), 300)
                self.assertEqual(pair.reviewed, counts)

    def test_audit_requires_a_verifiable_commit_for_an_interrupted_finding(self):
        h, attempt, receipt = self.interrupted_finding()

        # Recreate the empty archive from before the review was visible.
        h.reviews.remove(receipt)
        self.assert_archivable(h)
        self.assertEqual((self.folder / "pr-300.jsonl").read_text(), "")
        saved = {p: p.read_bytes() for p in self.folder.iterdir()}
        events = batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [e["status"] for e in events if e["attempt_id"] == attempt["attempt"]],
            ["pending", "superseded"],
        )

        h.reviews.append(receipt)
        for metadata in ({"commit_id": HEAD}, {"commit_id": None}, {}, {"commit_id": "invalid"}):
            with self.subTest(metadata=metadata):
                receipt.pop("commit_id", None)
                receipt.update(metadata)
                report = self.collect(h, auditing=True)
                self.assertEqual(report["audit"], "INCOMPLETE")
                problems = str(report["results"][0]["problems"])
                if metadata.get("commit_id") == HEAD:
                    self.assertIn("pull_request_review/81", problems)
                else:
                    self.assertIn("unreadable reviews at positions 1", problems)
                    self.assertNotIn("pull_request_review/81", problems)
                self.assertEqual({p: p.read_bytes() for p in self.folder.iterdir()}, saved)

    def test_unrelated_reviews_do_not_taint_an_interrupted_clean_attempt(self):
        h = assigned()
        begin(h, "@codex review")
        h.clock += timedelta(minutes=6)
        h.comments.append(clean_receipt())
        unmarked = finding_receipt("P1", number=89, commit_id=None, body="An ordinary comment")
        del unmarked["submitted_at"]
        del unmarked["id"]
        late = finding_receipt("P1", number=86, commit_id=None, at="2030-01-01T12:07:00Z")
        late.update(id=None, body=None)
        h.reviews.extend([
            finding_receipt("P1", number=81, user={"login": "other"}),
            finding_receipt("P1", number=82, commit_id=PUSHED),
            finding_receipt("P1", number=83, sha=PUSHED, commit_id=HEAD),
            finding_receipt("P1", number=84, at="2030-01-01T11:59:59Z"),
            finding_receipt("P1", number=85, at="2030-01-01T12:07:00Z"),
            late,
            finding_receipt("P1", number=87, body="An ordinary comment"),
            finding_receipt("P1", number=88, user=None),  # deleted unrelated account
            unmarked,
            finding_receipt("P1", number=90, commit_id=None, sha=PUSHED),
        ])
        merge_clean_revision(h)
        self.assert_archivable(h)
        self.assertEqual((self.folder / "pr-300.jsonl").read_text(), "")

    def test_interrupted_owner_acceptance_checks_only_the_selected_receipt(self):
        h = assigned()
        earlier = "2030-01-01T11:58:00Z"
        h.reviews.extend([finding_receipt("P1", at=earlier), finding_receipt("P2", number=82, at=earlier)])
        h.reviews.append(finding_receipt("P1", number=83, at=earlier, commit_id=None))
        del h.reviews[-1]["submitted_at"]
        attempt = begin(h, "/accept-review codex pull_request_review/82")
        merge_clean_revision(h)

        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("pull_request_review/82", problems)
        self.assertIn(attempt["attempt"], problems)
        self.assertNotIn("pull_request_review/81", problems)
        self.assertNotIn("unreadable reviews", problems)

    def test_missing_end_still_identifies_the_explicitly_selected_review(self):
        h = assigned()
        attempt = begin(h, "/accept-review codex pull_request_review/81")
        merge_clean_revision(h)
        run = h.runs[0]
        run["output"]["text"] = json.dumps(dict(batch.record_of(run), ended_at=None)) + "\n"
        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn(attempt["attempt"], problems)
        self.assertIn("pull_request_review/81", problems)
        self.assertIn("Missing Codex request times", problems)

    def test_interrupted_acceptance_cannot_claim_a_future_receipt(self):
        h = assigned()
        begin(h, "/accept-review codex pull_request_review/81")
        merge_clean_revision(h)
        h.reviews.append(finding_receipt("P3"))
        self.assert_archivable(h)

    def test_unverifiable_codex_request_needs_reconciliation(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        merge_clean_revision(h)
        output = h.runs[0]["output"]
        summary = output["summary"]
        event = batch.record_of(h.runs[0])
        for route in (
            None,
            "- Route: `session`\n" + summary,
            "- Route: `accepted pull_request_review/0`",
            "- Route: `accepted issue_comment/0`",
            summary,
        ):
            with self.subTest(route=route):
                output["summary"] = route
                if route == summary:
                    output["text"] = json.dumps(dict(event, ended_at=None)) + "\n"
                self.assertIn(attempt["attempt"], str(self.collect(h)["results"][0]["problems"]))

    def test_bad_inline_comment_does_not_hide_the_review_or_attempt(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        merge_clean_revision(h)
        client = batch.BatchGitHub("example/repo", "token")
        page = [
            {}, None, {"pull_request_review_id": []}, {"pull_request_review_id": 2**80},
            dict(h.reviews[0]["comments"][0], pull_request_review_id=81),
        ]
        with patch.object(client, "_pages", return_value=page), patch.object(
            h, "inline_comments", client.inline_comments
        ):
            problems = str(self.collect(h, write=True)["results"][0]["problems"])
        self.assertIn("pull_request_review/81", problems)
        self.assertIn(attempt["attempt"], problems)
        self.assertIn("unreadable inline comments at positions 1, 2, 3, 4", problems)
        self.assertFalse(list(self.folder.iterdir()))

    def test_bad_review_records_do_not_hide_a_public_finding(self):
        h = assigned()
        begin(h, "@codex review")
        h.clock += timedelta(minutes=5)
        h.reviews.append(finding_receipt("P3"))
        merge_clean_revision(h)
        # The inline comments endpoint remains usable despite bad review metadata.
        reviews = [
            None, {}, finding_receipt("P1", user="invalid"),
            finding_receipt("P1", body=None), finding_receipt("P1", id=2**80),
            finding_receipt("P1", id="invalid"), finding_receipt("P1", user={"login": []}),
            finding_receipt("P1", commit_id=[]), *h.reviews,
        ]
        with patch.object(h, "pull_request_reviews", return_value=reviews):
            problems = str(self.collect(h, write=True)["results"][0]["problems"])
        self.assertIn("pull_request_review/81", problems)
        self.assertIn("unreadable reviews at positions 1, 2, 3, 4, 5, 6, 7, 8", problems)
        self.assertNotIn("invalid", problems)
        self.assertFalse(list(self.folder.iterdir()))

    def test_native_finding_posted_before_supersession_needs_reconciliation(self):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.reviews.append(finding_receipt("P1"))
        finish(h, "codex", attempt)
        push_commit(h)
        review(h, "claude")
        review(h, "codex")
        mark_merged(h)

        result = self.collect(h, write=True)["results"][0]
        self.assertIn(attempt["attempt"], str(result["problems"]))
        self.assertIn("pull_request_review/81", str(result["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def retry_native_receipt(self, priority):
        h = assigned()
        attempt = begin(h, "@codex review")
        h.reviews.append(finding_receipt("P3"))
        finish(h, "codex", attempt)
        unavailable = h.artifacts.pop()
        review(h, "claude")
        h.artifacts.append(unavailable)
        h.reviews[0] = finding_receipt(priority)
        retry = begin(h, "/accept-review codex pull_request_review/81")
        finish(h, "codex", retry)
        return h

    def test_retry_releasing_the_same_native_finding_resolves_the_gap(self):
        self.check_published_round(self.retry_native_receipt("P3"), HEAD, 1, reviewer="codex")

    def test_retry_with_different_findings_still_needs_reconciliation(self):
        h = self.retry_native_receipt("P2")
        mark_merged(h)
        report = self.collect(h, write=True)["results"][0]
        self.assertIn("pull_request_review/81", str(report["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def test_failed_release_keeps_the_attempt_even_if_the_seal_reappears(self):
        h = assigned()
        unavailable = fail_before_release(h, "P1")
        h.artifacts.append(unavailable)
        review(h, "claude")
        mark_merged(h)

        self.assert_archivable(h)
        events = batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())
        [failed] = [e for e in events if e["status"] == "failed"]
        [retry] = [e for e in events if e["retry_of"] and e["status"] == "completed"]
        self.assertEqual(retry["retry_of"], failed["attempt_id"])
        self.assertEqual((self.folder / "pr-300.jsonl").read_text(), "")

    def test_failed_clean_seal_does_not_advance_the_retry_round(self):
        h = assigned()
        unavailable = fail_before_release(h)
        h.artifacts.append(unavailable)
        review(h, "claude", "P3")
        self.check_published_round(h, HEAD, 1)
        h.artifacts.remove(unavailable)
        self.assertEqual(self.collect(h, auditing=True)["audit"], "PASS")

    def check_round_after_clean_seal(self, *, released, expected):
        h = assigned()
        attempt = begin(h, "/start-review claude")
        h.comments.append(comment(session_result(attempt)))
        finish(h, "claude", attempt)
        if released:
            review(h, "codex")
        push_commit(h)
        review(h, "claude", "P3")
        review(h, "codex")
        self.check_published_round(h, PUSHED, expected)

    def check_published_round(self, h, head, expected, reviewer="claude"):
        mark_merged(h)

        key = f"{reviewer}:{head[:7]}:{expected}:1"
        self.assertIn(key, str(self.collect(h)["results"][0]["problems"]))
        h.comments.append(disposition(key))
        self.assert_archivable(h)
        [row] = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual((row["reviewed_sha"], row["round"]), (head[:7], expected))

    def test_unreleased_clean_seal_leaves_the_first_published_round_at_one(self):
        self.check_round_after_clean_seal(released=False, expected=1)

    def test_released_clean_review_counts_as_a_round(self):
        self.check_round_after_clean_seal(released=True, expected=2)

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_only_releases_advance_the_owner_decision_round(self):
        h = assigned()
        review(h, "claude")
        review(h, "codex")
        push_commit(h)
        review(h, "claude")  # Sealed, still waiting for Codex.
        final = "d" * 40
        push_commit(h, final)
        review(h, "claude", "P1")
        review(h, "codex")
        mark_merged(h)

        key = "claude:ddddddd:2:1"
        self.assertIn(key, str(self.collect(h)["results"][0]["problems"]))
        h.comments += [
            disposition(key, "real code bug"),
            record("## Owner Decision", {"ids": [key], "verdict": "speculative"}),
        ]
        self.assert_archivable(h)
        [row] = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual(
            (row["reviewed_sha"], row["round"], row["verdict"], row["verdict_by"]),
            (final[:7], 2, "speculative", "owner"),
        )
        events = batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [(e["head_sha"], e["status"]) for e in events if e["reviewer"] == "claude"],
            [(HEAD, "pending"), (HEAD, "completed"), (PUSHED, "pending"),
             (PUSHED, "superseded"), (final, "pending"), (final, "completed")],
        )
        h.comments[-1] = record(
            "## Owner Decision", {"ids": ["claude:ddddddd:3:1"], "verdict": "speculative"}
        )
        audit = self.collect(h, auditing=True)
        self.assertEqual(audit["audit"], "INCOMPLETE")
        self.assertIn(key, str(audit["results"][0]["problems"]))

    def test_edited_clean_submission_cannot_hide_a_later_finding(self):
        h = assigned()
        attempt = begin(h, "/start-review claude")
        receipt = comment(session_result(attempt), id=61)
        h.comments.append(receipt)
        finish(h, "claude", attempt)
        merge_clean_revision(h)
        repo = Repository(h, self.two)
        root = self.folder
        created = receipt["created_at"]
        cases = [
            {"updated_at": created},
            {"created_at": created},
            {"created_at": created, "updated_at": "2030-01-01T12:05:00Z"},
        ]
        for invalid in (None, "invalid", "2030-02-30T12:00:00Z", "2030-01-01T12:00:00.123Z"):
            cases.append({"created_at": invalid, "updated_at": invalid})

        def assert_reconciliation(mode, times):
            with patch.dict(receipt, body=session_result(attempt, "P1")):
                del receipt["created_at"], receipt["updated_at"]
                receipt.update(times)
                code, output = self.run_cli(repo, "--milestone", "6", mode)
            self.assertEqual(code, 1, output)
            self.assertIn("unmatched submission in comment 61", output)
            self.assertIn("| Audit | INCOMPLETE |", output)
            self.assertIn("| Observed majors | 0 |", output)

        for i, times in enumerate(cases):
            with self.subTest(collection=times):
                self.folder = root / str(i)
                folder = self.folder / "m6"
                folder.mkdir(parents=True)
                assert_reconciliation("--missing-only", times)
                self.assertFalse(list(folder.glob("pr-300.*")))
                self.assertTrue((folder / "pr-301.jsonl").exists())

        self.folder = root
        folder = root / "m6"
        folder.mkdir()
        code, output = self.run_cli(repo, "--milestone", "6", "--missing-only")
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(repo, "--milestone", "6", "--audit")
        self.assertEqual(code, 0, output)
        self.assertIn("| Audit | PASS |", output)
        events = batch.rows((folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [e["status"] for e in events if e["attempt_id"] == attempt["attempt"]],
            ["pending", "superseded"],
        )
        saved = {p: p.read_bytes() for p in folder.iterdir()}
        for times in cases:
            with self.subTest(audit=times):
                assert_reconciliation("--audit", times)
                self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, saved)

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_rounds_and_timeout_survive_clean_final_head(self):
        h = assigned(author="codex")
        late = begin(h, "@claude review")
        h.clock += timedelta(minutes=16)
        seal(h, 300, "claude", late, None)
        review(h, "claude", "P1")
        push_commit(h)
        h.pull.update(merged_at=MERGE, milestone={"number": 6}, user={"login": "dev"})
        review(h, "claude")
        h.pull.update(merged=True, state="closed")
        h.comments.append(record("Self-review findings", finding()))
        key = "claude:aaaaaaa:1:1"
        self.assertIn(key, str(self.collect(h, write=True)))
        h.comments += [
            record(
                "## Review dispositions",
                {
                    "id": key,
                    "verdict": "real code bug",
                    "resolution": "fixed",
                    "fixed_in": PUSHED[:7],
                    "same_as": None,
                    "introduced": "this-pr",
                },
            ),
            record("## Owner Decision", {"ids": [key], "verdict": "real code bug"}),
        ]
        result = self.collect(h, write=True)["results"][0]
        self.assertEqual(result["state"], "archived", result)
        self.assertEqual(result["attempts"], 3)
        found = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual(found[1]["id"], "pr300-2")
        self.assertEqual(found[1]["reviewed_sha"], HEAD[:7])
        self.assertEqual(found[1]["verdict_by"], "owner")
        self.assertIn("timed_out", (self.folder / "pr-300.attempts.jsonl").read_text())
        self.assertEqual(self.collect(h, auditing=True)["audit"], "PASS")
        attempts = self.folder / "pr-300.attempts.jsonl"
        attempts.write_text(attempts.read_text() * 2)
        self.assertTrue(self.collect(h)["results"][0]["problems"])

    def test_an_existing_start_must_match_the_outcome(self):
        h = assigned(author="codex")
        review(h, "claude")
        mark_merged(h)
        self.assert_archivable(h)
        path = self.folder / "pr-300.attempts.jsonl"
        events = batch.rows(path.read_text())
        [pending] = [e for e in events if e["status"] == "pending"]
        pending["started_at"] = "2000-01-01T00:00:00Z"
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
        self.assertIn("mismatched start", str(self.collect(h)["results"][0]["problems"]))

    def test_artifact_expiry_and_missing_start(self):
        h = assigned(author="codex")
        review(h, "claude")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        h.artifacts[0].update(id=21, created_at="2029-10-08T00:00:00Z")
        self.assertIn("expires", str(self.collect(h)))
        h.artifacts[0]["expired"] = True
        self.assertIn("missing evidence", str(self.collect(h)))
        h.artifacts.pop(0)
        self.assertIn("missing start", str(self.collect(h)))

    def test_expired_copy_does_not_override_a_verified_archive(self):
        h = assigned(author="codex")
        review(h, "claude")
        mark_merged(h)
        self.assert_archivable(h)
        for metadata in (
            {"expires_at": MERGE},
            {"expired": True},
            {"expired": True, "expires_at": "bad-date"},
            {"expired": True, "created_at": []},
        ):
            # As on GitHub, an expired copy is listed but only the live copy downloads.
            old = {"name": h.artifacts[-1]["name"], "id": 21, **metadata}
            with patch.object(Repository, "artifacts", return_value=[*h.artifacts, old]):
                report = self.collect(h, auditing=True)
                self.assertEqual(report["audit"], "PASS", report)
                self.assertIn("expired artifact 21", str(report["results"][0]["warnings"]))

    def test_expired_orphan_start_keeps_its_warning_and_blocks_audit(self):
        self.assert_archivable(self.one)
        orphan = {"name": f"review-attempt-300-{'c' * 40}-lost", "expired": True, "id": 23}
        with patch.object(Repository, "artifacts", return_value=[orphan]):
            report = self.collect(self.one, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertIn("without matching check", str(report["results"][0]["problems"]))
        self.assertIn("expired artifact 23", report["results"][0]["warnings"])

    def test_bad_expired_copy_ids_do_not_hide_verified_evidence(self):
        h = assigned(author="codex")
        review(h, "claude")
        mark_merged(h)
        self.assert_archivable(h)
        old = {"name": h.artifacts[-1]["name"], "expired": True}
        copies = [old, *(dict(old, id=value) for value in ([], True, 1.9, 2**80))]
        g = batch.BatchGitHub("example/repo", "token")
        metadata = [None, *copies, *(dict(a, expired=False) for a in h.artifacts)]
        with patch.object(g, "_pages", return_value=metadata):
            repo = Repository(h)
            repo.artifacts = g.artifacts
            repo.gaps = g.gaps
            report = batch.collect(repo, self.folder, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE", report)
        self.assertEqual(report["errors"], ["Unreadable artifact metadata row 1"])
        self.assertEqual(report["results"][0]["state"], "existing")
        self.assertEqual(
            report["results"][0]["warnings"],
            [f"expired artifact at position {i} (invalid ID)" for i in range(2, 7)],
        )

    def test_expiry_never_substitutes_saved_rows_for_live_evidence(self):
        h = assigned(author="codex")
        review(h, "claude")
        mark_merged(h)
        self.assert_archivable(h)
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        for item in list(h.artifacts):
            h.artifacts.remove(item)
            old = {"name": item["name"], "id": 22, "expired": True, "expires_at": MERGE}
            with patch.object(Repository, "artifacts", return_value=[*h.artifacts, old]):
                report = self.collect(h, auditing=True)
                h.artifacts.append(item)
                self.assertEqual(report["audit"], "INCOMPLETE")
                self.assertIn("expired artifact 22", str(report["results"][0]["warnings"]))
                self.assertRegex(str(report["results"][0]["problems"]), "attempt|findings")
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_paginated_main_window_uses_the_selected_milestone_closure(self):
        first_page = [dict(number=n, state="closed", merged_at=None) for n in range(1, 101)]
        final = development(414, merged_at=MERGE, user={"login": "dependabot[bot]"})
        after = development(415, merged_at="2030-01-01T14:00:01Z")
        for milestone, boundary in ((6, 350), (7, 436)):
            responses = {
                f"/pulls/{boundary}": {"merged_at": "2029-12-31T12:00:00Z"},
                f"/milestones/{milestone}": {"closed_at": MERGE},
                "/pulls?state=all&base=main&per_page=100&page=1": first_page,
                "/pulls?state=all&base=main&per_page=100&page=2": [final.pull, after.pull],
            }
            github = batch.BatchGitHub("example/repo", "token")
            def fetch(method, path, fields):
                self.assertEqual(method, "GET")
                return json.dumps(responses[path])

            with patch.object(github, "_fetch", side_effect=fetch):
                report = batch.collect(github, self.folder, milestone=milestone, auditing=True)
            self.assertEqual(report["excluded"], {414: "Dependabot"})
            self.assertEqual(report["audit"], "PASS", report)

    def test_m7_audit_cannot_pass_an_inverted_window(self):
        boundary = development(436)
        repo = Repository(boundary)
        with patch.object(repo, "end", return_value="2029-12-30T00:00:00Z"):
            with self.assertRaises(ValueError):
                batch.collect(repo, self.folder, milestone=7, auditing=True)

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_historical_group_requires_all_three_filed_matches(self):
        text = """## Owner Decision

I agree with the three findings from Antigravity's review of f22574d documented in #372.

Please record these three findings in the review archive with verdict_by: "owner" and resolution: "filed"."""
        h = development(370, finding(370))
        published = [
            finding(
                370,
                seq=i,
                stage="post-pr",
                reviewer="antigravity",
                reviewed_sha="f22574d",
                severity_raw="P2",
                round=2,
                verdict=None,
                link="https://github.com/kuangche-james/uncharted-xo/pull/370#issuecomment-8125359965",
            )
            for i in range(1, 5)
        ]
        h.comments += [
            record(
                "## Review dispositions",
                *[
                    {
                        "id": f"antigravity:f22574d:2:{i}",
                        "verdict": "real code bug",
                        "resolution": "filed" if i < 4 else "answered",
                        "fixed_in": "#372" if i < 4 else None,
                        "introduced": "this-pr",
                        "same_as": None,
                    }
                    for i in range(1, 5)
                ],
            ),
            comment(
                text,
                id=8135289271,
                created_at="2030-01-01T13:00:00Z",
                updated_at="2030-01-01T13:00:00Z",
            ),
        ]
        found = batch.reconcile(h.pull, h.comments, [dict(r) for r in published])
        self.assertEqual(
            [r["verdict_by"] for r in found], ["agent", "owner", "owner", "owner", "agent"]
        )
        # Swapping filed judgments onto the fourth finding must not shift owner credit.
        original = h.comments[-2]
        dispositions = batch.rows(original["body"].split("```jsonl\n")[1].split("```")[0])
        dispositions[0]["id"], dispositions[3]["id"] = dispositions[3]["id"], dispositions[0]["id"]
        h.comments[-2] = record("## Review dispositions", *dispositions)
        with self.assertRaisesRegex(batch.Gap, "ambiguous"):
            batch.reconcile(h.pull, h.comments, [dict(r) for r in published])
        h.comments[-2] = original
        h.comments[-1]["id"] = 1
        with self.assertRaisesRegex(batch.Gap, "ambiguous"):
            batch.reconcile(h.pull, h.comments, [dict(r) for r in published])

    def test_terminal_attempt_requires_its_sealed_result(self):
        h = assigned(author="codex")
        review(h, "claude", "P2")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        h.artifacts.pop()
        self.assertIn("missing evidence", str(self.collect(h)))
        h.runs[0]["output"]["summary"] = ""
        self.assertIn("missing evidence", str(self.collect(h)))

    def test_unparseable_attempt_and_duplicate_check_fail_closed(self):
        h = assigned(author="codex")
        review(h, "claude")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        h.runs.append(dict(h.runs[0]))
        self.assertIn("duplicate", str(self.collect(h)))
        h.runs.pop()
        h.runs[0]["output"]["text"] = "invalid"
        self.assertIn("missing evidence", str(self.collect(h)))

    def test_bad_discovery_record_does_not_hide_other_prs(self):
        for bad in (None, {}, {"number": "x"}, {"number": float("nan")}, {"number": 10**100}):
            with patch.object(Repository, "pulls", return_value=[bad, self.one.pull]):
                report = self.collect(self.one)
                self.assertEqual(report["results"][0]["state"], "ready")
                self.assertIn("pull list row 1", str(report["errors"]))
                self.assertEqual(report["audit"], "INCOMPLETE")

    def test_uncertain_archive_exemptions_do_not_hide_other_prs(self):
        path = "docs/reviews/m6/pr-299.jsonl"
        broken = development(311, path=path, changed_files=2)
        broken.files.append({"filename": path, "status": "renamed"})
        bad_count = development(312, path=path, changed_files=True)
        report = self.collect(self.one, broken, bad_count)
        self.assertEqual(report["excluded"], {})
        self.assertIn("PR #311: unreadable or repeated changed-file rows: 2", report["errors"])
        self.assertIn("PR #312: incomplete file list", report["errors"])
        self.assertEqual(report["results"][0]["state"], "ready")

    def test_failed_closed_pr_lookup_does_not_block_good_write(self):
        broken = development(312, changed_files=9)
        report = self.collect(self.one, broken, write=True)
        self.assertIn("PR #312", str(report["errors"]))
        self.assertEqual(report["results"][0]["state"], "archived")

    def test_audit_catches_missing_self_review_and_docs_only_empty_pair(self):
        self.collect(self.one, self.two, write=True)
        (self.folder / "pr-300.jsonl").write_text("")
        report = self.collect(self.one, self.two, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertIn("finding count", str(report))
        self.assertEqual(report["results"][1]["state"], "existing")

    def test_changed_existing_record_and_owner_without_proof(self):
        h = development(300, finding(verdict_by="owner"))
        self.assertIn("missing explicit owner", str(self.collect(h)))
        h.comments = [record("Self-review findings", finding())]
        self.collect(h, write=True)
        h.comments = [record("Self-review findings", finding(summary="altered"))]
        report = self.collect(h, auditing=True)
        self.assertIn("source mismatch", str(report))

    def test_first_batch_retries_a_failed_parent_sync_before_publishing(self):
        folder = self.folder / "m7"
        repo = Repository(development(414, milestone={"number": 7}))
        sync = os.fsync

        def fail_parent_sync(fd):
            if os.path.samefile(fd, self.folder):
                raise OSError("parent directory sync failed")
            sync(fd)

        with patch.object(os, "fsync", fail_parent_sync):
            for _ in range(2):
                report = batch.collect(repo, folder, milestone=7, write=True)
                self.assertEqual(report["results"][0]["state"], "failed collection")
                self.assertEqual(list(folder.iterdir()), [])
        retry = batch.collect(repo, folder, milestone=7, write=True)
        self.assertEqual(retry["results"][0]["state"], "archived")

    def test_directory_swap_during_parent_sync_does_not_write_into_m6(self):
        repo = Repository(development(414, milestone={"number": 7}))
        m6, m7 = self.folder / "m6", self.folder / "m7"
        m6.mkdir()
        sync = os.fsync

        def swap_on_sync(fd):
            if os.path.samefile(fd, self.folder):
                m7.rename(self.folder / "moved")
                m7.symlink_to(m6)
            sync(fd)

        with patch.object(os, "fsync", swap_on_sync):
            report = batch.collect(repo, m7, milestone=7, write=True)
        self.assertEqual(list(m6.iterdir()), [])
        self.assertEqual(report["audit"], "INCOMPLETE")

    def test_swap_between_links_rolls_back_in_the_original_directory(self):
        repo = Repository(development(414, milestone={"number": 7}))
        m6, m7, moved = (self.folder / name for name in ("m6", "m7", "moved"))
        m6.mkdir()
        link = os.link

        def swap_after_first_link(src, dst, **options):
            link(src, dst, **options)
            if not moved.exists():
                m7.rename(moved)
                m7.symlink_to(m6)

        with patch.object(os, "link", swap_after_first_link):
            report = batch.collect(repo, m7, milestone=7, write=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertFalse(list(m6.iterdir()))
        self.assertFalse(list(moved.glob("pr-*.jsonl")))

    def test_redirected_archive_cannot_pass_an_audit(self):
        m6, m7 = self.folder / "m6", self.folder / "m7"
        m6.mkdir()
        for suffix in ("jsonl", "attempts.jsonl"):
            (m6 / f"pr-414.{suffix}").touch()

        class Redirected(Repository):
            def pulls(self):
                m7.symlink_to(m6)
                return super().pulls()

        repo = Redirected(development(414, milestone={"number": 7}))
        report = batch.collect(repo, m7, milestone=7, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertEqual(report["pending_before"], 1)

    def test_symlinked_files_cannot_postpone_a_trigger_outside_the_selection(self):
        first = development(414, milestone={"number": 7})
        later = development(439, milestone={"number": 7}, merged_at="2030-01-09T14:00:00Z")
        repo = Repository(first, later)
        target = self.folder / "other"
        target.touch()
        for suffix in ("jsonl", "attempts.jsonl"):
            (self.folder / f"pr-414.{suffix}").symlink_to(target)
        with patch.object(repo, "now", return_value=batch.instant("2030-01-10T14:00:00Z")):
            report = batch.collect(repo, self.folder, milestone=7, prs=[439])
        self.assertEqual(report["pending_before"], 2)
        self.assertEqual(report["triggers"], ["7 days"])

    def test_new_m7_folder_cannot_redirect_publication_into_m6_during_discovery(self):
        m6 = self.folder / "m6"
        m6.mkdir()
        destination = self.folder / "m7"

        class Redirected(Repository):
            def pulls(self):
                destination.symlink_to(m6)
                return super().pulls()

        repo = Redirected(development(414, milestone={"number": 7}))
        code, output = self.run_cli(repo, "--milestone", "7", "--missing-only")
        self.assertEqual(code, 1, output)
        self.assertFalse(list(m6.iterdir()))

    def test_first_m7_batch_from_a_fresh_checkout(self):
        m7 = self.folder / "m7"
        m6 = self.folder / "m6"
        m6.mkdir()
        prior = m6 / "pr-300.jsonl"
        prior.write_bytes(b"prior evidence")
        self.one.pull["milestone"] = {"number": 7}
        repo = Repository(self.one)

        def run(*args):
            code, output = self.run_cli(repo, "--milestone", "7", "--json", *args)
            return code, json.loads(output)

        self.assertEqual(run("--dry-run")[1]["results"][0]["state"], "ready")
        self.assertEqual(run("--audit")[0], 1)
        self.assertFalse(m7.exists())
        self.assertEqual(run("--missing-only", "--prs", "300")[0], 0)
        self.assertEqual(
            {p.name for p in m7.iterdir()}, {"pr-300.attempts.jsonl", "pr-300.jsonl"}
        )
        self.assertEqual(run("--missing-only")[1]["results"][0]["state"], "existing")
        self.assertEqual(run("--audit")[1]["audit"], "PASS")
        self.assertEqual(prior.read_bytes(), b"prior evidence")

    def test_dry_run_json_and_no_automatic_archive(self):
        m6 = self.folder / "m6"
        m6.mkdir()
        code, output = self.run_cli(
            Repository(self.one, self.two), "--milestone", "6", "--prs", "301", "--json"
        )
        self.assertEqual(code, 0, output)
        self.assertEqual([r["pr"] for r in json.loads(output)["results"]], [301])
        self.assertFalse(list(m6.iterdir()))

    def test_attempt_date_when_artifact_time_unknown(self):
        h = assigned(author="codex")
        review(h, "claude")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        with patch.object(
            Repository, "now", return_value=batch.instant(MERGE) + timedelta(days=84)
        ):
            self.assertIn("earliest artifact", str(self.collect(h)))

    def test_saved_extra_rows_are_reported_without_triggering_a_new_batch(self):
        self.collect(self.one, write=True)
        self.one.comments.clear()
        report = self.collect(self.one, auditing=True)
        self.assertEqual(report["pending_before"], 0)
        self.assertEqual(report["audit"], "INCOMPLETE")

    def test_known_self_review_footer_and_rejected_session_submission(self):
        self.one.comments[0]["body"] += (
            "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
        )
        self.assertEqual(self.collect(self.one)["results"][0]["state"], "ready")
        self.one.comments.append(
            comment('/submit-review antigravity\n```json\n{"findings":[{}]}\n```')
        )
        self.assertIn("unmatched submission", str(self.collect(self.one, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    def test_guide_is_ordinary_docs_and_bad_date_is_reported(self):
        h = development(312, path="docs/reviews/README.md")
        broken = development(313, merged=False, merged_at="")
        report = self.collect(h, broken)
        self.assertEqual(report["results"][0]["state"], "ready")
        self.assertIn("313", str(report["errors"]))

    def test_malformed_shared_artifact_does_not_hide_valid_metadata(self):
        g = batch.BatchGitHub("example/repo", "token")
        valid = {"name": "review-300-example", "expired": False}
        with patch.object(g, "_pages", return_value=[None, {}, {"name": []}, valid]):
            self.assertEqual(g.artifact_names("review-"), ["review-300-example"])
            self.assertEqual(len(g.gaps), 3)

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_late_edits_and_same_second_decision_cannot_give_owner_credit(self):
        h = development(300, finding())
        h.comments.append(record("## Owner Decision", {"ids": ["pr300-1"], "verdict": "nit"}))
        h.comments[0]["updated_at"] = "2030-01-01T15:00:00Z"
        self.assertIn("source evidence changed", str(self.collect(h)))
        h.comments[0]["updated_at"] = h.comments[0]["created_at"]
        h.comments[1].update(updated_at=MERGE, created_at=MERGE)
        self.assertIn("before merge", str(self.collect(h)))

    def test_must_fix_cannot_be_downgraded(self):
        h = development(300, finding(severity_raw="Must fix", severity="trivial"))
        self.assertIn("inconsistent severity", str(self.collect(h)))

    def test_removed_disposition_cannot_be_recovered_from_new_archive(self):
        h = assigned(author="codex")
        review(h, "claude", "P3")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.extend(
            [
                record("Self-review findings"),
                record(
                    "## Review dispositions",
                    {
                        "id": "claude:aaaaaaa:1:1",
                        "verdict": "nit",
                        "resolution": "answered",
                        "fixed_in": None,
                        "introduced": "this-pr",
                        "same_as": None,
                    },
                ),
            ]
        )
        self.assertEqual(self.collect(h, write=True)["results"][0]["state"], "archived")
        h.comments.pop()
        self.assertIn("missing dispositions", str(self.collect(h, auditing=True)))

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_order_and_disposition_are_verified_even_with_owner_decision(self):
        from test_publisher import keep, release, result

        h = assigned(author="codex")
        attempt = begin(h, "/start-review claude")
        body = json.loads(result("P1", "P1"))
        body["findings"][1]["title"] = "Different defect"
        keep(h, "claude", attempt, seal(h, 300, "claude", attempt, json.dumps(body)))
        release(h, 300, HEAD)
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        items = [
            {
                "id": f"claude:aaaaaaa:1:{i}",
                "verdict": "nit",
                "resolution": "answered",
                "fixed_in": None,
                "introduced": "this-pr",
                "same_as": None,
            }
            for i in (1, 2)
        ]
        h.comments.extend(
            [
                record("Self-review findings"),
                record("## Review dispositions", dict(items[0], verdict="bad"), items[1]),
                record("## Owner Decision", {"ids": [items[0]["id"]], "verdict": "speculative"}),
            ]
        )
        self.assertIn("invalid verdict", str(self.collect(h)))
        h.comments[-2] = record("## Review dispositions", *items)
        self.assertEqual(self.collect(h, write=True)["results"][0]["state"], "archived")
        self.assertEqual(self.collect(h, auditing=True)["audit"], "PASS")
        path = self.folder / "pr-300.jsonl"
        a, b = batch.rows(path.read_text())
        a["summary"], b["summary"] = b["summary"], a["summary"]
        path.write_text(json.dumps(a) + "\n" + json.dumps(b) + "\n")
        self.assertIn("source mismatch", str(self.collect(h, auditing=True)))

    def test_lost_review_with_surviving_release_marker(self):
        self.one.comments.append(
            comment(
                "<!-- review-checks/v1/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa -->\nReview",
                user={"login": "github-actions[bot]"},
            )
        )
        self.assertIn("missing attempt", str(self.collect(self.one, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    def test_no_terminal_event(self):
        h = assigned(author="codex")
        begin(h, "/start-review claude")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        self.assertIn("no outcome", str(self.collect(h, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    def hand_in(self, h, *priorities, sha=HEAD, body=None):
        body = body or session_result({"attempt": "antigravity"}, *priorities, sha=sha)
        event = request(body=body, id=70 + len(h.comments))
        h.comments.append(event["comment"])
        return keep_start(h, event)

    def release_retry(self, h, sha=HEAD):
        finish(h, "antigravity", self.hand_in(h, "P3", sha=sha))
        self.check_published_round(h, sha, 1, reviewer="antigravity")
        return batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())

    def replaced_hand_in(self):
        h = assigned(author="claude")
        self.hand_in(h, "P1")
        finish(h, "antigravity", self.hand_in(h))
        mark_merged(h)
        return h

    def test_one_comment_replacement_keeps_both_attempts_but_only_one_round(self):
        h = assigned(author="claude")
        first = self.hand_in(h, "P1")
        events = self.release_retry(h)
        self.assertCountEqual(
            [e["status"] for e in events], ["pending", "superseded", "pending", "completed"]
        )
        [old] = [e for e in events if e["status"] == "superseded"]
        self.assertEqual(old["attempt_id"], first["attempt"])
        [retry] = [e for e in events if e["status"] == "completed"]
        self.assertEqual(retry["retry_of"], first["attempt"])
        self.assertIsNone(old["major_findings"])

    def test_push_before_one_comment_seal_preserves_the_old_attempt(self):
        h = assigned(author="claude")
        self.hand_in(h, "P1")
        push_commit(h)
        events = self.release_retry(h, PUSHED)
        [old] = [e for e in events if e["status"] == "superseded"]
        self.assertEqual(old["head_sha"], HEAD)

    def test_a_historical_one_comment_timeout_survives_a_retry(self):
        h = assigned(author="claude")
        first = self.hand_in(h, "P1")
        h.clock += timedelta(minutes=16)
        # Before #406 the receipt job sent this when GitHub was slow to list the comment.
        seal(h, 300, "antigravity", first, '{"error": "timed_out", "left_out": []}')
        events = self.release_retry(h)
        self.assertCountEqual(
            [e["status"] for e in events], ["pending", "timed_out", "pending", "completed"]
        )

    def test_stopped_one_comment_submissions_keep_the_stop_and_the_hand_in_distinct(self):
        from test_publisher import start

        h = assigned(author="claude")
        for cause in ("quota", "outage", "unclear", "error"):
            self.hand_in(h, "P1")
            stop = request(body=f"/stop-review antigravity {cause}", id=100 + len(h.comments))
            h.comments.append(stop["comment"])
            start(h, stop)
        events = self.release_retry(h)
        self.assertCountEqual(
            [e["status"] for e in events if e["status"] != "pending"],
            ["quota_exhausted", "unavailable", "failed", "failed", "completed"],
        )

    def test_audit_rejects_an_ambiguous_or_unrelated_submission_route(self):
        h = self.replaced_hand_in()
        self.assert_archivable(h)
        run = h.runs[0]
        original = run["output"]["summary"]
        for changes in (
            {"summary": original + "\n- Route: `submitted issue_comment/71`"},
            {"summary": original + "\n  - Route: `submitted issue_comment/71`"},
            {"summary": original.replace("issue_comment/70", "issue_comment/99")},
            {"summary": original.replace("submitted", "accepted")},
        ):
            with self.subTest(changes=changes), patch.dict(run["output"], changes):
                report = self.collect(h, auditing=True)
                self.assertEqual(report["audit"], "INCOMPLETE")
                self.assertIn("unmatched submission in comment 70", str(report))
        with patch.dict(run, external_id=run["external_id"].replace("/antigravity/", "/codex/")):
            report = self.collect(h, auditing=True)
            self.assertEqual(report["audit"], "INCOMPLETE")
            self.assertIn("unmatched submission in comment 70", str(report))

    def test_two_attempts_claiming_the_same_comment_need_reconciliation(self):
        h = self.replaced_hand_in()
        # The first comment is gone, and both checks now claim the second.
        h.comments.pop(0)
        output = h.runs[0]["output"]
        output["summary"] = output["summary"].replace("issue_comment/70", "issue_comment/71")
        problems = str(self.collect(h, write=True)["results"][0]["problems"])
        self.assertIn("ambiguous", problems)
        self.assertIn("issue_comment/71", problems)
        self.assertFalse(list(self.folder.iterdir()))

    def test_malformed_second_route_cannot_hide_behind_a_valid_one(self):
        h = self.replaced_hand_in()
        h.runs[0]["output"]["summary"] += "\n- Route: `submitted issue_comment/not-an-id`"
        result = self.collect(h, write=True)["results"][0]
        self.assertIn("ambiguous submission route", str(result["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def test_interrupted_hand_in_requires_verifiable_owner_and_edit_history(self):
        h = self.replaced_hand_in()
        for changes in (
            {"created_at": None, "updated_at": None},
            {"created_at": "invalid", "updated_at": "invalid"},
            {"updated_at": MERGE},
            {"performed_via_github_app": {"id": 5080568}},
        ):
            with self.subTest(changes=changes), patch.dict(h.comments[0], changes):
                problems = str(self.collect(h)["results"][0]["problems"])
                self.assertIn("unmatched submission in comment 70", problems)
                self.assertFalse(list(self.folder.iterdir()))

    def test_interrupted_route_needs_its_original_comment(self):
        h = self.replaced_hand_in()
        with patch.dict(h.comments[0], body="Retracted", updated_at=MERGE):
            self.assertIn("issue_comment/70", str(self.collect(h)))
        h.comments.pop(0)
        self.assertIn("issue_comment/70", str(self.collect(h)))
        output = h.runs[0]["output"]
        output["summary"] = output["summary"].replace("issue_comment/70", f"issue_comment/{2**63}")
        self.assertIn("ambiguous submission route", str(self.collect(h)))

    def test_unreadable_hand_in_check_names_the_gap_and_keeps_other_prs(self):
        h = self.replaced_hand_in()
        run = h.runs[0]
        checks = h.check_runs(HEAD)
        del checks[0]["head_sha"]
        with patch.object(h, "check_runs", return_value=checks):
            results = self.collect(h, self.two, write=True)["results"]
        by_pr = {r["pr"]: r for r in results}
        self.assertIn(f"check {run['id']}", str(by_pr[300]["problems"]))
        self.assertEqual(by_pr[301]["state"], "archived")

    def test_quota_stop_reference_cannot_also_excuse_an_unmatched_submission(self):
        from test_publisher import start

        h = assigned(author="claude")
        self.hand_in(h)
        stop = request(body="/stop-review antigravity quota", id=99)
        h.comments.append(stop["comment"])
        start(h, stop)
        finish(h, "antigravity", self.hand_in(h))
        mark_merged(h)
        self.assert_archivable(h)
        stop["comment"].update(body=session_result({"attempt": "antigravity"}, "P1"), updated_at=MERGE)
        report = self.collect(h, auditing=True)
        self.assertEqual(report["audit"], "INCOMPLETE")
        self.assertIn("unmatched submission in comment 99", str(report))

    def test_completed_retry_cannot_claim_the_interrupted_route(self):
        h = self.replaced_hand_in()
        output = h.runs[1]["output"]
        output["summary"] = output["summary"].replace("issue_comment/71", "issue_comment/70")
        problems = str(self.collect(h, write=True)["results"][0]["problems"])
        self.assertIn("ambiguous submission route", problems)
        self.assertFalse(list(self.folder.iterdir()))

    def test_an_interrupted_route_cannot_claim_a_future_submission(self):
        h = self.replaced_hand_in()
        h.comments.pop(0)
        output = h.runs[0]["output"]
        output["summary"] = output["summary"].replace("issue_comment/70", "issue_comment/99")
        body = session_result({"attempt": "antigravity"}, "P1")
        h.comments.append(comment(body, id=99, created_at=MERGE, updated_at=MERGE))
        problems = str(self.collect(h, write=True)["results"][0]["problems"])
        self.assertIn("unmatched submission in comment 99", problems)
        self.assertFalse(list(self.folder.iterdir()))

    def test_failed_hand_in_cannot_change_its_comment_reference(self):
        h = assigned(author="claude")
        body = session_result({"attempt": "antigravity"}, subscription_basis="not_included")
        finish(h, "antigravity", self.hand_in(h, body=body))
        finish(h, "antigravity", self.hand_in(h))
        mark_merged(h)
        self.assertEqual(self.collect(h)["results"][0]["state"], "ready")
        h.comments.pop(0)
        output = h.runs[0]["output"]
        output["summary"] = output["summary"].replace("issue_comment/70", "issue_comment/99")
        h.comments.append(comment(session_result({"attempt": "antigravity"}, "P1"), id=99))
        problems = str(self.collect(h)["results"][0]["problems"])
        self.assertIn("unmatched submission in comment 99", problems)

    def test_unrelated_hand_in_warns_once_without_clearing_the_route(self):
        h = self.replaced_hand_in()
        h.comments[0]["author_association"] = "NONE"
        result = self.collect(h)["results"][0]
        self.assertEqual(result["warnings"], ["ignored unrelated review comment 70"])
        self.assertIn("issue_comment/70", str(result["problems"]))

    def superseded_clean_hand_in(self):
        h = assigned(author="claude")
        attempt = self.hand_in(h)
        sealed = seal(h, 300, "antigravity", attempt, collect(h, 300, "antigravity", attempt))
        keep(h, "antigravity", attempt, sealed)
        push_commit(h)
        finish(h, "antigravity", self.hand_in(h, sha=PUSHED))
        mark_merged(h)
        return h

    def test_clean_hand_in_cannot_bypass_comment_time_validation(self):
        h = self.superseded_clean_hand_in()
        fractional = "2030-01-01T12:00:00.123Z"
        h.comments[0].update(
            body=session_result({"attempt": "antigravity"}, "P1"),
            created_at=fractional, updated_at=fractional,
        )
        (self.folder / "m6").mkdir()
        code, output = self.run_cli(Repository(h), "--milestone", "6", "--missing-only")
        self.assertEqual(code, 1, output)
        self.assertIn("unmatched submission in comment 70", output)
        self.assertFalse(list((self.folder / "m6").iterdir()))

    def test_interrupted_seal_and_route_cannot_cover_different_hand_ins(self):
        h = self.superseded_clean_hand_in()
        self.assertEqual(self.collect(h)["results"][0]["state"], "ready")

        h.comments.append(comment(session_result({"attempt": "antigravity"}, "P1"), id=69))
        output = h.runs[0]["output"]
        output["summary"] = output["summary"].replace("issue_comment/70", "issue_comment/69")
        report = self.collect(h, write=True)["results"][0]
        self.assertIn("route disagrees with sealed result", str(report["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def test_refused_hand_in_then_correction_keeps_both_attempts(self):
        h = assigned(author="claude")
        missing_levels = json.dumps({"head_sha": HEAD, "findings": []})
        for body in (
            f"/submit-review antigravity\n```json\n{missing_levels}\n```",
            None,
        ):
            finish(h, "antigravity", self.hand_in(h, body=body))
        mark_merged(h)
        failed = h.runs[0]["output"]
        summary = failed["summary"]
        for bad in ([], 123):
            failed["summary"] = bad
            self.assertIn("unreadable submission route", str(self.collect(h, write=True)))
        failed["summary"] = None
        self.assertIn("comment 70", str(self.collect(h, write=True)))
        failed["summary"] = summary.replace("submitted issue_comment/70", "session")
        self.assertIn("unmatched submission", str(self.collect(h, write=True)))
        failed["summary"] = summary
        h.comments[0]["updated_at"] = MERGE
        self.assertIn("unmatched submission", str(self.collect(h, write=True)))
        h.comments[0]["updated_at"] = h.comments[0]["created_at"]
        self.assertEqual(self.assert_archivable(h)["attempts"], 2)
        events = batch.rows((self.folder / "pr-300.attempts.jsonl").read_text())
        self.assertCountEqual(
            [e["status"] for e in events], ["pending", "failed", "pending", "completed"]
        )
        h.comments.append(comment(h.comments[0]["body"], id=99))
        self.assertEqual(self.collect(h, auditing=True)["audit"], "INCOMPLETE")

    def test_same_second_stop_cannot_hide_lost_start(self):
        from test_publisher import request, start

        for command in ("@claude review", "/start-review claude"):
            with self.subTest(command=command):
                h = assigned(author="codex")
                begin(h, command)
                h.artifacts.clear()
                event = request(id=61, body="/stop-review claude unclear")
                start(h, event)
                h.comments.append(event["comment"])
                if command.startswith("/"):
                    h.comments.append(comment(command))
                review(h, "claude")
                mark_merged(h)
                self.assertIn("missing start", str(self.collect(h, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    def test_verified_stop_while_waiting_has_no_start_artifact(self):
        from test_publisher import request, start

        root = self.folder
        for cause in ("quota", "outage", "error", "unclear"):
            with self.subTest(cause=cause):
                self.folder = root / cause
                self.folder.mkdir()
                h = assigned(author="codex")
                event = request(body="/stop-review claude " + cause)
                start(h, event)
                h.comments.append(event["comment"])
                review(h, "claude")
                mark_merged(h)
                stop = event["comment"]
                stop["author_association"] = "NONE"
                self.assertIn("missing start", str(self.collect(h, write=True)))
                stop["author_association"] = "OWNER"
                stop["id"] += 1
                self.assertIn("missing start", str(self.collect(h, write=True)))
                stop["id"] -= 1
                stop["updated_at"] = MERGE
                self.assertIn("missing start", str(self.collect(h, write=True)))
                stop["updated_at"] = stop["created_at"]
                self.assertEqual(self.assert_archivable(h)["attempts"], 2)

    def test_security_severity_and_crlf_description(self):
        h = development(
            300, finding(reviewer="security-and-hardening", severity_raw="High", severity="trivial")
        )
        self.assertIn("inconsistent severity", str(self.collect(h)))
        h.comments.clear()
        h.pull["body"] += "\r\nAll self-reviews found nothing.\r\nMore details"
        self.assertEqual(self.collect(h)["results"][0]["state"], "ready")

    def test_supplement_order_comes_from_the_historical_submission(self):
        evidence = {
            "head_sha": "a" * 40,
            "findings": [
                {"path": "f.py", "line": i, "title": f"Bug {i}", "priority": "P2"} for i in (1, 2)
            ],
        }
        c = comment(
            "/submit-review antigravity\n```json\n" + json.dumps(evidence) + "\n```", id=8125105757
        )
        saved = [finding(370, link=c["html_url"])]
        source = batch.audit_sources(370, [c], [], saved)
        self.assertEqual([r["summary"] for r in source], ["Bug 1", "Bug 2"])
        self.assertEqual(batch.audit_sources(369, [c], [], saved), [])
        result = {"problems": []}
        batch.check_submissions([c], "", result)
        self.assertIn("unmatched submission", str(result))

    def test_clean_retry_cannot_hide_a_lost_parent(self):
        h = assigned(author="codex")
        first = begin(h, "@claude review")
        h.clock += timedelta(minutes=16)
        seal(h, 300, "claude", first, None)
        review(h, "claude")
        h.pull.update(
            merged=True,
            state="closed",
            merged_at=MERGE,
            milestone={"number": 6},
            user={"login": "dev"},
        )
        h.comments.append(record("Self-review findings"))
        h.runs.pop(0)
        h.artifacts.pop(0)
        self.assertIn("missing prior attempt", str(self.collect(h, write=True)))
        self.assertFalse(list(self.folder.iterdir()))

    @patch("batch_findings.DECISION_CHANGE", "2030-01-02T00:00:00Z")
    def test_confirmation_after_edit_must_cover_each_changed_finding(self):
        h = development(300, finding(), finding(seq=2))
        h.comments[0]["updated_at"] = "2030-01-01T13:10:00Z"
        h.comments.append(
            record("## Owner Decision", {"ids": ["pr300-1", "pr300-2"], "verdict": "nit"})
        )
        for i in (1, 2):
            self.assertIn(f"pr300-{i}", str(self.collect(h)))
            h.comments.append(
                record(
                    "## Owner Decision",
                    {"ids": [f"pr300-{i}"], "verdict": "nit"},
                    created_at="2030-01-01T13:15:00Z",
                    id=60 + i,
                )
            )
        report = self.collect(h)
        self.assertEqual(report["results"][0]["state"], "ready", report)
