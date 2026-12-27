"""The #235 review-attempt contract, seen only through its write and read functions."""

import json
import unittest
from pathlib import Path

from review_attempts import InvalidRecord, read_jsonl, write_jsonl

EXAMPLE = (Path(__file__).parent / "examples" / "review-attempts.v1.jsonl").read_text(
    encoding="utf-8"
)


class RoundTrip(unittest.TestCase):
    def test_example_keeps_ids_times_and_unknown_apart_from_zero(self):
        timed_out, retry = read_jsonl(EXAMPLE)

        self.assertEqual(
            timed_out["attempt_id"], "00000000-0000-4000-8000-0000000000a1"
        )
        self.assertEqual(timed_out["started_at"], "2030-01-01T12:00:00Z")
        self.assertEqual(timed_out["captured_at"], "2030-01-01T12:15:01.250Z")
        self.assertIsNone(timed_out["major_findings"])
        self.assertIsNone(timed_out["input_tokens"])

        self.assertEqual(retry["retry_of"], timed_out["attempt_id"])
        self.assertEqual(retry["attempt_number"], 2)
        self.assertIs(retry["reviewer_contributed"], False)
        self.assertEqual(retry["major_findings"], 0)
        self.assertIs(type(retry["major_findings"]), int)

        self.assertEqual(write_jsonl([timed_out, retry]), EXAMPLE)


class Rejection(unittest.TestCase):
    def assert_rejected(self, records, message):
        """Both directions refuse the whole batch, with exactly this message."""
        text = "".join(json.dumps(record) + "\n" for record in records)
        for call, value in ((write_jsonl, records), (read_jsonl, text)):
            with self.assertRaises(InvalidRecord) as caught:
                call(value)
            self.assertEqual(str(caught.exception), message)

    def assert_field_rejected(self, field, *values):
        for value in values:
            with self.subTest(field=field, value=value):
                first, retry = read_jsonl(EXAMPLE)
                retry[field] = value
                self.assert_rejected([first, retry], f"line 2: invalid {field}")

    def test_ids_must_be_lowercase_random_uuids(self):
        for field in ("event_id", "assignment_id", "attempt_id"):
            self.assert_field_rejected(
                field,
                None,
                7,
                "",
                "attempt-2",
                "00000000-0000-4000-8000-0000000000AB",
                "00000000-0000-1000-8000-0000000000a2",
            )

    def test_times_must_be_real_utc_moments(self):
        for field in (
            "captured_at",
            "expires_at",
            "started_at",
            "ended_at",
            "quota_resets_at",
        ):
            self.assert_field_rejected(
                field,
                1893500000,
                "2030-01-01",
                "2030-02-30T12:00:00Z",
                "2030-01-01T24:00:00Z",
                "2030-01-01T12:00:00",
                "2030-01-01T20:00:00+08:00",
            )

    def test_revision_must_be_a_full_commit_id(self):
        self.assert_field_rejected("head_sha", None, "0123456", "main", "A" * 40)

    def test_deadline_counts_from_the_original_capture(self):
        self.assert_field_rejected(
            "expires_at",
            None,
            "2030-01-01T12:26:02Z",
            "2030-01-31T12:26:02.000001Z",
        )
        first, retry = read_jsonl(EXAMPLE)
        retry["classification"] = "sanitized_history"
        self.assert_rejected([first, retry], "line 2: invalid expires_at")
        retry["expires_at"] = None
        self.assertEqual(read_jsonl(write_jsonl([first, retry])), [first, retry])

    def test_an_attempt_cannot_end_before_it_starts_or_while_pending(self):
        self.assert_field_rejected("ended_at", "2030-01-01T12:19:59Z")
        first, _ = read_jsonl(EXAMPLE)
        first["status"] = "pending"
        self.assert_rejected([first], "line 1: invalid ended_at")

    def test_assignment_names_one_known_non_author_on_this_repository(self):
        self.assert_field_rejected("reviewer", None, "Claude", "human", "coderabbit")
        self.assert_field_rejected("reviewer", "codex")  # also the primary author
        self.assert_field_rejected("primary_author", "someone", "")
        self.assert_field_rejected("repository", None, "someone/else")
        for field in ("milestone", "pull_request"):
            self.assert_field_rejected(field, 0, -1, True, 1.0, "183")
        self.assert_field_rejected("pull_request", None)
        self.assert_field_rejected("issue", 0, True, "183")

    def test_a_pr_without_a_milestone_is_unknown(self):
        first, _ = read_jsonl(EXAMPLE)
        first["milestone"] = None
        self.assertEqual(read_jsonl(write_jsonl([first])), [first])

    def test_every_other_field_takes_only_its_own_values(self):
        for field in ("schema_version", "event_type", "classification", "trigger"):
            self.assert_field_rejected(field, None, 2, True, "other", [], {})
        for field in ("environment", "subscription_basis", "status"):
            self.assert_field_rejected(field, 1, "other", [], {})
        self.assert_field_rejected("status", None)
        self.assert_field_rejected("model", "claude", "sk-example", "gpt-5 leaked")
        self.assert_field_rejected("execution_ref", "1002", "workflow_run/1?x=y")
        self.assert_field_rejected("session_id", "session-1", "session_a/b", "secret")
        self.assert_field_rejected("operator_id", "kuangche")

    def test_contributor_overlap_is_yes_no_or_unknown(self):
        self.assert_field_rejected("reviewer_contributed", 0, 1, "false", [])
        first, _ = read_jsonl(EXAMPLE)
        for known in (True, False, None):
            record = {**first, "reviewer_contributed": known}
            record["provenance"]["reviewer_contributed"].update(
                assurance="unknown" if known is None else "declared", declared=known
            )
            self.assertEqual(read_jsonl(write_jsonl([record])), [record])

    def test_an_exhausted_allowance_is_not_an_outage(self):
        first, _ = read_jsonl(EXAMPLE)
        for status in ("quota_exhausted", "unavailable"):
            record = {**first, "status": status}
            self.assertEqual(read_jsonl(write_jsonl([record])), [record])

    def test_a_retry_names_the_attempt_before_it(self):
        self.assert_field_rejected("attempt_number", None, 0, True, 1.0)
        self.assert_field_rejected(
            "retry_of",
            None,  # attempt 2 must name what it retries
            "00000000-0000-4000-8000-0000000000a2",  # itself
        )
        first, _ = read_jsonl(EXAMPLE)
        first["retry_of"] = "00000000-0000-4000-8000-0000000000a0"
        self.assert_rejected([first], "line 1: invalid retry_of")

    def test_records_in_one_file_agree_with_each_other(self):
        first, retry = read_jsonl(EXAMPLE)
        self.assert_rejected([first, first], "line 2: repeated event_id")
        self.assert_rejected(
            [first, {**retry, "attempt_number": 3}], "line 2: invalid retry_of"
        )
        self.assert_rejected(
            [first, {**retry, "head_sha": "f" * 40}],
            "line 2: conflicting assignment_id",
        )
        self.assert_rejected(
            [first, {**retry, "attempt_id": first["attempt_id"], "retry_of": None}],
            "line 2: invalid retry_of",
        )
        self.assert_rejected(
            [
                first,
                {
                    **first,
                    "event_id": retry["event_id"],
                    "attempt_number": 2,
                    "retry_of": retry["attempt_id"],
                },
            ],
            "line 2: conflicting attempt_id",
        )
        other = "00000000-0000-4000-8000-0000000000c2"
        self.assert_rejected(
            [first, {**retry, "assignment_id": other}], "line 2: invalid retry_of"
        )

    def test_a_retry_can_arrive_without_or_before_its_first_attempt(self):
        first, retry = read_jsonl(EXAMPLE)
        for records in ([retry], [retry, first]):
            self.assertEqual(read_jsonl(write_jsonl(records)), records)
        self.assert_rejected(
            [{**retry, "attempt_number": 3}, first], "line 1: invalid retry_of"
        )

    def test_one_attempt_can_be_recorded_pending_and_then_finished(self):
        first, _ = read_jsonl(EXAMPLE)
        pending = {
            **first,
            "event_id": "00000000-0000-4000-8000-0000000000e0",
            "status": "pending",
            "ended_at": None,
        }
        self.assertEqual(read_jsonl(write_jsonl([pending, first])), [pending, first])

    def assert_provenance_rejected(self, field, **changes):
        with self.subTest(field=field, changes=changes):
            first, retry = read_jsonl(EXAMPLE)
            retry["provenance"][field].update(changes)
            self.assert_rejected(
                [first, retry], f"line 2: invalid provenance of {field}"
            )

    def test_a_verified_value_names_its_method_reference_and_time(self):
        for missing in ("method", "reference", "verified_at"):
            self.assert_provenance_rejected("head_sha", **{missing: None})
        self.assert_provenance_rejected("head_sha", method="self_declared")
        self.assert_provenance_rejected("head_sha", reference="trust me")
        self.assert_provenance_rejected("head_sha", verified_at="yesterday")
        self.assert_provenance_rejected("head_sha", assurance="certain")

    def test_a_declaration_cannot_verify_itself(self):
        self.assert_provenance_rejected("model", assurance="verified")
        self.assert_provenance_rejected("model", method="github_api")
        self.assert_provenance_rejected("model", declared="gpt-5")
        self.assert_provenance_rejected("model", declared=None)

    def test_a_verified_value_cannot_hide_a_different_declaration(self):
        self.assert_provenance_rejected("status", declared="failed")
        self.assert_provenance_rejected("status", declared="free text")

    def test_a_dispute_keeps_both_the_declaration_and_the_evidence(self):
        first, retry = read_jsonl(EXAMPLE)
        retry["provenance"]["status"].update(assurance="disputed", declared="failed")
        records = [first, retry]
        self.assertEqual(read_jsonl(write_jsonl(records)), records)
        self.assert_provenance_rejected("status", assurance="disputed")
        self.assert_provenance_rejected(
            "status", assurance="disputed", declared="free text"
        )
        self.assert_provenance_rejected("status", assurance="disputed", declared=None)
        self.assert_provenance_rejected(
            "status", assurance="disputed", declared="failed", reference=None
        )

    def test_a_disputed_author_can_turn_out_to_be_the_reviewer(self):
        first, retry = read_jsonl(EXAMPLE)
        retry["primary_author"] = "claude"
        retry["provenance"]["primary_author"] = {
            "assurance": "disputed",
            "declared": "codex",
            "method": "owner_attestation",
            "reference": "issue_comment/2001",
            "verified_at": "2030-01-01T12:30:00Z",
        }
        self.assert_rejected([first, retry], "line 2: invalid reviewer_contributed")
        retry["reviewer_contributed"] = True
        retry["provenance"]["reviewer_contributed"]["declared"] = True
        records = [first, retry]
        self.assertEqual(read_jsonl(write_jsonl(records)), records)

    def test_unknown_and_missing_must_say_the_same_thing(self):
        first, retry = read_jsonl(EXAMPLE)
        retry["model"] = None
        self.assert_rejected([first, retry], "line 2: invalid provenance of model")
        self.assert_provenance_rejected("model", assurance="unknown", declared=None)
        evidence = {
            "method": "github_api",
            "reference": "issue_comment/2001",
            "verified_at": "2030-01-01T12:30:00Z",
        }
        for claim in (
            {"assurance": "verified", "declared": None, **evidence},
            {"assurance": "unknown", "declared": None, **evidence},
            {**retry["provenance"]["model"], "assurance": "unknown"},
        ):
            retry["provenance"]["model"] = claim
            self.assert_rejected([first, retry], "line 2: invalid provenance of model")

    def test_counts_are_null_or_whole_numbers(self):
        for field in (
            "major_findings",
            "minor_findings",
            "trivial_findings",
            "input_tokens",
            "cached_tokens",
            "output_tokens",
            "requests",
        ):
            self.assert_field_rejected(field, -1, 0.0, True, False, "0", "", 2**63)

    def test_a_missing_value_must_be_written_as_null(self):
        first, retry = read_jsonl(EXAMPLE)
        for field in retry:
            with self.subTest(field=field):
                partial = {key: retry[key] for key in retry if key != field}
                self.assert_rejected([first, partial], f"line 2: missing {field}")
        for field in retry["provenance"]:
            with self.subTest(provenance=field):
                partial = {k: v for k, v in retry["provenance"].items() if k != field}
                self.assert_rejected(
                    [first, {**retry, "provenance": partial}],
                    "line 2: invalid provenance",
                )
        self.assert_field_rejected("provenance", None, [], {}, "declared")

    def test_unknown_fields_are_refused_without_naming_them(self):
        first, retry = read_jsonl(EXAMPLE)
        self.assert_rejected(
            [first, {**retry, "prompt": "secret"}], "line 2: unknown field"
        )
        retry["provenance"]["prompt"] = "secret"
        self.assert_rejected([first, retry], "line 2: invalid provenance")
        self.assert_provenance_rejected("model", prompt="secret")

    def assert_unreadable(self, text, message):
        with self.assertRaises(InvalidRecord) as caught:
            read_jsonl(text)
        self.assertEqual(str(caught.exception), message)
        # A traceback or a log of the error must not carry the input either.
        self.assertIsNone(caught.exception.__context__)

    def test_a_damaged_file_is_refused_whole(self):
        first = EXAMPLE.splitlines(keepends=True)[0]
        self.assert_unreadable("", "no records")
        self.assert_unreadable(EXAMPLE[:-1], "line 2: cut off")
        self.assert_unreadable(first + first[:200], "line 2: cut off")
        for line in ("", "secret", "[]", "null", "NaN", "[" * 200_000, "9" * 5000):
            self.assert_unreadable(first + line + "\n", "line 2: not a JSON object")

    def test_a_repeated_key_cannot_replace_a_value(self):
        line = EXAMPLE.splitlines(keepends=True)[0]
        self.assert_unreadable(
            line.replace("{", '{"status":"completed",', 1), "line 1: repeated key"
        )

    def test_values_json_cannot_hold_are_refused_when_writing(self):
        first, _ = read_jsonl(EXAMPLE)
        loop = []
        loop.append(loop)
        for value in (object(), {1, 2}, b"secret", loop, {(1, 2): 3}):
            with self.assertRaises(InvalidRecord) as caught:
                write_jsonl([{**first, "model": value}])
            self.assertEqual(str(caught.exception), "line 1: not JSON")
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(InvalidRecord):
            write_jsonl([])

    def test_an_open_dispute_can_leave_the_value_unknown(self):
        first, retry = read_jsonl(EXAMPLE)
        retry["primary_author"] = None
        retry["provenance"]["primary_author"].update(
            assurance="disputed",
            method="github_api",
            reference="issue_comment/2001",
            verified_at="2030-01-01T12:30:00Z",
        )
        records = [first, retry]
        self.assertEqual(read_jsonl(write_jsonl(records)), records)

    def test_a_mismatched_receipt_stays_on_file_as_a_dispute(self):
        first, retry = read_jsonl(EXAMPLE)
        evidence = {
            "assurance": "disputed",
            "method": "github_api",
            "reference": "pull_request_review/3001",
            "verified_at": "2030-01-01T12:30:00Z",
        }
        for field, claimed, actual in (
            ("head_sha", "a" * 40, retry["head_sha"]),
            ("head_sha", retry["head_sha"], "a" * 40),
            ("reviewer", "claude", None),
            ("reviewer", "claude", "antigravity"),
        ):
            with self.subTest(field=field, actual=actual):
                receipt = {
                    **retry,
                    field: actual,
                    "provenance": {
                        **retry["provenance"],
                        field: {**evidence, "declared": claimed},
                    },
                }
                for records in ([first, receipt], [receipt, first]):
                    self.assertEqual(read_jsonl(write_jsonl(records)), records)

    def test_a_receipt_that_fits_no_known_attempt_is_ambiguous(self):
        first, retry = read_jsonl(EXAMPLE)
        retry.update(attempt_number=None, retry_of=None)
        self.assert_rejected([first, retry], "line 2: invalid attempt_number")
        retry["status"] = "ambiguous"
        retry["provenance"]["status"]["declared"] = None
        self.assert_rejected(
            [first, {**retry, "retry_of": first["attempt_id"]}],
            "line 2: invalid retry_of",
        )
        later = {
            **first,
            "event_id": "00000000-0000-4000-8000-0000000000e3",
            "attempt_id": "00000000-0000-4000-8000-0000000000a3",
            "attempt_number": 3,
            "retry_of": retry["attempt_id"],
        }
        records = [first, retry, later]
        self.assertEqual(read_jsonl(write_jsonl(records)), records)

    def test_original_ids_references_and_models_are_kept(self):
        first, _ = read_jsonl(EXAMPLE)
        for field, values in {
            "session_id": (
                "session_01ExampleExampleExample1",
                "01890000-0000-7000-8000-000000000001",
            ),
            "execution_ref": ("pull_request/901", "commit/" + "a" * 40),
        }.items():
            for value in values:
                record = {**first, field: value}
                self.assertEqual(read_jsonl(write_jsonl([record])), [record])
        for model in (
            "claude-opus-5-6[1m]",
            "gemini-3-pro",
            "codex-1",
            "o3",
            "o4-mini",
        ):
            record = {**first, "model": model}
            record["provenance"]["model"].update(assurance="declared", declared=model)
            self.assertEqual(read_jsonl(write_jsonl([record])), [record])

    def test_a_disputed_reviewer_can_turn_out_to_be_the_author(self):
        first, _ = read_jsonl(EXAMPLE)
        first.update(reviewer="codex", reviewer_contributed=True)
        first["provenance"]["reviewer_contributed"]["declared"] = True
        self.assert_rejected([first], "line 1: invalid reviewer")
        first["provenance"]["reviewer"].update(assurance="disputed", declared="claude")
        self.assertEqual(read_jsonl(write_jsonl([first])), [first])

    def test_each_shared_identity_field_must_match(self):
        first, retry = read_jsonl(EXAMPLE)
        other_id = "00000000-0000-4000-8000-0000000000f1"
        for key, field, value in (
            ("assignment_id", "pull_request", 902),
            ("assignment_id", "head_sha", "f" * 40),
            ("assignment_id", "reviewer", "antigravity"),
            ("attempt_id", "assignment_id", other_id),
            ("attempt_id", "attempt_number", 3),
            ("attempt_id", "retry_of", other_id),
        ):
            with self.subTest(field=field):
                # Without the first attempt, no other rule can catch the change.
                again = {**retry, "event_id": first["event_id"], field: value}
                self.assert_rejected([retry, again], f"line 2: conflicting {key}")

    def test_times_are_compared_as_moments_not_text(self):
        first, _ = read_jsonl(EXAMPLE)
        for ended in ("2030-01-01T12:00:00Z", "2030-01-01T12:00:00.250Z"):
            record = {**first, "ended_at": ended}
            self.assertEqual(read_jsonl(write_jsonl([record])), [record])

    def test_every_documented_value_is_accepted(self):
        first, _ = read_jsonl(EXAMPLE)
        some_id = "00000000-0000-4000-8000-0000000000f2"
        for field, values in {
            "issue": (None,),
            "primary_author": ("codex", "antigravity", "human"),
            "trigger": ("automatic", "owner_started"),
            "environment": ("github_actions", "cloud_session", "local", None),
            "subscription_basis": ("included", "not_included"),
            "operator_id": (some_id,),
            "quota_resets_at": ("2030-01-02T00:00:00Z",),
            "started_at": (None,),
            "status": (
                "completed",
                "timed_out",
                "quota_exhausted",
                "unavailable",
                "failed",
                "ambiguous",
                "superseded",
            ),
            "execution_ref": (
                "workflow_run/1",
                "check_run/1",
                "pull_request/1",
                "pull_request_review/1",
                "issue_comment/1",
                None,
            ),
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    record = json.loads(json.dumps({**first, field: value}))
                    if field in ("primary_author", "subscription_basis"):
                        record["provenance"][field]["declared"] = value
                    self.assertEqual(read_jsonl(write_jsonl([record])), [record])
        for method in ("github_api", "provider_receipt", "owner_attestation"):
            record = json.loads(json.dumps(first))
            record["provenance"]["status"]["method"] = method
            self.assertEqual(read_jsonl(write_jsonl([record])), [record])


if __name__ == "__main__":
    unittest.main()
