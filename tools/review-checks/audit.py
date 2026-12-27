"""Show whether each agent reviewed each other author on the merge revision (#242).

It only reads: GitHub's checks, and the archive in docs/reviews/.
"""

import argparse
import json
import sys
from collections import Counter
from itertools import permutations
from pathlib import Path
from typing import NamedTuple

from archive import archive, reviewed_commits
from assign import (
    ASSIGNMENT,
    REVIEWERS,
    DocsOnly,
    NoReviewer,
    Unassigned,
    assignment,
    authorship,
    checks_of,
    current_checks,
)
from attempts import record_of
from client import GitHub
from publisher import Refused

LEVELS = ("major_findings", "minor_findings", "trivial_findings")
# Not from the review itself, but set in the archive (docs/reviews/README.md). A round is counted again
# when the archive also has reviews that no check published.
ARCHIVE_ONLY = {
    "id",
    "round",
    "verdict",
    "verdict_by",
    "resolution",
    "same_as",
    "introduced",
    "fixed_in",
}

VERDICTS = {
    "real code bug",
    "real doc error",
    "real test gap",
    "design note or accepted risk",
    "nit",
    "speculative",
    "hallucinated",
}


class Pair(NamedTuple):
    """One author and one reviewer on the merge revision of one PR."""

    author: str
    reviewer: str
    pull_request: int
    head_sha: str
    check: str | None
    attempts: list[str]  # the status of each one on this revision, oldest first
    findings: tuple
    reviewed: bool


def _expected(record: dict) -> str:
    """How the check of a completed review concludes (README.md, Checks).

    Written again here, not taken from publisher.py, so the audit can catch its mistakes.
    """
    if record["major_findings"]:
        return "failure"
    return "neutral" if any(record[level] for level in LEVELS) else "success"


def _completed(
    github, number: int, head_sha: str, author: str, reviewer: str
) -> tuple[dict, dict] | None:
    """The check and the record of this agent's completed review of this author's commit."""
    run = current_checks(github, number, head_sha).get(f"Review: {reviewer.capitalize()}")
    record = run and record_of(run)
    if (
        record
        and run["status"] == record["status"] == "completed"
        and (record["pull_request"], record["head_sha"]) == (number, head_sha)
        and (record["primary_author"], record["reviewer"]) == (author, reviewer)
        # Every review assesses P0 and P1. A level it skipped is null (#344).
        and record["major_findings"] is not None
    ):
        return run, record
    return None


def _published(rows: list[dict]) -> Counter:
    """What the reviews themselves said, without what the archive adds."""
    return Counter(
        json.dumps({field: row[field] for field in row.keys() - ARCHIVE_ONLY}, sort_keys=True)
        for row in rows
    )


def _archive_problems(github, folder: Path, number: int) -> list[str]:
    """Where the archive in this folder isn't what archive.py reads from GitHub today."""
    live = archive(github, number)
    problems = list(live.problems)
    attempts, findings = (folder / f"pr-{number}.{end}" for end in ("attempts.jsonl", "jsonl"))
    problems += [f"{f.name} is not archived." for f in (attempts, findings) if not f.exists()]
    if attempts.exists() and attempts.read_text() != live.attempts:
        problems.append(f"{attempts.name} differs from the attempts on GitHub.")
    if findings.exists():
        published = [json.loads(line) for line in live.findings.splitlines()]
        try:
            saved = [json.loads(line) for line in findings.read_text().splitlines()]
            unjudged = [row["id"] for row in saved if row["verdict"] not in VERDICTS]
            # Only this way round: the archive also holds reviews that no check published.
            lost = (_published(published) - _published(saved)).total()
        except (ValueError, KeyError, TypeError):  # the rows are completed by hand
            problems.append(f"{findings.name} can't be read.")
        else:
            problems += [f"{row} has no verdict in {findings.name}." for row in unjudged]
            if lost:
                problems.append(f"{findings.name} lacks or changed {lost} published finding(s).")
    return [f"PR {number}: {problem}" for problem in problems]


def _expected_reviewers(github, pull: dict) -> tuple[str, list[str]]:
    """The author and who had to review the merge revision, or raise Unassigned.

    M5 assigned two reviewers by a rule that is gone, so the checks count as well, also one
    that GitHub marked stale. A cancelled one was no longer assigned.
    """
    shown = {
        run["external_id"].split("/")[-2]
        for run in checks_of(github, pull["number"], pull["head"]["sha"])
        if run["name"] != ASSIGNMENT and run["conclusion"] != "cancelled"
    }
    try:
        found = assignment(github, pull)
        author, shown = found.author, shown | found.reviewers.keys()
    except (DocsOnly, NoReviewer):
        if not shown:
            raise
        author, _, _ = authorship(pull, github.pull_request_commits(pull["number"]))
        if shown == {author}:  # left from before the disclosure was corrected
            raise
    return author, [name for name in REVIEWERS if name in shown and name != author]


def audit(github, folder: Path, number: int) -> tuple[list[Pair], list[str]]:
    """The pairings of this merged PR, and what is missing, stale or different."""
    pull = github.pull_request(number)
    head_sha = pull["head"]["sha"]
    try:
        author, reviewers = _expected_reviewers(github, pull)
    except DocsOnly:
        return [], []
    pairs, problems = [], []
    for reviewer in reviewers:
        who = f"PR {number}, {reviewer}"
        records = map(record_of, checks_of(github, number, head_sha))
        statuses = [r["status"] for r in records if r and r["reviewer"] == reviewer]
        done = _completed(github, number, head_sha, author, reviewer)
        conclusion, findings = None, (None, None, None)
        if done:
            run, record = done
            conclusion = run["conclusion"]
            findings = tuple(record[level] for level in LEVELS)
            if conclusion != _expected(record):
                problems.append(
                    f"{who}: the check says {conclusion}, but its record says {_expected(record)}."
                )
                done = None
        else:
            commits, replaced = reviewed_commits(github, number)
            earlier = [sha for sha in [*replaced, *commits] if sha != head_sha]
            old = [sha for sha in earlier if _completed(github, number, sha, author, reviewer)]
            stale = f" It completed {old[-1]}, now stale." if old else ""
            problems.append(f"{who}: no completed review of {head_sha}.{stale}")
        pairs.append(
            Pair(author, reviewer, number, head_sha, conclusion, statuses, findings, bool(done))
        )
    return pairs, problems + _archive_problems(github, folder, number)


def uncovered(pairs: list[Pair]) -> list[str]:
    """Each of the six pairings that has no completed review on a merge revision."""
    seen = {(pair.author, pair.reviewer) for pair in pairs if pair.reviewed}
    return [
        f"No completed review of {author}'s work by {reviewer}."
        for author, reviewer in permutations(REVIEWERS, 2)
        if (author, reviewer) not in seen
    ]


def _row(pair: Pair) -> str:
    counts = " / ".join("?" if count is None else str(count) for count in pair.findings)
    cells = (
        pair.author,
        pair.reviewer,
        f"#{pair.pull_request}",
        f"`{pair.head_sha}`",
        pair.check or "none",
        counts,
        ", ".join(pair.attempts) or "none",
    )
    return f"| {' | '.join(cells)} |"


def main(github, folder: Path, args: list[str]) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-pairings", action="store_true")
    parser.add_argument("numbers", type=int, nargs="+")
    wanted = parser.parse_args(args)
    pairs, problems = [], []
    for number in wanted.numbers:
        try:
            found, wrong = audit(github, folder, number)
        except (Unassigned, Refused, OSError) as reason:
            problems.append(f"PR {number}: {reason}")
            continue
        pairs += found
        problems += wrong
    print(
        "| Author | Reviewer | PR | Merge revision | Check | Major / Minor / Trivial | Attempts |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- |")
    print("\n".join(map(_row, pairs)))
    if wanted.all_pairings:
        problems += uncovered(pairs)
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main(GitHub.from_env(), Path(sys.argv[1]), sys.argv[2:])
