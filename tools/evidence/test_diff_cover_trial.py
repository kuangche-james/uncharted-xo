"""The diff-cover follow-up trial, checked through its one command (#341)."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE / "examples/diff-cover"
INTAKE = Path("docs/reviews/m6/diff-cover-trial")
SOURCE = "analytics/src/analytics/"
# The groups follow from the first byte of the hash, worked out with sha256sum: de, 34, f7, 77.
GROUPS = {
    ("307", "8125105757"): "A",
    ("307", "8125105759"): "A",
    ("156", "8125105758"): "B",
    ("310", "8125105757"): "B",
}
# A Git hook sets GIT_DIR, which would point these tests at the caller's repository.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def trial(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-B", HERE / "diff_cover_trial.py", *map(str, args)],
        cwd=cwd, env=ENV, capture_output=True, text=True, timeout=60,
    )  # fmt: skip


def both_sides(diff):
    """The files before and after, from a diff that has every line as context."""
    before, after = {}, {}
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            name = line.split(" b/")[1].strip()
            before[name], after[name] = "", ""
            in_header = True
        elif line.startswith("@@"):
            in_header = False
        elif not in_header:
            if line[0] in " -":
                before[name] += line[1:]
            if line[0] in " +":
                after[name] += line[1:]
    return before, after


class Repository(unittest.TestCase):
    """A pull request in a temporary repository, tested at its merge commit like in CI."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "repo"
        self.root.mkdir()
        self.report = Path(folder.name) / "coverage.xml"
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        user = ("-c", "user.name=CI", "-c", "user.email=ci@example.org")
        command = ["git", *user, "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args]
        return subprocess.check_output(command, cwd=self.root, env=ENV, text=True).strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def merge_topic(self):
        self.git("checkout", "-q", "main")
        self.git("reset", "-q", "--hard", self.base)
        self.git("merge", "-q", "--no-ff", "-m", "merge", "topic")
        self.tested = self.git("rev-parse", "HEAD")

    def pull_request(self, before, after):
        self.base = self.commit(before)
        self.git("checkout", "-q", "-b", "topic")
        self.head = self.commit(after)
        self.merge_topic()

    def example(self, number):
        diff, report = (
            gzip.decompress((EXAMPLES / f"pr-{number}.{kind}.gz").read_bytes())
            for kind in ("diff", "xml")
        )
        self.report.write_bytes(report)
        self.pull_request(*both_sides(diff.decode()))

    def check(self, cwd=".", **replaced):
        args = {"head": self.head, "tested": self.tested} | replaced
        return trial("check", *args.values(), self.report, cwd=self.root / cwd)

    def checked(self, **replaced):
        done = self.check(**replaced)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)


class Check(Repository):
    def test_pr_307_has_the_misses_that_github_showed(self):
        # The owner's screenshot of the live report: docs/evidence/m5/pr-analysis.md.
        self.example(307)
        found = self.checked()
        self.assertEqual(found["status"], "misses")
        self.assertEqual((found["covered"], found["measurable"]), (59, 61))
        self.assertEqual(found["missed"], {SOURCE + "transforms.py": [214, 215]})
        shas = {"base": self.base, "head": self.head, "tested": self.tested}
        self.assertEqual({name: found[name] for name in shas}, shas)
        digest = hashlib.sha256(self.report.read_bytes()).hexdigest()
        self.assertEqual(found["coverage_sha256"], digest)

    def test_pr_156_misses_only_the_returns_of_marimo_cells(self):
        self.example(156)
        found = self.checked()
        self.assertEqual((found["covered"], found["measurable"]), (35, 39))
        self.assertEqual(found["missed"], {SOURCE + "workbench.py": [186, 217, 224, 270]})

    def refused(self, status, *words, **replaced):
        """The answer when a report can't be used: a reason, and no count to mistake for one."""
        found = self.checked(**replaced)
        self.assertEqual(found["status"], status)
        for word in words:
            self.assertIn(word, found["reason"])
        self.assertEqual([found[k] for k in ("covered", "measurable", "missed")], [None] * 3)

    def test_a_report_of_another_merge_is_stale(self):
        self.example(307)
        moved = self.commit({"README.md": "a push after the run\n"})
        self.refused("stale", "head", head=moved)
        self.refused("stale", "merge", tested=moved)

    def test_a_report_of_other_code_is_stale(self):
        self.example(307)
        name = SOURCE + "transforms.py"
        self.git("checkout", "-q", "topic")
        text = (self.root / name).read_text()
        self.head = self.commit({name: "# one line more than the report knows\n" + text})
        self.merge_topic()
        self.refused("stale", "transforms.py")

    def small(self, before, after, report='<line number="1" hits="1"/><line number="2" hits="1"/>'):
        name = SOURCE + "a.py"
        self.report.write_text(
            f'<coverage><class filename="a.py"><lines>{report}</lines></class></coverage>'
        )
        self.pull_request({name: before}, {name: after})

    def test_no_misses_differs_from_nothing_to_measure(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        found = self.checked()
        self.assertEqual((found["status"], found["covered"]), ("no_misses", 1))

        self.setUp()
        self.small("a = 1\nb = 2\n", "a = 1\nb = 2\n# note\n")
        found = self.checked()
        self.assertEqual((found["status"], found["measurable"]), ("not_measurable", 0))

    def test_a_merge_without_analytics_source_has_nothing_to_measure(self):
        self.report.write_text("<coverage/>")
        self.pull_request({"README.md": "a\n"}, {"README.md": "b\n", "tools/x.py": "x = 1\n"})
        self.assertEqual(self.checked()["status"], "not_measurable")

    def test_a_missing_or_unreadable_report_is_unavailable(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        for content in ('<?xml version="1.0" encoding="nope"?><coverage/>', "<coverage>", "<coverage/>", "", '<c><class filename="a.py">'
                        '<line number="x" hits="1"/></class></c>'):  # fmt: skip
            with self.subTest(content):
                self.report.write_text(content)
                self.refused("unavailable")
        self.report.unlink()
        self.refused("unavailable")
        self.assertIsNone(self.checked()["coverage_sha256"])

    def change_one_line(self):
        self.pull_request({SOURCE + "a.py": "a = 1\n"}, {SOURCE + "a.py": "a = 2\n"})

    def test_conflicting_hits_are_unavailable_in_either_order(self):
        self.change_one_line()
        for first, second in ((0, 1), (1, 0), (1, 2)):
            with self.subTest(first=first, second=second):
                self.report.write_text(
                    '<coverage><class filename="a.py">'
                    f'<line number="1" hits="{first}"/><line number="1" hits="{second}"/>'
                    '</class></coverage>'
                )
                self.refused("unavailable", "conflicting", "a.py", "1")

    def test_invalid_hit_counts_cannot_cover_a_line(self):
        self.change_one_line()
        for hits in ("-1", "1_0", "NaN", "1.5", "", None):
            with self.subTest(hits=hits):
                attribute = "" if hits is None else f' hits="{hits}"'
                self.report.write_text(
                    f'<class filename="a.py"><line number="1"{attribute}/></class>'
                )
                self.refused("unavailable", "invalid hits", "a.py", "1")

    def test_a_second_class_cannot_replace_coverage_for_the_same_file(self):
        self.change_one_line()
        missed = '<class filename="a.py"><line number="1" hits="0"/></class>'
        covered = '<class filename="a.py"><line number="1" hits="1"/></class>'
        for other in ('<class filename="a.py"/>', covered):
            with self.subTest(other=other):
                self.report.write_text(f"<coverage>{missed}{other}</coverage>")
                self.refused("unavailable", "conflicting", "a.py")

    def test_identical_entries_count_a_missed_line_once(self):
        self.change_one_line()
        line = '<line number="1" hits="0"/>'
        entry = f'<class filename="a.py">{line}{line}</class>'
        self.report.write_text(f"<coverage>{entry}{entry}</coverage>")
        found = self.checked()
        self.assertEqual(found["status"], "misses")
        self.assertEqual(found["measurable"], 1)
        self.assertEqual(found["missed"], {SOURCE + "a.py": [1]})

    def test_a_changed_file_that_the_report_lacks_is_named(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        self.report.write_text(self.report.read_text().replace("a.py", "z.py"))
        self.refused("unavailable", "a.py")

    def test_the_readers_own_git_settings_change_nothing(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        before = self.checked()
        for setting, value in (("noprefix", "true"), ("renames", "false"), ("relative", "true"),
                               ("indentHeuristic", "false")):  # fmt: skip
            self.git("config", f"diff.{setting}", value)
        self.assertEqual(self.checked(cwd="analytics"), before)
        self.assertEqual(before["measurable"], 1)

    def test_a_renamed_file_counts_only_what_changed(self):
        text = "".join(f"x{n} = {n}\n" for n in range(1, 21))
        lines = "".join(f'<line number="{n}" hits="{n // 21}"/>' for n in range(1, 22))
        self.report.write_text(f'<c><class filename="b.py">{lines}</class></c>')
        self.base = self.commit({SOURCE + "a.py": text})
        self.git("config", "diff.renames", "false")
        self.git("checkout", "-q", "-b", "topic")
        self.git("mv", SOURCE + "a.py", SOURCE + "b.py")
        self.head = self.commit({SOURCE + "b.py": text + "y = 1\n"})
        self.merge_topic()
        self.assertEqual(self.checked()["measurable"], 1)

    def test_a_statement_that_starts_with_a_bracket_line_is_no_other_code(self):
        # coverage.py counts the lines of `match`, `case (`, both bodies and `@(`.
        code = 'match 1:\n    case (\n        1\n        | 2\n    ):\n        a = 1\n'
        code += "@(\n    print\n)\ndef f():\n    pass\n"
        lines = "".join(f'<line number="{n}" hits="1"/>' for n in (1, 2, 6, 7, 10, 11))
        self.small("a = 1\n", code, lines)
        self.assertEqual(self.checked()["status"], "no_misses")

    def test_an_odd_line_end_is_still_one_line(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        self.git("checkout", "-q", "topic")
        (self.root / SOURCE / "a.py").write_bytes(b"a = 1\nb = 2\n# x\r\r\n")
        self.head = self.commit({})
        self.merge_topic()
        self.assertEqual(self.checked()["measurable"], 1)

    def test_changes_close_together_are_counted_apart(self):
        lines = "".join(f'<line number="{n}" hits="0"/>' for n in range(1, 6))
        self.small("a = 1\nb = 1\nc = 1\nd = 1\ne = 1\n", "a = 2\nb = 1\nc = 2\nd = 1\ne = 1\n", lines)
        self.git("config", "diff.interHunkContext", "9")
        self.assertEqual(self.checked()["missed"], {SOURCE + "a.py": [1, 3]})

    def test_a_deleted_file_adds_nothing(self):
        files = {SOURCE + "a.py": "a = 1\n", SOURCE + "b.py": "b = 1\n"}
        self.report.write_text('<c><class filename="b.py"><line number="1" hits="1"/>'
                               '<line number="2" hits="0"/></class></c>')  # fmt: skip
        self.base = self.commit(files)
        self.git("checkout", "-q", "-b", "topic")
        (self.root / SOURCE / "a.py").unlink()
        self.head = self.commit({SOURCE + "b.py": "b = 1\nc = 2\n"})
        self.merge_topic()
        self.assertEqual(self.checked()["missed"], {SOURCE + "b.py": [2]})

    def test_a_failed_git_call_is_an_error_and_no_answer(self):
        self.small("a = 1\n", "a = 1\nb = 2\n")
        for replaced in ({"tested": "0" * 40}, {"head": "--help"}):
            with self.subTest(replaced):
                done = self.check(**replaced)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertNotIn("Traceback", done.stderr)
                self.assertTrue(done.stderr)


class Draw(Repository):
    def draw(self, *args):
        self.saved = self.root.parent / "check.json"
        if not self.saved.exists():
            self.example(307)
            self.saved.write_text(self.check().stdout)
        done = trial("draw", *args, self.saved)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        group, _, prompt = done.stdout.partition("\n\n")
        return group, prompt

    def test_the_draw_can_be_repeated_by_hand(self):
        # printf 'diff-cover-trial-1:307:8125105757' | sha256sum, and so on: an even first byte is A.
        for args, group in GROUPS.items():
            with self.subTest(args):
                self.assertEqual(self.draw(*args)[0], f"Group {group}")

    def test_only_group_b_sees_the_missed_lines_and_nothing_else_differs(self):
        a, b = (next(args for args, group in GROUPS.items() if group == wanted) for wanted in "AB")
        without, hinted = (self.draw(*args)[1] for args in (a, b))
        for sha in (self.tested, self.base):  # their digits can look like any number
            self.assertIn(sha, without)
            without, hinted = (prompt.replace(sha, "SHA") for prompt in (without, hinted))
        without, hinted = without.replace(a[0], "N"), hinted.replace(b[0], "N")
        hint = "analytics/src/analytics/transforms.py: 214, 215"
        self.assertIn(hint, hinted)
        self.assertNotIn("transforms.py", without)
        start = hinted.index("## Lines that no test ran")
        self.assertEqual(hinted[:start].rstrip(), without.rstrip())
        for prompt in (without, hinted):
            for leak in ("59", "61", "%", "Group", "hint", "trial"):
                self.assertNotIn(leak, prompt)

    def test_a_report_without_verified_misses_gets_no_draw(self):
        self.draw("307", "8125105757")
        good = json.loads(self.saved.read_text())
        unusable = good | dict.fromkeys(("covered", "measurable", "missed"))
        answers = {
            "stale": unusable | {"status": "stale"},
            "unavailable": unusable | {"status": "unavailable"},
            "no_misses": good | {"status": "no_misses", "covered": 61, "missed": {}},
        }
        for status in answers:
            with self.subTest(status):
                self.saved.write_text(json.dumps(answers[status]))
                done = trial("draw", "307", "8125105757", self.saved)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertIn(status, done.stderr)

    def test_a_damaged_check_gets_no_draw(self):
        self.draw("307", "8125105757")
        good = json.loads(self.saved.read_text())
        for bad in (good | {"missed": None}, good | {"base": "x"}, [], {"status": "misses"}):
            with self.subTest(bad):
                self.saved.write_text(json.dumps(bad))
                done = trial("draw", "307", "8125105757", self.saved)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertNotIn("Traceback", done.stderr)

    def test_a_wrong_command_is_refused_without_a_group(self):
        self.draw("307", "8125105757")
        good = self.saved
        for args in ((), ("draw",), ("draw", "307", "x", "missing.json"), ("other",),
                     ("draw", "307", "1", "missing.json"), ("check", "a"),
                     ("draw", "-307", "1", good), ("draw", "0", "0", good),
                     ("draw", "8125105757", "307", good)):  # fmt: skip
            with self.subTest(args):
                done = trial(*args)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                self.assertNotIn("Traceback", done.stderr)


def confirmed(before="fail", after="pass"):
    return {
        "command": "uv run pytest tests/test_airbox.py",
        "before_sha": "5f5b031eee6d8e31f6b213deb9e14f7aaa64886d", 
        "before": before, "after_sha": "b" * 40, "after": after,
    }  # fmt: skip


class Checkout(Repository):
    def test_checkout_preserves_cohort_bytes_with_automatic_line_endings(self):
        attributes = (HERE.parents[1] / ".gitattributes").read_text()
        names = ["cohort.json", "cohort-v3.json", "cohort-v10.json"]
        paths = [(INTAKE / name).as_posix() for name in names]
        sample = '{\n  "version": 3\n}\n'
        self.commit({".gitattributes": attributes, **dict.fromkeys(paths, sample)})
        self.git("config", "core.autocrlf", "true")
        for path in paths:
            with self.subTest(snapshot=path):
                target = self.root / path
                target.unlink()
                self.git("checkout-index", "--", path)
                self.assertEqual(target.read_bytes(), sample.encode())


class Report(unittest.TestCase):
    """The committed example, and copies of it with one thing changed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cohort.json"
        self.cohort = json.loads((EXAMPLES / "cohort.json").read_text())
        self.marimo, self.quota, self.gap, self.clean, self.stale = self.cohort["pull_requests"]

    def run_report(self):
        self.path.write_text(json.dumps(self.cohort))
        return trial("report", self.path)

    def printed(self):
        done = self.run_report()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def row(self, label):
        """The cells for groups A and B in the row with this label."""
        line = next(x for x in self.printed().splitlines() if x.startswith(f"| {label} |"))
        return [cell.strip() for cell in line.split("|")[2:-1]]

    def refused(self, *words):
        done = self.run_report()
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertNotIn("Traceback", done.stderr)
        for word in words:
            self.assertIn(word, done.stderr)

    def test_the_guides_point_to_the_latest_report_and_every_snapshot_still_works(self):
        root = HERE.parents[1]
        folder = root / INTAKE
        frozen = folder / "cohort.json"
        third = folder / "cohort-v3.json"
        paths = {frozen, third, *folder.glob("cohort*.json")}
        snapshots = {path: json.loads(path.read_bytes()) for path in paths}
        by_version = sorted(paths, key=lambda p: snapshots[p]["version"])
        enrolled = []
        for path in by_version:
            with self.subTest(snapshot=path.name):
                done = trial("report", path)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                cohort = snapshots[path]
                version = cohort["version"]
                self.assertEqual(path.name, "cohort.json" if version == 2 else f"cohort-v{version}.json")
                numbers = [entry["pull_request"] for entry in cohort["pull_requests"]]
                self.assertEqual(numbers[:len(enrolled)], enrolled)
                if path == frozen:
                    self.assertEqual(numbers, [386, 389])
                if path == third:
                    self.assertEqual(numbers, [386, 389, 392, 396, 398])
                self.assertIn(f"| Enrolled | {len(numbers)} of 20 |", done.stdout)
                enrolled = numbers

        current = by_version[-1]
        command = "python3 -B tools/evidence/diff_cover_trial.py report "
        index = (folder / "README.md").read_text()
        self.assertIn(f"]({current.name})", index)
        self.assertEqual(
            [line for line in index.splitlines() if line.startswith(command)],
            [command + (INTAKE / current.name).as_posix()],
        )
        guide = (HERE / "diff-cover-trial.md").read_text()
        records = (root / "docs/reviews/README.md").read_text()
        self.assertIn(command + (INTAKE / third.name).as_posix(), guide.splitlines())
        self.assertIn("](../../docs/reviews/m6/diff-cover-trial/README.md)", guide)
        self.assertIn("](m6/diff-cover-trial/README.md)", records)

    def test_the_example_counts_every_pr_and_every_assignment(self):
        self.assertEqual(self.row("Enrolled"), ["5 of 20"])
        self.assertEqual(self.row("Complete baseline"), ["5"])
        self.assertEqual(self.row("Qualifying"), ["3"])
        self.assertEqual(self.row("Assigned"), ["1", "2"])
        self.assertEqual(self.row("Completed"), ["0", "2"])
        self.assertEqual(self.row("PRs with an additional confirmed defect, missing outcomes"), ["1", "0"])
        self.assertEqual(self.row("PRs with newly verified protection, missing outcomes"), ["1", "0"])
        # A failed follow-up stays in its group, and nothing completed is no rate of zero.
        self.assertEqual(self.row("PRs with an additional confirmed defect, of assigned"), ["0 of 1", "0 of 2"])
        self.assertEqual(self.row("PRs with newly verified protection, of assigned"), ["0 of 1", "1 of 2"])
        self.assertEqual(self.row("PRs with newly verified protection, of known outcomes"), ["unknown", "1 of 2"])
        self.assertEqual(self.row("Unique test gaps"), ["0", "1"])
        self.assertEqual(self.row("No test warranted"), ["0", "1"])
        self.assertEqual(self.row("Extra invocations"), ["1", "2"])
        self.assertEqual(self.row("#9003"), ["stale", "", ""])
        self.assertEqual(self.row("#9002"), ["no missed lines", "", ""])
        self.assertEqual(self.row("#9001"), ["assigned", "A", "quota_exhausted"])

    def test_a_defect_needs_a_reproducer_that_fails_before_and_passes_after(self):
        finding = self.gap["findings"][0]
        finding["verdict"] = "confirmed defect"
        self.refused("#307", "reproducer")
        finding["reproducer"] = confirmed(before="pass")
        self.refused("#307", "reproducer")
        for wrong in ({"after_sha": self.gap["coverage"]["tested"]}, {"before_sha": "c" * 40}):
            finding["reproducer"] = confirmed() | wrong
            self.refused("#307", "enrolled revision")
        finding["reproducer"] = confirmed()
        self.assertEqual(self.row("PRs with an additional confirmed defect, of assigned"), ["0 of 1", "1 of 2"])

    def test_a_duplicate_earns_nothing(self):
        finding = self.gap["findings"][0]
        finding |= {"verdict": "confirmed defect", "reproducer": confirmed(), "same_as": "pr307-1"}
        label = "PRs with an additional confirmed defect, of assigned"
        self.assertEqual(self.row(label), ["0 of 1", "0 of 2"])
        self.assertEqual(self.row("PRs with newly verified protection, of assigned"), ["0 of 1", "0 of 2"])
        self.assertEqual(self.row("Duplicates of earlier findings"), ["0", "1"])

    def test_one_behavior_counts_once(self):
        self.gap["findings"].append(self.gap["findings"][0] | {"id": "307-2"})
        self.assertEqual(self.row("Unique test gaps"), ["0", "1"])
        finding = self.gap["findings"][0]
        mutation = finding["mutations"][0] | {"revision": self.marimo["coverage"]["tested"]}
        self.marimo["findings"] = [finding | {"id": "156-2", "mutations": [mutation]}]
        self.assertEqual(self.row("Unique test gaps"), ["0", "1"])
        label = "PRs with newly verified protection, of assigned"
        self.assertEqual(self.row(label), ["0 of 1", "2 of 2"])

    def test_a_behavior_known_as_a_duplicate_earns_nothing_under_another_id(self):
        copy = self.gap["findings"][0] | {"id": "307-2", "same_as": "pr307-1"}
        self.gap["findings"].append(copy)
        self.assertEqual(self.row("Unique test gaps"), ["0", "0"])

    def test_one_proven_gain_settles_a_pr_with_other_findings_open(self):
        proven = self.gap["findings"][0]
        for verdict, kind in (("real test gap", "newly verified protection"),
                              ("confirmed defect", "an additional confirmed defect")):  # fmt: skip
            with self.subTest(verdict):
                proven |= {"verdict": verdict, "reproducer": confirmed()}
                other = proven | {"id": "307-2", "behavior": "other", "verdict": "unknown",
                                  "reproducer": None, "test": None, "mutations": []}  # fmt: skip
                self.gap["findings"] = [proven, other]
                self.assertEqual(self.row(f"PRs with {kind}, of known outcomes")[1], "1 of 2")
                self.assertEqual(self.row(f"PRs with {kind}, missing outcomes")[1], "0")

    def test_revision_credit_for_mutation_protection(self):
        from unittest.mock import patch

        # A dotted unittest invocation from the repo root omits the script directory.
        with patch.object(sys, "path", [str(HERE), *sys.path]):
            from diff_cover_trial import report

        mutation = self.gap["findings"][0]["mutations"][0]
        tested = self.gap["coverage"]["tested"]
        # Even a matching short SHA cannot establish which revision ran.
        unrelated = tested[:7] + "f" * 33
        for revision, assigned, known, missing, new, invalid in (
            (tested, "1 of 2", "1 of 2", "0", "1", "0"),
            (unrelated, "0 of 2", "0 of 1", "1", "0", "1"),
        ):
            with self.subTest(revision=revision):
                mutation["revision"] = revision
                output = self.printed()
                self.assertEqual(report(str(self.path)), output)
                label = "PRs with newly verified protection"
                self.assertIn(f"| {label}, of assigned | 0 of 1 | {assigned} |", output)
                self.assertIn(f"| {label}, of known outcomes | unknown | {known} |", output)
                self.assertIn(f"| {label}, missing outcomes | 1 | {missing} |", output)
                self.assertIn(f"| Mutations: new protection | 0 | {new} |", output)
                self.assertIn(f"| Mutations: invalid | 0 | {invalid} |", output)

    def test_an_added_test_revision_takes_precedence_over_the_tested_merge(self):
        finding = self.gap["findings"][0]
        finding["test"]["revision"] = "a" * 40
        label = "PRs with newly verified protection, of assigned"
        self.assertEqual(self.row(label)[1], "0 of 2")
        finding["mutations"][0]["revision"] = "a" * 40
        self.assertEqual(self.row(label)[1], "1 of 2")

    def test_a_mismatched_run_does_not_hide_valid_mutations(self):
        runs = self.gap["findings"][0]["mutations"]
        runs.append(runs[0] | {"id": "307-1-b", "revision": "f" * 40})
        self.assertEqual(self.row("Mutations: new protection")[1], "1")
        self.assertEqual(self.row("Mutations: invalid")[1], "1")
        self.assertEqual(self.row("PRs with newly verified protection, of known outcomes")[1], "1 of 2")

    def test_only_a_mutation_the_old_tests_miss_proves_new_protection(self):
        mutation = self.gap["findings"][0]["mutations"][0]
        good = dict(mutation)
        for change, outcome in (
            ({}, "new protection"),
            ({"existing": "fail"}, "existing protection"),
            ({"with_new": "pass"}, "survived"),
            ({"intended_reason": False}, "unrelated failure"),
            ({"intended_reason": None}, "reason unknown"),
            ({"correct": "fail"}, "invalid"),
            ({"restored": "fail"}, "invalid"),
            ({"existing": "flaky"}, "flaky"),
            ({"existing": "blocked"}, "blocked"),
            ({"restored": "not_run"}, "not run"),
            ({"equivalent": True}, "equivalent"),
        ):
            with self.subTest(outcome=outcome, **change):
                mutation.clear()
                mutation |= good | change
                self.assertEqual(self.row(f"Mutations: {outcome}"), ["0", "1"])
                undecided = outcome in ("reason unknown", "invalid", "flaky", "blocked", "not run",
                                        "equivalent")  # fmt: skip
                label = "PRs with newly verified protection, missing outcomes"
                self.assertEqual(self.row(label), ["1", "1" if undecided else "0"])
                protected = "1 of 2" if outcome == "new protection" else "0 of 2"
                label = "PRs with newly verified protection, of assigned"
                self.assertEqual(self.row(label)[1], protected)
                label = "PRs with an additional confirmed defect, of assigned"
                self.assertEqual(self.row(label)[1], "0 of 2")

    def test_a_new_test_without_a_mutation_run_is_a_missing_outcome(self):
        finding = self.gap["findings"][0]
        finding["mutations"] = []
        label = "PRs with newly verified protection, missing outcomes"
        self.assertEqual(self.row(label), ["1", "1"])
        finding["test"] = None  # Not written yet.
        self.assertEqual(self.row(label), ["1", "1"])
        finding["resolution"] = "answered"  # The owner declined the test, so there is nothing to verify.
        self.assertEqual(self.row(label), ["1", "0"])

    def test_a_broken_baseline_keeps_its_assignment_and_loses_its_credit(self):
        for change in (
            {"hints_seen_early": True}, {"hints_seen_early": None},
            {"reviews": [review | {"status": "timed_out"} for review in self.gap["reviews"]]},
        ):  # fmt: skip
            with self.subTest(change):
                saved = dict(self.gap)
                self.gap |= change
                self.assertEqual(self.row("Assigned"), ["1", "2"])
                self.assertEqual(self.row("PRs with newly verified protection, missing outcomes"), ["1", "1"])
                label = "PRs with newly verified protection, of assigned"
                self.assertEqual(self.row(label), ["0 of 1", "0 of 2"])
                self.assertEqual(self.row("Qualifying"), ["2"])
                self.gap |= saved

    def test_an_unknown_verdict_is_a_missing_outcome(self):
        self.marimo["findings"][0]["verdict"] = "unknown"
        self.assertEqual(self.row("PRs with newly verified protection, missing outcomes"), ["1", "1"])

    def test_wrong_exposure_is_flagged_in_the_assigned_group(self):
        self.gap["follow_up"]["hints_shown"] = False
        self.assertEqual(self.row("Not shown as assigned"), ["0", "1"])
        self.assertEqual(self.row("Exposure unknown"), ["0", "0"])
        self.quota["follow_up"]["hints_shown"] = None
        self.assertEqual(self.row("Not shown as assigned"), ["0", "1"])
        self.assertEqual(self.row("Exposure unknown"), ["1", "0"])
        self.assertEqual(self.row("Assigned"), ["1", "2"])

    def test_skips_are_listed_and_never_assigned(self):
        empty = dict.fromkeys(self.gap["follow_up"]) | {"decision": "declined", "comment_id": 2}
        self.gap |= {"follow_up": empty, "findings": []}
        self.marimo |= {"follow_up": None, "findings": []}
        self.quota |= {"follow_up": None, "state": "closed"}
        self.assertEqual(self.row("Assigned"), ["0", "0"])
        self.assertEqual(self.row("#307"), ["declined", "", ""])
        self.assertEqual(self.row("#156"), ["waiting for the owner", "", ""])
        self.assertEqual(self.row("#9001"), ["withdrawn", "", ""])
        self.gap |= {"follow_up": None, "reviews": []}
        self.assertEqual(self.row("#307"), ["incomplete baseline", "", ""])

    def test_a_cohort_that_breaks_the_rules_gives_no_report(self):
        first = self.cohort["pull_requests"]
        finding, follow_up = self.gap["findings"][0], self.gap["follow_up"]
        for target, change, words in (
            (follow_up, {"group": "A"}, ("#307", "draw")),
            (follow_up, {"reviewer": "claude"}, ("#307", "author")),
            (follow_up, {"reviewer": "codex"} | {"group": None}, ("#307", "lacks")),
            (self.gap, {"reviews": self.gap["reviews"][:1]}, ("#307", "assigned reviewers")),
            (finding, {"id": self.marimo["findings"][0]["id"]}, ("#307", "used twice")),
            (self.gap, {"run_id": -1}, ("#307", "run_id")),
            (self.gap["coverage"], {"covered": 1e99}, ("#307", "coverage: invalid covered")),
            (follow_up, {"status": "failed"}, ("#307", "finding")),
            (follow_up, {"decision": "declined"}, ("#307", "declined")),
            (self.gap["coverage"], {"status": "stale"}, ("#307", "coverage")),
            (self.gap["coverage"], {"covered": 60}, ("#307", "coverage")),
            (self.gap, {"enrolled_at": "2026-12-01T12:00:00Z"}, ("#307", "order")),
            (self.marimo, {"enrolled_at": "2026-11-30T00:00:00Z"}, ("#156", "activated")),
            (self.gap, {"pull_request": 156}, ("#156", "twice")),
            (self.gap, {"note": "two\nlines"}, ("#307", "note")),
            (self.gap, {"pull_request": True}, ("entry 3", "pull_request")),
            (self.gap, {"email": "someone@example.org"}, ("#307", "fields")),
            (finding, {"verdict": "great"}, ("#307", "verdict")),
            (finding, {"test": None}, ("#307", "test")),
            (finding, {"mutations": [7]}, ("#307", "mutations")),
            (self.cohort, {"activated_at": None}, ("activated",)),
            (self.cohort, {"schema_version": 2}, ("schema_version",)),
            (self.cohort, {"pull_requests": first * 5}, ("20",)),
            (self.cohort, {"pull_requests": [7]}, ("entry 1",)),
        ):
            with self.subTest(change):
                saved = dict(target)
                target |= change
                self.refused(*words)
                target.clear()
                target |= saved

    def test_a_missing_field_is_refused(self):
        del self.gap["follow_up"]["group"]
        self.refused("#307", "follow_up: its fields must be")

    def test_every_problem_is_named_at_once(self):
        self.gap["state"] = self.stale["author"] = "?"
        self.refused("#307", "state", "#9003", "author")

    def test_an_unreadable_cohort_is_refused(self):
        for text in ("", "[]", "{", '{"version": NaN}', '{"version": 1, "version": 2}', "\udcff"):
            with self.subTest(text):
                self.path.write_bytes(text.encode(errors="surrogateescape"))
                done = trial("report", self.path)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
