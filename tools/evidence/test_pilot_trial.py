"""Offline replay through the #355 M6 reader, without Promptfoo or Git."""

import gzip
import json
import shutil
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot_trial import COHORT, EXAMPLE, INTAKE, trial

ROOT = Path(__file__).resolve().parents[2]


class Trial(unittest.TestCase):
    def setUp(self):
        # Use synthetic XML so new enrollments in #341 never gate a PR on #355.
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        folder = (self.root / COHORT).parent
        folder.mkdir(parents=True)
        (self.root / EXAMPLE).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / EXAMPLE, self.root / EXAMPLE)
        cohort = json.loads((ROOT / EXAMPLE).read_bytes())
        cohort.update(version=2, cohort="m6", pull_requests=cohort["pull_requests"][:2])
        for pr, entry in zip((386, 389), cohort["pull_requests"], strict=True):
            name = f"pr-{pr}.attempts.jsonl"
            sample = (ROOT / "docs/reviews/m5/pr-307.attempts.jsonl").read_text()
            attempts = [r for r in map(json.loads, sample.splitlines()) if r["reviewer"] == "claude"]
            (folder.parent / name).write_text("".join(
                json.dumps(dict(r, pull_request=pr, milestone=6)) + "\n" for r in attempts
            ))
            head = attempts[0]["head_sha"]
            line = 305 if pr == 386 else 364
            xml = (
                '<root><class filename="engine.py"/><class filename="_taipei.py"/>'
                f'<class filename="transforms.py"><line number="{line}" hits="0"/></class></root>'
            ).encode()
            (folder / f"pr-{pr}.xml.gz").write_bytes(gzip.compress(xml))
            entry.update(pull_request=pr, follow_up=None, findings=[], run_id=INTAKE[pr]["run_id"],
                         reviews=[{"reviewer": "claude", "reference": "baseline", "status": "completed"}])
            entry["coverage"].update(
                tested=INTAKE[pr]["tested"], head=head, base=INTAKE[pr]["base"],
                coverage_sha256=sha256(xml).hexdigest(), measurable=1, covered=0,
                missed={"analytics/src/analytics/transforms.py": [line]},
            )
        (self.root / COHORT).write_text(json.dumps(cohort))

    def test_enrolled_heads_match_archived_attempts_and_recounted_xml(self):
        cases, _, summary = trial(self.root)
        self.assertEqual([386, 389], [case["pr"] for case in cases])
        self.assertEqual([1, 1], [case["expected"]["measurable"] for case in cases])
        for case in cases:
            self.assertEqual(case["actual"], case["expected"])
            self.assertEqual("waiting for the owner", case["disposition"])
        self.assertEqual(2, summary["eligible"])
        self.assertEqual(1, summary["evidence_completeness"]["rate"])
        self.assertEqual(0, summary["assigned"])

    def test_examples_distinguish_regression_protection_from_a_production_bug(self):
        _, controls, _ = trial(self.root)
        checks = {c["case"]: c for c in controls}
        self.assertEqual(["airbox-impossible-date"], checks["fallback"]["actual"]["protection"])
        self.assertEqual([], checks["fallback"]["actual"]["defects"])
        self.assertEqual([], checks["framework"]["actual"]["protection"])
        self.assertEqual([], checks["existing"]["actual"]["protection"])
        self.assertEqual([], checks["duplicate"]["actual"]["protection"])
        for name in ("wrong-test", "wrong-revision", "wrong-mutation", "wrong-reason"):
            self.assertFalse(checks[name]["should_pass"])
            self.assertEqual([], checks[name]["actual"]["protection"], name)
        self.assertEqual([], checks["withheld"]["actual"]["protection"])
        for name in ("mismatch", "duplicate", "leaked", "dropped", "existing", "false-bug"):
            self.assertFalse(checks[name]["should_pass"])
        for case in controls:
            self.assertEqual(case["should_pass"], case["actual"] == case["expected"], case["case"])

    def test_no_completed_draw_does_not_mean_zero_gain(self):
        _, _, summary = trial(self.root)
        self.assertEqual(2, summary["intake"])
        self.assertIsNone(summary["difference_B_minus_A"]["protection"])
        for group in summary["groups"].values():
            for metric in ("precision", "duplicate_rate", "recall", "false_positive_rate",
                           "defects_assigned", "protection_completed", "invocations_per_defect"):
                self.assertEqual({"numerator": 0, "denominator": 0, "rate": None}, group[metric])

    def test_partial_or_wrong_cohort_is_not_an_observed_result(self):
        path = self.root / COHORT
        original = json.loads(path.read_bytes())
        for broken in ({"cohort": "example"}, {"pull_requests": original["pull_requests"][:1]}):
            path.write_text(json.dumps(original | broken))
            with self.assertRaisesRegex(ValueError, "intake"):
                trial(self.root)

    def test_swapped_xml_does_not_confer_eligibility(self):
        folder = (self.root / COHORT).parent
        shutil.copyfile(folder / "pr-389.xml.gz", folder / "pr-386.xml.gz")
        cases, _, summary = trial(self.root)
        self.assertNotEqual(cases[0]["actual"], cases[0]["expected"])
        self.assertEqual(cases[1]["actual"], cases[1]["expected"])
        self.assertEqual(1, summary["eligible"])

    def assert_only_first_unverified(self):
        cases, _, summary = trial(self.root)
        self.assertEqual("unverified", cases[0]["disposition"])
        self.assertTrue(cases[0]["exclusions"])
        self.assertNotEqual(cases[0]["actual"], cases[0]["expected"])
        self.assertEqual(cases[1]["actual"], cases[1]["expected"])
        self.assertEqual(1, summary["eligible"])
        self.assertEqual(0.5, summary["evidence_completeness"]["rate"])

    def test_lost_baseline_only_excludes_its_own_case(self):
        path = (self.root / COHORT).parent.parent / "pr-386.attempts.jsonl"
        path.write_text(path.read_text().splitlines()[0] + "\n")
        self.assert_only_first_unverified()

    def test_corrupt_or_missing_xml_only_excludes_its_own_case(self):
        path = (self.root / COHORT).parent / "pr-386.xml.gz"
        for data in (gzip.compress(b"<root/>"), gzip.compress(b"<"), b"corrupt", b"\x1f\x8b"):
            with self.subTest(data=data):
                path.write_bytes(data)
                self.assert_only_first_unverified()
        path.unlink()
        self.assert_only_first_unverified()

    def test_unknown_hint_exposure_cannot_earn_protection(self):
        path = self.root / EXAMPLE
        example = json.loads(path.read_bytes())
        example["pull_requests"][2]["follow_up"]["hints_shown"] = None
        path.write_text(json.dumps(example))
        _, controls, _ = trial(self.root)
        fallback = next(c for c in controls if c["case"] == "fallback")
        self.assertFalse(fallback["actual"]["valid"])
        self.assertEqual([], fallback["actual"]["protection"])
