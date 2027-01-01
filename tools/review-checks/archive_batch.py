"""Manual review archive batches. Read GitHub, publish complete local pairs only on request."""

import argparse
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from archive import _rows, archive, matches_start, readable_comments, reviewed_commits, save, stopped_waiting
from assign import MARK, Unassigned, checks_of
from attempts import REPOSITORY, attempt_name, record_of
from audit import audit
from batch_findings import Gap, reconcile, rows, unrelated, validate
from client import GitHub
from docs_only import docs_only
from publisher import COMMANDS, Refused
from receipts import SUBMISSION, direct_owner, unedited_from_owner, unique_keys
from review_attempts import FIELDS, InvalidRecord, read_jsonl

REVIEWS = Path(__file__).resolve().parents[2] / "docs/reviews"
BOUNDARIES = {6: 350, 7: 436}
WEEK = timedelta(days=7)
BAD = (
    OSError,
    TypeError,
    ValueError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
    RecursionError,
    RuntimeError,
    Unassigned,
    Refused,
)


class BatchGitHub(GitHub):
    """Share one snapshot of the paginated reads used by archive and audit."""

    def pulls(self):
        return self._pages("/pulls?state=all&base=main")

    def end(self, milestone):
        return self._call("GET", f"/milestones/{milestone}")["closed_at"]

    def artifacts(self):
        valid = []
        for index, item in enumerate(self._pages("/actions/artifacts", "artifacts"), 1):
            if (
                isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and type(item.get("expired")) is bool
            ):
                valid.append(dict(item, _position=index))
            else:
                self.gaps.append(f"Unreadable artifact metadata row {index}")
        return valid

    def artifact_names(self, prefix):
        return [
            a["name"] for a in self.artifacts() if not a["expired"] and a["name"].startswith(prefix)
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.gaps = []
        for method in (
            "artifacts",
            "pull_request",
            "pull_request_files",
            "pull_request_commits",
            "issue_comments",
            "pull_request_reviews",
            "inline_comments",
            "check_runs",
            "artifact_texts",
        ):
            setattr(self, method, cache(getattr(self, method)))


def instant(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("missing UTC offset")
    return t


def changed_paths(github, n):
    files = github.pull_request_files(n)
    paths, complete, warning = file_paths(files, github.pull_request(n).get("changed_files"))
    if not complete:
        raise Gap(warning or "incomplete file list", "missing evidence")
    return paths


def _usable_path(name):
    """Git reports relative names, without empty components or directory traversal."""
    return (
        isinstance(name, str)
        and bool(name.strip())
        and "\0" not in name
        and all(part not in ("", ".", "..") for part in name.split("/"))
    )


def file_paths(files, expected):
    """Return usable paths, whether the list is complete, and a warning for bad rows."""
    paths, bad, seen = [], [], set()
    for position, row in enumerate(files, 1):
        if not isinstance(row, dict):
            bad.append(str(position))
            continue
        current = row.get("filename")
        names = [current]
        if row.get("status") == "renamed" or "previous_filename" in row:
            names.append(row.get("previous_filename"))
        usable = [name for name in names if _usable_path(name)]
        if len(usable) != len(names) or current in seen:
            bad.append(str(position))
        else:
            seen.add(current)
        paths.extend(usable)
    complete = bool(files) and not bad and type(expected) is int and len(files) == expected
    warning = "unreadable or repeated changed-file rows: " + ", ".join(bad) if bad else None
    return paths, complete, warning


def dependabot(pull):
    return pull["user"]["login"] == "dependabot[bot]"


def archive_only(paths):
    return all(
        re.fullmatch(r"docs/reviews/m[0-9]+/(?:pr-[0-9]+(?:\.attempts)?\.jsonl|diff-cover-trial/.+)", p)
        for p in paths
    )


def discover(github, report, now):
    """Discover by merge window, including PRs whose milestones were never set."""
    milestone = report["milestone"]
    start = instant(github.pull_request(BOUNDARIES[milestone])["merged_at"])
    closed = github.end(milestone)
    end = instant(closed) if closed is not None else now
    if end < start:
        raise ValueError("merge cutoff precedes archive boundary")
    report["cutoff"] = end.isoformat()
    pair = re.compile(rf"docs/reviews/m{milestone}/pr-([1-9][0-9]*)\.(?:attempts\.)?jsonl")
    candidates, opened, batches = {}, {}, []
    seen = set()
    for index, item in enumerate(github.pulls(), 1):
        label = f"pull list row {index}"
        try:
            n = item["number"]
            if type(n) is not int or not 0 < n < 2**63:
                raise ValueError()
            label = f"PR #{n}"
            if n in seen:
                raise ValueError()
            seen.add(n)
            merged = item["merged_at"]
            if item["state"] not in ("open", "closed") or (
                merged is not None and item["state"] != "closed"
            ):
                raise ValueError()
            if merged is None and item["state"] != "open":
                continue
            if merged is not None and not start < instant(merged) <= end:
                continue
            if dependabot(item):
                report["excluded"][n] = "Dependabot"
                continue
            pull = github.pull_request(n)
            if pull["number"] != n or pull["merged_at"] != merged or pull["merged"] != bool(merged):
                raise ValueError()
            paths = changed_paths(github, n)
            sources = {int(m[1]) for path in paths if (m := pair.fullmatch(path))}
            if not merged:
                opened.update(dict.fromkeys(sources, n))
            elif archive_only(paths):
                report["excluded"][n] = "archive only"
                if sources and (
                    len(sources) > 1 or re.search(r"\bbatch\b", item["title"], re.IGNORECASE)
                ):
                    batches.append(instant(merged))
            else:
                candidates[n] = pull
        except BAD as error:
            if not isinstance(item, dict) or item.get("state") != "closed":
                report["unknown_open"] = True
            reason = str(error) if isinstance(error, Gap) else f"discovery failed ({type(error).__name__})"
            report["errors"].append(f"{label}: {reason}")
    return candidates, opened, max(batches, default=None), end if closed else None


def complete_pair(paths):
    return all(not path.is_symlink() and path.is_file() for path in paths)


def read_pair(number, paths):
    attempts, findings = paths
    if not complete_pair(paths):
        raise Gap("incomplete or unsafe archive pair", "missing evidence")
    text = findings.read_text()
    if text and not text.endswith("\n"):
        raise Gap("truncated finding file", "audit failure")
    found = rows(text)
    validate(number, found)
    return attempts.read_text(), found


def publish(folder, paths, texts):
    """Stage both, then link without replacement. A crash between links leaves a visible gap."""
    # Discovery can take minutes. Recheck the destination before writing.
    if folder.resolve() != folder.absolute():
        raise Gap("unsafe archive directory")
    folder.mkdir(exist_ok=True)
    # An interrupted first writer may have created the folder without syncing it.
    parent = os.open(folder.parent, os.O_RDONLY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Keep both links and rollback in the directory we actually opened.
        if folder.resolve() != folder.absolute() or not os.path.samefile(fd, folder):
            raise Gap("unsafe archive directory")
        # On Linux keep temporary writes anchored across directory renames, too.
        pinned = Path(f"/proc/self/fd/{fd}")
        staging_root = pinned if pinned.is_dir() else folder
        with tempfile.TemporaryDirectory(dir=staging_root, prefix=".archive-stage-") as stage:
            for path, text in zip(paths, texts, strict=True):
                save(Path(stage, path.name), text)
            link_pair(fd, folder, stage, paths)
    finally:
        os.close(fd)


def link_pair(fd, folder, stage, paths):
    """Never replace a destination, including one created by another collector."""
    linked = []
    try:
        for path in paths:
            os.link(Path(stage, path.name), path.name, dst_dir_fd=fd)
            linked.append(path.name)
        os.fsync(fd)
        if folder.is_symlink() or not os.path.samefile(fd, folder):
            raise Gap("archive directory changed during publication")
    except BaseException:
        for name in linked:
            target = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if os.path.samestat(target, Path(stage, name).stat()):
                os.unlink(name, dir_fd=fd)
        os.fsync(fd)
        raise


def verified_waiting_stop(github, event):
    """Check a saved event against its live check and the owner's command."""
    number = event["pull_request"]
    runs = checks_of(github, number, event["head_sha"])
    return any(
        record_of(run) == event
        and stopped_waiting(event, run["output"].get("summary"), checked_comments(github, number))
        for run in runs
    )


def measure(github, number, attempts, findings, result):
    try:
        events = read_jsonl(attempts) if attempts else []
    except InvalidRecord as error:
        raise Gap(f"invalid attempts: {error}", "audit failure") from None
    ids = {}
    for event in events:
        if event["pull_request"] != number or event["classification"] != "sanitized_history":
            raise Gap("foreign or unsanitized attempt")
        key = (event["attempt_id"], event["status"] == "pending")
        if key in ids:
            raise Gap("duplicate attempt event")
        ids[key] = event
    attempt_ids = {attempt for attempt, _ in ids}
    for event in events:
        if event["retry_of"] and event["retry_of"] not in attempt_ids:
            raise Gap(f"missing prior attempt {event['retry_of']}", "missing evidence")
    for attempt in sorted(attempt_ids):
        start = ids.get((attempt, True))
        outcome = ids.get((attempt, False))
        if not outcome:
            result["problems"].append(f"no outcome for attempt {attempt}")
        elif start and not matches_start(start, outcome):
            raise Gap(f"mismatched start for {attempt}", "missing evidence")
        elif not start and not verified_waiting_stop(github, outcome):
            raise Gap(f"missing start artifact for {attempt}", "missing evidence")
    for event in events:
        if event["status"] == "completed":
            matching = Counter(
                r["severity"]
                for r in findings
                if r["stage"] == "post-pr"
                and r["reviewer"] == event["reviewer"]
                and r["reviewed_sha"] == event["head_sha"][:7]
            )
            for level in ("major", "minor", "trivial"):
                count = event[f"{level}_findings"] or 0
                if matching[level] < count:
                    raise Gap(f"missing findings for {event['attempt_id']}", "missing evidence")
                if matching[level] > count:
                    result["warnings"].append(
                        f"extra {level} rows for {event['attempt_id']}, check supplemental evidence"
                    )
    majors = [r for r in findings if r["severity"] == "major"]
    if any(r["resolution"] == "open" for r in findings):
        raise Gap(
            "unresolved findings: "
            + ", ".join(r["id"] for r in findings if r["resolution"] == "open")
        )
    result.update(
        attempts=len(attempt_ids),
        findings=len(findings),
        majors=len(majors),
        owner_majors=sum(r["verdict_by"] == "owner" for r in majors),
    )


# An unfinished hand-in can retain a workflow or stop command as its
# execution reference. Only its check route names the initiating comment.
HAND_IN_OUTCOMES = {"completed", "failed", "superseded", "timed_out", "quota_exhausted", "unavailable"}


def hand_in_reference(run, record, number, problems):
    if not (
        record["reviewer"] == "antigravity"
        and record["started_at"] is None
        and record["status"] in HAND_IN_OUTCOMES
    ):
        return None
    if (
        run.get("status") != "completed"
        or run.get("name") != "Review: Antigravity"
        or run.get("external_id") != f"{MARK}{number}/antigravity/{record['assignment_id']}"
        or run.get("head_sha") != record["head_sha"]
    ):
        problems.append(f"check {int(run['id'])}: inconsistent submission check")
        return None
    summary = run["output"].get("summary")
    if "summary" not in run["output"] or (summary is not None and not isinstance(summary, str)):
        raise Gap(f"check {int(run['id'])}: unreadable submission route")
    routes = [line for line in (summary or "").splitlines() if line.lstrip().startswith("- Route:")]
    route = routes[0] if len(routes) == 1 else ""
    match = re.fullmatch(r"- Route: `submitted (issue_comment/([1-9][0-9]{0,18}))`", route)
    if not match or int(match[2]) >= 2**63:
        problems.append(f"check {int(run['id'])}: ambiguous submission route")
        return None
    reference = record["execution_ref"] or ""
    # A quota stop points at the stop command. Other comment references
    # identify the submission itself and must agree with the route.
    claims_comment = reference.startswith("issue_comment/") and record["status"] != "quota_exhausted"
    if (claims_comment or record["status"] == "completed") and reference != match[1]:
        problems.append(f"check {int(run['id'])}: ambiguous submission route")
        return None
    return None if record["status"] == "completed" else match[1]


def check_history(github, pull, now, result, *, existing):
    """An artifact can outlast a check, and a check can outlast its artifact."""
    number = pull["number"]
    commits, replaced = reviewed_commits(github, number)
    if len(commits) != pull["commits"] or pull["head"]["sha"] not in commits:
        raise Gap("incomplete commit list", "missing evidence")
    checks = [run for sha in commits + replaced for run in checks_of(github, number, sha)]
    records = []
    hand_ins = {}
    for run in checks:
        record = record_of(run)
        if not record:
            continue
        records.append(record)
        reference = hand_in_reference(run, record, number, result["problems"])
        if reference:
            if reference in hand_ins:
                result["problems"].append(f"ambiguous submission route for {reference}")
            hand_ins[reference] = record["attempt_id"]
    # A released retry may already claim the comment in its execution record.
    for record in records:
        reference = record["execution_ref"]
        if reference in hand_ins and hand_ins[reference] != record["attempt_id"]:
            result["problems"].append(f"ambiguous submission route for {reference}")
    paths = changed_paths(github, number)
    if (
        not records
        and not docs_only(paths)
        and not any(run["name"].startswith("Review: ") for run in checks)
    ):
        raise Gap("no review checks for code PR", "missing evidence")
    starts = {attempt_name(r) for r in records}
    deadlines = []

    for index, item in enumerate(github.artifacts(), 1):
        if not re.match(rf"review-(?:attempt-)?{number}-[0-9a-f]{{40}}-", item["name"]):
            continue
        expired = item.get("expired")
        date = None
        if not expired:
            if item.get("expires_at"):
                date = instant(item["expires_at"])
            elif item.get("created_at"):
                date = instant(item["created_at"]) + timedelta(days=90)
        if expired or (date is not None and date <= now):
            artifact_id = item.get("id")
            if type(artifact_id) is int and 0 < artifact_id < 2**63:
                message = f"expired artifact {artifact_id}"
            else:
                position = item.get("_position", index)
                message = f"expired artifact at position {position} (invalid ID)"
            if not existing:
                raise Gap(message, "missing evidence")
            # Another copy may still verify. Audit the live attempt and seal below.
            result["warnings"].append(message)
        elif date is not None:
            deadlines.append(date)
        if item["name"].startswith("review-attempt-") and item["name"] not in starts:
            raise Gap("attempt artifact without matching check", "missing evidence")
    deadlines.extend(
        instant(r["started_at"] or r["captured_at"]) + timedelta(days=90) for r in records
    )
    if deadlines and min(deadlines) <= now + WEEK:
        result["warnings"].append(f"earliest artifact expires around {min(deadlines).isoformat()}")
    return hand_ins


def checked_comments(github, number):
    """Do not publish a batch from a partial comment history."""
    comments, problem = readable_comments(github, number)
    if problem:
        raise Gap(problem)
    return comments


def check_submissions(comments, attempts, result, hand_ins=(), *, clean_sources=()):
    events = read_jsonl(attempts) if attempts else []
    # An interrupted hand-in's execution reference can be the quota stop.
    # Only the submitted route can account for its initiating comment.
    refs = {
        event["execution_ref"] for event in events
        if event["reviewer"] != "antigravity" or event["started_at"] or event["status"] == "completed"
    }
    # The comment opened the attempt. A later post cannot be its source.
    starts = {e["attempt_id"]: instant(e["captured_at"]) for e in events if e["status"] == "pending"}
    remaining = set(hand_ins)
    markers = {f"<!-- {MARK}{e['attempt_id']} -->" for e in events if e["status"] == "completed"}
    for c in comments:
        marker = c["body"].partition("\n")[0].strip()
        if (
            c["user"]["login"] == "github-actions[bot]"
            and c["body"].startswith(f"<!-- {MARK}")
            and marker not in markers
            and marker not in clean_sources
        ):
            raise Gap(
                f"missing attempt for release comment {int(c['id'])}",
                "missing evidence",
            )
        reference = f"issue_comment/{c['id']}"
        match = SUBMISSION.fullmatch(c["body"].strip())
        if not match and reference not in remaining:
            continue
        if unrelated(c, result.setdefault("warnings", [])):
            continue
        if (
            reference in remaining
            and COMMANDS["submitted"].match(c["body"])
            and FIELDS["captured_at"](c.get("created_at"))
            and hand_ins[reference] in starts
            and instant(c["created_at"]) <= starts[hand_ins[reference]]
            and c["created_at"] == c.get("updated_at")
            and direct_owner(c)
        ):
            remaining.remove(reference)
            continue
        if not match:
            continue
        created = c.get("created_at")
        if (
            reference in clean_sources
            and FIELDS["captured_at"](created)
            and len(created) == 20  # GitHub issue comments use whole UTC seconds.
            and created == c.get("updated_at")
        ):
            continue
        if reference not in refs:
            result["problems"].append(
                f"unmatched submission in comment {int(c['id'])}, reconcile by hand"
            )
    for reference in sorted(remaining):
        result["problems"].append(f"unverified submission at {reference}, reconcile by hand")


def audit_sources(number, comments, published, saved):
    """Check #373's manual supplement too, without clearing the unmatched receipt gap."""
    if number == 370:
        for c in comments:
            if c["id"] != 8125105757 or not unedited_from_owner(c):
                continue
            match = SUBMISSION.fullmatch(c["body"].strip())
            if match and match[1] == "antigravity":
                result = json.loads(match[2], object_pairs_hook=unique_keys)
                # The manual submission has no base. Its historical value still needs
                # human verification. Use the submission's ordering for duplicate links.
                bases = {r["base_sha"] for r in saved if r["link"] == c["html_url"]}
                if len(bases) != 1:
                    raise Gap("ambiguous base in #373 supplement", "audit failure")
                submission = {
                    "reviewer": match[1],
                    "head_sha": result["head_sha"],
                    "base_sha": bases.pop(),
                    "result": result,
                }
                supplement = _rows(number, submission, c["html_url"], 1)
                for i, row in enumerate(supplement, 1):
                    row["id"] = f"pr370-{i}"
                return supplement + published
    return published


def process(github, folder, paths, pull, result, *, write, auditing, now):
    n = pull["number"]
    existing = any(os.path.lexists(p) for p in paths)
    if existing:
        attempts, findings = read_pair(n, paths)
        measure(github, n, attempts, findings, result)
        if not auditing:
            return "pending reconciliation" if result["problems"] else "existing"
    comments = checked_comments(github, n)
    hand_ins = check_history(github, pull, now, result, existing=existing)
    if auditing:
        _, problems = audit(github, folder, n)
        result["problems"].extend(problems)
        if not existing:
            raise Gap("not archived", "missing evidence")
    live = archive(github, n)
    if live.problems:
        raise Gap("; ".join(live.problems), "missing evidence")
    check_submissions(comments, live.attempts, result, hand_ins, clean_sources=live.clean_sources)
    if existing:
        if attempts != live.attempts:
            raise Gap("attempt history differs", "audit failure")
        # Source positions must come from released submissions, never the saved rows.
        published = audit_sources(n, comments, rows(live.findings), findings)
        reconcile(pull, comments, published, findings, warnings=result["warnings"])
        return "audit failure" if result["problems"] else "existing"
    if result["problems"]:
        raise Gap("check additional submissions before writing")
    findings = reconcile(pull, comments, rows(live.findings), warnings=result["warnings"])
    measure(github, n, live.attempts, findings, result)
    if result["problems"]:
        return "pending reconciliation"
    if not write:
        return "ready"
    text = "".join(json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in findings)
    publish(folder, paths, [live.attempts, text])
    return "archived"


def collect(github, folder, *, milestone=6, write=False, auditing=False, prs=None, trigger=None):
    report = {
        "milestone": milestone,
        "results": [],
        "excluded": {},
        "errors": [],
        "triggers": [],
        "owner_majors_label": (
            "Observed Major findings with owner verdicts (historical direct or agent-attested)"
        ),
    }
    now = github.now()
    candidates, opened, last, closed = discover(github, report, now)
    pending = {}
    for n, pull in sorted(candidates.items(), key=lambda p: (p[1]["merged_at"], p[0])):
        paths = [folder / f"pr-{n}.{s}" for s in ("attempts.jsonl", "jsonl")]
        safe = folder.resolve() == folder.absolute()
        if not safe or not complete_pair(paths):
            pending[n] = instant(pull["merged_at"])
        if prs and n not in prs:
            continue
        result = {"pr": n, "warnings": [], "problems": []}
        report["results"].append(result)
        try:
            if not safe:
                raise Gap("unsafe archive directory", "missing evidence")
            tag = pull["milestone"]
            if tag is None:
                result["warnings"].append("no milestone, included by merge window")
            elif tag["number"] != milestone:
                raise Gap(f"milestone conflicts with M{milestone} merge window")
            if n in opened:
                raise Gap(f"open archive PR #{opened[n]}", "in progress")
            if report.get("unknown_open") and write:
                raise Gap("incomplete discovery, check for open archives")
            result["state"] = process(
                github, folder, paths, pull, result, write=write, auditing=auditing, now=now
            )
        except Gap as error:
            result["state"] = error.state
            if "duplicate" in str(error) or "repeated event_id" in str(error):
                result["duplicates"] = 1
            result["problems"].append(str(error))
        except BAD as error:
            result["state"] = "failed collection"
            result["problems"].append(
                f"check GitHub evidence and local files ({type(error).__name__})"
            )
    report["errors"].extend(getattr(github, "gaps", []))
    for n in sorted(set(prs or []) - candidates.keys() - report["excluded"].keys()):
        report["errors"].append(f"PR #{n} outside the merged M{milestone} window")
    report["earliest_trigger"] = None
    if pending:
        times = sorted(pending.values())
        deadlines = {"7 days": max(times[0], (last or times[0]) + WEEK)}
        if len(times) >= 10:
            deadlines["10 pending"] = times[9]
        if trigger:
            deadlines[trigger] = now
        if closed:
            deadlines["close"] = closed
        for reason in sorted(deadlines, key=deadlines.get):
            at = deadlines[reason]
            if report["earliest_trigger"] is None:
                report["earliest_trigger"] = {"reason": reason, "at": at.isoformat()}
            if at <= now:
                report["triggers"].append(reason)
    report["pending_before"] = len(pending)
    incomplete = report["errors"] or any(
        r["state"] not in ("archived", "existing") for r in report["results"]
    )
    report["audit"] = "INCOMPLETE" if incomplete else ("PASS" if auditing else "NOT RUN")
    return report


def markdown(report):
    results = report["results"]
    states = Counter(r["state"] for r in results)
    earliest = report["earliest_trigger"]
    due = f"{earliest['reason']} at {earliest['at']}" if earliest else "none"
    lines = [
        f"## Review Archive — M{report['milestone']}",
        "",
        f"Merge cutoff (inclusive) — {report['cutoff']}",
        "",
        "| Metric | Result |",
        "| --- | ---: |",
        f"| Eligible in selection | {len(results)} |",
        f"| Pending before run (whole window) | {report['pending_before']} |",
        f"| Excluded | {len(report['excluded'])} |",
    ]
    for state in (
        "archived",
        "existing",
        "ready",
        "in progress",
        "pending reconciliation",
        "missing evidence",
        "failed collection",
        "audit failure",
    ):
        lines.append(f"| {state.capitalize()} | {states[state]} |")
    for field in ("attempts", "findings", "majors", "owner_majors"):
        total = sum(r.get(field, 0) for r in results)
        label = report["owner_majors_label"] if field == "owner_majors" else f"Observed {field}"
        lines.append(f"| {label} | {total} |")
    lines.append(f"| PRs with duplicate records | {sum(r.get('duplicates', 0) for r in results)} |")
    lines += [
        f"| Audit | {report['audit']} |",
        "",
        f"Earliest trigger — {due}",
        "",
        "Triggers — " + (", ".join(report["triggers"]) or "none"),
        "",
        "### Owner Attention Required",
        "",
    ]
    attention = [f"- {error}" for error in report["errors"]]
    for r in results:
        for problem in r["warnings"] + r["problems"]:
            attention.append(f"- #{r['pr']} ({r['state']}) — {problem}")
    lines += attention or ["None."]
    for state in ("archived", "ready", "existing"):
        ids = [f"#{r['pr']}" for r in results if r["state"] == state]
        if ids:
            lines += ["", f"### {state.capitalize()} PRs", "", ", ".join(ids)]
    if report["excluded"]:
        lines += ["", "### Excluded", ""]
        lines += [f"- #{n} — {why}" for n, why in sorted(report["excluded"].items())]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--milestone", type=int, choices=BOUNDARIES, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    mode.add_argument("--missing-only", action="store_true", help="write new local pairs")
    mode.add_argument("--audit", action="store_true", help="read the entire merge window")
    parser.add_argument("--prs", nargs="+", type=int)
    parser.add_argument("--trigger", choices=["halfway", "close", "owner"])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.audit and args.prs:
        parser.error("--audit needs the full merge window")
    try:
        if os.environ.get("GITHUB_REPOSITORY", REPOSITORY) != REPOSITORY:
            parser.error(f"expected {REPOSITORY}")
        folder = REVIEWS / f"m{args.milestone}"
        if folder.resolve() != folder or (folder.exists() and not folder.is_dir()):
            parser.error("expected a review folder without symbolic links")
        if args.milestone == 6 and not folder.is_dir():
            parser.error("expected the existing M6 folder")
        report = collect(
            BatchGitHub.from_env(),
            folder,
            milestone=args.milestone,
            write=args.missing_only,
            auditing=args.audit,
            prs=args.prs,
            trigger=args.trigger,
        )
    except BAD as error:
        sys.exit(f"Discovery failed ({type(error).__name__}). Check GitHub access and credentials.")
    print(json.dumps(report, sort_keys=True) if args.json else markdown(report))
    return int(bool(report["errors"] or any(r["problems"] for r in report["results"])))


if __name__ == "__main__":
    sys.exit(main())
