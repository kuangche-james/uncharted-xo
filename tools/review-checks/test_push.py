"""Push to a pull request on a fake GitHub and read what becomes of its checks (#238)."""

import unittest

from assign import assign
from attempts import record_of
from publisher import Refused, release, seal, start
from test_publisher import HEAD, PUSHED, assigned, check, request, result, submit

WAITING = ("queued", None)


def push(hub, sha=PUSHED):
    before = hub.pull["head"]["sha"]
    hub.pull["head"]["sha"] = sha
    assign(hub, 300, before)


def rows(hub, sha):
    return {
        run["name"]: (run["status"], run["conclusion"])
        for run in hub.runs
        if run["head_sha"] == sha
    }


class Push(unittest.TestCase):
    def test_the_old_checks_are_cancelled_and_the_new_head_waits(self):
        hub = assigned()
        push(hub)
        cancelled = ("completed", "cancelled")
        self.assertEqual(
            rows(hub, HEAD), {"Review: Codex": cancelled, "Review: Claude": cancelled}
        )
        self.assertEqual(
            rows(hub, PUSHED), {"Review: Codex": WAITING, "Review: Claude": WAITING}
        )
        # The old checks go first, so a run that dies leaves nothing that looks current.
        self.assertEqual(
            [name for name, _ in hub.writes],
            ["update_check_run"] * 2 + ["create_check_run"] * 2,
        )

    def test_a_running_review_is_cancelled_and_its_attempt_kept(self):
        hub = assigned()
        attempt = start(hub, request())
        before = record_of(check(hub, "Claude"))
        push(hub)
        self.assertEqual(hub.cancelled, [hub.run_id])
        [old] = [run for run in hub.runs if run["id"] == attempt["check_run"]]
        record = record_of(old)
        self.assertEqual(record["status"], "superseded")
        for field in ("attempt_id", "assignment_id", "head_sha", "started_at"):
            self.assertEqual(record[field], before[field])
        self.assertIsNone(record["major_findings"])

    def test_a_finished_review_of_the_old_head_stays_as_it_was(self):
        hub = assigned()
        submit(hub, "claude", result("P1"))
        submit(hub, "codex", result())
        before = hub.check_runs(HEAD)
        push(hub)
        self.assertEqual(hub.check_runs(HEAD), before)
        self.assertEqual(
            rows(hub, PUSHED), {"Review: Codex": WAITING, "Review: Claude": WAITING}
        )

    def test_a_sealed_review_keeps_the_way_to_its_result(self):
        hub = assigned()
        submit(hub, "claude", result("P1"))
        push(hub)
        [old] = [r for r in hub.check_runs(HEAD) if r["name"] == "Review: Claude"]
        self.assertEqual(old["conclusion"], "cancelled")
        self.assertIn("- Sealed: `sha256:", old["output"]["summary"])

    def test_a_burst_of_pushes_leaves_only_the_last_head_waiting(self):
        hub = assigned()
        heads = [HEAD, "1" * 40, "2" * 40, "3" * 40]
        hub.pull["head"]["sha"] = heads[-1]  # all pushed before the first event is handled
        for before in heads[:-1]:
            assign(hub, 300, before)
        waiting = {run["head_sha"] for run in hub.runs if run["status"] != "completed"}
        self.assertEqual(waiting, {heads[-1]})
        self.assertEqual(len(hub.check_runs(heads[-1])), 2)

    def test_a_push_while_the_new_checks_are_made_leaves_none_open(self):
        hub = assigned()
        hub.pull["head"]["sha"] = PUSHED
        create = hub.create_check_run

        def pushed_again(**fields):
            hub.pull["head"]["sha"] = "d" * 40
            return create(**fields)

        hub.create_check_run = pushed_again
        assign(hub, 300, HEAD)
        self.assertNotIn(WAITING, rows(hub, PUSHED).values())

    def test_a_late_or_repeated_event_does_not_touch_the_current_head(self):
        hub = assigned()
        before = hub.check_runs(HEAD)
        assign(hub, 300, HEAD)
        self.assertEqual(hub.check_runs(HEAD), before)


class LateResult(unittest.TestCase):
    def test_it_cannot_reach_either_head(self):
        hub = assigned()
        attempt = start(hub, request())
        push(hub)
        state = [dict(run) for run in hub.runs]
        with self.assertRaises(Refused):
            seal(hub, 300, "claude", attempt, result())
        self.assertEqual(hub.runs, state)

    def test_a_superseded_run_cannot_overwrite_its_replacement(self):
        hub = assigned()
        old = start(hub, request())
        push(hub)
        new = start(hub, request())
        with self.assertRaises(Refused):
            seal(hub, 300, "claude", old, result())
        with self.assertRaises(Refused):  # not even with the new check's number
            seal(hub, 300, "claude", {**old, "check_run": new["check_run"]}, result())
        self.assertEqual(check(hub, "Claude")["status"], "in_progress")
        self.assertIsNotNone(seal(hub, 300, "claude", new, result()))

    def test_a_push_during_publication_stops_the_rest(self):
        hub = assigned()
        submit(hub, "claude", result("P1"))
        attempt = start(hub, request(body="@codex review"))
        sealed = seal(hub, 300, "codex", attempt, result("P1"))
        hub.artifacts.append({"name": sealed.artifact, "text": sealed.text})
        comment = hub.create_comment

        def pushed_meanwhile(number, body):
            hub.pull["head"]["sha"] = PUSHED
            comment(number, body)

        hub.create_comment = pushed_meanwhile
        with self.assertRaises(Refused):
            release(hub, 300, HEAD)
        self.assertEqual(sum(name == "create_comment" for name, _ in hub.writes), 1)
        self.assertEqual(rows(hub, PUSHED), {})

    def test_a_push_while_an_attempt_opens_ends_it(self):
        hub = assigned()
        update = hub.update_check_run

        def pushed_meanwhile(*args, **fields):
            hub.pull["head"]["sha"] = PUSHED
            return update(*args, **fields)

        hub.update_check_run = pushed_meanwhile
        with self.assertRaises(Refused):
            start(hub, request())
        self.assertEqual(check(hub, "Claude")["conclusion"], "cancelled")


class NothingStartsByItself(unittest.TestCase):
    def test_a_push_makes_only_waiting_checks(self):
        hub = assigned()
        start(hub, request())
        hub.writes.clear()
        push(hub)
        for name, fields in hub.writes:
            self.assertIn(name, ("create_check_run", "update_check_run"))
            self.assertIn(fields["status"], ("queued", "completed"))


if __name__ == "__main__":
    unittest.main()
