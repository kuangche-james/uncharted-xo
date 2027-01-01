"""Replay PR events at the GitHub boundary without starting an agent."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from archive import archive
from archive_batch import collect
from assign import assign
from audit import audit
from review_record import refresh
from test_archive_batch import Repository, development, finding, mark_merged, record
from test_audit import review
from test_publisher import assigned, comment


class ReviewRecord(unittest.TestCase):
    def test_307_waits_for_both_then_reports_both_at_merge(self):
        hub = development(307, path="analytics/workbench.py", milestone=None)
        hub.comments.clear()
        hub.pull.update(state="open", merged=False, merged_at=None)
        refresh(hub, 307)
        [run] = hub.runs
        self.assertEqual((run["name"], run["status"]), ("Review record", "queued"))
        hub.pull.update(state="closed", merged=True, merged_at="2026-12-27T02:45:08Z")
        refresh(hub, 307)
        [run] = hub.runs
        self.assertEqual((run["status"], run["conclusion"]), ("completed", "failure"))
        self.assertIn("milestone", run["output"]["summary"])
        self.assertIn("self-review", run["output"]["summary"])

    def test_382_late_comment_repairs_the_same_check(self):
        hub = development(
            382, path="tools/review-checks/publisher.py", merged_at="2026-12-29T12:33:28Z"
        )
        late = hub.comments.pop()
        refresh(hub, 382)
        self.assertEqual(hub.runs[0]["conclusion"], "failure")
        late.update(created_at="2026-12-29T12:34:33Z", updated_at="2026-12-29T12:34:33Z")
        hub.comments.append(late)
        refresh(hub, 382)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "success")
        self.assertNotIn("Missing", run["output"]["summary"])

    def test_malformed_or_duplicate_publications_explain_the_gap_without_echoing_input(self):
        for body, reason in (
            ("private", "missing"),
            ("Self-review findings\nprivate", "malformed"),
            ("Self-review findings\n```jsonl\nprivate\n```", "malformed"),
            ('Self-review findings\n```jsonl\n{"private":1}\n```', "malformed"),
            ("Self-review findings\n```jsonl\n\n```", "duplicate"),
        ):
            with self.subTest(body=body):
                hub = development(381)
                if reason == "duplicate":
                    hub.comments.append(comment(body, id=61))
                else:
                    hub.comments[0]["body"] = body
                refresh(hub, 381)
                [run] = hub.runs
                self.assertEqual(run["conclusion"], "failure")
                self.assertIn(reason, run["output"]["summary"].lower())
                self.assertNotIn("private", str(run["output"]))

    def test_366_and_381_need_records_even_for_docs_but_archive_and_dependabot_do_not(self):
        for n, path in ((366, "docs/adr/0007.md"), (381, "tools/review-checks/archive_batch.py")):
            # GitHub still returns draft=true for merged PR #381.
            hub = development(n, path=path, draft=n == 381)
            hub.comments.clear()
            refresh(hub, n)
            self.assertEqual(hub.runs[0]["conclusion"], "failure")
        for hub in (
            development(391, path="docs/reviews/m6/pr-381.jsonl"),
            development(391, path="docs/reviews/m6/diff-cover-trial/cohort.json"),
            development(391, user={"login": "dependabot[bot]"}),
            development(391, state="open", merged=False, draft=True),
            development(391, merged=False, merged_at=None),
        ):
            hub.comments.clear()
            refresh(hub, 391)
            self.assertEqual(hub.writes, [])

    def test_hold_advice_does_not_distinguish_zero_from_findings(self):
        hub = assigned(author="codex")
        hub.pull.update(milestone={"number": 6}, user={"login": "dev"})
        hub.runs[0].update(status="in_progress")
        refresh(hub, 300)
        run = hub.runs[-1]
        self.assertEqual(run["status"], "queued")
        self.assertIn("Hold", run["output"]["summary"])
        self.assertIn("released", run["output"]["summary"])
        hub.pull["body"] += "\nAll self-reviews found nothing.\n"
        refresh(hub, 300)
        empty = run["output"].copy()
        hub.pull["body"] = ""
        hub.comments.append(record("Self-review findings", finding()))
        refresh(hub, 300)
        self.assertEqual(run["output"], empty)
        self.assertIn("Hold", run["output"]["summary"])

    def test_edit_delete_milestone_and_push_refresh_the_current_head_only(self):
        hub = development(300, state="open", merged=False, merged_at=None)
        refresh(hub, 300)
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "success")
        hub.comments[0]["body"] = "unrelated"
        refresh(hub, 300)
        self.assertEqual(run["status"], "queued")
        # A PATCH with any conclusion forces completed, even if status says queued.
        self.assertNotIn("conclusion", hub.writes[-1][1])
        hub.comments.clear()
        hub.pull.update(body="Self-reviews found no issues.", milestone=None)
        refresh(hub, 300)
        self.assertIn("Missing: milestone", run["output"]["summary"])
        hub.pull["head"]["sha"] = "e" * 40
        hub.pull["milestone"] = {"number": 6}
        refresh(hub, 300)
        self.assertEqual(len(hub.runs), 2)
        self.assertEqual(hub.runs[-1]["head_sha"], "e" * 40)
        self.assertEqual(hub.runs[-1]["conclusion"], "success")

    def test_closing_without_merge_retires_an_open_check_without_failing(self):
        hub = development(300, state="open", merged=False, merged_at=None)
        hub.comments.clear()
        refresh(hub, 300)
        hub.pull.update(state="closed")
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual((run["status"], run["conclusion"]), ("completed", "cancelled"))

    def test_workflow_serializes_pr_and_comment_events_and_uses_only_main(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/review-checks-record.yml"
        workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(set(workflow["on"]), {"pull_request_target", "issue_comment"})
        self.assertEqual(
            set(workflow["on"]["pull_request_target"]["types"]),
            {
                "opened",
                "reopened",
                "synchronize",
                "edited",
                "closed",
                "ready_for_review",
                "converted_to_draft",
                "milestoned",
                "demilestoned",
            },
        )
        self.assertEqual(
            set(workflow["on"]["issue_comment"]["types"]), {"created", "edited", "deleted"}
        )
        self.assertEqual(
            workflow["permissions"],
            {
                "contents": "read",
                "pull-requests": "read",
                "checks": "write",
            },
        )
        [job] = workflow["jobs"].values()
        self.assertIn("github.event.issue.pull_request", job["if"])
        self.assertEqual(
            job["concurrency"],
            {
                "group": "review-record-${{ github.event.pull_request.number || github.event.issue.number }}",
                "queue": "max",
            },
        )
        checkout, check = job["steps"]
        self.assertEqual(checkout["with"]["ref"], "${{ github.event.repository.default_branch }}")
        self.assertEqual(checkout["with"]["persist-credentials"], "false")
        self.assertNotIn("secrets.", str(workflow))
        self.assertEqual(check["run"], 'python3 tools/review-checks/review_record.py "$NUMBER"')

    def test_record_never_becomes_a_reviewer_or_changes_archived_evidence(self):
        hub = assigned(author="codex")
        hub.pull.update(milestone={"number": 6}, user={"login": "dev"}, title="Example")
        refresh(hub, 300)
        assign(hub, 300)
        review(hub, "claude")
        mark_merged(hub)
        refresh(hub, 300)
        self.assertEqual(
            [(r["name"], r["conclusion"]) for r in hub.runs],
            [("Review: Claude", "success"), ("Review record", "success")],
        )
        repo = Repository(hub)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertEqual(collect(repo, folder, write=True)["results"][0]["state"], "archived")
            before = (
                archive(hub, 300),
                audit(hub, folder, 300),
                collect(repo, folder, auditing=True),
            )
            self.assertEqual(before[2]["audit"], "PASS", before)
            hub.runs.pop()
            self.assertEqual(
                before,
                (archive(hub, 300), audit(hub, folder, 300), collect(repo, folder, auditing=True)),
            )

    def test_only_the_owner_counts_and_other_record_types_are_independent(self):
        hub = development(300)
        hub.comments[0]["author_association"] = "CONTRIBUTOR"
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "failure")
        hub.comments += [
            comment("## Review dispositions\nbroken", id=61),
            record("Self-review findings", finding(), id=62),
        ]
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "success")

    def test_two_events_for_one_head_create_once_and_leave_other_pr_alone(self):
        hub = development(300)
        hub.runs.append(
            {
                "id": 50,
                "head_sha": hub.pull["head"]["sha"],
                "name": "Review record",
                "external_id": "review-record/v1/301",
            }
        )
        refresh(hub, 300)
        refresh(hub, 300)
        self.assertEqual([name for name, _ in hub.writes], ["create_check_run", "update_check_run"])
        self.assertEqual(hub.writes[-1][1]["id"], hub.runs[-1]["id"])
        self.assertEqual(len(hub.runs), 2)

    def test_an_invalid_row_is_not_a_duplicate_publication(self):
        for row in (
            None,
            {},
            finding(seq=2, round="bad"),
            finding(seq=2, summary=[]),
            finding(seq=2, round=float("nan")),
            finding(seq=2, round=10**90),
        ):
            with self.subTest(row=row):
                hub = development(300, finding(), row)
                refresh(hub, 300)
                self.assertIn("malformed", hub.runs[0]["output"]["summary"])

    def test_merge_does_not_lift_the_release_rule(self):
        hub = assigned(author="codex")
        hub.pull.update(merged=True, state="closed", user={"login": "dev"}, milestone=None)
        hub.runs[0]["status"] = "in_progress"
        refresh(hub, 300)
        self.assertIn("Hold", hub.runs[-1]["output"]["summary"])

    def test_a_briefly_invisible_creation_cannot_duplicate_the_check(self):
        hub = development(300)
        read = hub.check_runs
        delay = [True]

        def delayed(sha):
            runs = read(sha)
            if runs and delay:
                delay.pop()
                return []
            return runs

        hub.check_runs = delayed
        refresh(hub, 300)
        refresh(hub, 300)
        self.assertEqual(len(hub.runs), 1)

    def test_an_archive_path_and_a_missing_filename_cannot_exempt_a_merged_pr(self):
        hub = development(300, path="docs/reviews/m7/pr-299.jsonl", changed_files=2, milestone=None)
        hub.files.append({})
        hub.comments.clear()
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "failure")
        summary = run["output"]["summary"]
        self.assertIn("complete file list", summary)
        self.assertIn("milestone", summary)
        self.assertIn("self-review record", summary)

    def test_unusable_file_rows_keep_the_check_queued_until_corrected(self):
        path = "docs/reviews/m7/pr-299.jsonl"
        hub = development(300, path=path, state="open", merged=False, merged_at=None)
        hub.files.extend(
            [
                None,
                {"previous_filename": path},
                {"filename": None},
                {"filename": []},
                {"filename": ""},
                {"filename": "  "},
                {"filename": float("nan")},
                {"filename": 10**90},
                {"filename": "docs/reviews/m7/diff-cover-trial/\0"},
            ]
        )
        hub.pull["changed_files"] = len(hub.files)
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["status"], "queued")
        self.assertIn("complete file list", run["output"]["summary"])
        self.assertIn("2, 3, 4, 5, 6, 7, 8, 9, 10", run["output"]["summary"])
        hub.files = [{"filename": f"docs/reviews/m7/pr-{n}.jsonl"} for n in range(1, 11)]
        refresh(hub, 300)
        self.assertEqual(run["conclusion"], "cancelled")

    def test_archive_exemption_requires_both_names_of_a_rename(self):
        hub = development(300, path="docs/reviews/m7/pr-299.jsonl")
        hub.comments.clear()
        [row] = hub.files
        row["status"] = "renamed"
        refresh(hub, 300)
        [run] = hub.runs
        self.assertIn("complete file list", run["output"]["summary"])
        row["previous_filename"] = "analytics/workbench.py"
        refresh(hub, 300)
        self.assertEqual(run["conclusion"], "failure")
        self.assertNotIn("complete file list", run["output"]["summary"])
        row["previous_filename"] = "docs/reviews/m6/pr-299.jsonl"
        refresh(hub, 300)
        self.assertEqual(run["conclusion"], "cancelled")

    def test_unreadable_rows_cannot_hide_a_visible_code_change(self):
        hub = development(300, changed_files=3)
        hub.files = [
            None,
            {"filename": "analytics/workbench.py"},
            {"filename": "private", "previous_filename": 3},
        ]
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "success")
        self.assertIn("Unreadable or repeated changed-file rows: 1, 3", run["output"]["summary"])
        self.assertNotIn("private", str(run["output"]))

    def test_repeated_current_names_do_not_prove_every_file_was_listed(self):
        hub = development(300, path="docs/reviews/m7/pr-299.jsonl", changed_files=2)
        hub.files.append(hub.files[0].copy())
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "failure")
        self.assertIn("complete file list", run["output"]["summary"])

    def test_a_malformed_path_under_the_trial_prefix_cannot_exempt_a_pr(self):
        hub = development(300, path="docs/reviews/m7/diff-cover-trial/../../../../analytics/workbench.py")
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "failure")
        self.assertIn("complete file list", run["output"]["summary"])

    def test_archive_exemption_requires_a_reliable_file_count(self):
        for count in (True, 1.0, float("nan"), 10**90, 2):
            with self.subTest(count=count):
                hub = development(300, path="docs/reviews/m7/pr-299.jsonl", changed_files=count)
                refresh(hub, 300)
                [run] = hub.runs
                self.assertEqual(run["conclusion"], "failure")
                self.assertIn("complete file list", run["output"]["summary"])

    def test_a_visible_code_change_counts_even_if_github_caps_the_file_list(self):
        hub = development(300, path="analytics/workbench.py", changed_files=3001)
        hub.files += [{"filename": f"docs/{i}.md"} for i in range(2999)]
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "success")

    def test_unrelated_broken_check_does_not_hide_the_previous_record(self):
        hub = development(300)
        refresh(hub, 300)
        hub.runs.insert(0, {"head_sha": hub.pull["head"]["sha"], "id": 44})
        hub.pull["milestone"] = None
        refresh(hub, 300)
        self.assertEqual(hub.runs[1]["conclusion"], "failure")
        self.assertEqual(len(hub.runs), 2)

    def test_deleted_account_elsewhere_does_not_hide_a_valid_record(self):
        hub = development(300)
        hub.comments.insert(0, comment("thanks", user=None))
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "success")
        for key in ("id", "updated_at"):
            with self.subTest(key=key):
                hub.comments[1] = record("Self-review findings")
                del hub.comments[1][key]
                refresh(hub, 300)
                self.assertEqual(hub.runs[0]["conclusion"], "failure")

    def test_a_stale_success_does_not_hide_a_later_correction(self):
        hub = development(300)
        refresh(hub, 300)
        old = hub.check_runs(hub.pull["head"]["sha"])
        hub.pull["milestone"] = None
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "failure")
        hub.pull["milestone"] = {"number": 6}
        hub.check_runs = lambda sha: old
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "success")

    def test_retargeting_to_archive_only_cancels_the_old_check(self):
        hub = development(300, state="open", merged=False, merged_at=None)
        hub.comments.clear()
        refresh(hub, 300)
        hub.files = [{"filename": "docs/reviews/m6/pr-300.jsonl"}]
        refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "cancelled")

    def test_stale_completion_cannot_prevent_cancellation(self):
        hub = development(300, state="open", merged=False, merged_at=None)
        refresh(hub, 300)
        stale = hub.check_runs(hub.pull["head"]["sha"])
        hub.comments.clear()
        refresh(hub, 300)
        hub.pull["state"] = "closed"
        hub.check_runs = lambda sha: stale
        refresh(hub, 300)
        self.assertEqual(hub.runs[0]["conclusion"], "cancelled")

    def test_a_stale_empty_list_on_the_next_event_does_not_create_again(self):
        hub = development(300)
        refresh(hub, 300)
        hub.pull["milestone"] = None
        read = hub.check_runs
        delay = [True]
        hub.check_runs = lambda sha: [] if delay and delay.pop() else read(sha)
        with patch("review_record.time.sleep"):
            refresh(hub, 300)
        [run] = hub.runs
        self.assertEqual(run["conclusion"], "failure")

    def test_two_visible_writes_converge_to_one_active_result(self):
        hub = development(300)
        refresh(hub, 300)
        hub.runs.append(dict(hub.runs[0], id=2))
        hub.comments.clear()
        refresh(hub, 300)
        self.assertCountEqual([r["conclusion"] for r in hub.runs], ["failure", "cancelled"])
