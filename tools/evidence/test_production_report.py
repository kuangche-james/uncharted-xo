"""#260 through the frozen inputs and published report."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from production_report import build_report, coverage, render_markdown, review_slot
from review_attempts import read_jsonl, write_jsonl

ROOT = Path(__file__).resolve().parents[2]


class ProductionReport(unittest.TestCase):
    def test_same_second_outcomes_and_retries_survive_either_file_order(self):
        rows = read_jsonl((ROOT / "docs/reviews/m5/pr-307.attempts.jsonl").read_text())
        events = [r for r in rows if r["reviewer"] == "antigravity"]
        head = events[0]["head_sha"]
        for event in events:
            event["captured_at"] = events[0]["captured_at"]
        for order in (events[:2], events[:2][::-1]):
            self.assertEqual(review_slot("antigravity", head, order)["outcome"], "timed_out")
        for order in (events, events[::-1]):
            slot = review_slot("antigravity", head, order)
            self.assertEqual(slot["outcome"], "completed")
            self.assertEqual(
                [(a["id"], a["status"]) for a in slot["attempts"]],
                [
                    (events[0]["attempt_id"], "timed_out"),
                    (events[2]["attempt_id"], "timed_out"),
                    (events[4]["attempt_id"], "completed"),
                ],
            )

    def test_tied_completion_keeps_an_ambiguous_receipt_visible(self):
        rows = read_jsonl((ROOT / "docs/reviews/m5/pr-307.attempts.jsonl").read_text())
        start, done = [r for r in rows if r["reviewer"] == "claude"]
        start["captured_at"] = done["captured_at"]
        unmatched = dict(
            done,
            event_id="00000000-0000-4000-8000-0000000000e3",
            attempt_id="00000000-0000-4000-8000-0000000000a3",
            status="ambiguous",
            attempt_number=None,
            major_findings=None,
        )
        for order in ([start, done, unmatched], [unmatched, done, start]):
            events = read_jsonl(write_jsonl(order))
            slot = review_slot("claude", done["head_sha"], events)
            self.assertEqual(slot["outcome"], "completed")
            self.assertCountEqual(
                [(a["id"], a["status"]) for a in slot["attempts"]],
                [(done["attempt_id"], "completed"), (unmatched["attempt_id"], "ambiguous")],
            )

    def test_frozen_selection_uses_merge_order_including_intervening_fix(self):
        report = build_report(ROOT)
        self.assertEqual([case["pr"] for case in report["cases"]], [307, 308, 313, 310, 314])
        self.assertEqual(report["later"], [316, 328, 330, 331, 339])
        self.assertEqual(report["unmerged"], [22, 23, 24, 148])

    def test_every_attempt_including_old_heads_and_two_timeouts(self):
        cases = build_report(ROOT)["cases"]
        self.assertEqual(sum(len(c["slots"]) for c in cases), 10)
        self.assertEqual(sum(len(s["attempts"]) for c in cases for s in c["slots"]), 14)
        slots = {s["reviewer"]: s for s in cases[0]["slots"]}
        self.assertEqual(
            [a["status"] for a in slots["antigravity"]["attempts"]],
            ["timed_out", "timed_out", "completed"],
        )
        self.assertEqual(slots["antigravity"]["outcome"], "completed")
        for slot in cases[3]["slots"]:
            self.assertEqual([a["sha"][:7] for a in slot["attempts"]], ["23418dd", "f9e909f"])
            self.assertEqual(slot["outcome"], "completed")

    def test_exact_head_is_independent_of_last_receipt_and_findings(self):
        rows = read_jsonl((ROOT / "docs/reviews/m5/pr-307.attempts.jsonl").read_text())
        done = next(r for r in rows if r["reviewer"] == "claude" and r["status"] == "completed")
        head = done["head_sha"]
        self.assertEqual(review_slot("claude", "0" * 40, rows)["outcome"], "missing")
        unassessed = {**done, "major_findings": None}
        self.assertEqual(review_slot("claude", head, [unassessed])["outcome"], "unknown")
        done["major_findings"] = 1
        self.assertEqual(review_slot("claude", head, rows)["outcome"], "completed")
        for key in ("head_sha", "reviewer", "status", "primary_author"):
            with self.subTest(key=key):
                disputed = {
                    **done,
                    "provenance": {**done["provenance"], key: {"assurance": "disputed"}},
                }
                self.assertEqual(review_slot("claude", head, [disputed])["outcome"], "unknown")

    def test_failure_and_no_assignment_are_separate(self):
        rows = read_jsonl((ROOT / "docs/reviews/m5/pr-307.attempts.jsonl").read_text())
        head = rows[0]["head_sha"]
        self.assertEqual(review_slot("antigravity", head, rows[:5])["outcome"], "timed_out")
        self.assertEqual(review_slot("antigravity", head, [])["outcome"], "missing")
        self.assertEqual(
            review_slot("antigravity", head, [], required=False)["outcome"], "unassigned"
        )

    def test_coverage_checks_the_minimum_separately_from_the_target(self):
        cases = build_report(ROOT)["cases"]
        self.assertTrue(coverage(cases)["target"])
        self.assertEqual(
            coverage(cases)["by_reviewer"], {"antigravity": 4, "claude": 3, "codex": 3}
        )
        for slot in cases[2]["slots"]:
            slot["outcome"] = "timed_out"
        result = coverage(cases)
        self.assertFalse(result["target"])
        self.assertTrue(all(result["rules"].values()))  # 8/10, four pairs, 2+ per reviewer
        self.assertFalse(result["ask_owner"])
        cases[4]["slots"][0]["outcome"] = "missing"
        self.assertTrue(coverage(cases)["ask_owner"])

    def test_each_coverage_rule_can_stop_the_sample(self):
        for index, field, value, rule in (
            (3, "author", "claude", "three authors"),
            (3, "issue", 999, "planned fixes"),
        ):
            with self.subTest(rule=rule):
                cases = build_report(ROOT)["cases"]
                cases[index][field] = value
                self.assertFalse(coverage(cases)["rules"][rule])
        for index in (0, 1):
            cases = build_report(ROOT)["cases"]
            cases[index]["slots"][0]["outcome"] = "unavailable"
            self.assertFalse(coverage(cases)["rules"]["first two fixes"])
        cases = build_report(ROOT)["cases"]
        for index in (3, 4):
            for slot in cases[index]["slots"]:
                if slot["reviewer"] == "claude":
                    slot.update(required=False, outcome="unassigned")
        result = coverage(cases)
        self.assertEqual((result["completed"], result["required"]), (8, 8))
        self.assertFalse(result["rules"]["four pairs"])
        self.assertFalse(result["rules"]["two per reviewer"])
        self.assertTrue(result["ask_owner"])

    def test_published_outputs_agree_with_the_polars_cohort(self):
        report = build_report(ROOT)
        folder = ROOT / "docs/evidence/m6"
        self.assertEqual(json.loads((folder / "production-sample.json").read_text()), report)
        self.assertEqual((folder / "production-sample.md").read_text(), render_markdown(report))
        cohorts = json.loads((folder / "report.json").read_text())["cohorts"]
        cohort = next(c for c in cohorts if c["cohort_id"] == "m5_production_sample")
        self.assertEqual(cohort["pull_requests"], [case["pr"] for case in report["cases"]])
        self.assertEqual(
            cohort["attempts"]["completed_on_final_head"], report["coverage"]["completed"]
        )
        self.assertEqual(cohort["attempts"]["started"], 14)
        self.assertEqual(cohort["distinct_confirmed_defects"]["post_pr_only"], 0)

    def test_partial_evidence_cannot_publish_a_smaller_sample(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "docs/evidence/m6"
            folder.mkdir(parents=True)
            for name in ("manifest.json", "pulls.jsonl"):
                (folder / name).write_bytes((ROOT / "docs/evidence/m6" / name).read_bytes())
            with self.assertRaisesRegex(FileNotFoundError, "pr-307.attempts.jsonl"):
                build_report(root)
            (folder / "pulls.jsonl").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "pulls.jsonl"):
                build_report(root)
