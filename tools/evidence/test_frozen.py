"""The frozen M1-M5 evidence, checked through its one command (#256)."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def check(root=REPO):
    return subprocess.run(
        [sys.executable, "-B", HERE / "frozen.py", root], capture_output=True, text=True, timeout=60
    )


class Copy(unittest.TestCase):
    """Each test breaks one thing in a copy of the evidence."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for path in ("docs/evidence/m6", "docs/reviews/m4", "docs/reviews/m5"):
            shutil.copytree(REPO / path, self.root / path)

    def refreeze(self, path, text):
        """Change a file and its manifest entry, as if it had been frozen this way."""
        content = text.encode()
        (self.root / path).write_bytes(content)
        manifest = self.root / "docs/evidence/m6/manifest.json"
        frozen = json.loads(manifest.read_text())
        entry = next(entry for entry in frozen["files"] if entry["path"] == path)
        entry |= {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        manifest.write_text(json.dumps(frozen))

    @contextmanager
    def preserve(self, *paths):
        saved = {
            rel: (self.root / rel).read_bytes()
            for rel in {*paths, "docs/evidence/m6/manifest.json"}
        }
        try:
            yield
        finally:
            for rel, content in saved.items():
                (self.root / rel).write_bytes(content)

    def refused(self, *words):
        done = check(self.root)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertNotIn("Traceback", done.stderr)
        for word in words:
            self.assertIn(word, done.stderr)


class Files(Copy):
    def test_the_committed_evidence_is_intact(self):
        done = check()
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_a_changed_record_is_named(self):
        record = self.root / "docs/reviews/m4/pr-147.jsonl"
        text = record.read_text()
        record.write_text(text.replace("real code bug", "real test gap", 1))
        self.refused("docs/reviews/m4/pr-147.jsonl: changed")
        record.write_text(text)
        self.assertEqual(check(self.root).returncode, 0)

    def test_a_missing_and_an_unlisted_record_are_both_named(self):
        (self.root / "docs/reviews/m5/pr-313.jsonl").unlink()
        (self.root / "docs/reviews/m4/pr-999.jsonl").write_text("")
        self.refused("docs/reviews/m5/pr-313.jsonl: missing", "docs/reviews/m4/pr-999.jsonl: not in")

    def test_the_pr_data_must_be_listed_too(self):
        manifest = self.root / "docs/evidence/m6/manifest.json"
        frozen = json.loads(manifest.read_text())
        frozen["files"] = [file for file in frozen["files"] if "pulls" not in file["path"]]
        manifest.write_text(json.dumps(frozen))
        self.refused("docs/evidence/m6/pulls.jsonl: not in the manifest")

    def test_a_file_listed_twice_is_refused(self):
        manifest = self.root / "docs/evidence/m6/manifest.json"
        frozen = json.loads(manifest.read_text())
        frozen["files"].append(frozen["files"][-1])
        manifest.write_text(json.dumps(frozen))
        self.refused("docs/reviews/m5/signoff.jsonl: listed twice")

    def test_an_m4_file_gone_from_disk_and_manifest_is_named(self):
        (self.root / "docs/reviews/m4/pr-147.jsonl").unlink()
        manifest = self.root / "docs/evidence/m6/manifest.json"
        frozen = json.loads(manifest.read_text())
        frozen["files"] = [file for file in frozen["files"] if "m4/pr-147" not in file["path"]]
        manifest.write_text(json.dumps(frozen))
        self.refused("docs/reviews/m4/pr-147.jsonl: not in the manifest")

    def test_a_manifest_with_a_repeated_key_is_refused(self):
        manifest = self.root / "docs/evidence/m6/manifest.json"
        manifest.write_text(manifest.read_text().replace('"size":', '"size": 1, "size":', 1))
        self.refused("docs/evidence/m6/manifest.json: repeated key")

    def test_a_missing_manifest_is_named_without_a_traceback(self):
        manifest = self.root / "docs/evidence/m6/manifest.json"
        manifest.unlink()
        self.refused("docs/evidence/m6/manifest.json: missing or unreadable")
        manifest.mkdir()
        self.refused("docs/evidence/m6/manifest.json: missing or unreadable")

    def test_a_manifest_with_a_nonstandard_json_constant_is_refused(self):
        manifest_path = "docs/evidence/m6/manifest.json"
        for token in ("NaN", "Infinity", "-Infinity", "1e309", "-1e309"):
            for target, replacement in (
                ('"version": 1', f'"version": {token}'),
                ('"version": 1', f'"extra": {token}, "version": 1'),
            ):
                with self.subTest(token=token, replacement=replacement), self.preserve():
                    manifest = self.root / manifest_path
                    text = manifest.read_text(encoding="utf-8")
                    updated = text.replace(target, replacement, 1)
                    self.assertNotEqual(updated, text)
                    manifest.write_text(updated, encoding="utf-8")
                    self.refused(f"{manifest_path}:", token)
        with self.preserve():
            manifest = self.root / manifest_path
            text = manifest.read_text(encoding="utf-8")
            updated = text.replace('"version": 1', '"extra": 1.5, "version": 1', 1)
            self.assertNotEqual(updated, text)
            manifest.write_text(updated, encoding="utf-8")
            self.assertEqual(check(self.root).returncode, 0)
        with self.preserve():
            manifest = self.root / manifest_path
            text = manifest.read_text(encoding="utf-8")
            huge = "1" + "0" * 500 + ".0"
            updated = text.replace('"version": 1', f'"version": {huge}', 1)
            self.assertNotEqual(updated, text)
            manifest.write_text(updated, encoding="utf-8")
            done = check(self.root)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(done.stdout, "")
            self.assertNotIn("Traceback", done.stderr)
            self.assertIn("...", done.stderr)
            self.assertLess(len(done.stderr), 200)

    def test_a_deeply_nested_manifest_is_refused_without_a_traceback(self):
        manifest_path = "docs/evidence/m6/manifest.json"
        with self.preserve():
            (self.root / manifest_path).write_text(
                '{"a":' * 50000 + "1" + "}" * 50000, encoding="utf-8"
            )
            self.refused(f"{manifest_path}:", "recursion")


class M4(Copy):
    """The numbers of docs/retros/m4.md and of the owner's metrics decision on #210."""

    def test_the_published_numbers_come_out_again(self):
        report = check().stdout
        for row in (
            "| Record files | 27 | 27 |",
            "| Rows | 687 | 687 |",
            "| Distinct findings (groups) | 598 | 598 |",
            "| Judged real | 330 | 330 |",
            "| Real code bugs | 159 | 159 |",
            "| Real doc errors | 136 | 136 |",
            "| Real test gaps | 35 | 35 |",
            "| Code PRs | 17 | 17 |",
            "| Median minutes from opening to merge | 100 | 100 |",
        ):
            self.assertIn(row, report)

    def test_the_owners_judgments_stay_apart_from_the_agents(self):
        self.assertIn("397 rows are marked real: 396 by an agent, 1 by the owner.", check().stdout)

    def test_groups_whose_verdicts_disagree_are_named(self):
        self.assertIn(
            "6 groups have verdicts that disagree: "
            "pr147-7, pr147-37, pr157-21, pr166-6, pr174-1, pr177-34.",
            check().stdout,
        )

    def test_a_number_that_no_longer_comes_out_is_refused(self):
        path = "docs/reviews/m4/pr-147.jsonl"
        rows = (self.root / path).read_text().splitlines(keepends=True)
        self.refreeze(path, "".join(rows[:-1]))
        self.refused("M4: Rows is 686, published 687")

    def test_the_27_files_are_named(self):
        named = check().stdout.split("The 27 files:")[1].splitlines()[0]
        self.assertEqual(named.count("pr-"), 27)
        self.assertIn("pr-141.jsonl", named)
        self.assertNotIn("pr-200.jsonl", named)


class BadRecords(Copy):
    def test_a_record_that_cannot_be_read_is_named(self):
        path = "docs/reviews/m4/pr-147.jsonl"
        good = (self.root / path).read_text()
        place = len(good.splitlines()) + 1
        twice = good.splitlines()[0].replace("{", '{"verdict": "nit", ', 1)
        for bad in ("{cut off", "5", '{"id": "pr147-99"}', twice):
            with self.subTest(bad):
                self.refreeze(path, good + bad + "\n")
                self.refused(f"{path}:{place}:")

    def test_a_last_row_without_a_line_end_still_counts(self):
        path = "docs/reviews/m4/pr-147.jsonl"
        self.refreeze(path, (self.root / path).read_text().rstrip("\n"))
        self.assertIn("| Rows | 687 | 687 |", check(self.root).stdout)

    def _edit_first_row(self, path, update):
        rows = [
            json.loads(line)
            for line in (self.root / path).read_text(encoding="utf-8").splitlines()
        ]
        update(rows[0])
        self.refreeze(path, "".join(json.dumps(row) + "\n" for row in rows))

    def test_nonstandard_json_constants_are_refused_in_records(self):
        cases = (
            ("docs/reviews/m4/pr-147.jsonl", '"round": 1', '"round": {token}'),
            ("docs/reviews/m5/pr-313.jsonl", '"round": 1', '"round": {token}'),
            ("docs/reviews/m5/pr-307.attempts.jsonl", '"major_findings":null',
             '"major_findings":{token}'),
            ("docs/evidence/m6/pulls.jsonl", '"updated_at": "2026-12-02T01:07:42Z"',
             '"updated_at": {token}'),
        )
        for path, target, template in cases:
            for token in ("NaN", "Infinity", "-Infinity", "1e309", "-1e309"):
                with self.subTest(path=path, token=token), self.preserve(path):
                    text = (self.root / path).read_text(encoding="utf-8")
                    updated = text.replace(target, template.format(token=token), 1)
                    self.assertNotEqual(updated, text)
                    self.refreeze(path, updated)
                    self.refused(f"{path}:1:", token)
        path = "docs/reviews/m5/pr-313.jsonl"
        with self.preserve(path):
            self._edit_first_row(
                path, lambda row: row.update(summary="Reject NaN and Infinity", round=1.5)
            )
            self.assertEqual(check(self.root).returncode, 0)

    def test_a_deeply_nested_record_is_refused_without_a_traceback(self):
        path = "docs/reviews/m5/pr-313.jsonl"
        with self.preserve(path):
            self.refreeze(path, '{"a":' * 50000 + "1" + "}" * 50000 + "\n")
            self.refused(f"{path}:1:", "recursion")

    def test_review_record_fields_are_validated(self):
        bad_text = (
            [1], 1, True, None, "", "   ", "\t", "\n", "a\nb", "a\rb",
            " pr313-1", "pr313-1 ", "pr147-7\ud800", "pr147-7\u2028\x1b[31m",
        )
        cases = (
            ("id", ({"a": 1}, *bad_text)),
            ("verdict", (*bad_text, "real code bug ", "real bug")),
            ("same_as", tuple(v for v in bad_text if v is not None)),
            ("verdict_by", (None, "", "human", 1, True, ["agent"])),
        )
        for path in ("docs/reviews/m4/pr-147.jsonl", "docs/reviews/m5/pr-313.jsonl"):
            for field, values in cases:
                for value in values:
                    with self.subTest(path=path, field=field, value=value), self.preserve(path):

                        def mutate(row, field=field, value=value):
                            self.assertEqual(row["verdict"], "real code bug")
                            row[field] = value

                        self._edit_first_row(path, mutate)
                        self.refused(f"{path}:1: invalid {field}")
        path = "docs/reviews/m5/pr-313.jsonl"
        with self.preserve(path):
            self._edit_first_row(path, lambda row: row.pop("verdict_by"))
            self.refused(f"{path}:1: no verdict_by")
        for same_as, verdict_by in ((None, "agent"), ("pr313-1", "owner")):
            with self.subTest(same_as=same_as, verdict_by=verdict_by), self.preserve(path):
                self._edit_first_row(
                    path,
                    lambda row, s=same_as, v=verdict_by: row.update(same_as=s, verdict_by=v),
                )
                self.assertEqual(check(self.root).returncode, 0)


class Attribution(Copy):
    PULLS = "docs/evidence/m6/pulls.jsonl"

    def edit(self, number, **fields):
        pulls = [json.loads(line) for line in (self.root / self.PULLS).read_text().splitlines()]
        next(pull for pull in pulls if pull["pull_request"] == number).update(fields)
        self.refreeze(self.PULLS, "".join(json.dumps(pull) + "\n" for pull in pulls))

    def line_of(self, number):
        lines = (self.root / self.PULLS).read_text(encoding="utf-8").split("\n")
        if lines[-1] == "":
            lines.pop()
        return next(
            place
            for place, line in enumerate(lines, 1)
            if json.loads(line)["pull_request"] == number
        )

    def row(self, number, root=REPO):
        rows = check(root).stdout.splitlines()
        return next(row for row in rows if row.startswith(f"| [#{number}]"))

    def test_every_merge_counts_once_under_its_milestone(self):
        # Counted by hand from GitHub and the retros.
        report = check().stdout
        self.assertIn("112 of 112 PRs merged to `main` have a milestone.", report)
        for milestone, merged in {"M1": 10, "M2": 20, "M3": 13, "M4": 31, "M5": 38}.items():
            self.assertIn(f"| {milestone} | {merged} |", report)

    def test_each_rule_names_its_evidence(self):
        for number, *expected in (
            (20, "M1", "PR milestone"),
            (147, "M4", "Linked issue", "closes #130"),
            (54, "M2", "Linked issue", "part of #16"),
            (7, "M1", "Committed record", "docs/retros/m1.md"),
            (146, "M4", "Committed record", "docs/reviews/m4/pr-146.jsonl"),
            (312, "M5", "Committed record", "only changes docs/reviews/m5/"),
            (302, "M5", "Linked issue", "refers to #233", "medium"),
            (26, "M2", "Date window", "low"),
        ):
            with self.subTest(number):
                row = self.row(number)
                for part in expected:
                    self.assertIn(part, row)

    def test_work_that_began_in_an_earlier_milestone_is_carried_over(self):
        self.assertIn("| M5 | M4 |", self.row(307))  # #183 moved from M4 to M5
        self.assertIn("| M2 | M1 |", self.row(51))  # the M1 retro carried #18 forward
        self.assertIn("| M5 | M4 |", self.row(202))
        self.assertIn("| M2 | M1 |", self.row(70))  # the second PR of #16

    def test_a_milestone_set_after_the_merge_does_not_count(self):
        late = {"at": "2026-12-27T00:00:00Z", "milestone": 5}
        self.edit(26, milestones=[late])
        self.assertIn("| M2 | M2 | Date window |", self.row(26, self.root))

    def test_a_milestone_taken_off_before_the_merge_does_not_count(self):
        taken_off = [
            {"at": "2026-12-07T11:40:00Z", "milestone": 3},
            {"at": "2026-12-07T11:41:00Z", "milestone": None},
        ]
        self.edit(26, milestones=taken_off)
        self.assertIn("| M2 | M2 | Date window |", self.row(26, self.root))

    def test_an_issue_moved_after_the_merge_changes_no_origin(self):
        moved = [
            {"at": "2026-12-23T14:09:00Z", "milestone": 5},
            {"at": "2026-12-28T00:00:00Z", "milestone": 4},
        ]
        issue = {"number": 192, "relation": "closes", "milestones": moved}
        self.edit(308, issues=[issue])
        self.assertIn("| M5 | M5 |", self.row(308, self.root))

    def test_an_agents_choice_is_not_shown_as_the_owners(self):
        self.assertIn("Decided by an agent", self.row(202))

    def test_sources_that_disagree_are_named(self):
        conflicts = check().stdout.split("### Conflicts")[1].split("###")[0]
        self.assertEqual(
            [line.split("**")[1] for line in conflicts.splitlines() if line.startswith("- ")],
            ["#20", "#202", "#352"],
        )

    def test_a_merge_without_evidence_stays_in_the_denominator(self):
        self.edit(303, milestones=[], issues=[], merged_at="2026-12-28T00:00:00Z")
        self._drop_pr_303_record()
        report = check(self.root).stdout
        self.assertIn("111 of 112 PRs merged to `main` have a milestone. Unresolved: #303.", report)

    def test_a_pr_that_did_not_reach_main_is_excluded(self):
        excluded = check().stdout.split("### Excluded")[1].split("##")[0]
        for number in (22, 23, 24, 148):
            self.assertIn(f"#{number}", excluded)

    def test_a_pr_listed_twice_is_refused(self):
        self.edit(7, pull_request=8)
        self.refused("PR 8 is listed twice")

    def test_a_pr_without_files_is_refused(self):
        self.edit(72, files=[])
        self.refused("docs/evidence/m6/pulls.jsonl:34: invalid files")

    def test_a_value_of_the_wrong_kind_is_refused(self):
        early, late = "2026-12-12T13:00:00Z", "2026-12-12T13:01:00Z"
        for field, *values in (
            ("pull_request", float("nan"), True, -1, "72", 10**400),
            ("bot", "false", None),
            ("files", "README.md", [7]),
            ("merged_at", "yesterday", "2026-12-12T13:34:05.500Z", "2026-12-12T13:34:05+00:00"),
            ("created_at", None, "2026-12-13T00:00:00Z"),  # not after the merge
            ("milestones", "M3", [{"at": early, "milestone": True}], [{"milestone": 3}],
             [{"at": late, "milestone": 3}, {"at": early, "milestone": 2}]),
            ("issues", [{"number": 1}], {}),
            ("named_in", {"milestone": 3}, "docs/retros/m3.md"),
            ("carried_from", {"milestone": float("nan"), "path": "x"}, {"milestone": 0, "path": "x"}),
            ("decision", {"milestone": 3}),
        ):  # fmt: skip
            for value in values:
                with self.subTest(field=field, value=str(value)[:60]), self.preserve(self.PULLS):
                    self.edit(72, **{field: value})
                    self.refused("docs/evidence/m6/pulls.jsonl:34:")

    def test_a_milestone_that_is_not_frozen_is_refused(self):
        self.edit(303, milestones=[{"at": "2026-12-26T08:00:00Z", "milestone": 6}])
        self.refused(f"{self.PULLS}:{self.line_of(303)}: PR 303: M6 is not in the manifest")

    def test_so_is_one_that_did_not_decide(self):
        self.edit(202, milestones=[{"at": "2026-12-23T15:33:00Z", "milestone": 6}])
        self.refused(f"{self.PULLS}:{self.line_of(202)}: PR 202: M6 is not in the manifest")

    def _drop_pr_303_record(self):
        (self.root / "docs/reviews/m5/pr-303.jsonl").unlink()
        manifest = self.root / "docs/evidence/m6/manifest.json"
        frozen = json.loads(manifest.read_text(encoding="utf-8"))
        frozen["files"] = [file for file in frozen["files"] if "pr-303." not in file["path"]]
        manifest.write_text(json.dumps(frozen), encoding="utf-8")

    def test_carried_from_milestone_not_in_manifest_is_refused(self):
        for number, extra in (
            (308, {"carried_from": {"milestone": 6, "path": "docs/retros/m5.md"}}),
            (148, {"carried_from": {"milestone": 6, "path": "x"}}),
            (303, {"milestones": [], "issues": [], "merged_at": "2026-12-28T00:00:00Z",
                   "carried_from": {"milestone": 6, "path": "x"}}),
        ):
            with (
                self.subTest(number=number),
                self.preserve(self.PULLS, "docs/reviews/m5/pr-303.jsonl"),
            ):
                if number == 303:
                    self._drop_pr_303_record()
                self.edit(number, **extra)
                self.refused(
                    f"{self.PULLS}:{self.line_of(number)}: PR {number}: M6 is not in the manifest"
                )

    def test_issue_milestone_not_in_manifest_up_to_merge_is_refused(self):
        cases = (
            (308, "2026-12-27T03:02:51Z", [
                {"at": "2026-12-23T14:09:00Z", "milestone": 6},
                {"at": "2026-12-23T14:10:00Z", "milestone": 5},
            ]),
            (308, "2026-12-27T03:02:51Z", [
                {"at": "2026-12-23T14:09:00Z", "milestone": 6},
                {"at": "2026-12-23T14:10:00Z", "milestone": None},
            ]),
            (308, "2026-12-27T03:02:51Z", [
                {"at": "2026-12-23T14:09:00Z", "milestone": 5},
                {"at": "2026-12-27T03:02:51Z", "milestone": 6},
            ]),
            (303, "2026-12-28T00:00:00Z", [
                {"at": "2026-12-26T08:00:00Z", "milestone": 6},
                {"at": "2026-12-26T09:00:00Z", "milestone": None},
            ]),
        )
        for number, merged_at, history in cases:
            with (
                self.subTest(number=number, history=history),
                self.preserve(self.PULLS, "docs/reviews/m5/pr-303.jsonl"),
            ):
                extra = {"issues": [{"number": 192, "relation": "closes", "milestones": history}]}
                if number == 303:
                    self._drop_pr_303_record()
                    extra |= {"milestones": [], "merged_at": merged_at}
                self.edit(number, **extra)
                self.refused(
                    f"{self.PULLS}:{self.line_of(number)}: PR {number}: M6 is not in the manifest"
                )

    def test_post_merge_move_to_unfrozen_milestone_is_ignored(self):
        moved = [
            {"at": "2026-12-23T14:09:00Z", "milestone": 5},
            {"at": "2026-12-27T03:02:52Z", "milestone": 6},
        ]
        with self.preserve(self.PULLS):
            self.edit(308, issues=[{"number": 192, "relation": "closes", "milestones": moved}])
            self.assertIn("| M5 | M5 |", self.row(308, self.root))
        with self.preserve(self.PULLS):
            self.edit(26, milestones=[{"at": "2026-12-27T00:00:00Z", "milestone": 6}])
            self.assertIn("| M2 | M2 | Date window |", self.row(26, self.root))
        with self.preserve(self.PULLS):
            self.edit(
                148,
                issues=[{
                    "number": 192,
                    "relation": "closes",
                    "milestones": [{"at": "2026-12-23T14:09:00Z", "milestone": 6}],
                }],
            )
            self.assertEqual(check(self.root).returncode, 0)

    def test_a_merge_to_another_branch_counts_nowhere(self):
        self.edit(334, base="release")  # without a record, so it was also named as missing one
        report = check(self.root).stdout
        self.assertIn("111 of 111 PRs merged to `main` have a milestone.", report)
        self.assertIn("No finding record: #337.", report)

    def test_a_code_pr_merged_to_another_branch_leaves_m4s_count(self):
        self.edit(147, base="release")
        self.refused("M4: Code PRs is 16, published 17")

    def test_nothing_is_printed_when_a_pr_lacks_a_field(self):
        pulls = (self.root / self.PULLS).read_text()
        self.refreeze(self.PULLS, pulls.replace('"title": ', '"name": ', 1))
        self.refused("title")


class Gaps(Copy):
    def test_prs_without_the_record_they_should_have_are_named(self):
        report = check().stdout
        self.assertIn("No finding record: #334, #337.", report)
        self.assertIn("No attempt record: #350.", report)

    def test_empty_fields_are_counted_per_kind_of_record(self):
        report = check().stdout
        # Counted with a separate script on the same files.
        self.assertIn("| M4 findings | 31 | 727 | `base_sha` 7, `fixed_in` 208, `link` 564,", report)
        self.assertIn("| M5 attempts | 12 | 66 | `cached_tokens` 62,", report)

    def test_a_field_that_a_row_lacks_is_counted_as_absent(self):
        path = "docs/reviews/m5/pr-313.jsonl"
        rows = [json.loads(line) for line in (self.root / path).read_text().splitlines()]
        del rows[0]["introduced"]
        self.refreeze(path, "".join(json.dumps(row) + "\n" for row in rows))
        self.assertIn("`introduced` absent 1", check(self.root).stdout)


class Published(unittest.TestCase):
    def test_the_committed_inventory_is_what_the_check_prints(self):
        committed = (REPO / "docs/evidence/m6/inventory.md").read_text()
        self.assertEqual(check().stdout, committed)


if __name__ == "__main__":
    unittest.main()
