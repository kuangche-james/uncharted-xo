"""The #241 production sample rules, seen only through select_sample."""

import unittest

from production_sample import InvalidMerge, select_sample


def merged(number, minute, *files):
    return {
        "pull_request": number,
        "merged_at": f"2030-01-01T12:{minute:02}:00Z",
        "files": list(files or ("analytics/src/analytics/engine.py",)),
    }


class Selection(unittest.TestCase):
    def test_the_first_five_eligible_merges_count_in_merge_order(self):
        # PR 11 opened before PR 12 and merged last.
        merges = [merged(11, 9)] + [merged(n, n - 10) for n in range(12, 18)]

        result = select_sample([merged(10, 1), *merges], bootstrap=10)

        self.assertEqual(result["sample"], [12, 13, 14, 15, 16])
        self.assertEqual(result["later"], [17, 11])
        self.assertEqual(result["excluded"], {10: "bootstrap"})

    def test_merges_can_come_from_a_generator(self):
        merges = [merged(10, 1), merged(11, 2)]

        result = select_sample((merge for merge in merges), 10)

        self.assertEqual(result, select_sample(merges, 10))

    def test_merges_in_the_same_second_go_by_number(self):
        result = select_sample([merged(12, 2), merged(11, 2), merged(10, 1)], 10)

        self.assertEqual(result["sample"], [11, 12])

    def test_setup_merged_before_the_bootstrap_never_counts(self):
        result = select_sample([merged(9, 1), merged(10, 2), merged(8, 3)], 10)

        self.assertEqual(result["sample"], [8])
        self.assertEqual(result["excluded"], {9: "setup", 10: "bootstrap"})

    def test_until_the_bootstrap_merges_everything_is_setup(self):
        result = select_sample([merged(8, 1), merged(9, 2)], bootstrap=None)

        self.assertEqual(
            result, {"sample": [], "later": [], "excluded": {8: "setup", 9: "setup"}}
        )

    def assert_reason(self, reason, *files):
        with self.subTest(files=files):
            result = select_sample([merged(10, 1), merged(11, 2, *files)], 10)
            self.assertEqual(result["excluded"].get(11), reason)
            self.assertEqual(result["sample"], [] if reason else [11])

    def test_docs_only_merges_are_left_out(self):
        self.assert_reason("docs_only", "README.md", "tools/evidence/README.md")
        self.assert_reason("docs_only", "docs/reviews/m5/pr-11.jsonl")
        self.assert_reason("docs_only", "docs/reviews/m5/pr-11.jsonl", "AGENTS.md")

    def test_a_file_in_docs_that_is_not_text_counts(self):
        self.assert_reason(None, "docs/evidence/m5/hud.png", "AGENTS.md")

    def test_mixed_and_supporting_changes_count(self):
        records = "docs/reviews/m5/pr-11.jsonl"
        self.assert_reason(None, "analytics/src/analytics/engine.py", records)
        self.assert_reason(None, "infra/gcp/up.sh", records)
        self.assert_reason(None, ".github/workflows/analytics-ci.yml", records)
        self.assert_reason(None, "analytics/tests/test_engine.py", records)
        self.assert_reason(None, "omarchy/docs/setup.sh")

    def test_dependency_only_merges_are_left_out(self):
        records = "docs/reviews/m5/pr-11.jsonl"
        for files in (
            ["analytics/uv.lock"],
            ["analytics/uv.lock", "analytics/pyproject.toml"],
            ["exact-app/exact.pin"],
            ["tools/pr-analysis/requirements.txt", "tools/pr-analysis/coverage.lock"],
            [".agents/skills/correct/SOURCE", ".agents/skills/correct/run.sh"],
            ["omarchy/vendor/SOURCE", "omarchy/vendor/bin/omarchy-theme-set"],
            [".agents/skills/correct/pyproject.toml"],
        ):
            self.assert_reason("dependency_only", *files, records)

    def test_a_dependency_change_with_other_work_counts(self):
        self.assert_reason(None, "analytics/uv.lock", "analytics/tests/test_engine.py")
        # Without the lock, pyproject.toml changed a setting and not a dependency.
        self.assert_reason(None, "analytics/pyproject.toml")


class Rejection(unittest.TestCase):
    def assert_refused(self, message, *merges, bootstrap=10):
        with self.subTest(message=message):
            with self.assertRaises(InvalidMerge) as caught:
                select_sample([merged(10, 1), *merges], bootstrap)
            self.assertEqual(str(caught.exception), message)

    def test_an_unknown_bootstrap_is_refused(self):
        self.assert_refused("bootstrap #99 is not among the merges", bootstrap=99)

    def test_a_bootstrap_that_is_not_a_number_is_refused(self):
        for value in (True, 10.0, "10", [10], 0):
            self.assert_refused("invalid bootstrap", bootstrap=value)

    def test_a_review_result_cannot_reach_the_rule(self):
        self.assert_refused(
            "merge 2: fields must be files, merged_at, pull_request",
            merged(11, 2) | {"completed_reviews": 0},
        )

    def test_a_merge_that_cannot_be_placed_is_refused(self):
        for value in (None, [11, "2030-01-01T12:02:00Z", ["a.py"]]):
            self.assert_refused("merge 2: not an object", value)
        fields = "merge 2: fields must be files, merged_at, pull_request"
        self.assert_refused(fields, {"pull_request": 11, "files": ["a.py"]})
        for field, *values in (
            ("pull_request", None, 0, True, "11"),
            # An unmerged PR has a null merged_at.
            ("merged_at", None, "", "2030-01-01", "2030-01-01T20:00:00+08:00"),
            ("merged_at", "2030-02-30T12:00:00Z"),
            ("files", None, [], "README.md", [None], [""]),
        ):
            for value in values:
                self.assert_refused(
                    f"merge 2: invalid {field}", merged(11, 2) | {field: value}
                )

    def test_a_repeated_pull_request_is_refused(self):
        self.assert_refused("merge 3: repeated #11", merged(11, 2), merged(11, 3))


if __name__ == "__main__":
    unittest.main()
