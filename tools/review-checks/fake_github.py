"""An in-memory GitHub for the offline tests. It has the methods of client.GitHub that
the tests need, and holds what GitHub's REST API returns.

`writes` lists every write in order as (method, details). A call this class doesn't
define raises AttributeError, so a test fails when code reaches for anything else.
"""

import copy
from datetime import UTC, datetime


class FakeGitHub:
    def __init__(self, pull_request: dict, files: list[dict], commits: list[dict]):
        self.pull = pull_request
        self.files = files
        self.commits = commits
        self.runs: list[dict] = []
        self.comments: list[dict] = []
        self.artifacts: list[dict] = []
        self.reviews: list[dict] = []
        self.cancelled: list[int] = []
        self.clock = datetime(2030, 1, 1, 12, 0, 5, tzinfo=UTC)
        self.run_id = 5001
        self.writes: list[tuple[str, dict]] = []

    def _pull(self, number: int) -> dict:
        if number != self.pull["number"]:
            raise LookupError(f"no pull request {number}")
        return self.pull

    def now(self) -> datetime:
        return self.clock

    def pull_request(self, number: int) -> dict:
        return copy.deepcopy(self._pull(number))

    def pull_request_files(self, number: int) -> list[dict]:
        self._pull(number)
        return copy.deepcopy(self.files)

    def pull_request_commits(self, number: int) -> list[dict]:
        self._pull(number)
        return copy.deepcopy(self.commits)

    def issue_comments(self, number: int) -> list[dict]:
        self._pull(number)
        return copy.deepcopy(self.comments)

    def create_comment(self, number: int, body: str) -> None:
        self._pull(number)
        self.writes.append(("create_comment", {"body": body}))
        self.comments.append(
            {
                "id": 900 + len(self.comments),
                "html_url": f"https://example.invalid/{900 + len(self.comments)}",
                "body": body,
                "author_association": "NONE",
                "created_at": self.clock.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "updated_at": self.clock.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "user": {"login": "github-actions[bot]", "type": "Bot"},
            }
        )

    def pull_request_reviews(self, number: int) -> list[dict]:
        """Each review here also holds its own inline `comments`."""
        self._pull(number)
        return copy.deepcopy(self.reviews)

    def inline_comments(self, number: int) -> list[dict]:
        self._pull(number)
        return [
            dict(comment, pull_request_review_id=review["id"])
            for review in self.reviews if isinstance(review, dict)
            for comment in review["comments"]
        ]

    def review_comments(self, number: int, review_id: int) -> list[dict]:
        self._pull(number)
        [review] = [
            review for review in self.reviews
            if isinstance(review, dict) and review.get("id") == review_id
        ]
        return copy.deepcopy(review["comments"])

    def artifact_names(self, prefix: str) -> list[str]:
        return [item["name"] for item in self.artifacts if item["name"].startswith(prefix)]

    def cancel_workflow_run(self, run_id: int) -> None:
        self.cancelled.append(run_id)

    def artifact_texts(self, name: str) -> list[str]:
        return [item["text"] for item in self.artifacts if item["name"] == name]

    def run_artifact_texts(self, name: str) -> list[str]:
        """Only what this workflow run uploaded. An artifact without a `run` is from it."""
        return [
            item["text"]
            for item in self.artifacts
            if item["name"] == name and item.get("run", self.run_id) == self.run_id
        ]

    def check_runs(self, head_sha: str) -> list[dict]:
        return copy.deepcopy([run for run in self.runs if run["head_sha"] == head_sha])

    def create_check_run(self, **fields) -> dict:
        self.writes.append(("create_check_run", copy.deepcopy(fields)))
        run = {
            "id": len(self.runs) + 1,
            "conclusion": None,
            "output": None,
            **copy.deepcopy(fields),
        }
        self.runs.append(run)
        return copy.deepcopy(run)

    def update_check_run(self, check_run_id: int, **fields) -> dict:
        run = next(run for run in self.runs if run["id"] == check_run_id)
        self.writes.append(("update_check_run", {"id": check_run_id, **copy.deepcopy(fields)}))
        run.update(copy.deepcopy(fields))
        return copy.deepcopy(run)
