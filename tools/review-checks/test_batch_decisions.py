"""Exercise the Step 7 publication through collection and a fresh source audit."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import archive_batch as batch
import owner_decisions
from archive import _rows
from test_archive_batch import Repository, development, finding, mark_merged, record
from test_audit import review
from test_publisher import assigned, comment

KEY = "claude:aaaaaaa:1:1"


class BatchDecisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"XO_TRUSTED_DECISION_APP_ID": "41"}))
        h = self.hub = assigned(author="codex")
        review(h, "claude", "P2")
        submission = json.loads(h.artifacts[-1]["text"])
        (published,) = _rows(300, submission, h.comments[-1]["html_url"], 1)
        h.pull["merged_at"] = None
        h.pull["base"]["repo"]["full_name"] = owner_decisions.REPO
        root = finding(severity_raw="Must fix", severity="major")
        fix = {
            "id": KEY,
            "verdict": "real code bug",
            "resolution": "fixed",
            "fixed_in": "1234567",
            "introduced": "this-pr",
            "same_as": root["id"],
        }
        disposition = record("## Review dispositions", fix)
        rows = {root["id"]: root, KEY: dict(published, **fix)}
        body = owner_decisions.preview(
            h.pull,
            rows,
            {KEY: "speculative"},
            evidence={key: disposition["updated_at"] for key in rows},
        )
        posted, confirmed = "2030-01-01T13:20:00Z", "2030-01-01T13:21:00Z"
        self.proposal = comment(
            body,
            id=90,
            performed_via_github_app={"id": 41},
            created_at=posted,
            updated_at=posted,
        )
        self.reply = comment(
            "I confirm decision comment 90.",
            id=91,
            created_at=confirmed,
            updated_at=confirmed,
        )

        mark_merged(h)
        h.comments[-1] = record("Self-review findings", root)
        h.comments.append(disposition)

    def collect(self, *others, **options):
        return batch.collect(Repository(self.hub, *others), self.folder, **options)

    def test_only_verified_source_gets_credit_and_audit_rechecks_proof(self):
        self.hub.comments.extend([self.proposal, self.reply])
        self.assertEqual(self.collect(write=True)["results"][0]["state"], "archived")
        root, post = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual(root["verdict_by"], "agent")
        self.assertEqual((post["id"], post["same_as"]), ("pr300-2", "pr300-1"))
        self.assertEqual(
            (post["verdict_by"], post["verdict"]), ("owner", "speculative")
        )
        self.assertEqual((post["resolution"], post["fixed_in"]), ("fixed", "1234567"))
        self.assertEqual(self.collect(auditing=True)["audit"], "PASS")
        self.hub.comments.pop()
        self.assertEqual(self.collect(auditing=True)["audit"], "INCOMPLETE")

    def test_missing_or_unverified_decision_isolated_to_affected_pr(self):
        for extra in (
            [],
            [self.proposal],
            [self.proposal, dict(self.reply, performed_via_github_app={"id": 41})],
        ):
            with self.subTest(comments=len(extra)):
                self.hub.comments.extend(extra)
                bad, good = self.collect(development(301))["results"]
                self.assertEqual(bad["state"], "pending reconciliation", bad)
                self.assertIn(KEY, str(bad["problems"]))
                self.assertEqual(good["state"], "ready")
                if extra:
                    del self.hub.comments[-len(extra) :]

    def test_changed_root_timestamp_invalidates_approval(self):
        self.hub.comments[-2]["updated_at"] = "2030-01-01T12:01:00Z"
        self.hub.comments.extend([self.proposal, self.reply])
        self.assertIn(KEY, str(self.collect(write=True)["results"][0]["problems"]))
        self.assertFalse(list(self.folder.iterdir()))

    def test_direct_block_cannot_bypass_verification(self):
        self.hub.comments.append(
            record("## Owner Decision", {"ids": [KEY], "verdict": "nit"})
        )
        self.assertEqual(
            self.collect()["results"][0]["state"], "pending reconciliation"
        )

    def test_transition_preserves_history_without_reviving_stale_self_verdict(self):
        old = record(
            "## Owner Decision",
            {"ids": ["pr300-1", KEY], "verdict": "speculative"},
            id=88,
            created_at="2026-12-28T11:51:40Z",
        )
        self.hub.comments.extend([old, self.proposal, self.reply])
        result = self.collect(write=True)["results"][0]
        self.assertEqual(result["state"], "archived", result)
        self.assertIn("pr300-1", str(result["warnings"]))
        root, post = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual((root["verdict_by"], post["verdict_by"]), ("agent", "owner"))
        self.assertEqual(self.collect(auditing=True)["audit"], "PASS")
        old["body"] = old["body"].replace("speculative", "nit")
        self.assertIn("conflicting verdicts", str(self.collect(auditing=True)))

    def test_transition_without_eligible_findings_needs_no_publication(self):
        h = development(300, finding())
        h.comments.append(
            record(
                "## Owner Decision",
                {"ids": ["pr300-1"], "verdict": "nit"},
                id=88,
                created_at="2026-12-28T11:51:40Z",
            )
        )
        result = batch.collect(Repository(h), self.folder, write=True)["results"][0]
        self.assertEqual(result["state"], "archived", result)
        self.assertIn("pr300-1", str(result["warnings"]))
        (saved,) = batch.rows((self.folder / "pr-300.jsonl").read_text())
        self.assertEqual(saved, finding())

    def test_report_unreadable_decision_positions_without_comment_text(self):
        h = development(300)
        for value in (None, "bad", 1 << 100):
            h.comments.append(dict(self.proposal, id=value))
        bad, good = batch.collect(Repository(h, development(301)), self.folder)[
            "results"
        ]
        self.assertEqual(good["state"], "ready")
        self.assertIn("positions 2, 3, 4", str(bad["problems"]))
        self.assertNotIn("xo-owner-verdicts", str(bad["problems"]))

    def test_verifier_sees_original_positions_and_altered_app_proposals(self):
        h = self.hub
        h.comments.extend([self.proposal, self.reply])
        self.assertEqual(self.collect(write=True)["results"][0]["state"], "archived")
        h.comments.insert(
            0, record("Self-review findings", id=85, author_association="NONE")
        )
        h.comments.append(
            dict(
                self.proposal,
                id=92,
                user={"login": "publisher[bot]", "type": "Bot"},
                author_association="NONE",
                body=self.proposal["body"].replace(
                    owner_decisions.TITLE, "## Owner Decision"
                ),
            )
        )
        expected = f"unreadable comments at positions {len(h.comments)}"
        self.assertIn(
            expected, str(self.collect(auditing=True)["results"][0]["problems"])
        )
        with tempfile.TemporaryDirectory() as tmp:
            bad = batch.collect(Repository(h), Path(tmp), write=True)["results"][0]
            self.assertIn(expected, str(bad["problems"]))
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_malformed_duplicate_reference_names_the_source(self):
        disposition = self.hub.comments[-1]
        disposition["body"] = disposition["body"].replace('"pr300-1"', '["pr300-1"]')
        self.hub.comments.extend([self.proposal, self.reply])
        bad, good = self.collect(development(301), write=True)["results"]
        self.assertIn(KEY, str(bad["problems"]))
        self.assertEqual(good["state"], "archived")

    def test_unreadable_bodies_keep_positions_before_archive_reads_comments(self):
        h = development(300)
        h.comments.extend([None, {}, comment(None), comment(456)])
        repo = Repository(h, development(301))
        bad, good = batch.collect(repo, self.folder, write=True)["results"]
        self.assertIn("positions 2, 3, 4, 5", str(bad["problems"]))
        self.assertEqual(good["state"], "archived")
        self.assertFalse((self.folder / "pr-300.jsonl").exists())
        audit = batch.collect(repo, self.folder, auditing=True)
        self.assertIn("positions 2, 3, 4, 5", str(audit["results"][0]["problems"]))
