"""Select the two reviewers of a pull request and create their checks (#236).

README.md has the rules. Nothing here starts a review: the only writes are check runs.
"""

import re
import sys
import uuid

from client import GitHub

REVIEWERS = ("codex", "claude", "antigravity")
AUTHORS = (*REVIEWERS, "human")
# How an agent signs its commits. Antigravity has no known address.
AGENT_EMAILS = {"noreply@anthropic.com": "claude", "noreply@openai.com": "codex"}
START = {
    "codex": "comment `@codex review this PR`, or use a signed-in Codex session",
    "claude": "comment `@claude review this PR`, or use a signed-in Claude Code session",
    "antigravity": "use a signed-in Antigravity session",
}
CONFIRM = (
    "Only the owner starts or retries a review. First confirm that the included "
    "subscription covers it and that no paid use can start."
)
# Every check made here has external_id "review-checks/v1/<reviewer or assignment>/<uuid4>".
# The UUID is the assignment's ID: made once, kept on every later run and retry.
MARK = "review-checks/v1/"
ASSIGNMENT = "Review assignment"
CO_AUTHOR = re.compile(r"^co-authored-by:.*<([^<>]+)>\s*$", re.IGNORECASE | re.MULTILINE)


class Held(Exception):
    """Authorship the owner has to settle. The message is shown on the PR."""


def _disclosure(body: str | None) -> tuple[str, set[str]]:
    """The declared primary author and contributors."""
    visible = re.sub(r"<!--.*?(-->|\Z)", "", body or "", flags=re.DOTALL)
    sections = re.split(r"^## +", visible, flags=re.MULTILINE)
    text = "".join(s for s in sections if s.startswith("AI Disclosure"))

    def names(field: str) -> list[str]:
        lines = re.findall(rf"^- \*\*{field}:\*\*(.*)$", text, re.MULTILINE)
        if len(lines) != 1:
            raise Held(f"The AI Disclosure needs exactly one `{field}` line.")
        found = [name.strip().lower() for name in lines[0].split(",")]
        if found == ["none"] and field == "Contributors":
            return []
        # The rejected text comes from the PR, so it is not repeated.
        if not set(found) <= set(AUTHORS):
            raise Held(f"`{field}` has a name other than {', '.join(AUTHORS)}.")
        return found

    primary = names("Primary author")
    if len(primary) != 1:
        raise Held("`Primary author` must name one author.")
    return primary[0], set(names("Contributors")) - set(primary)


def _signed_by(commits: list[dict]) -> tuple[set[str], set[str]]:
    """The agents that signed any commit, and the authors of all of them."""
    agents, authors = set(), set()
    for item in commits:
        author = AGENT_EMAILS.get(item["commit"]["author"]["email"].lower())
        authors.add(author)
        emails = CO_AUTHOR.findall(item["commit"]["message"])
        agents |= {author, *(AGENT_EMAILS.get(email.lower()) for email in emails)}
    return agents - {None}, authors


def _check_authorship(pull: dict, commits: list[dict]) -> tuple[str, set[str], set[str]]:
    """The primary author, the contributors, and which agents the commits confirm."""
    primary, contributors = _disclosure(pull["body"])
    # GitHub lists at most 250 commits of a PR.
    if len(commits) != pull["commits"]:
        raise Held("GitHub did not list every commit, so authorship can't be checked.")
    agents, authors = _signed_by(commits)
    if hidden := agents - {primary} - contributors:
        raise Held(f"Commits are signed by {_names(hidden)}, which the disclosure leaves out.")
    if len(authors) == 1 and authors <= set(REVIEWERS) - {primary}:
        raise Held(
            f"The disclosure names {_names({primary})} as primary author, "
            f"but {_names(authors)} authored every commit."
        )
    return primary, contributors, agents


def _names(authors: set[str]) -> str:
    return ", ".join(name.capitalize() for name in AUTHORS if name in authors)


def _roles(label: str, authors: set[str], verified: set[str]) -> list[str]:
    return [
        f"- {label}: {name.capitalize()} "
        + ("(verified in the commits)" if name in verified else "(declared only)")
        for name in AUTHORS
        if name in authors
    ]


def fork_authorization(pull: dict) -> str | None:
    """What the owner has to comment before this head is reviewed, if it is from a fork."""
    head = pull["head"]
    # A deleted fork has no repository.
    if (head["repo"] or {}).get("id") == pull["base"]["repo"]["id"]:
        return None
    return f"/authorize-review {head['sha']}"


def _only_review_records(pull: dict, files: list[dict]) -> bool:
    paths = [f["filename"] for f in files]
    paths += [f["previous_filename"] for f in files if "previous_filename" in f]
    # GitHub lists at most 3000 files, so a longer change can hide code.
    return len(files) == pull["changed_files"] > 0 and all(
        path.startswith("docs/reviews/") for path in paths
    )


def assign(github, number: int) -> None:
    pull = github.pull_request(number)
    if pull["state"] != "open" or pull["draft"]:
        return
    head_sha = pull["head"]["sha"]

    ours = {
        run["name"]: run
        for run in sorted(github.check_runs(head_sha), key=lambda run: run["id"])
        if (run["external_id"] or "").startswith(MARK)
        and run["conclusion"] not in ("cancelled", "stale")
    }

    def create(name: str, kind: str, **fields) -> None:
        github.create_check_run(
            name=name, head_sha=head_sha, external_id=f"{MARK}{kind}/{uuid.uuid4()}", **fields
        )

    def report(conclusion: str, title: str, summary: str) -> None:
        fields = {
            "status": "completed",
            "conclusion": conclusion,
            "output": {"title": title, "summary": summary},
        }
        if run := ours.get(ASSIGNMENT):
            github.update_check_run(run["id"], **fields)
        else:
            create(ASSIGNMENT, "assignment", **fields)

    if _only_review_records(pull, github.pull_request_files(number)):
        report(
            "skipped",
            "No agent review needed",
            "This PR changes only `docs/reviews/`, which the owner reviews.",
        )
        return
    try:
        author, contributors, verified = _check_authorship(
            pull, github.pull_request_commits(number)
        )
    except Held as reason:
        report("failure", "Held for the owner: authorship is unclear", str(reason))
        return

    if author == "human":
        turn = number % 3
        reviewers = [REVIEWERS[turn], REVIEWERS[(turn + 1) % 3]]
        why = f"a human is the primary author, and {number} modulo 3 is {turn}"
    else:
        reviewers = [reviewer for reviewer in REVIEWERS if reviewer != author]
        why = "did not write this PR as its primary author"
    roles = _roles("Primary author", {author}, verified) + _roles(
        "Contributor", contributors, verified
    )
    words = fork_authorization(pull)
    for reviewer in reviewers:
        name = reviewer.capitalize()
        lines = [
            f"**Awaiting the owner.** To start this review, {START[reviewer]}.",
            CONFIRM,
            *([f"This PR is from a fork, so first comment `{words}`."] if words else []),
            f"- Revision: `{head_sha}`",
            f"- Why {name}: {why}",
            *roles,
        ]
        if reviewer in contributors:
            lines.append(f"- **Overlap:** {name} also contributed to this PR.")
        output = {"title": "Awaiting the owner", "summary": "\n".join(lines)}
        run = ours.pop(f"Review: {name}", None)
        if run is None:
            create(f"Review: {name}", reviewer, status="queued", output=output)
        elif run["status"] == "queued" and run["output"]["summary"] != output["summary"]:
            github.update_check_run(run["id"], output=output)

    # Last, so a run that dies before this is still held or still shows the old check.
    settled = ours.pop(ASSIGNMENT, None)
    for run in ours.values():
        github.update_check_run(
            run["id"],
            status="completed",
            conclusion="cancelled",
            output={
                "title": "No longer assigned",
                "summary": "The disclosed authorship changed, so another agent reviews this.",
            },
        )
    if settled:
        github.update_check_run(
            settled["id"],
            status="completed",
            conclusion="success",
            output={"title": "Two reviewers assigned", "summary": "\n".join(roles)},
        )


if __name__ == "__main__":
    assign(GitHub.from_env(), int(sys.argv[1]))
