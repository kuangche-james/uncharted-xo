"""Run publisher.py's commands in the order claude.yml does, on a fake GitHub."""

import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path
from unittest import mock

import publisher
from attempts import SEALED, record_of
from test_publisher import PUSHED, SECRET, assigned, check, comment, posted, request, result
from test_receipts import clean_receipt, session_result


class PublishJob(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.hub = assigned()
        patch = mock.patch.object(publisher.GitHub, "from_env", lambda: self.hub)
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, job, command, *files):
        """Run one step with its job's environment, and return the step's outputs."""
        written = self.folder / "output"
        written.write_text("")
        env = {**job, "GITHUB_OUTPUT": str(written)}
        env["GITHUB_EVENT_PATH"] = str(self.folder / "event")
        with mock.patch.dict(os.environ, env):
            publisher._main(command, *(str(self.folder / name) for name in files))
        return dict(line.split("=", 1) for line in written.read_text().splitlines())

    def start_job(self, body):
        (self.folder / "event").write_text(json.dumps(request(body=body)))
        outputs = self.run_command({}, "start", "attempt")
        self.assertIn(outputs["attempt"], (self.folder / "attempt").read_text())
        names = ("reviewer", "attempt", "check_run", "head_sha")
        return {name.upper(): outputs[name] for name in names}

    def review(self, body, submission=None, before_release=lambda: None):
        job = self.start_job(body)
        if submission is None:
            self.run_command(job, "wait", "result")
        else:
            (self.folder / "result").write_text(submission)
        self.upload(self.run_command(job, "seal", "result", "sealed"))
        self.run_command(job, "mark", "sealed")
        before_release()
        self.run_command(job, "release")
        return job

    def upload(self, outputs):
        """The workflow's upload step. Like the real one, it fails if the name is taken."""
        if "upload" in outputs:
            self.assertNotIn(outputs["upload"], [item["name"] for item in self.hub.artifacts])
            text = (self.folder / "sealed").read_text()
            self.hub.artifacts.append({"name": outputs["upload"], "text": text})


class CommandLine(PublishJob):
    def test_two_reviews_go_from_the_owners_comment_to_the_checks(self):
        self.review("@claude review this PR", result("P2"))
        self.hub.comments.append(clean_receipt())
        self.review("@codex review this PR")
        self.assertEqual(check(self.hub, "Claude")["conclusion"], "neutral")
        self.assertEqual(check(self.hub, "Codex")["conclusion"], "success")

    def test_a_publish_job_that_runs_again_has_nothing_to_seal(self):
        job = self.review("@claude review this PR", result("P2"))
        self.hub.writes.clear()
        self.assertEqual(self.run_command(job, "seal", "gone", "sealed"), {})
        self.assertEqual(self.hub.writes, [])


class RunAgain(PublishJob):
    """The publish job runs again after an interruption (#338)."""

    def setUp(self):
        super().setUp()
        self.hub = assigned("codex", author="antigravity")
        self.job = self.start_job("@codex review this PR")
        self.hub.clock += timedelta(minutes=5)
        self.hub.comments.append(clean_receipt())
        self.run_command(self.job, "wait", "result")

    def seal_step(self):
        (self.folder / "sealed").unlink(missing_ok=True)
        return self.run_command(self.job, "seal", "result", "sealed")

    def kept(self):
        return [a["text"] for a in self.hub.artifacts if a["name"].endswith("-codex")]

    def sealed_once(self):
        self.upload(self.seal_step())
        before = json.loads(json.dumps(self.hub.runs))
        self.run_command(self.job, "mark", "sealed")
        self.hub.clock += timedelta(minutes=1)  # a new result would get another end time
        return before

    def test_a_late_seal_never_replaces_the_kept_result(self):
        for shown in ("before mark", "after mark"):
            with self.subTest(shown):
                self.setUp()
                before = self.sealed_once()
                [text] = self.kept()
                current, self.hub.check_runs = self.hub.check_runs, lambda sha: before
                outputs = self.seal_step()
                self.assertNotIn("upload", outputs)
                self.assertIn("artifact", outputs)
                self.assertEqual((self.folder / "sealed").read_text(), text)
                if shown == "before mark":
                    self.hub.check_runs = current
                self.run_command(self.job, "mark", "sealed")
                self.hub.check_runs = current
                self.assertEqual(self.kept(), [text])
                digest = hashlib.sha256(text.encode()).hexdigest()
                self.assertEqual(SEALED.search(check(self.hub, "Codex")["output"]["summary"])[1], digest)
                self.run_command(self.job, "release")
                self.assertEqual(check(self.hub, "Codex")["conclusion"], "success")

    def test_a_result_that_was_kept_but_never_marked_is_used_as_it_is(self):
        self.upload(self.seal_step())
        [text] = self.kept()
        self.hub.comments.clear()  # the submission is gone, but it was kept already
        self.hub.comments.append(comment("/add-reviewer codex", id=40))
        self.hub.clock += timedelta(minutes=1)
        self.upload(self.seal_step())
        self.run_command(self.job, "mark", "sealed")
        self.run_command(self.job, "release")
        self.assertEqual(self.kept(), [text])
        self.assertEqual(check(self.hub, "Codex")["conclusion"], "success")

    def test_an_upload_that_never_completed_is_made_again(self):
        self.assertIn("upload", self.seal_step())
        self.hub.clock += timedelta(minutes=1)
        self.upload(self.seal_step())
        self.run_command(self.job, "mark", "sealed")
        self.run_command(self.job, "release")
        self.assertEqual(check(self.hub, "Codex")["conclusion"], "success")

    def test_a_visible_seal_still_says_that_the_result_is_in(self):
        self.sealed_once()
        log = io.StringIO()
        with redirect_stdout(log):
            self.assertEqual(self.seal_step(), {})
        self.assertIn("has its result already", log.getvalue())

    def test_a_failed_lookup_is_not_read_as_nothing_kept(self):
        before = self.sealed_once()
        self.hub.check_runs = lambda sha: before
        self.hub.writes.clear()
        with (
            mock.patch.object(self.hub, "run_artifact_texts", side_effect=OSError("cut off")),
            self.assertRaisesRegex(publisher.Refused, "kept"),
        ):
            self.seal_step()
        self.assertEqual(self.hub.writes, [])
        self.assertFalse((self.folder / "sealed").exists())

    def test_what_another_run_uploaded_under_this_name_is_no_kept_result(self):
        """A PR's own workflow can upload anything, and the attempt's ID is public."""
        name = self.seal_step()["artifact"]
        text = (self.folder / "sealed").read_text()
        forged = text.replace('"assessed"', '"model": "gpt-5", "assessed"', 1)
        self.hub.artifacts.append({"name": name, "text": forged, "run": 6002})
        self.assertIn("upload", self.seal_step())
        self.assertNotIn("gpt-5", (self.folder / "sealed").read_text())

    def test_a_kept_file_in_another_form_stops_the_job(self):
        name = self.seal_step()["artifact"]
        good = json.loads((self.folder / "sealed").read_text())
        for text in (
            "not JSON",
            "[]",
            json.dumps({**good, "result": {"findings": []}}),
        ):
            with self.subTest(text):
                self.hub.artifacts = [{"name": name, "text": text}]
                with self.assertRaisesRegex(publisher.Refused, "kept"):
                    self.seal_step()


class LaggingChecks(PublishJob):
    """GitHub's check list can miss a seal that was written just before it is read (#319)."""

    def setUp(self):
        super().setUp()
        self.waits = []
        clock = {"sleep": self.waits.append, "monotonic": lambda: sum(self.waits)}
        for name, fake in clock.items():
            patch = mock.patch.object(publisher.time, name, side_effect=fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_submission_that_never_appears_fails_without_timing_out_the_reviewer(self):
        for size, jump in product((1, 20), (16, -16, 0)):
            with self.subTest(comments=size, wall_minutes=jump):
                self.waits.clear()
                self.hub = assigned(author="claude")
                job = self.start_job(session_result({"attempt": "antigravity"}))
                self.hub.clock += timedelta(minutes=jump)  # No polling time has passed.
                others = [comment("unrelated", id=100 + i) for i in range(size)]

                def listing(number):
                    self.assertLess(sum(self.waits), 17 * 60, "Polled after the lookup deadline")
                    self.waits.append(1)  # Each listing takes one second of the job's budget.
                    return others

                self.hub.issue_comments = listing
                self.run_command(job, "wait", "result")
                self.assertEqual(sum(self.waits), 17 * 60, "Use elapsed time for the lookup")
                self.assertEqual(self.run_command(job, "seal", "result", "sealed"), {})
                shown = check(self.hub, "Antigravity")
                record = record_of(shown)
                self.assertEqual(record["status"], "failed")
                self.assertEqual(datetime.fromisoformat(record["captured_at"]), self.hub.clock)
                self.assertIn("GitHub did not list", shown["output"]["summary"])

    def test_a_lookup_that_returns_after_the_job_deadline_cannot_supply_a_result(self):
        self.hub = assigned(author="claude")
        body = session_result({"attempt": "antigravity"})
        job = self.start_job(body)

        def listing(number):
            self.waits.append(17 * 60 + 1)
            return [comment(body)]

        self.hub.issue_comments = listing
        with self.assertRaisesRegex(SystemExit, "deadline"):
            self.run_command(job, "wait", "result")
        self.assertFalse((self.folder / "result").exists())

    def test_the_job_interrupts_a_blocked_lookup(self):
        self.hub = assigned(author="claude")
        body = session_result({"attempt": "antigravity"})
        job = self.start_job(body)

        def blocked(number):
            threading.Event().wait(2)
            self.fail("The listing returned without being interrupted")

        self.hub.issue_comments = blocked
        with mock.patch.object(publisher, "LOOKUP_BUDGET", 0.1):
            with self.assertRaisesRegex(SystemExit, "deadline"):
                self.run_command(job, "wait", "result")
        self.assertFalse((self.folder / "result").exists())

    def wait_to_deadline(self, job, last_comment=None):
        # A backwards correction puts the 15-minute deadline at the end of the last sleep.
        self.hub.clock -= timedelta(seconds=125)

        def sleep(seconds):
            self.waits.append(seconds)
            self.hub.clock += timedelta(seconds=seconds)
            if last_comment and sum(self.waits) >= 17 * 60:
                self.hub.comments.append(last_comment)

        publisher.time.sleep.side_effect = sleep
        self.run_command(job, "wait", "result")

    def test_a_timely_result_can_appear_during_the_last_sleep(self):
        self.hub = assigned(author="claude")
        job = self.start_job("/start-review antigravity")
        at = "2030-01-01T12:14:59Z"
        body = session_result({"attempt": "antigravity"}, "P1")
        self.wait_to_deadline(job, comment(body, id=71, created_at=at, updated_at=at))
        self.assertIn("artifact", self.run_command(job, "seal", "result", "sealed"))
        sealed = json.loads((self.folder / "sealed").read_text())
        self.assertEqual(sealed["result"]["reference"], "issue_comment/71")

    @mock.patch.object(publisher, "MAX_RESULT", 100)
    def test_the_size_limit_applies_even_if_a_receipt_appears_in_the_last_sleep(self):
        for late in (False, True):
            with self.subTest(late=late):
                self.waits.clear()
                self.hub = assigned()
                job = self.start_job("@codex review this PR")
                if late:
                    self.wait_to_deadline(job, clean_receipt())
                else:
                    self.hub.comments.append(clean_receipt())
                    self.run_command(job, "wait", "result")
                self.assertEqual(self.run_command(job, "seal", "result", "sealed"), {})
                self.assertEqual(record_of(check(self.hub, "Codex"))["status"], "failed")

    def test_a_started_review_can_reach_its_deadline_during_the_last_sleep(self):
        self.hub = assigned(author="claude")
        job = self.start_job("/start-review antigravity")
        self.wait_to_deadline(job)
        self.assertEqual(self.run_command(job, "seal", "result", "sealed"), {})
        self.assertEqual(record_of(check(self.hub, "Antigravity"))["status"], "timed_out")

    def test_a_timeout_during_the_last_sleep_keeps_the_reason_for_exclusion(self):
        job = self.start_job("@codex review this PR")
        self.hub.comments.append(clean_receipt(sha=PUSHED))
        self.wait_to_deadline(job)
        self.assertEqual(self.run_command(job, "seal", "result", "sealed"), {})
        shown = check(self.hub, "Codex")
        self.assertEqual(record_of(shown)["status"], "timed_out")
        self.assertIn("`issue_comment/71`: it is for another revision", shown["output"]["summary"])

    def test_a_failed_listing_is_not_evidence_of_a_missing_submission(self):
        self.hub = assigned(author="claude")
        job = self.start_job(session_result({"attempt": "antigravity"}))
        self.hub.issue_comments = mock.Mock(side_effect=OSError("offline"))
        with self.assertRaisesRegex(SystemExit, "GitHub gave no usable answer"), redirect_stdout(
            io.StringIO()
        ):
            self.run_command(job, "wait", "result")
        self.assertEqual(sum(self.waits), 17 * 60)
        self.assertFalse((self.folder / "result").exists())

    def hide_seal(self, reviewer, reads):
        """Leave the seal of this review out of the next `reads` check lists."""
        real, left = self.hub.check_runs, [reads]

        def lagging(head_sha):
            runs = real(head_sha)
            if left[0]:
                left[0] -= 1
                run = next(run for run in runs if run["name"] == f"Review: {reviewer}")
                run["output"]["summary"] = SEALED.sub("", run["output"]["summary"])
            return runs

        self.hub.check_runs = lagging

    def test_a_seal_that_shows_late_still_releases_both_reviews_once(self):
        self.review("@claude review this PR", result("P2"))
        self.review("/start-review codex", result("P1"), lambda: self.hide_seal("Codex", 1))
        self.assertEqual(check(self.hub, "Claude")["conclusion"], "neutral")
        self.assertEqual(check(self.hub, "Codex")["conclusion"], "failure")
        self.assertEqual(len(posted(self.hub)), 2)

    def test_a_seal_that_never_shows_fails_the_job_and_says_what_to_do(self):
        self.review("@claude review this PR", result("P2"))
        log = io.StringIO()
        with self.assertRaises(publisher.Refused) as failure, redirect_stdout(log):
            self.review("/start-review codex", result("P1"), lambda: self.hide_seal("Codex", 999))
        self.assertIn("run this job again", str(failure.exception))
        self.assertIn("Codex", str(failure.exception))
        self.assertLessEqual(sum(self.waits), 70)
        self.assertRegex(log.getvalue(), r"Review: Claude .*in_progress.* sha256:[0-9a-f]{64}")
        self.assertRegex(log.getvalue(), r"Review: Codex .*in_progress.* no seal")
        self.assertNotIn(SECRET, log.getvalue() + str(failure.exception))
        self.assertEqual(posted(self.hub), [])

    def test_a_review_that_still_runs_keeps_the_sealed_one_private(self):
        publisher.start(self.hub, request(body="@codex review this PR"))
        log = io.StringIO()
        with redirect_stdout(log):
            self.review("@claude review this PR", result("P1"))
        self.assertEqual((posted(self.hub), self.waits), ([], []))
        self.assertEqual(check(self.hub, "Claude")["status"], "in_progress")
        self.assertRegex(log.getvalue(), r"Review: Codex .*in_progress.* no seal")
        self.assertNotIn(SECRET, log.getvalue())

    def test_a_review_that_ended_without_a_result_has_no_seal_to_wait_for(self):
        attempt = publisher.start(self.hub, request())
        publisher.seal(self.hub, 300, "claude", attempt, "not JSON")
        (self.folder / "event").write_text(json.dumps(request()))
        job = {"HEAD_SHA": attempt["head_sha"], "CHECK_RUN": str(attempt["check_run"])}
        self.run_command(job, "release")
        self.assertEqual((posted(self.hub), self.waits), ([], []))

    def test_a_push_while_the_job_looks_again_publishes_nothing(self):
        self.review("@claude review this PR", result("P2"))

        def push(_):
            self.hub.pull["head"]["sha"] = "c" * 40

        publisher.time.sleep.side_effect = push
        with self.assertRaisesRegex(publisher.Refused, "newer commit"):
            self.review("/start-review codex", result("P1"), lambda: self.hide_seal("Codex", 1))
        self.assertEqual(posted(self.hub), [])


if __name__ == "__main__":
    unittest.main()
