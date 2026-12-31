"""The diff-cover follow-up trial (#341). Offline. diff-cover-trial.md has the procedure.

    diff_cover_trial.py check HEAD TESTED COVERAGE_XML
    diff_cover_trial.py draw PULL_REQUEST COMMENT_ID CHECK_JSON
    diff_cover_trial.py report COHORT_JSON
"""

import hashlib
import io
import json
import re
import subprocess
import sys
import tokenize
import xml.etree.ElementTree as ET
from pathlib import Path

from diff_cover_cohort import check_problems, group_of, measured_status, read_cohort, render

SOURCE = "analytics/src/analytics/"
PROMPT = Path(__file__).with_name("diff_cover_prompt.md")


class Refused(Exception):
    """Says what is wrong, for the person who runs the command."""


class Unusable(Exception):
    """A coverage report that can't be used, with the status to record."""


def git(*args: str) -> str:
    try:
        done = subprocess.run(["git", *args], capture_output=True, timeout=60, check=True)
        return done.stdout.decode()  # text=True would change the line ends
    except subprocess.CalledProcessError as error:
        why = error.stderr.decode(errors="replace").strip()
        raise Refused(f"git {args[0]} failed: {why}") from None
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as error:
        raise Refused(f"git {args[0]} failed: {type(error).__name__}") from None


def added_lines(diff: str) -> dict[str, list[int]]:
    """The new line numbers of each file in a diff without context."""
    added, body = {}, 0
    for line in diff.split("\n"):  # splitlines() would also cut at a form feed
        if body:  # An added line can look like a header, so count instead of guessing.
            body -= line[0] in "+-"
        elif line.startswith("+++ "):  # /dev/null for a deleted file, which adds nothing
            numbers = added[line[4:].removeprefix("b/").rstrip("\t")] = []
        elif hunk := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            removed, first, count = (int(part or 1) for part in hunk.groups())
            body = removed + count
            numbers += range(first, first + count)
    return added


def base_of(head: str, tested: str) -> str:
    """The commit the tested merge was made on. The base that GitHub names for a run can be older."""
    # The commit itself, because a shallow clone hides parents from `git log`.
    header = git("cat-file", "commit", tested).split("\n\n")[0]
    parents = re.findall(r"^parent (\w+)$", header, re.MULTILINE)
    if len(parents) != 2:
        raise Unusable("stale", "the tested commit is not a merge commit")
    if head != parents[1]:
        raise Unusable("stale", f"the tested merge has another head: {parents[1]}")
    return parents[0]


def read_hits(content: bytes) -> dict[str, dict[int, int]]:
    """How often each measured line of each file ran. One bad line spoils it: a gap reads as a miss."""
    try:
        files = {}
        for entry in ET.fromstring(content).iter("class"):
            name = SOURCE + entry.attrib["filename"]
            counts = {}
            for line in entry.iter("line"):
                number = int(line.attrib["number"])
                raw = line.get("hits", "")
                if not re.fullmatch("[0-9]+", raw):
                    raise Unusable("unavailable", f"invalid hits for {name}:{number}")
                hits = int(raw)
                if number in counts and counts[number] != hits:
                    raise Unusable("unavailable", f"conflicting hits for {name}:{number}")
                counts[number] = hits
            if name in files and files[name] != counts:
                raise Unusable("unavailable", f"conflicting classes for {name}")
            files[name] = counts
        return files
    except (ET.ParseError, LookupError, ValueError) as error:
        raise Unusable("unavailable", f"unreadable report: {type(error).__name__}") from None


def match_source(tested: str, name: str, numbers: set[int]) -> None:
    """Coverage counts a statement at its first line, so a count elsewhere is for other code."""
    layout = (tokenize.NEWLINE, tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT)
    source = io.StringIO(git("show", f"{tested}:{name}"), newline=None)  # as Python reads it
    starts, at_start = set(), True
    try:
        for token in tokenize.generate_tokens(source.readline):
            if at_start and token.type not in layout:
                starts.add(token.start[0])
            if token.type not in layout or token.type == tokenize.NEWLINE:
                at_start = token.type == tokenize.NEWLINE
    except (SyntaxError, tokenize.TokenError):
        raise Refused(f"this Python can't read {name}") from None
    if other := numbers - starts:
        raise Unusable("stale", f"no statement starts at line {min(other)} of {name}")


def count_misses(diff: str, tested: str, content: bytes) -> tuple[int, dict[str, list[int]]]:
    """How many changed lines the report measures, and which of them never ran."""
    hits = read_hits(content)
    measurable, missed = 0, {}
    for name, numbers in added_lines(diff).items():
        if not numbers:
            continue
        if name not in hits:
            raise Unusable("unavailable", f"the report has no data for {name}")
        match_source(tested, name, set(hits[name]))
        counted = [number for number in numbers if number in hits[name]]
        measurable += len(counted)
        if lines := [number for number in counted if not hits[name][number]]:
            missed[name] = lines
    return measurable, missed


def check(head: str, tested: str, report: str) -> dict:
    """Whether a coverage report belongs to a pull request's tested merge, and what it misses."""
    for sha in (head, tested):
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise Refused("head and tested must be full commit SHAs")
    found = dict.fromkeys(("status", "reason", "base", "head", "tested", "coverage_sha256",
                           "covered", "measurable", "missed"))  # fmt: skip
    found |= {"head": head, "tested": tested}
    try:
        found["base"] = base = base_of(head, tested)
        # The comparison of CI's report (tools/pr-analysis/summary.py), without the reader's own
        # settings for `git diff`.
        diff = git("diff-tree", "-p", "--no-ext-diff", "--indent-heuristic", "--find-renames",
                   "-U0", base, tested, "--", f":(top,glob){SOURCE}**/*.py")  # fmt: skip
        try:
            content = Path(report).read_bytes()
        except OSError as error:
            raise Unusable("unavailable", f"no report: {type(error).__name__}") from None
        found["coverage_sha256"] = hashlib.sha256(content).hexdigest()
        measurable, missed = count_misses(diff, tested, content)
    except Unusable as problem:
        found["status"], found["reason"] = problem.args
        return found
    covered = measurable - sum(map(len, missed.values()))
    return found | {
        "status": measured_status(measurable, missed), "covered": covered, "measurable": measurable,
        "missed": missed,
    }  # fmt: skip


def draw(pull_request: str, comment_id: str, saved: str) -> str:
    """The group of an accepted follow-up, and the prompt to start it with."""
    try:
        numbers = int(pull_request), int(comment_id)
        found = json.loads(Path(saved).read_text())
        if not 0 < numbers[0] < numbers[1]:  # GitHub's comment IDs are far above any PR number
            raise ValueError("give the pull request, then the ID of the owner's comment")
    except (OSError, ValueError, RecursionError) as error:
        raise Refused(f"no draw: {type(error).__name__}: {error}") from None
    if wrong := check_problems(found):
        raise Refused(f"no draw: {saved}: {'; '.join(wrong)}")
    if found["status"] != "misses":
        raise Refused(f"no draw: the coverage check says {found['status']}, not misses")
    prompt = PROMPT.read_text().format(pull_request=numbers[0], **found)
    group = group_of(*numbers)
    if group == "B":
        lines = "\n".join(f"- {name}: {', '.join(map(str, lost))}" for name, lost in found["missed"].items())
        prompt += f"\n## Lines that no test ran\n\n{lines}\n"
    return f"Group {group}\n\n{prompt}"


def report(saved: str) -> str:
    """The counts of a saved cohort, once all of it follows the trial's rules."""
    try:
        content = Path(saved).read_bytes()
        cohort = read_cohort(content)
    except (OSError, ValueError) as error:
        raise Refused(f"no report of {saved}\n{error}") from None
    return render(cohort, hashlib.sha256(content).hexdigest())


def main(command: str = "", *args: str) -> str:
    match command, len(args):
        case "check", 3:
            return json.dumps(check(*args), indent=2) + "\n"
        case "draw", 3:
            return draw(*args)
        case "report", 1:
            return report(*args)
    raise Refused(f"usage:{__doc__.split('procedure.')[1].rstrip()}")


if __name__ == "__main__":
    try:
        sys.stdout.write(main(*sys.argv[1:]))
    except Refused as problem:
        sys.exit(f"diff_cover_trial.py: {problem}")
