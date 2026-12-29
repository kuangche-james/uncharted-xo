"""Post-PR decision cards and their public evidence, without GitHub access."""

import unittest

import owner_decisions as decisions
from fake_github import FakeGitHub
from test_publisher import comment as make_comment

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


URL = "https://github.com/kuangche-james/uncharted-xo/pull/42#issuecomment-60"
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


def comment(body, *, number=42, **changes):
    item = make_comment(body, **changes)
    if "html_url" not in changes:
        item["html_url"] = (
            f"https://github.com/{decisions.REPO}/pull/{number}#issuecomment-{item['id']}"
        )
    return item


def preview(pull, rows, answers):
    return decisions.preview(
        pull, rows, answers, evidence=dict.fromkeys(rows, "2029-01-01T00:00:00Z")
    )


def existing(pull, rows, comments, answers):
    return decisions.existing(
        pull,
        rows,
        comments,
        answers,
        evidence=dict.fromkeys(rows, "2029-01-01T00:00:00Z"),
    )


def verify(pull, rows, comments, **options):
    options.setdefault("evidence", dict.fromkeys(rows, "2029-01-01T00:00:00Z"))
    return decisions.verify(pull, rows, comments, **options)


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
        self.assertEqual(decisions.groups(rows), [[C, A], [B]])
        self.assertEqual(decisions.groups({"pr42-1": rows["pr42-1"]}), [])

    def test_mixed_answers_are_explicit_and_do_not_rewrite_resolutions(self):
        rows = {A: finding(), B: dict(finding(), resolution="answered", fixed_in=None)}
        self.assertEqual(preview(PULL, {}, {}), "")
        for answer in (
            {A: BUG},
            {A: BUG, B: "discuss"},
            {A: BUG, B: None},
            {A: BUG, B: "reject"},
        ):
            with self.assertRaises(ValueError):
                preview(PULL, rows, answer)
        message = preview(PULL, rows, {A: BUG, B: "speculative"})
        self.assertIn("Posted by the agent", message)
        self.assertIn("speculative", message)
        self.assertIn("7654321", message)
        self.assertEqual(rows[B]["resolution"], "answered")
        rows[B]["same_as"] = A
        with self.assertRaises(ValueError):
            preview(PULL, rows, {A: BUG, B: "speculative"})

    def test_one_session_approved_summary_is_sufficient(self):
        rows = {A: finding()}
        body = preview(PULL, rows, {A: BUG})
        self.assertIn("explicitly approved this summary in session", body)
        for app in (None, {"id": 1144995}):
            publication = comment(body, performed_via_github_app=app)
            self.assertEqual(verify(PULL, rows, [publication]), {A: BUG})
            self.assertEqual(
                verify(dict(PULL, merged_at=MERGED), rows, [publication]), {A: BUG}
            )
        self.assertEqual(verify(PULL, rows, [comment("## Owner Decision")]), {})

    def test_only_the_exact_unedited_premerge_summary_matches(self):
        rows = {A: finding()}
        body = preview(PULL, rows, {A: BUG})
        published = comment(body)
        for changed in (
            dict(published, updated_at=LATER),
            dict(published, body=body + "!"),
            dict(published, body=body.replace("**real code bug**", "**nit**")),
            dict(
                published, body=body.replace("explicitly approved", "has not approved")
            ),
            dict(published, body=body.replace('"real code bug"', '"nit"')),
            dict(published, created_at=MERGED, updated_at=MERGED),
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                verify(dict(PULL, merged_at=MERGED), rows, [changed])
        for changed in (
            dict(PULL, number=43),
            dict(PULL, head={"sha": "b" * 40}),
            dict(PULL, base={"repo": {"full_name": "other/project"}}),
        ):
            with self.assertRaises(ValueError):
                verify(changed, rows, [published])
        with self.assertRaises(ValueError):
            verify(PULL, {A: dict(finding(), summary="changed")}, [published])
        with self.assertRaises(ValueError):
            verify(PULL, rows, [published, dict(published, id=61)])

    def test_no_implicit_approval_or_upgrade_of_an_old_pending_proposal(self):
        rows = {A: finding()}
        self.assertEqual(
            verify(PULL, rows, [comment("I agree"), comment("Approved")]), {}
        )
        body = preview(PULL, rows, {A: BUG})
        old = body.splitlines()
        old[3] = "Owner attribution requires separate proof of authorization."
        before = comment("\n".join(old))
        with self.assertRaises(ValueError):
            verify(PULL, rows, [before])
        # The pending summary on #377 remains history after a new push.
        changed = dict(PULL, head={"sha": "b" * 40})
        after = comment(
            preview(changed, rows, {A: BUG}), id=61, created_at=LATER, updated_at=LATER
        )
        self.assertEqual(verify(changed, rows, [before, after]), {A: BUG})

    def test_retry_reuses_the_comment_and_stale_publication_is_refused(self):
        rows = {A: finding()}
        message = preview(PULL, rows, {A: BUG})
        draft = comment(message)
        self.assertIsNone(existing(PULL, rows, [], {A: BUG}))
        self.assertEqual(existing(PULL, rows, [draft], {A: BUG}), draft["html_url"])
        for previous in (
            [draft, draft],
            [dict(draft, updated_at=LATER)],
            [dict(draft, body=message + "!")],
        ):
            with self.assertRaises(ValueError):
                existing(PULL, rows, previous, {A: BUG})
        with self.assertRaises(ValueError):
            existing(PULL, rows, [draft], {A: "nit"})
        with self.assertRaises(ValueError):
            existing(dict(PULL, merged_at=MERGED), rows, [], {A: BUG})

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
        proposal = comment(
            preview(pull, rows, answers), number=377, performed_via_github_app={"id": 1}
        )
        self.assertEqual(verify(pull, rows, [proposal]), answers)
        with self.assertRaises(ValueError):
            verify(pull, rows, [proposal], evidence={disputed: LATER})
        self.assertEqual(len(rows), 35)

    def test_live_preflight_and_readback_never_post_or_accept_a_changed_head(self):
        hub = FakeGitHub(dict(PULL, state="open"), [], [])
        rows = {A: finding()}
        args = (hub, 42, "a" * 40, rows, {A: BUG})
        proposal = decisions.inspect_pr(*args, evidence={A: "2029-01-01T00:00:00Z"})
        self.assertEqual(proposal, preview(PULL, rows, {A: BUG}))
        hub.comments.append(comment(proposal, performed_via_github_app={"id": 1}))
        self.assertEqual(
            decisions.inspect_pr(*args, evidence={A: "2029-01-01T00:00:00Z"}),
            URL,
        )
        self.assertEqual(
            decisions.inspect_pr(
                *args, evidence={A: "2029-01-01T00:00:00Z"}, check=True
            ),
            URL,
        )
        with self.assertRaisesRegex(ValueError, A):
            decisions.inspect_pr(*args, evidence={A: LATER}, check=True)
        hub.pull["head"] = {"sha": "b" * 40}
        with self.assertRaises(ValueError):
            decisions.inspect_pr(*args, evidence={A: "2029-01-01T00:00:00Z"})
        self.assertEqual(hub.writes, [])

    def test_bad_publication_link_never_becomes_a_new_draft_or_verified_link(self):
        hub = FakeGitHub(dict(PULL, state="open"), [], [])
        args = (hub, 42, "a" * 40, {A: finding()}, {A: BUG})
        evidence = {A: "2029-01-01T00:00:00Z"}
        body = decisions.inspect_pr(*args, evidence=evidence)
        for link in (None, "", " ", 5, URL + "1"):
            hub.comments[:] = [comment(body, html_url=link)]
            for check in (False, True):
                with (
                    self.subTest(link=link, check=check),
                    self.assertRaisesRegex(ValueError, "decision URL"),
                ):
                    decisions.inspect_pr(*args, evidence=evidence, check=check)

    def test_other_accounts_cannot_publish_or_block_a_verdict_by_copying_it(self):
        rows = {A: finding()}
        message = preview(PULL, rows, {A: BUG})
        valid = comment(message, performed_via_github_app={"id": 1144995})
        for identity in (
            {"author_association": "NONE"},
            {"user": {"type": "User", "login": "someone-else"}},
            {"user": {"type": "Bot", "login": "publisher[bot]"}},
        ):
            other = dict(valid, id=61, **identity)
            self.assertEqual(verify(PULL, rows, [other]), {})
            self.assertEqual(verify(PULL, rows, [valid, other]), {A: BUG})
            self.assertIsNone(existing(PULL, rows, [other], {A: BUG}))

    def test_unreadable_author_cannot_hide_a_conflicting_summary(self):
        rows = {A: finding()}
        valid = comment(preview(PULL, rows, {A: BUG}))
        other = comment(preview(PULL, rows, {A: "nit"}), id=61)
        for identity in (
            {"author_association": []},
            {"author_association": "UNKNOWN"},
            {"user": {"type": 1, "login": "kuangche-james"}},
            {"user": {"type": "User"}},
            {"user": {"type": "User", "login": None}},
            {"user": {"type": "User", "login": " "}},
        ):
            comments = [valid, dict(other, **identity)]
            with self.subTest(identity=identity):
                with self.assertRaisesRegex(ValueError, "positions 2"):
                    verify(PULL, rows, comments)
                with self.assertRaisesRegex(ValueError, "positions 2"):
                    existing(PULL, rows, comments, {A: BUG})

    def test_reordered_rows_preserve_the_same_authorization(self):
        answers = {A: BUG, B: BUG}
        self.assertEqual(
            preview(PULL, {A: finding(), B: finding()}, answers),
            preview(PULL, {B: finding(), A: finding()}, answers),
        )

    def test_bad_source_cannot_disappear_or_inject_a_decision(self):
        for bad in (
            None,
            {},
            finding(["P2"]),
            dict(finding(), round="1"),
            dict(finding(), round=1 << 80),
            dict(finding(), round=float("nan")),
            dict(finding(), fixed_in="bad\n@mention"),
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, B):
                decisions.groups({A: finding(), B: bad})

    def test_unreadable_comments_or_missing_times_keep_the_record_pending(self):
        rows = {A: finding()}
        proposal = comment(
            preview(PULL, rows, {A: BUG}), performed_via_github_app={"id": 1}
        )
        for bad in (None, {}, {"id": 34, "body": []}):
            with self.assertRaisesRegex(ValueError, "comment"):
                verify(PULL, rows, [proposal, bad])
        for bad in ("", [], "2020", LATER):
            with self.assertRaisesRegex(ValueError, A):
                verify(PULL, rows, [proposal], evidence={A: bad})

    def test_duplicate_root_matters_but_never_receives_an_owner_verdict(self):
        rows = {
            "pr42-1": finding(
                "High", stage="self-review", reviewer="failure-path-check"
            ),
            A: finding(same_as="pr42-1"),
        }
        proposal = comment(
            preview(PULL, rows, {A: BUG}), performed_via_github_app={"id": 1}
        )
        evidence = dict.fromkeys(rows, "2029-01-01T00:00:00Z")
        self.assertEqual(verify(PULL, rows, [proposal], evidence=evidence), {A: BUG})
        with self.assertRaisesRegex(ValueError, "pr42-1"):
            verify(PULL, rows, [proposal], evidence={**evidence, "pr42-1": LATER})
        rows["pr42-1"]["summary"] = "Different defect"
        with self.assertRaises(ValueError):
            verify(PULL, rows, [proposal], evidence=evidence)

    def test_live_times_bind_before_the_owner_is_asked_and_on_retry(self):
        hub = FakeGitHub(dict(PULL, state="open"), [], [])
        args = (hub, 42, "a" * 40, {A: finding()}, {A: BUG})
        for bad in ({}, {A: "broken"}, {A: "2100-01-01T00:00:00Z"}):
            with self.assertRaises(ValueError):
                decisions.inspect_pr(*args, evidence=bad)
        body = decisions.inspect_pr(*args, evidence={A: "2029-01-01T00:00:00Z"})
        hub.comments.append(comment(body))
        for stamp in (LATER, "2029-01-02T00:00:00Z"):
            with self.assertRaises(ValueError):
                decisions.inspect_pr(*args, evidence={A: stamp})

    def test_preserve_old_head_and_reauthorize_only_the_new_one(self):
        rows = {A: finding()}
        first = comment(preview(PULL, rows, {A: BUG}))
        changed = dict(PULL, head={"sha": "b" * 40})
        self.assertIsNone(existing(changed, rows, [first], {A: BUG}))
        with self.assertRaises(ValueError):
            verify(changed, rows, [first])
        second = comment(
            preview(changed, rows, {A: BUG}),
            id=71,
            performed_via_github_app={"id": 1},
            created_at=LATER,
            updated_at=LATER,
        )
        self.assertEqual(verify(changed, rows, [first, second]), {A: BUG})

    def test_altered_heading_on_a_delegated_post_is_never_lost(self):
        rows = {A: finding()}
        proposal = comment(
            preview(PULL, rows, {A: BUG}), performed_via_github_app={"id": 1}
        )
        altered = dict(proposal, body=proposal["body"].replace("Decision", "Decisions"))
        with self.assertRaises(ValueError):
            verify(PULL, rows, [altered])
        with self.assertRaises(ValueError):
            existing(PULL, rows, [altered], {A: BUG})

    def test_oversize_body_never_reaches_publication(self):
        rows = {
            f"claude:1234567:1:{n}": dict(finding(), summary="x" * 1200)
            for n in range(1, 56)
        }
        with self.assertRaisesRegex(ValueError, "too long"):
            preview(PULL, rows, dict.fromkeys(rows, BUG))

    def test_ordinary_comments_can_quote_the_marker(self):
        rows = {A: finding()}
        quote = comment(
            'Self-review findings\n\n{"summary":"Marker <!-- xo-owner-verdicts quoted"}'
        )
        self.assertIsNone(existing(PULL, rows, [quote], {A: BUG}))
        self.assertEqual(verify(PULL, rows, [quote]), {})
