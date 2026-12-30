"""Offline adapter tests. The separately installed Promptfoo pilot stays outside CI."""
import unittest
from pathlib import Path

from pilot_history import historical

ROOT = Path(__file__).resolve().parents[2]


class HistoryTest(unittest.TestCase):
    def test_slot_and_finding_reconciliation(self):
        cases, _, summary = historical(ROOT)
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
        cases, controls, summary = historical(ROOT)
        failed = [c["case"] for c in cases if c["actual"] != c["expected"]]
        self.assertEqual(failed, ["groma-103", "checks-496d71a", "checks-ae2e46a", "checks-87b21ae"])
        self.assertEqual(summary["checks"]["recall"]["denominator"], 3)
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
        import tempfile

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
