"""Report the presence of a milestone and self-review record on the current PR head."""

import sys

from archive_batch import archive_only, changed_paths, checked_comments, dependabot
from batch_findings import DuplicatePublication, Gap, record_blocks, self_review_record
from client import GitHub


def refresh(github, number):
    pull = github.pull_request(number)
    if dependabot(pull):
        return
    sha = pull["head"]["sha"]
    key = f"review-record/v1/{number}"
    previous = next((r for r in github.check_runs(sha) if r["external_id"] == key), None)
    if pull["draft"] or (pull["state"] == "closed" and not pull["merged"]):
        if previous and previous["status"] != "completed":
            github.update_check_run(previous["id"], status="completed", conclusion="cancelled")
        return
    if archive_only(changed_paths(github, number)):
        return
    missing = []
    if not pull["milestone"]:
        missing.append("milestone")
    try:
        blocks = record_blocks(checked_comments(github, number), pull, [], self_only=True)
        self_review_record(number, blocks)
    except DuplicatePublication:
        missing.append("self-review record (duplicate)")
    except Gap as error:
        if error.state == "missing evidence":
            missing.append("self-review record")
        else:
            missing.append("self-review record (malformed)")
    except (TypeError, ValueError, RecursionError):
        missing.append("self-review record (malformed)")
    output = {"title": "Review record", "summary": "Missing: " + ", ".join(missing)}
    fields = dict(status="queued", output=output)
    if not missing:
        output.update(title="Review record complete", summary="Milestone and self-review record present.")
        fields.update(status="completed", conclusion="success")
    elif pull["merged"]:
        fields.update(status="completed", conclusion="failure")
    if not pull["merged"]:
        output["summary"] += (
            "\n\nHold self-review findings until all assigned reviews are released "
            "or the owner confirms none will start."
        )
    if not previous:
        github.create_check_run(name="Review record", head_sha=sha, external_id=key, **fields)
    elif (previous["status"] != fields["status"]
          or previous["conclusion"] != fields.get("conclusion")
          or any(previous["output"][k] != v for k, v in output.items())):
        github.update_check_run(previous["id"], **fields)


if __name__ == "__main__":
    refresh(GitHub.from_env(), int(sys.argv[1]))
