"""Select the reviewers of a pull request and create their checks (#236).

README.md has the rules. Nothing here starts a review: the only writes are check runs.
"""

import re
import sys
import uuid
from typing import NamedTuple

from attempts import supersede
from client import GitHub
from docs_only import docs_only
from receipts import issue_comments, unedited_from_owner

REVIEWERS = ("codex", "claude", "antigravity")
AUTHORS = (*REVIEWERS, "human")
# How an agent signs its commits. Antigravity has no known address.
AGENT_EMAILS = {"noreply@anthropic.com": "claude", "noreply@openai.com": "codex"}
# Who reviews a primary author's PRs (docs/adr/0007-one-reviewer-per-code-pr.md).
USUAL = {"claude": "antigravity", "codex": "claude"}
START = {
    "codex": "comment `@codex review this PR`, or `/start-review codex` for a signed-in session",
    "claude": "comment `@claude review this PR`, or `/start-review claude` for a signed-in session",
    "antigravity": "run the prompt in `tools/review-checks/README.md` § Antigravity in a fresh "
    "session, and paste its answer, which begins with `/submit-review antigravity`",
}
CONFIRM = (
    "Only the owner starts or retries a review. First confirm that the included "
    "subscription covers it and that no paid use can start."
)
# The owner's comment that adds a reviewer to a PR.
ADD = re.compile(r"/add-reviewer (codex|claude|antigravity)\s*\Z")
# Every check made here has external_id
# "review-checks/v1/<PR number>/<reviewer or assignment>/<uuid4>".
# The UUID is the assignment's ID: made once, kept on every later run and retry.
MARK = "review-checks/v1/"
ASSIGNMENT = "Review assignment"
CO_AUTHOR = re.compile(r"^co-authored-by:.*<([^<>]+)>\s*$", re.IGNORECASE | re.MULTILINE)


class Unassigned(Exception):
    """Why a PR gets no reviewer. The message is shown on the PR."""

    conclusion = "failure"


class Held(Unassigned):
    """Authorship the owner has to settle."""

    title = "Held for the owner: authorship is unclear"


class NoReviewer(Unassigned):
    """The owner has to name a reviewer."""

    title = "Held for the owner: no reviewer is set"


class DocsOnly(Unassigned):
    """Nobody has to review it."""

    conclusion = "skipped"
    title = "No agent review needed"


class Assignment(NamedTuple):
    author: str
    contributors: set[str]
    verified: set[str]  # the agents that the commits confirm
    reviewers: dict[str, str]  # each one with the reason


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


def authorship(pull: dict, commits: list[dict]) -> tuple[str, set[str], set[str]]:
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


def _is_docs_only(pull: dict, files: list[dict]) -> bool:
    paths = [f["filename"] for f in files]
    paths += [f["previous_filename"] for f in files if "previous_filename" in f]
    # GitHub lists at most 3000 files, so a longer change can hide code.
    return len(files) == pull["changed_files"] and docs_only(paths)


def _named_by_owner(github, pull: dict) -> set[str]:
    """Whom the owner added before the merge. Read on every run, so a push keeps them."""
    merged = pull.get("merged_at") or "9999"
    return {
        named[1]
        for comment in issue_comments(github, pull["number"])
        if (named := ADD.match(comment["body"]))
        and unedited_from_owner(comment)
        and comment["created_at"] <= merged
    }


def assignment(github, pull: dict) -> Assignment:
    """Who reviews this PR and why, or raise Unassigned."""
    number = pull["number"]
    exempt = _is_docs_only(pull, github.pull_request_files(number))
    named = _named_by_owner(github, pull)
    skip = DocsOnly("This PR changes only docs (`*.md` or `docs/reviews/`). The owner reviews it.")
    if exempt and not named:
        raise skip
    author, contributors, verified = authorship(pull, github.pull_request_commits(number))
    reasons = dict.fromkeys(named, "the owner added this reviewer")
    usual = None if exempt else USUAL.get(author)
    if usual and usual not in contributors:
        reasons[usual] = f"{usual.capitalize()} reviews what {author.capitalize()} writes"
    reviewers = {name: reasons[name] for name in REVIEWERS if name in reasons and name != author}
    if exempt and not reviewers:
        raise skip
    if not reviewers:
        why = f"No agent is set to review a PR by {author.capitalize()}."
        if usual:
            why = f"{usual.capitalize()} usually reviews this PR, but also contributed to it."
        raise NoReviewer(f"{why} The owner names one with `/add-reviewer <agent>`.")
    return Assignment(author, contributors, verified, reviewers)


def checks_of(github, number: int, head_sha: str) -> list[dict]:
    """This PR's own checks on the commit, oldest first. Two PRs can share a commit."""
    runs = sorted(github.check_runs(head_sha), key=lambda run: run["id"])
    return [run for run in runs if (run["external_id"] or "").startswith(f"{MARK}{number}/")]


def current_checks(github, number: int, head_sha: str) -> dict[str, dict]:
    """The newest check that still counts, by name."""
    return {
        run["name"]: run
        for run in checks_of(github, number, head_sha)
        if run["conclusion"] not in ("cancelled", "stale")
    }


def _retire(github, number: int, head_sha: str) -> None:
    """End the unfinished checks of a commit that is no longer the head."""
    for run in checks_of(github, number, head_sha):
        if run["status"] != "completed":
            supersede(github, run, "Superseded", "The PR has a newer commit.")


def assign(github, number: int, before: str | None = None) -> None:
    """Bring the checks of the PR's head up to date. `before` is the head a push replaced."""
    pull = github.pull_request(number)
    if before and before != pull["head"]["sha"]:
        _retire(github, number, before)
    if pull["state"] != "open" or pull["draft"]:
        return
    head_sha = pull["head"]["sha"]

    ours = current_checks(github, number, head_sha)

    def create(name: str, kind: str, **fields) -> None:
        github.create_check_run(
            name=name,
            head_sha=head_sha,
            external_id=f"{MARK}{number}/{kind}/{uuid.uuid4()}",
            **fields,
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

    def unassign(others: dict) -> None:
        for run in checks_of(github, number, head_sha):
            # Earlier attempts too, or the last one of them would count again.
            if run["name"] in others and run["conclusion"] != "cancelled":
                supersede(
                    github,
                    run,
                    "No longer assigned",
                    "The authorship or the owner's choice changed, so this agent doesn't review it.",
                )

    try:
        author, contributors, verified, reviewers = assignment(github, pull)
    except Unassigned as reason:
        report(reason.conclusion, reason.title, str(reason))
        if isinstance(reason, DocsOnly):
            unassign({name: run for name, run in ours.items() if name != ASSIGNMENT})
        return

    roles = _roles("Primary author", {author}, verified) + _roles(
        "Contributor", contributors, verified
    )
    words = fork_authorization(pull)
    for reviewer, why in reviewers.items():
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
    unassign(ours)
    if settled:
        github.update_check_run(
            settled["id"],
            status="completed",
            conclusion="success",
            output={"title": "Reviewers assigned", "summary": "\n".join(roles)},
        )
    # A push after this line has its own event, which retires what was made here.
    if github.pull_request(number)["head"]["sha"] != head_sha:
        _retire(github, number, head_sha)


if __name__ == "__main__":
    assign(GitHub.from_env(), int(sys.argv[1]), *sys.argv[2:])
