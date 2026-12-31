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

from archive import _rows, archive, reviewed_commits, save
from assign import MARK, Unassigned, checks_of
from attempts import REPOSITORY, ROUTE, attempt_name, record_of
from audit import audit
from batch_findings import Gap, direct_owner, reconcile, rows, unrelated, validate
from client import GitHub
from docs_only import docs_only
from publisher import COMMANDS, STOP, STOPS, Refused
from receipts import SUBMISSION, unedited_from_owner, unique_keys
from review_attempts import InvalidRecord, read_jsonl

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
    if (
        not files
        or len(files) != github.pull_request(n)["changed_files"]
        or any(not f["filename"] for f in files)
    ):
        raise ValueError()
    return file_paths(files)


def file_paths(files):
    return [f[k] for f in files for k in ("filename", "previous_filename") if k in f]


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
            report["errors"].append(f"{label}: discovery failed ({type(error).__name__})")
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


def stopped_waiting(github, event):
    """publisher._stop can end a waiting assignment before a start event exists."""
    proof = event["provenance"]["status"]
    if proof["method"] != "owner_attestation" or event["subscription_basis"] is not None:
        return False
    # Waiting stops have a synthetic session route. A running review can
    # start in the same second, and "unclear" clears its subscription too.
    runs = checks_of(github, event["pull_request"], event["head_sha"])
    if not any(
        record_of(run) == event
        and isinstance(run["output"].get("summary"), str)
        and ROUTE.findall(run["output"]["summary"]) == ["session"]
        for run in runs
    ):
        return False
    comments = checked_comments(github, event["pull_request"])
    if any(
        (start := COMMANDS["session"].match(c["body"]))
        and c["created_at"] == event["started_at"]
        and start[1] == event["reviewer"]
        and unedited_from_owner(c)
        for c in comments
    ):
        return False
    return any(
        # Only quota also changes execution_ref from the workflow to the comment.
        proof["reference"] == f"issue_comment/{c['id']}"
        and event["started_at"] == c["created_at"]
        and direct_owner(c)
        and (stop := STOP.match(c["body"]))
        and stop[1] == event["reviewer"]
        and STOPS.get(stop[2], "failed") == event["status"]
        and (stop[2] != "quota" or event["execution_ref"] == proof["reference"])
        for c in comments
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
    for attempt, pending in sorted(ids):
        if pending and (attempt, False) not in ids:
            result["problems"].append(f"no outcome for attempt {attempt}")
        if (
            not pending
            and (attempt, True) not in ids
            and not stopped_waiting(github, ids[attempt, False])
        ):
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


def check_history(github, pull, now, result, *, existing):
    """An artifact can outlast a check, and a check can outlast its artifact."""
    number = pull["number"]
    commits, replaced = reviewed_commits(github, number)
    if len(commits) != pull["commits"] or pull["head"]["sha"] not in commits:
        raise Gap("incomplete commit list", "missing evidence")
    checks = [run for sha in commits + replaced for run in checks_of(github, number, sha)]
    records = []
    refused = set()
    for run in checks:
        record = record_of(run)
        if not record:
            continue
        records.append(record)
        # A refused one-comment hand-in keeps the workflow as its execution
        # reference. Only its check route identifies the initiating comment.
        if (
            record["reviewer"] == "antigravity"
            and record["status"] == "failed"
            and record["started_at"] is None
            and run["status"] == "completed"
            and run["name"] == "Review: Antigravity"
        ):
            summary = run["output"].get("summary")
            if "summary" not in run["output"] or (summary is not None and not isinstance(summary, str)):
                raise Gap(f"check {int(run['id'])}: unreadable submission route")
            routes = ROUTE.findall(summary or "")
            if len(routes) == 1 and routes[0].startswith("submitted issue_comment/"):
                refused.add(routes[0].split()[1])
            else:
                result["problems"].append(f"check {int(run['id'])}: ambiguous submission route")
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
    return refused


def checked_comments(github, number):
    """Preserve the original positions before archive and audit scan comment bodies."""
    comments = github.issue_comments(number)
    bad = [
        str(i)
        for i, c in enumerate(comments, 1)
        if not isinstance(c, dict)
        or not isinstance(c.get("body"), str)
        or not isinstance(c.get("user"), dict)
        or not isinstance(c["user"].get("login"), str)
        or not c["user"]["login"].strip()
    ]
    if bad:
        raise Gap("unreadable comments at positions " + ", ".join(bad))
    return comments


def check_submissions(comments, attempts, result, refused=(), *, clean_sources=()):
    events = read_jsonl(attempts) if attempts else []
    refs = {event["execution_ref"] for event in events}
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
        match = SUBMISSION.fullmatch(c["body"].strip())
        if not match or unrelated(c, result.setdefault("warnings", [])):
            continue
        reference = f"issue_comment/{c['id']}"
        if reference in clean_sources and c["created_at"] == c["updated_at"]:
            continue
        if match[1] == "antigravity" and reference in refused and direct_owner(c):
            continue
        if reference not in refs:
            result["problems"].append(
                f"unmatched submission in comment {int(c['id'])}, reconcile by hand"
            )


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
    refused = check_history(github, pull, now, result, existing=existing)
    if auditing:
        _, problems = audit(github, folder, n)
        result["problems"].extend(problems)
        if not existing:
            raise Gap("not archived", "missing evidence")
    live = archive(github, n)
    if live.problems:
        raise Gap("; ".join(live.problems), "missing evidence")
    check_submissions(comments, live.attempts, result, refused, clean_sources=live.clean_sources)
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
