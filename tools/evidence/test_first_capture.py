"""Offline examples for M5 #234. Use fabricated inputs only."""

import base64
import gzip
import io
import logging
import secrets
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime

from first_capture import capture

NOW = datetime(2030, 1, 1, 12, tzinfo=UTC)


def marker():
    return "synthetic-" + secrets.token_hex(16)


def example():
    return {
        "schema_version": 1,
        "event_id": "00000000-0000-4000-8000-000000000234",
        "captured_at": "2030-01-01T12:00:00Z",
        "expires_at": "2030-01-31T12:00:00Z",
        "classification": "operational_metadata",
        "event_type": "review_attempt",
        "provenance": "declared",
        "outcome": "pending",
        "retry_count": 0,
        "tokens": None,
    }


class FirstCapture(unittest.TestCase):
    def setUp(self):
        self.writes = []

    def test_safe_metadata_without_consent_preserves_unknown_and_zero(self):
        self.assertTrue(capture([example()], now=NOW, emit=self.writes.append))
        self.assertEqual(self.writes, [[example()]])

    def test_unapproved_prompt_in_first_record_is_silent(self):
        self.assert_rejected([dict(example(), prompt=marker())])

    def assert_rejected(self, batch, *, now=NOW):
        output = io.StringIO()
        # A positive control verifies log capture. Only compare counts so a
        # regression cannot put the marker into an assertion failure.
        with (
            redirect_stdout(output),
            redirect_stderr(output),
            self.assertLogs(level=1) as logs,
        ):
            logging.getLogger(__name__).info("control")
            accepted = capture(batch, now=now, emit=self.writes.append)
        self.assertEqual(len(logs.records), 1)
        self.assertTrue(accepted is False, "missing rejection")
        self.assertEqual(len(self.writes), 0, "rejected data reached the destination")
        self.assertEqual(
            len(output.getvalue()), 0, "rejected data produced console output"
        )

    def test_allowlisted_names_cannot_carry_sensitive_values(self):
        for key in example():
            with self.subTest(field=key):
                self.assert_rejected([{**example(), key: marker()}])

    def test_expiry_uses_the_original_capture_clock(self):
        self.assert_rejected([example()], now=datetime(2030, 1, 31, 12, tzinfo=UTC))
        self.assert_rejected([dict(example(), expires_at="2030-01-31T12:00:01Z")])
        self.assert_rejected([dict(example(), captured_at="2030-01-01T12:00:01Z")])

    def test_bad_envelopes_never_commit_a_prefix(self):
        for invalid in (
            [],
            None,
            [None],
            [example(), []],
            [example(), {"prompt": "secret"}],
        ):
            self.assert_rejected(invalid)

    def test_bound_counts_and_do_not_treat_flags_as_counts(self):
        for invalid in (True, -1, 0.0, 2**64, [], {}):
            self.assert_rejected([dict(example(), retry_count=invalid)])
            self.assert_rejected([dict(example(), tokens=invalid)])

    def test_cannot_relabel_or_hide_protected_data(self):
        class Label(str):
            pass

        self.assert_rejected([dict(example(), outcome=Label("pending"))])
        self.assert_rejected([dict(example(), provenance="verified")])
        self.assert_rejected([dict(example(), classification="diagnostics")])

    def test_type_equality_cannot_smuggle_extra_attributes(self):
        class Impersonator(type):
            def __eq__(cls, other):
                return other is str

        class Label(str, metaclass=Impersonator):
            pass

        outcome = Label("pending")
        outcome.payload = marker()
        self.assert_rejected([dict(example(), outcome=outcome)])

    def test_unknown_clock_fails_closed(self):
        for unknown in (None, NOW.replace(tzinfo=None)):
            self.assert_rejected([example()], now=unknown)

    def test_offline_or_unverified_consent_never_opens_a_content_channel(self):
        for claim in ("offline", "expired", "revoked", "wrong-scope", "self-approved"):
            self.assert_rejected([dict(example(), approval=claim, prompt=marker())])
            self.assert_rejected([dict(example(), approval=claim)])
        self.assertTrue(capture([example()], now=NOW, emit=self.writes.append))
        self.assertEqual(self.writes, [[example()]])

    def test_hidden_content_rejects_the_whole_batch(self):
        sensitive = marker()
        encoded = base64.b64encode(gzip.compress(sensitive.encode())).decode()
        for extra in (
            {"span": {"events": [{"authorization": sensitive}]}},
            {"outcome": {"token": sensitive}},
            {"outcome": encoded},
            {"diagnostics": encoded},
            {sensitive: None},
            {"filename": "private.txt"},
            {"cookie": sensitive, "approval": "verified"},
        ):
            self.assert_rejected([example(), {**example(), **extra}])

    def test_missing_required_metadata_or_invalid_calendar_date(self):
        for key in example().keys() - {"tokens"}:
            record = example()
            del record[key]
            self.assert_rejected([record])
        self.assert_rejected([dict(example(), captured_at="2030-02-30T12:00:00Z")])
        self.assert_rejected([dict(example(), captured_at="2030-01-01T12:00:00")])

    def test_sanitized_batch_is_a_snapshot_with_optional_counts(self):
        first = example()
        del first["tokens"]
        second = dict(
            example(), event_id="00000000-0000-4000-8000-000000000235", tokens=0
        )
        expected = [first.copy(), second.copy()]
        self.assertTrue(capture([first, second], now=NOW, emit=self.writes.append))
        first["prompt"] = marker()
        self.assertTrue(
            self.writes == [expected], "a later change affected the captured batch"
        )

    def test_destination_failure_cannot_report_success(self):
        def fail(_batch):
            raise OSError("synthetic write failure")

        with self.assertRaises(OSError):
            capture([example()], now=NOW, emit=fail)

    def test_rejected_content_is_never_requested_or_formatted(self):
        class Protected:
            def __call__(self):
                raise AssertionError("read protected content")

            def __repr__(self):
                raise AssertionError("formatted protected content")

        self.assert_rejected([dict(example(), prompt=Protected())])
        self.assert_rejected([dict(example(), outcome=Protected())])

    def test_earlier_deadline_wins(self):
        record = dict(example(), expires_at="2030-01-01T12:00:01Z")
        self.assertTrue(capture([record], now=NOW, emit=self.writes.append))
        self.assertEqual(self.writes, [[record]])
        self.writes.clear()
        self.assert_rejected([record], now=datetime(2030, 1, 1, 12, 0, 1, tzinfo=UTC))
