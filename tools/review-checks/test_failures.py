"""Failures and quota limits end an attempt with their cause, and start nothing (#240)."""

import json
import unittest
from datetime import timedelta

from assign import assign
from attempts import record_of
from claude_result import result_of
from publisher import Refused, collect, seal, start
from test_publisher import assigned, check, request, result, submit
from test_receipts import CODEX, clean_receipt, finish


def ask_codex(hub=None):
    hub = hub or assigned()
    return hub, start(hub, request(body="@codex review this PR"))


def bot_says(body, at="2030-01-01T12:01:00Z"):
    return {**clean_receipt(75, at=at), "body": body, "user": CODEX}


QUOTA = "You have reached your Codex usage limits for code reviews. You can see your limits."


class Deadline(unittest.TestCase):
    def test_an_unstarted_check_never_times_out(self):
        hub = assigned()
        hub.clock += timedelta(days=3)
        assign(hub, 300)
        self.assertEqual(hub.writes, [])
        self.assertEqual(check(hub, "Codex")["status"], "queued")

    def test_the_15_minutes_start_with_the_owners_request(self):
        hub, attempt = ask_codex()
        hub.clock += timedelta(minutes=14, seconds=54)  # 14:59 after the request
        self.assertIsNone(collect(hub, 300, "codex", attempt))
        hub.clock += timedelta(seconds=1)
        self.assertEqual(finish(hub, "codex", attempt)["status"], "timed_out")
        run = check(hub, "Codex")
        self.assertEqual((run["conclusion"], run["output"]["title"]), ("failure", "Timed out"))

    def test_a_working_comment_does_not_stop_the_clock(self):
        hub, attempt = ask_codex()
        hub.comments.append(bot_says("Codex Review Summary: In progress"))
        hub.clock += timedelta(minutes=15)
        self.assertEqual(finish(hub, "codex", attempt)["status"], "timed_out")

    def test_a_result_after_the_deadline_does_not_count(self):
        hub, attempt = ask_codex()
        hub.comments.append(clean_receipt(at="2030-01-01T12:15:01Z"))
        hub.clock += timedelta(minutes=16)
        self.assertEqual(finish(hub, "codex", attempt)["status"], "timed_out")
        self.assertIn("after the deadline", check(hub, "Codex")["output"]["summary"])
        # The owner can still settle on it, with an attempt of its own.
        accept = start(hub, request(body="/accept-review codex issue_comment/71"))
        self.assertIsNotNone(seal(hub, 300, "codex", accept, collect(hub, 300, "codex", accept)))

        hub = assigned()
        attempt = start(hub, request())
        hub.clock += timedelta(minutes=15)
        self.assertIsNone(seal(hub, 300, "claude", attempt, result()))
        self.assertEqual(record_of(check(hub, "Claude"))["status"], "timed_out")

    def test_a_claude_review_that_ended_in_time_counts_when_published_later(self):
        for ended, counts in (
            ("12:14:50", True),
            ("12:14:59.999999", True),
            ("12:15:00", False),
            ("12:15:00.250", False),  # as text, this sorts before the deadline (#422)
            ("12:15:01", False),
        ):
            with self.subTest(ended):
                hub = assigned()
                attempt = start(hub, request())
                hub.clock += timedelta(minutes=16)
                given = {**json.loads(result()), "ended_at": f"2030-01-01T{ended}Z"}
                sealed = seal(hub, 300, "claude", attempt, json.dumps(given))
                self.assertEqual(sealed is not None, counts)

    def test_the_end_stays_between_the_request_and_now_at_any_precision(self):
        now = "2030-01-01T12:05:05Z"
        for given, kept in (
            ("2030-01-01T11:59:59.900Z", "2030-01-01T12:00:00Z"),
            ("2030-01-01T12:00:00.250Z", "2030-01-01T12:00:00.250Z"),
            ("2030-01-01T12:05:04.999Z", "2030-01-01T12:05:04.999Z"),
            ("2030-01-01T12:05:05.100Z", now),
            ("2030-01-01T12:05:06Z", now),
        ):
            with self.subTest(given):
                hub = assigned()
                attempt = start(hub, request())
                hub.clock += timedelta(minutes=5)
                text = json.dumps({**json.loads(result()), "ended_at": given})
                sealed = seal(hub, 300, "claude", attempt, text)
                self.assertEqual(json.loads(sealed.text)["ended_at"], kept)

    def test_publishing_an_hour_later_changes_neither_the_time_nor_the_cause(self):
        for given, status in ((result(), "completed"), ('{"error": "failed"}', "failed")):
            with self.subTest(status):
                hub = assigned()
                attempt = start(hub, request())
                hub.clock += timedelta(hours=1)
                late = json.dumps({**json.loads(given), "ended_at": "2030-01-01T12:05:00Z"})
                if sealed := seal(hub, 300, "claude", attempt, late):
                    self.assertEqual(json.loads(sealed.text)["ended_at"], "2030-01-01T12:05:00Z")
                else:
                    record = record_of(check(hub, "Claude"))
                    self.assertEqual(record["status"], status)
                    self.assertEqual(record["ended_at"], "2030-01-01T12:05:00Z")

    def test_a_result_that_is_there_at_the_deadline_still_counts(self):
        hub, attempt = ask_codex()
        hub.comments.append(clean_receipt(at="2030-01-01T12:14:00Z"))
        hub.clock += timedelta(minutes=16)
        self.assertIsNotNone(seal(hub, 300, "codex", attempt, collect(hub, 300, "codex", attempt)))

    def test_a_claude_run_without_a_result_after_15_minutes_timed_out(self):
        for minutes, status in ((3, "failed"), (15, "timed_out")):
            with self.subTest(minutes):
                hub = assigned()
                attempt = start(hub, request())
                hub.clock += timedelta(minutes=minutes)
                seal(hub, 300, "claude", attempt, None)
                self.assertEqual(record_of(check(hub, "Claude"))["status"], status)

    def test_an_attempt_whose_runner_died_can_be_replaced(self):
        hub, dead = ask_codex()
        hub.clock += timedelta(minutes=20)
        with self.assertRaises(Refused):  # its publish job could still be running
            start(hub, request(body="@codex review"))
        hub.clock += timedelta(minutes=10)
        new = start(hub, request(body="@codex review"))
        old, current = [record_of(r) for r in hub.runs if r["name"] == "Review: Codex"]
        self.assertEqual((old["attempt_id"], old["status"]), (dead["attempt"], "timed_out"))
        self.assertEqual((current["attempt_id"], current["status"]), (new["attempt"], "pending"))
        self.assertEqual(current["retry_of"], dead["attempt"])

    def test_a_dead_attempt_stays_as_it_is_when_the_new_one_is_refused(self):
        hub, _ = ask_codex()
        hub.clock += timedelta(minutes=30)
        hub.pull["body"] = "no disclosure"
        hub.writes.clear()
        with self.assertRaises(Refused):
            start(hub, request(body="@codex review"))
        self.assertEqual(hub.writes, [])

    def test_a_sealed_review_does_not_expire(self):
        hub = assigned()
        submit(hub, "claude", result())
        hub.clock += timedelta(hours=5)
        with self.assertRaises(Refused):
            start(hub, request())


class CodexAnswersWithAProblem(unittest.TestCase):
    def test_exhausted_quota_is_neutral_and_incomplete(self):
        hub, attempt = ask_codex()
        hub.comments.append(bot_says(QUOTA))
        record = finish(hub, "codex", attempt)
        self.assertEqual(record["status"], "quota_exhausted")
        self.assertEqual(record["execution_ref"], "issue_comment/75")
        self.assertIsNone(record["major_findings"])
        run = check(hub, "Codex")
        self.assertEqual(run["conclusion"], "neutral")
        self.assertIn("incomplete", run["output"]["title"])
        self.assertIn("reset time is not known", run["output"]["summary"])

    def test_an_outage_is_a_failure_with_its_cause(self):
        hub, attempt = ask_codex()
        hub.comments.append(bot_says("Codex Review: Something went wrong. Try again later."))
        self.assertEqual(finish(hub, "codex", attempt)["status"], "unavailable")
        self.assertEqual(check(hub, "Codex")["conclusion"], "failure")

    def test_the_same_words_from_before_or_from_others_count_for_nothing(self):
        for said in (
            bot_says(QUOTA, at="2030-01-01T11:00:00Z"),
            {**bot_says(QUOTA), "user": {"login": "x", "type": "User"}},
        ):
            hub, attempt = ask_codex()
            hub.comments.append(said)
            self.assertIsNone(collect(hub, 300, "codex", attempt))

    def test_a_retry_after_an_answered_failure_is_not_ambiguous(self):
        hub, attempt = ask_codex()
        hub.comments.append(bot_says(QUOTA))
        finish(hub, "codex", attempt)
        later = "2030-01-01T18:00:00Z"
        hub.clock += timedelta(hours=6)
        retry = start(hub, request(body="@codex review", created_at=later, updated_at=later))
        self.assertIsNone(collect(hub, 300, "codex", retry))
        hub.comments.append(clean_receipt(at="2030-01-01T18:04:00Z"))
        finish(hub, "codex", retry)
        old, new = [record_of(r) for r in hub.runs if r["name"] == "Review: Codex"]
        self.assertEqual(old["status"], "quota_exhausted")
        self.assertEqual((new["attempt_number"], new["retry_of"]), (2, old["attempt_id"]))


class OwnerStops(unittest.TestCase):
    def stop(self, words, hub=None):
        hub = hub or assigned()
        hub.run_id = 7001  # each comment has its own workflow run
        self.assertEqual(start(hub, request(body=f"/stop-review {words}")), {})
        return hub, record_of(check(hub, "Codex"))

    def test_the_owner_reports_quota_with_its_reset(self):
        hub, attempt = ask_codex()
        hub, record = self.stop("codex quota 2030-01-02T08:00:00Z", hub)
        self.assertEqual(record["attempt_id"], attempt["attempt"])
        self.assertEqual(record["status"], "quota_exhausted")
        self.assertEqual(record["quota_resets_at"], "2030-01-02T08:00:00Z")
        self.assertEqual(record["provenance"]["status"]["method"], "owner_attestation")
        run = check(hub, "Codex")
        self.assertEqual(run["conclusion"], "neutral")
        self.assertIn("2030-01-02T08:00:00Z", run["output"]["summary"])
        self.assertEqual(hub.cancelled, [5001])

    def test_unclear_cover_is_recorded_as_a_blocker_before_any_start(self):
        hub, record = self.stop("codex unclear")
        run = check(hub, "Codex")
        self.assertEqual((run["conclusion"], record["status"]), ("failure", "failed"))
        self.assertIn("Blocked", run["output"]["title"])
        self.assertEqual(hub.cancelled, [])

    def test_outage_and_error(self):
        for word, status in (("outage", "unavailable"), ("error", "failed")):
            with self.subTest(word):
                hub, record = self.stop(f"codex {word}")
                self.assertEqual(record["status"], status)
                self.assertEqual(check(hub, "Codex")["conclusion"], "failure")

    def test_a_finished_or_sealed_review_cannot_be_stopped(self):
        hub = assigned()
        submit(hub, "codex", result())
        for _ in ("sealed", "released"):
            hub.writes.clear()
            with self.assertRaises(Refused):
                start(hub, request(body="/stop-review codex quota"))
            self.assertEqual(hub.writes, [])
            submit(hub, "claude", result()) if check(hub, "Claude")["status"] == "queued" else None

    def test_a_malformed_stop_does_nothing(self):
        for words in ("codex", "codex maybe", "codex quota tomorrow", "codex quota\nnow"):
            with self.subTest(words), self.assertRaises(Refused):
                start(assigned(), request(body=f"/stop-review {words}"))


INIT = {"type": "system", "subtype": "init", "model": "claude-opus-5-6", "session_id": "x"}
USAGE = {
    "input_tokens": 10,
    "cache_read_input_tokens": 4,
    "cache_creation_input_tokens": 1,
    "output_tokens": 5,
}


def ended(**fields):
    return {"type": "result", "subtype": "success", "is_error": False, "usage": USAGE, **fields}


def limit(status="rejected", **info):
    return {"type": "rate_limit_event", "rate_limit_info": {"status": status, **info}}


def failed_with(error):
    return {"type": "assistant", "error": error, "message": {"content": []}}


class ClaudeTranscript(unittest.TestCase):
    """What the Claude workflow hands to the publisher, from the action's own log."""

    def publish(self, *messages):
        hub = assigned()
        attempt = start(hub, request())
        given = result_of(json.dumps(messages))
        seal(hub, 300, "claude", attempt, json.dumps(given))
        return check(hub, "Claude"), record_of(check(hub, "Claude"))

    def test_a_finished_review_keeps_its_model_and_usage(self):
        found = result_of(
            json.dumps([INIT, limit("allowed"), ended(structured_output={"findings": []})])
        )
        self.assertEqual(
            found,
            {
                "findings": [],
                "model": "claude-opus-5-6",
                "input_tokens": 15,
                "cached_tokens": 4,
                "output_tokens": 5,
            },
        )

    def test_the_record_keeps_only_the_levels_claude_assessed(self):
        given = {"assessed": ["P0", "P1", "P2"], "findings": []}
        found = result_of(json.dumps([INIT, ended(structured_output=given)]))
        hub = assigned(author="codex")
        submit(hub, "claude", json.dumps(found))
        record = record_of(check(hub, "Claude"))
        self.assertEqual((record["minor_findings"], record["trivial_findings"]), (0, None))

    def test_a_missing_result_is_not_called_malformed(self):
        hub = assigned()
        seal(hub, 300, "claude", start(hub, request()), None)
        self.assertNotIn("can't be used", check(hub, "Claude")["output"]["summary"])
        run, _ = self.publish(INIT, ended(structured_output=json.loads(result("P1", path=None))))
        self.assertNotIn("can't be used", run["output"]["summary"])

    def test_a_claude_review_without_its_levels_is_refused_with_the_reason(self):
        for given, reason in (
            ({"findings": []}, "it doesn't say which levels it assessed"),
            ({"assessed": ["P0"], "findings": []}, "it has to assess at least P0 and P1"),
        ):
            with self.subTest(reason):
                run, record = self.publish(INIT, ended(structured_output=given))
                self.assertEqual(record["status"], "failed")
                self.assertIn(reason, run["output"]["summary"])

    def test_a_level_claude_reported_but_did_not_list_does_not_lose_the_review(self):
        given = {**json.loads(result("P2")), "assessed": ["P0", "P1"]}
        hub = assigned(author="codex")
        submit(hub, "claude", json.dumps(result_of(json.dumps([ended(structured_output=given)]))))
        record = record_of(check(hub, "Claude"))
        self.assertEqual((record["minor_findings"], record["trivial_findings"]), (1, None))

    def test_a_rejected_limit_is_quota_with_its_reset_time(self):
        run, record = self.publish(
            INIT, limit(resetsAt=1893531600), failed_with("rate_limit"), ended(is_error=True)
        )
        self.assertEqual(record["status"], "quota_exhausted")
        self.assertEqual(record["quota_resets_at"], "2030-01-01T21:00:00Z")
        self.assertEqual(run["conclusion"], "neutral")

    def test_a_provider_failure_is_an_outage(self):
        for error in ("overloaded", "server_error"):
            with self.subTest(error):
                run, record = self.publish(INIT, failed_with(error), ended(is_error=True))
                self.assertEqual((record["status"], run["conclusion"]), ("unavailable", "failure"))

    def test_an_error_that_was_overcome_does_not_hide_the_review(self):
        found = result_of(
            json.dumps([INIT, failed_with("overloaded"), ended(structured_output={"findings": []})])
        )
        self.assertEqual(found["findings"], [])

    def test_an_unknown_model_name_does_not_lose_the_review(self):
        init = {**INIT, "model": "Some Model"}
        found = result_of(json.dumps([init, ended(structured_output={"findings": []})]))
        self.assertNotIn("model", found)
        self.assertEqual(found["findings"], [])

    def test_a_run_on_paid_overage_does_not_count(self):
        run, record = self.publish(
            INIT,
            limit("allowed", isUsingOverage=True),
            ended(structured_output={"findings": []}),
        )
        self.assertEqual((record["status"], run["conclusion"]), ("failed", "failure"))
        self.assertEqual(record["subscription_basis"], "not_included")

    def test_odd_telemetry_does_not_lose_the_review(self):
        for usage in ({**USAGE, "output_tokens": -1}, {**USAGE, "input_tokens": "many"}):
            found = result_of(
                json.dumps([INIT, ended(usage=usage, structured_output={"findings": []})])
            )
            self.assertEqual(found["findings"], [])
            self.assertNotIn("output_tokens", found)
        _, record = self.publish(limit(resetsAt=1e300))
        self.assertEqual((record["status"], record["quota_resets_at"]), ("quota_exhausted", None))

    def test_a_finding_about_a_whole_file_does_not_lose_the_review(self):
        given = json.loads(result("P2", line=0))
        run, _ = self.publish(INIT, ended(structured_output=given))
        self.assertIsNotNone(run)
        self.assertIsNone(
            result_of(json.dumps([ended(structured_output=given)]))["findings"][0]["line"]
        )

    def test_paid_overage_is_reported_when_the_result_has_a_wrong_form_too(self):
        run, record = self.publish(
            limit("allowed", isUsingOverage=True),
            ended(structured_output={"findings": [{"priority": "P1"}]}),
        )
        self.assertEqual(run["output"]["title"], "Paid use is not allowed")
        self.assertEqual(record["subscription_basis"], "not_included")

    def test_paid_overage_is_reported_when_the_run_fails_too(self):
        run, record = self.publish(
            limit("allowed", isUsingOverage=True), failed_with("server_error")
        )
        self.assertEqual(run["output"]["title"], "Paid use is not allowed")
        self.assertEqual(record["subscription_basis"], "not_included")

    def test_anything_else_is_a_failed_run(self):
        for name, text in {
            "nothing": "",
            "not a list": "{}",
            "odd entries": '[1, null, {"type": "result"}]',
            "no output": json.dumps([INIT, ended()]),
            "an error result": json.dumps([INIT, ended(subtype="error_during_execution")]),
        }.items():
            with self.subTest(name):
                self.assertEqual(result_of(text), {"error": "failed"})


class NothingRetriesByItself(unittest.TestCase):
    def test_no_failure_reset_or_repeat_starts_another_attempt(self):
        hub, attempt = ask_codex()
        hub.comments.append(bot_says(QUOTA))
        finish(hub, "codex", attempt)
        hub.writes.clear()
        hub.clock += timedelta(days=8)
        assign(hub, 300)
        with self.assertRaises(Refused):
            finish(hub, "codex", attempt)
        self.assertEqual(hub.writes, [])


if __name__ == "__main__":
    unittest.main()
