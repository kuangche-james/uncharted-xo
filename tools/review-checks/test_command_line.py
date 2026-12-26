"""Run publisher.py's commands in the order claude.yml does, on a fake GitHub."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import publisher
from test_publisher import assigned, check, request, result
from test_receipts import clean_receipt


class CommandLine(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.hub = assigned()
        patch = mock.patch.object(publisher.GitHub, "from_env", lambda: self.hub)
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, job, command, *files):
        """Run one step with its job's environment, and return the step's outputs."""
        written = self.folder / "output"
        written.write_text("")
        env = {**job, "GITHUB_OUTPUT": str(written)}
        env["GITHUB_EVENT_PATH"] = str(self.folder / "event")
        with mock.patch.dict(os.environ, env):
            publisher._main(command, *(str(self.folder / name) for name in files))
        return dict(line.split("=", 1) for line in written.read_text().splitlines())

    def review(self, body, submission=None):
        (self.folder / "event").write_text(json.dumps(request(body=body)))
        outputs = self.run_command({}, "start", "attempt")
        self.assertIn(outputs["attempt"], (self.folder / "attempt").read_text())
        names = ("reviewer", "attempt", "check_run", "head_sha")
        job = {name.upper(): outputs[name] for name in names}
        if submission is None:
            self.run_command(job, "wait", "result")
        else:
            (self.folder / "result").write_text(submission)
        name = self.run_command(job, "seal", "result", "sealed")["artifact"]
        text = (self.folder / "sealed").read_text()
        self.hub.artifacts.append({"name": name, "text": text})
        self.run_command(job, "mark", "sealed")
        self.run_command(job, "release")
        return job

    def test_two_reviews_go_from_the_owners_comment_to_the_checks(self):
        self.review("@claude review this PR", result("P2"))
        self.hub.comments.append(clean_receipt())
        self.review("@codex review this PR")
        self.assertEqual(check(self.hub, "Claude")["conclusion"], "neutral")
        self.assertEqual(check(self.hub, "Codex")["conclusion"], "success")

    def test_a_publish_job_that_runs_again_has_nothing_to_seal(self):
        job = self.review("@claude review this PR", result("P2"))
        self.hub.writes.clear()
        self.assertEqual(self.run_command(job, "seal", "gone", "sealed"), {})
        self.assertEqual(self.hub.writes, [])


if __name__ == "__main__":
    unittest.main()
