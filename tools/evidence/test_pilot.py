"""Offline adapter tests. The separately installed Promptfoo pilot stays outside CI."""
import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from pilot_history import historical
from review_attempts import write_jsonl

ROOT = Path(__file__).resolve().parents[2]


class HistoryTest(unittest.TestCase):
    def setUp(self):
        # Exercise the Markdown readers on small fixture tables. The live M5
        # narratives can change without making the advisory pilot a PR check.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("docs/reviews/m5", "tools/evidence/examples/diff-cover"):
            shutil.copytree(ROOT / folder, self.root / folder)
        for filename in ("report.json", "pulls.jsonl"):
            path = Path("docs/evidence/m6") / filename
            (self.root / path).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / path, self.root / path)
        docs = self.root / "docs/evidence/m5"
        docs.mkdir()
        (docs / "defect-replay.md").write_text("".join(
            f"| `{rev}` | state | 1 passed | 1 passed |\n"
            for rev in ("496d71a", "ae2e46a", "d31df04", "87b21ae", "cb93be1")
        ))
        examples = json.loads((ROOT / "tools/evidence/examples/diff-cover/cohort.json").read_bytes())
        table = ["| `7095dd7` | contract |", "| PR 156 | 35 of 39 |", "| PR 307 | 59 of 61 |"]
        for item in examples["pull_requests"]:
            cov = item["coverage"]
            table.append(f"| PR {item['pull_request']} | `{cov['base']}` | `{cov['tested']}` |")
        (docs / "pr-analysis.md").write_text("\n".join(table))

    def test_missing_advisory_output_is_not_a_true_negative(self):
        path = self.root / "docs/evidence/m5/pr-analysis.md"
        path.write_text(path.read_text().replace("7095dd7", "missing"))
        with self.assertRaisesRegex(ValueError, "7095dd7"):
            historical(self.root)

    def test_invalid_coverage_only_excludes_its_own_historical_comparison(self):
        path = self.root / "tools/evidence/examples/diff-cover/pr-307.xml.gz"
        path.write_bytes(gzip.compress(b'<class filename="a.py"><line number="1" hits="-1"/></class>'))
        cases, controls, _ = historical(self.root)
        by_pr = {case["pr"]: case for case in cases if case["surface"] == "diff-cover"}
        self.assertEqual(by_pr[156]["actual"], by_pr[156]["expected"])
        self.assertEqual("unavailable", by_pr[307]["disposition"])
        self.assertIn("invalid hits", by_pr[307]["exclusions"][0])
        self.assertNotEqual(by_pr[307]["actual"], by_pr[307]["expected"])
        for control in controls:
            self.assertEqual(control["should_pass"], control["actual"] == control["expected"])

    def test_same_second_history_keeps_the_timeouts_and_completed_retry(self):
        path = self.root / "docs/reviews/m5/pr-307.attempts.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        for row in rows:
            row["captured_at"] = rows[0]["captured_at"]
        for order in (rows, rows[::-1]):
            path.write_text(write_jsonl(order))
            _, _, summary = historical(self.root)
            head = next(h for h in summary["heads"] if h["pr"] == 307)
            self.assertEqual(head["completed"], ["antigravity", "claude"])
            self.assertEqual(
                [(number, status) for reviewer, number, status, _ in head["attempts"]
                 if reviewer == "antigravity"],
                [(1, "timed_out"), (2, "timed_out"), (3, "completed")],
            )

    def test_slot_and_finding_reconciliation(self):
        cases, _, summary = historical(self.root)
        self.assertEqual(summary["sample"], [307, 308, 313, 310, 314])
        self.assertEqual(summary["attempts"], 14)
        self.assertEqual(summary["timed_out"], 2)
        self.assertEqual(len(summary["directions"]), 6)
        self.assertEqual(len(summary["blinded_pairs"]), 3)
        self.assertEqual(summary["common_heads"], 6)
        self.assertIsNone(summary["precision"]["rate"])
        self.assertEqual(summary["step4_code_groups"], 9)
        self.assertEqual([c["case"] for c in cases if c["policy"] == "m5_two_reviewers" and c["actual"] != c["expected"]], [])

    def test_advisories_and_defect_replay_use_separate_labels(self):
        cases, controls, summary = historical(self.root)
        failed = [c["case"] for c in cases if c["actual"] != c["expected"]]
        self.assertEqual(failed, ["groma-103", "checks-496d71a", "checks-ae2e46a", "checks-87b21ae"])
        self.assertEqual(summary["checks"]["recall"]["denominator"], 3)
        self.assertEqual(summary["groma"]["false_positive_rate"],
                         {"numerator": 1, "denominator": 1, "rate": 1})
        self.assertEqual(summary["checks"]["false_positive_rate"]["denominator"], 2)
        for surface in ("diff-cover", "groma", "self-review", "independent", "checks"):
            self.assertEqual({c["should_pass"] for c in controls if c["surface"] == surface},
                             {True, False})
        for c in controls:
            self.assertEqual(c["actual"] == c["expected"], c["should_pass"], c["case"])


class IntakeTest(unittest.TestCase):
    def test_mixed_cohorts_and_unverified_controls_never_publish(self):
        from pilot import reconcile
        row = {"case": "A", "cohort": "history", "actual": 1, "expected": 1}
        control = row | {"case": "B", "should_pass": False, "actual": 0}
        with self.assertRaises(ValueError):
            reconcile("history", [row, control | {"cohort": "m6"}], [True, False])
        for results in ([True], [True, True], [False, False], [1, False]):
            with self.assertRaises(ValueError):
                reconcile("history", [row, control], results)
        self.assertEqual(reconcile("history", [row, control], [True, False]), [])

    def test_engine_cannot_claim_a_different_installed_version(self):

        from pilot import pinned_version
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            (config / "package.json").write_text('{"dependencies":{"promptfoo":"1.0.0"}}')
            installed = config / "node_modules/promptfoo"
            installed.mkdir(parents=True)
            (installed / "package.json").write_text('{"version":"1.0.1"}')
            with self.assertRaisesRegex(ValueError, "installed"):
                pinned_version(config)

    def test_comparison_excludes_pre_review_fixes_and_unequal_exposure(self):
        from pilot_history import compare_head
        rows = [
            {"stage":"self-review", "id":"p1", "reviewer":"skill", "resolution":"fixed"},
            {"stage":"post-pr", "id":"p2", "reviewer":"claude", "same_as":"p1"},
            {"stage":"post-pr", "id":"p3", "reviewer":"claude"},
            {"stage":"post-pr", "id":"p4", "reviewer":"codex", "same_as":"p3"},
            {"stage":"post-pr", "id":"p5", "reviewer":"codex"},
            {"stage":"post-pr", "id":"p6", "reviewer":"codex","reviewed_sha":"bbbbbbb"},
        ]
        rows = [dict({"reviewed_sha":"aaaaaaa", "verdict_by":"owner",
                      "verdict":"real code bug", "same_as":None}, **row) for row in rows]
        pair = compare_head(rows, "aaaaaaa", {"codex", "claude"}, "claude")
        self.assertEqual((pair["first_count"], pair["union"], pair["overlap"], pair["additional"]),
                         (1, 2, 1, 1))
        self.assertIsNone(compare_head(rows, "aaaaaaa", {"codex"}, "claude")["union"])
