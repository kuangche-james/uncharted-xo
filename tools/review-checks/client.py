"""The GitHub REST calls the review checks make, and no others."""

import http.client
import io
import json
import lzma
import os
import urllib.error
import urllib.request
import zipfile
import zlib
from contextlib import suppress
from datetime import UTC, datetime

# What reading a damaged or hand-made zip can raise.
BROKEN = (
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    EOFError,
    OSError,
    RuntimeError,
    ValueError,
)
MAX_ARTIFACT = 8_000_000  # bytes, above any result the publisher accepts


def _only_text(packed: bytes) -> str:
    """The one small text file in this zip, or one of BROKEN."""
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        [member] = archive.infolist()
        if member.file_size > MAX_ARTIFACT:
            raise ValueError("too large")
        # With a limit, because the header can give a false size.
        return archive.open(member).read(MAX_ARTIFACT).decode()


class GitHub:
    def __init__(self, repository: str, token: str, api: str = "https://api.github.com"):
        self._root = f"{api}/repos/{repository}"
        self._token = token
        self.run_id = os.environ.get("GITHUB_RUN_ID")

    def now(self) -> datetime:
        return datetime.now(UTC)

    @classmethod
    def from_env(cls) -> "GitHub":
        """Read what every GitHub Actions job has, plus GITHUB_TOKEN."""
        return cls(
            os.environ["GITHUB_REPOSITORY"],
            os.environ["GITHUB_TOKEN"],
            os.environ.get("GITHUB_API_URL", "https://api.github.com"),
        )

    def _call(self, method: str, path: str, fields: dict | None = None):
        return json.loads(self._fetch(method, path, fields))

    def _fetch(self, method: str, path: str, fields: dict | None = None) -> bytes:
        request = urllib.request.Request(
            self._root + path,
            method=method,
            data=None if fields is None else json.dumps(fields).encode(),
            headers={
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "review-checks",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        # An artifact download redirects to another host, which must not get the token.
        request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except http.client.HTTPException as error:  # such as an answer that was cut off
            raise OSError(f"GitHub's answer was unusable: {error!r}") from None

    def _pages(self, path: str, key: str | None = None) -> list[dict]:
        found, page = [], 1
        while True:
            joiner = "&" if "?" in path else "?"
            answer = self._call("GET", f"{path}{joiner}per_page=100&page={page}")
            items = answer[key] if key else answer
            found += items
            if len(items) < 100:
                return found
            page += 1

    def pull_request(self, number: int) -> dict:
        return self._call("GET", f"/pulls/{number}")

    def pull_request_files(self, number: int) -> list[dict]:
        return self._pages(f"/pulls/{number}/files")

    def pull_request_commits(self, number: int) -> list[dict]:
        return self._pages(f"/pulls/{number}/commits")

    def issue_comments(self, number: int) -> list[dict]:
        return self._pages(f"/issues/{number}/comments")

    def create_comment(self, number: int, body: str) -> None:
        self._call("POST", f"/issues/{number}/comments", {"body": body})

    def pull_request_reviews(self, number: int) -> list[dict]:
        return self._pages(f"/pulls/{number}/reviews")

    def inline_comments(self, number: int) -> list[dict]:
        return self._pages(f"/pulls/{number}/comments")

    def review_comments(self, number: int, review_id: int) -> list[dict]:
        """The inline comments of one review. Only the PR's own list gives their lines."""
        return [
            comment
            for comment in self.inline_comments(number)
            if comment["pull_request_review_id"] == review_id
        ]

    def cancel_workflow_run(self, run_id: int) -> None:
        """Try to stop a run. Its attempt is closed already, so a failure changes nothing."""
        try:
            self._fetch("POST", f"/actions/runs/{run_id}/cancel")
        except OSError as error:  # 409 when it has already ended
            print(f"::warning::Run {run_id} was not cancelled: {error}")

    def artifact_names(self, prefix: str) -> list[str]:
        """The names of all unexpired artifacts that start like this."""
        return [
            item["name"]
            for item in self._pages("/actions/artifacts", "artifacts")
            if item["name"].startswith(prefix) and not item["expired"]
        ]

    def artifact_texts(self, name: str) -> list[str]:
        """The one file inside every unexpired artifact with this name.

        A PR's own workflow can upload anything under any name, so what isn't one small
        text file is left out.
        """
        texts = []
        for item in self._pages(f"/actions/artifacts?name={name}", "artifacts"):
            if item["expired"] or item["size_in_bytes"] > MAX_ARTIFACT:
                continue
            try:
                packed = self._packed(item)
            except urllib.error.HTTPError as error:
                if error.code in (404, 410):  # deleted or expired since the list was read
                    continue
                raise
            with suppress(*BROKEN):
                texts.append(_only_text(packed))
        return texts

    def run_artifact_texts(self, name: str) -> list[str]:
        """The same, but only what this workflow run uploaded, and a gap raises OSError.

        Another run can't add to this list, so a PR's own workflow can't forge an entry.
        """
        texts = []
        for item in self._pages(f"/actions/runs/{self.run_id}/artifacts?name={name}", "artifacts"):
            packed = self._packed(item)
            try:
                texts.append(_only_text(packed))
            except BROKEN as error:
                raise OSError(f"artifact {item['id']} can't be read: {error!r}") from None
        return texts

    def _packed(self, item: dict) -> bytes:
        return self._fetch("GET", f"/actions/artifacts/{item['id']}/zip")

    def check_runs(self, head_sha: str) -> list[dict]:
        """Every run on the commit, including older runs with the same name."""
        try:
            return self._pages(f"/commits/{head_sha}/check-runs?filter=all", "check_runs")
        except urllib.error.HTTPError as error:
            if error.code == 422:  # there is no such commit, or no longer
                return []
            raise

    def create_check_run(self, **fields) -> dict:
        return self._call("POST", "/check-runs", fields)

    def update_check_run(self, check_run_id: int, **fields) -> dict:
        return self._call("PATCH", f"/check-runs/{check_run_id}", fields)
