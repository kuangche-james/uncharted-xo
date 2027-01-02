"""Archive a merged pull request's reviews from a fake GitHub (#239)."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import timedelta
from pathlib import Path

from archive import archive, main
from attempts import attempt_name, record_of
from publisher import Refused, collect, seal, start
from review_attempts import read_jsonl, write_jsonl
from test_publisher import HEAD, PUSHED, SECRET, assigned, check, keep_start, request, result, submit
from test_push import push
from test_receipts import clean_receipt, finding_receipt, finish


def begin(hub, body):
    return keep_start(hub, request(body=body))


def reviewed():
    """Claude timed out, then found two things. Codex was clean. A push, then all again."""
    hub = assigned()
    late = begin(hub, "@claude review")
    hub.clock += timedelta(minutes=15)
    seal(hub, 300, "claude", late, None)
    submit(hub, "claude", result("P1", "P3"))
    codex = begin(hub, "@codex review")
    hub.comments.append(clean_receipt())
    finish(hub, "codex", codex)
    return hub


def merged(hub):
    hub.pull.update(state="closed", merged=True)
    hub.writes.clear()
    return archive(hub, 300)


def start_artifact(hub, outcome):
    [artifact] = [a for a in hub.artifacts if a["name"] == attempt_name(outcome)]
    [pending] = read_jsonl(artifact["text"])
    return artifact, pending


class Archive(unittest.TestCase):
    def test_same_second_failure_and_retry_are_archived_in_lifecycle_order(self):
        hub = assigned(author="codex")
        submit(hub, text="not JSON")
        submit(hub)
        # Force each outcome's ID to sort before its start on the fixed GitHub clock.
        for run in hub.runs:
            outcome = record_of(run)
            artifact, pending = start_artifact(hub, outcome)
            suffix = f'-0000-4000-8000-{outcome["attempt_number"]:012d}'
            artifact["text"] = write_jsonl([dict(pending, event_id="ffffffff" + suffix)])
            output = run["output"]
            output["text"] = output["text"].replace(outcome["event_id"], "00000000" + suffix)

        files = merged(hub)

        self.assertEqual(files.problems, [])
        self.assertEqual(
            [(r["attempt_number"], r["status"]) for r in read_jsonl(files.attempts)],
            [(1, "pending"), (1, "failed"), (2, "pending"), (2, "completed")],
        )

    def test_distinct_starts_are_ambiguous_in_either_order_but_copies_agree(self):
        hub = assigned(author="codex")
        submit(hub, "claude", result("P1"))
        outcome = record_of(check(hub, "Claude"))
        artifact, pending = start_artifact(hub, outcome)
        other = dict(pending, event_id="aa000000-0000-4000-8000-000000000000")
        alternative = {**artifact, "text": write_jsonl([other])}
        for index in (0, len(hub.artifacts)):
            hub.artifacts.insert(index, alternative)
            files = merged(hub)
            self.assertEqual(files.problems, [f"ambiguous start for {outcome['attempt_id']}"])
            self.assertEqual(read_jsonl(files.attempts), [outcome])
            self.assertEqual(json.loads(files.findings)["severity_raw"], "P1")
            hub.artifacts.pop(index)
        hub.artifacts.append(artifact.copy())
        files = merged(hub)
        self.assertEqual(files.problems, [])
        self.assertCountEqual(read_jsonl(files.attempts), [pending, outcome])

    def test_conflicting_check_ids_still_keep_the_released_findings(self):
        hub = reviewed()
        claude = check(hub, "Claude")["output"]
        outcome = record_of(check(hub, "Claude"))
        other = record_of(check(hub, "Codex"))
        claude["text"] = claude["text"].replace(outcome["event_id"], other["event_id"])
        files = merged(hub)
        self.assertIn("Conflicting event", str(files.problems))
        self.assertEqual(len(files.findings.splitlines()), 2)

    def test_a_shared_start_id_cannot_displace_an_unambiguous_start(self):
        hub = reviewed()
        codex = record_of(check(hub, "Codex"))
        claude = record_of(check(hub, "Claude"))
        artifact, pending = start_artifact(hub, codex)
        _, other = start_artifact(hub, claude)
        conflict = dict(pending, event_id=other["event_id"])
        hub.artifacts.insert(0, {**artifact, "text": write_jsonl([conflict])})
        files = merged(hub)
        events = read_jsonl(files.attempts)
        self.assertIn(pending, events)
        self.assertNotIn(conflict, events)
        self.assertIn(claude, events)
        self.assertEqual(files.problems, [f"missing start artifact for {claude['attempt_id']}"])

    def test_an_unverifiable_stop_does_not_hide_the_released_retry(self):
        hub = assigned(author="codex")
        stop = request(body="/stop-review claude quota")
        start(hub, stop)
        stopped = record_of(check(hub, "Claude"))
        hub.comments.append({"id": 60, "body": "edited", "user": stop["comment"]["user"]})
        submit(hub, "claude", result("P1"))
        files = merged(hub)
        self.assertEqual(files.problems, [f"missing start artifact for {stopped['attempt_id']}"])
        self.assertIn(stopped, read_jsonl(files.attempts))
        self.assertEqual(json.loads(files.findings)["severity_raw"], "P1")

    def test_unreadable_comments_cannot_hide_a_waiting_stop_or_its_retry(self):
        hub = assigned(author="codex")
        stop = request(body="/stop-review claude quota")
        start(hub, stop)
        hub.comments.append(stop["comment"])
        submit(hub, "claude", result("P1"))
        command = stop["comment"]
        hub.comments[:0] = [
            None,
            {key: value for key, value in command.items() if key != "id"},
            dict(command, body=None),
            dict(command, id=float("nan")),
            dict(command, id=2**100),
        ]
        files = merged(hub)
        self.assertEqual(files.problems, ["unreadable comments at positions 1, 2, 3, 4, 5"])
        self.assertIn(record_of(check(hub, "Claude")), read_jsonl(files.attempts))
        self.assertEqual(json.loads(files.findings)["severity_raw"], "P1")

    def test_a_comment_without_its_authors_standing_blocks_credit_but_not_the_archive(self):
        """The one difference between the two rules for a readable comment (#500)."""
        hub = assigned("codex", author="antigravity")
        attempt = begin(hub, "@codex review")
        partial = clean_receipt()
        del partial["author_association"]
        hub.comments.append(partial)
        with redirect_stderr(io.StringIO()) as warnings:
            self.assertIsNone(collect(hub, 300, "codex", attempt))
        self.assertIn("unreadable issue comments at positions 2", warnings.getvalue())
        hub.comments.append(clean_receipt(72))
        with redirect_stderr(io.StringIO()):
            self.assertEqual(finish(hub, "codex", attempt)["execution_ref"], "issue_comment/72")
        self.assertEqual(merged(hub).problems, [])
        # What neither rule accepts is a gap for both.
        del partial["id"]
        self.assertEqual(merged(hub).problems, ["unreadable comments at positions 2"])

    def test_a_stop_in_the_same_second_keeps_the_uploaded_start(self):
        hub = assigned(author="codex")
        attempt = begin(hub, "/start-review claude")
        stop = request(id=61, body="/stop-review claude unclear")
        start(hub, stop)
        # The owner subsequently edited the start command.
        edited = request(body="/start-review claude", updated_at="2030-01-01T12:01:00Z")
        hub.comments.extend([edited["comment"], stop["comment"]])
        files = merged(hub)
        [pending] = read_jsonl(attempt["record"])
        self.assertCountEqual(read_jsonl(files.attempts), [pending, record_of(check(hub, "Claude"))])
        self.assertEqual(files.problems, [])
        hub.artifacts.clear()
        self.assertEqual(merged(hub).problems, [f"missing start artifact for {pending['attempt_id']}"])

    def test_a_retry_requires_a_start_for_the_same_attempt_and_predecessor(self):
        hub = reviewed()
        outcome = record_of(check(hub, "Claude"))
        other = record_of(check(hub, "Codex"))
        start, pending = start_artifact(hub, outcome)
        for field in ("attempt_id", "retry_of"):
            with self.subTest(field=field):
                start["text"] = write_jsonl([{**pending, field: other["attempt_id"]}])
                files = merged(hub)
                self.assertIn(outcome, read_jsonl(files.attempts))
                self.assertEqual(files.problems, [f"missing start artifact for {outcome['attempt_id']}"])

    def test_a_start_cannot_displace_a_check_event(self):
        hub = reviewed()
        outcomes = [record_of(run) for run in hub.runs]
        retry = record_of(check(hub, "Claude"))
        start, pending = start_artifact(hub, retry)
        for outcome in outcomes:
            with self.subTest(event=outcome["event_id"]):
                start["text"] = write_jsonl([{**pending, "event_id": outcome["event_id"]}])
                files = merged(hub)
                events = read_jsonl(files.attempts)
                self.assertCountEqual([e for e in events if e["status"] != "pending"], outcomes)
                self.assertEqual(files.problems, [f"missing start artifact for {retry['attempt_id']}"])

    def test_missing_start_reports_the_attempt_after_saving_its_outcome_and_findings(self):
        hub = assigned(author="codex")
        submit(hub, "claude", result("P1"))
        outcome = record_of(check(hub, "Claude"))
        hub.artifacts = [a for a in hub.artifacts if a["name"] != attempt_name(outcome)]
        hub.pull.update(state="closed", merged=True)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(SystemExit, f"missing start.*{outcome['attempt_id']}"):
                main(hub, 300, Path(folder))
            attempts = Path(folder, "pr-300.attempts.jsonl").read_text()
            self.assertEqual(read_jsonl(attempts), [outcome])
            self.assertEqual(json.loads(Path(folder, "pr-300.jsonl").read_text())["severity_raw"], "P1")

    def test_a_terminal_artifact_is_not_a_second_outcome(self):
        hub = reviewed()
        outcome = record_of(check(hub, "Codex"))
        start, pending = start_artifact(hub, outcome)
        start["text"] = write_jsonl([{**outcome, "event_id": pending["event_id"]}])
        files = merged(hub)
        events = [e for e in read_jsonl(files.attempts) if e["attempt_id"] == outcome["attempt_id"]]
        self.assertEqual(events, [outcome])
        self.assertEqual(files.problems, [f"missing start artifact for {outcome['attempt_id']}"])

    def test_a_foreign_or_expiring_start_cannot_hide_the_matching_start(self):
        hub = reviewed()
        outcome = record_of(check(hub, "Codex"))
        start, pending = start_artifact(hub, outcome)
        misplaced = {**pending, "pull_request": 301}
        temporary = dict(pending, classification="operational_metadata", expires_at="2030-01-02T00:00:00Z")
        hub.artifacts[:0] = [{**start, "text": write_jsonl([e])} for e in (misplaced, temporary)]
        files = merged(hub)
        events = [e for e in read_jsonl(files.attempts) if e["attempt_id"] == outcome["attempt_id"]]
        self.assertCountEqual(events, [pending, outcome])
        self.assertEqual(files.problems, [])

    def test_every_attempt_keeps_its_ids_and_times(self):
        hub = reviewed()
        on_github = [record_of(run) for run in hub.runs]
        files = merged(hub)
        records = read_jsonl(files.attempts)
        for record in on_github:
            self.assertIn(record, records)
        self.assertEqual({r["status"] for r in records}, {"pending", "timed_out", "completed"})
        self.assertEqual(files.problems, [])

    def test_a_clean_attempt_has_a_record_and_no_finding_row(self):
        files = merged(reviewed())
        rows = [json.loads(line) for line in files.findings.splitlines()]
        self.assertEqual({row["reviewer"] for row in rows}, {"claude"})
        clean = [
            r
            for r in read_jsonl(files.attempts)
            if r["reviewer"] == "codex" and r["status"] == "completed"
        ]
        self.assertEqual([r["major_findings"] for r in clean], [0])

    def test_a_finding_row_has_the_fields_of_the_review_records(self):
        rows = [json.loads(line) for line in merged(reviewed()).findings.splitlines()]
        self.assertEqual(
            rows[0],
            {
                "id": "pr300-1",
                "base_sha": "b" * 7,
                "reviewed_sha": HEAD[:7],
                "reviewer": "claude",
                "stage": "post-pr",
                "round": 1,
                "location": "analytics/gate.py:3",
                "summary": "Bug",
                "link": "https://example.invalid/903",
                "severity_raw": "P1",
                "severity": "major",
                "verdict": None,
                "verdict_by": "agent",
                "resolution": "open",
                "same_as": None,
                "introduced": "unknown",
                "fixed_in": None,
            },
        )
        self.assertEqual((rows[1]["id"], rows[1]["severity"]), ("pr300-2", "trivial"))
        self.assertNotIn(SECRET, str(rows))

    def test_rounds_follow_the_times_and_not_their_text(self):
        """"12:00:05.500Z" sorts before "12:00:05Z" as text (#422)."""
        hub = assigned(author="codex")
        asked = hub.clock

        def sealed_later():
            hub.clock = asked + timedelta(seconds=9)

        for at, priority in (("05Z", "P1"), ("05.500Z", "P2")):
            hub.clock = asked
            given = {**json.loads(result(priority)), "ended_at": f"2030-01-01T12:00:{at}"}
            submit(hub, "claude", json.dumps(given), before_seal=sealed_later)
            if priority == "P1":
                hub.commits.append({**hub.commits[0], "sha": PUSHED})
                hub.pull["commits"] = 2
                push(hub)
        rows = [json.loads(line) for line in merged(hub).findings.splitlines()]
        self.assertEqual([(r["severity_raw"], r["round"]) for r in rows], [("P1", 1), ("P2", 2)])

    def test_a_native_review_links_to_codexs_own(self):
        hub = assigned()
        submit(hub, "claude", result())
        codex = begin(hub, "@codex review")
        hub.reviews.append(finding_receipt("P2"))
        finish(hub, "codex", codex)
        [row] = [json.loads(line) for line in merged(hub).findings.splitlines()]
        self.assertEqual(row["link"], "https://example.invalid/r81")

    def test_an_earlier_head_that_was_force_pushed_away_is_still_archived(self):
        hub = assigned()
        old = begin(hub, "@claude review")
        push(hub)
        hub.commits = [{**hub.commits[0], "sha": PUSHED}]
        submit(hub, "claude", result("P2"))
        submit(hub, "codex", result())
        files = merged(hub)
        records = [r for r in read_jsonl(files.attempts) if r["attempt_id"] == old["attempt"]]
        self.assertEqual({r["head_sha"] for r in records}, {HEAD})
        self.assertEqual({r["status"] for r in records}, {"pending", "superseded"})
        self.assertEqual(json.loads(files.findings)["reviewed_sha"], PUSHED[:7])

    def test_findings_released_before_a_push_are_kept(self):
        hub = assigned()
        submit(hub, "claude", result("P1"))
        submit(hub, "codex", result())
        push(hub)
        files = merged(hub)
        self.assertEqual(json.loads(files.findings)["reviewed_sha"], HEAD[:7])

    def test_a_lost_result_is_reported_not_skipped(self):
        hub = reviewed()
        hub.artifacts = [a for a in hub.artifacts if "claude" not in a["name"]]
        lost = record_of(check(hub, "Claude"))["attempt_id"]
        [problem] = merged(hub).problems
        self.assertIn(lost, problem)

    def test_a_strangers_artifact_name_is_no_commit(self):
        hub = reviewed()
        hub.check_runs = lambda sha, real=hub.check_runs: real(sha) if len(sha) == 40 else 1 / 0
        hub.artifacts += [{"name": f"review-300-{x}", "text": ""} for x in ("", "x-y", "../a-b")]
        self.assertEqual(merged(hub).problems, [])

    def test_an_unknown_commit_is_reported_and_the_rest_archived(self):
        hub = reviewed()
        hub.artifacts.append({"name": f"review-300-{'d' * 40}-claude", "text": ""})
        files = merged(hub)
        self.assertIn("d" * 40, files.problems[0])
        self.assertTrue(files.findings)

    def test_a_half_saved_archive_is_completed_and_a_judged_one_kept(self):
        hub = reviewed()
        files = merged(hub)
        with tempfile.TemporaryDirectory() as folder:
            attempts, findings = (Path(folder, f"pr-300.{s}") for s in ("attempts.jsonl", "jsonl"))
            attempts.write_text(files.attempts)
            main(hub, 300, Path(folder))
            self.assertEqual(findings.read_text(), files.findings)
            self.assertEqual(len(list(Path(folder).iterdir())), 2)
            findings.write_text("judged\n")
            with self.assertRaises(SystemExit):
                main(hub, 300, Path(folder))
            self.assertEqual(findings.read_text(), "judged\n")

    def test_it_writes_nothing_to_github_and_waits_for_the_merge(self):
        hub = reviewed()
        hub.writes.clear()
        with self.assertRaises(Refused):
            archive(hub, 300)
        merged(hub)
        self.assertEqual(hub.writes, [])


if __name__ == "__main__":
    unittest.main()
