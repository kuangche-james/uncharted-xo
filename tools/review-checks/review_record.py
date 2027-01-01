"""Report the presence of a milestone and self-review record on the current PR head."""

import sys
import time

from archive_batch import archive_only, dependabot, file_paths
from batch_findings import DuplicatePublication, Gap, record_blocks, self_review_record
from client import GitHub


def _cancel(github, check_id, reason):
    github.update_check_run(
        check_id,
        status="completed",
        conclusion="cancelled",
        output={"title": "Review record cancelled", "summary": reason},
    )


def _latest(github, sha, key):
    """A previous job may have died after creating a check but before it was visible."""
    matches = []
    for position, run in enumerate(github.check_runs(sha), 1):
        if not isinstance(run, dict) or "external_id" not in run or type(run.get("id")) is not int:
            print(f"Unreadable check at position {position}")
            continue
        if run["external_id"] == key:
            matches.append(run)
    if not matches:
        return None
    latest = max(run["id"] for run in matches)
    for run in matches:
        if run["id"] != latest and run.get("conclusion") != "cancelled":
            _cancel(github, run["id"], "A newer check covers this PR head.")
    return latest


def _publication_gap(pull, comments):
    """Only the publication matters here. Never copy input or exception text into a check."""
    try:
        blocks = record_blocks(comments, pull, [], self_only=True)
        self_review_record(pull["number"], blocks)
    except DuplicatePublication:
        return "self-review record (duplicate)"
    except Gap as error:
        if error.state == "missing evidence":
            return "self-review record"
        return "self-review record (malformed)"
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError, OverflowError):
        return "self-review record (malformed)"
    return None


def _report(github, pull):
    if not pull["merged"] and (pull["draft"] or pull["state"] == "closed"):
        return None
    number = pull["number"]
    files = github.pull_request_files(number)
    missing = []
    paths, complete, bad = file_paths(files, pull.get("changed_files"))
    if archive_only(paths):
        if complete:
            return None
        # GitHub lists at most 3,000 files. Never infer an exemption from a prefix.
        missing.append("complete file list")
    if not pull["milestone"]:
        missing.append("milestone")
    if reason := _publication_gap(pull, github.issue_comments(number)):
        missing.append(reason)
    output = {"title": "Review record", "summary": "Missing: " + ", ".join(missing)}
    fields = {"status": "queued", "output": output}
    if not missing:
        output.update(
            title="Review record complete", summary="Milestone and self-review record present."
        )
        fields.update(status="completed", conclusion="success")
    elif pull["merged"]:
        fields.update(status="completed", conclusion="failure")
    if bad:
        output["summary"] += "\n\nChanged files with unreadable rows: " + ", ".join(bad)
    output["summary"] += (
        "\n\nHold self-review findings until all assigned reviews are released "
        "or the owner confirms none will start."
    )
    return fields


def refresh(github, number):
    pull = github.pull_request(number)
    if dependabot(pull):
        return
    sha = pull["head"]["sha"]
    key = f"review-record/v1/{number}"
    previous = _latest(github, sha, key)
    fields = _report(github, pull)
    # Check again after the PR reads in case the first list was stale.
    previous = previous or _latest(github, sha, key)
    if fields is None:
        if previous:
            _cancel(github, previous, "PR no longer eligible.")
        return
    if previous:
        # The list may still show an older result. Always apply the live PR state.
        github.update_check_run(previous, **fields)
        return
    created = github.create_check_run(name="Review record", head_sha=sha, external_id=key, **fields)
    # GitHub's list can lag a write (#319). Keep the PR lock until the next
    # job can see this ID. Never repeat a possibly successful create.
    for delay in (0, 1, 2, 4, 8, 16):
        if delay:
            time.sleep(delay)
        if _latest(github, sha, key) == created["id"]:
            return
    raise RuntimeError("Review record was created but is still absent from the check list")


if __name__ == "__main__":
    refresh(GitHub.from_env(), int(sys.argv[1]))
