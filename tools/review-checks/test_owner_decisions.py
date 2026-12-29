"""Post-PR decision cards and their public evidence, without GitHub access."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import owner_decisions as decisions
from fake_github import FakeGitHub
from test_publisher import comment

LATER = "2030-01-01T12:01:00Z"
MERGED = "2030-01-01T12:02:00Z"


def finding(priority="P2", *, stage="post-pr", reviewer="claude", same_as=None):
    return {
        "stage": stage,
        "reviewer": reviewer,
        "reviewed_sha": "1234567",
        "round": 1,
        "severity_raw": priority,
        "same_as": same_as,
        "summary": "A stalled feed blocks others",
        "resolution": "fixed",
        "fixed_in": "7654321",
        "verdict": "real code bug",
        "verdict_by": "agent",
    }


BUG = "real code bug"
PULL = {
    "number": 42,
    "head": {"sha": "a" * 40},
    "base": {"repo": {"full_name": "kuangche-james/uncharted-xo"}},
    "merged_at": None,
}

A = "claude:1234567:1:1"
B = "claude:1234567:1:2"
C = "antigravity:1234567:1:1"


class Decisions(unittest.TestCase):
    def test_only_independent_p0_through_p2_even_when_a_self_review_came_first(self):
        rows = {
            "pr42-1": finding(
                "High", stage="self-review", reviewer="security-and-hardening"
            ),
            "pr42-2": finding("P0", stage="ci", reviewer="ci"),
            A: finding("P0", same_as="pr42-1"),
            B: dict(
                finding("P2"),
                verdict="hallucinated",
                resolution="answered",
                fixed_in=None,
            ),
            C: finding("P1", reviewer="antigravity", same_as="pr42-1"),
            "claude:1234567:1:3": finding("P3"),
        }
        self.assertEqual(decisions.groups(rows), [[A, C], [B]])
        self.assertEqual(decisions.groups({"pr42-1": rows["pr42-1"]}), [])

    def test_mixed_answers_are_explicit_and_do_not_rewrite_resolutions(self):
        rows = {A: finding(), B: dict(finding(), resolution="answered", fixed_in=None)}
        self.assertEqual(decisions.preview(PULL, {}, {}), "")
        for answer in (
            {A: BUG},
            {A: BUG, B: "discuss"},
            {A: BUG, B: None},
            {A: BUG, B: "reject"},
        ):
            with self.assertRaises(ValueError):
                decisions.preview(PULL, rows, answer)
        message = decisions.preview(PULL, rows, {A: BUG, B: "speculative"})
        self.assertIn("Posted by the agent", message)
        self.assertIn("speculative", message)
        self.assertIn("7654321", message)
        self.assertEqual(rows[B]["resolution"], "answered")
        rows[B]["same_as"] = A
        with self.assertRaises(ValueError):
            decisions.preview(PULL, rows, {A: BUG, B: "speculative"})

    def test_fallback_needs_a_later_direct_confirmation_of_the_unchanged_comment(self):
        rows = {A: finding()}
        proposal = comment(
            decisions.preview(PULL, rows, {A: BUG}), performed_via_github_app={"id": 1}
        )
        yes = comment(
            "I confirm decision comment 60.", id=61, created_at=LATER, updated_at=LATER
        )
        for bad in (
            [],
            [dict(yes, author_association="NONE")],
            [dict(yes, performed_via_github_app={"id": 1})],
            [dict(yes, body="I confirm decision comment 61.")],
            [dict(yes, updated_at=MERGED)],
        ):
            with self.assertRaises(ValueError):
                decisions.verify(PULL, rows, [proposal, *bad])
        self.assertEqual(
            decisions.verify(dict(PULL, merged_at=MERGED), rows, [proposal, yes]),
            {A: BUG},
        )
        self.assertEqual(
            decisions.verify(PULL, rows, [comment("## Owner Decision")]), {}
        )
        for changed in (
            dict(proposal, updated_at=LATER),
            dict(proposal, body=proposal["body"] + "!"),
        ):
            with self.assertRaises(ValueError):
                decisions.verify(PULL, rows, [changed, yes])
        with self.assertRaises(ValueError):
            decisions.verify(dict(PULL, merged_at=LATER), rows, [proposal, yes])
        with self.assertRaises(ValueError):
            decisions.verify(
                PULL, {A: dict(finding(), summary="changed")}, [proposal, yes]
            )

    def test_session_approval_binds_an_external_signer_to_the_exact_decision(self):
        rows = {A: finding()}
        body = decisions.preview(PULL, rows, {A: BUG})
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder, "owner")
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
                check=True,
                timeout=10,
            )
            trusted = Path(folder, "allowed_signers")
            trusted.write_text("kuangche-james " + key.with_suffix(".pub").read_text())
            signed = subprocess.run(
                ["ssh-keygen", "-Y", "sign", "-n", "xo-owner-decision", "-f", str(key)],
                input=body.encode(),
                capture_output=True,
                check=True,
                timeout=10,
            )
            proof = signed.stdout.decode()
            proposal = comment(
                body + "\n\n" + proof.strip(), performed_via_github_app={"id": 1}
            )
            self.assertEqual(
                decisions.verify(PULL, rows, [proposal], signers=trusted), {A: BUG}
            )
            for changed in (dict(PULL, number=43), dict(PULL, head={"sha": "b" * 40})):
                with self.assertRaises(ValueError):
                    decisions.verify(changed, rows, [proposal], signers=trusted)
            altered = decisions.preview(PULL, rows, {A: "nit"})
            with self.assertRaises(ValueError):
                decisions.verify(
                    PULL,
                    rows,
                    [dict(proposal, body=altered + "\n\n" + proof.strip())],
                    signers=trusted,
                )
            trusted.write_text("")
            with self.assertRaises(ValueError):
                decisions.verify(PULL, rows, [proposal], signers=trusted)

    def test_retry_reuses_the_comment_and_stale_publication_is_refused(self):
        rows = {A: finding()}
        message = decisions.preview(PULL, rows, {A: BUG})
        draft = comment(message)
        self.assertIsNone(decisions.existing(PULL, rows, [], {A: BUG}))
        self.assertEqual(
            decisions.existing(PULL, rows, [draft], {A: BUG}), draft["html_url"]
        )
        for previous in (
            [draft, draft],
            [dict(draft, updated_at=LATER)],
            [dict(draft, body=message + "!")],
        ):
            with self.assertRaises(ValueError):
                decisions.existing(PULL, rows, previous, {A: BUG})
        with self.assertRaises(ValueError):
            decisions.existing(PULL, rows, [draft], {A: "nit"})
        with self.assertRaises(ValueError):
            decisions.existing(dict(PULL, merged_at=MERGED), rows, [], {A: BUG})

    def test_377_all_rounds_and_no_inherited_owner_attribution(self):
        rows = {
            f"pr377-{n}": finding(
                "High", stage="self-review", reviewer="failure-path-check"
            )
            for n in range(1, 30)
        }
        for n in range(1, 5):
            rows[f"claude:3ea661e:1:{n}"] = dict(finding(), reviewed_sha="3ea661e")
        disputed = "claude:7e9866d:2:1"
        rows[disputed] = dict(
            finding(),
            reviewed_sha="7e9866d",
            round=2,
            resolution="answered",
            verdict="hallucinated",
            fixed_in=None,
        )
        rows["claude:7e9866d:2:2"] = dict(
            finding("P3"), reviewed_sha="7e9866d", round=2
        )
        pull = dict(PULL, number=377)
        self.assertEqual(len(decisions.groups(rows)), 5)
        answers = {
            key: rows[key]["verdict"]
            for group in decisions.groups(rows)
            for key in group
        }
        proposal = comment(decisions.preview(pull, rows, answers))
        yes = comment(
            "I confirm decision comment 60.", id=61, created_at=LATER, updated_at=LATER
        )
        self.assertEqual(decisions.verify(pull, rows, [proposal, yes]), answers)
        with self.assertRaises(ValueError):
            decisions.verify(pull, rows, [proposal, yes], evidence={disputed: LATER})
        self.assertEqual(len(rows), 35)

    def test_live_preflight_and_readback_never_post_or_accept_a_changed_head(self):
        hub = FakeGitHub(dict(PULL, state="open"), [], [])
        rows = {A: finding()}
        args = (hub, 42, "a" * 40, rows, {A: BUG})
        proposal = decisions.inspect_pr(*args)
        self.assertEqual(proposal, decisions.preview(PULL, rows, {A: BUG}))
        hub.comments.append(comment(proposal))
        self.assertEqual(decisions.inspect_pr(*args), "https://example.invalid/c60")
        with self.assertRaises(ValueError):
            decisions.inspect_pr(*args, check=True)
        hub.comments.append(
            comment(
                "I confirm decision comment 60.",
                id=61,
                created_at=LATER,
                updated_at=LATER,
            )
        )
        self.assertEqual(
            decisions.inspect_pr(*args, check=True), "https://example.invalid/c60"
        )
        hub.pull["head"] = {"sha": "b" * 40}
        with self.assertRaises(ValueError):
            decisions.inspect_pr(*args)
        self.assertEqual(hub.writes, [])
