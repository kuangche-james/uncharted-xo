"""Independent checks of selected saved #258 outputs, never a new production sample."""

import gzip
import json
import re
import zlib
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations, permutations

from diff_cover_trial import Unusable, read_hits
from review_attempts import event_order, read_jsonl

SAMPLE = [307, 308, 313, 310, 314]  # #241 register, in merge order
FIRST = {"claude": "antigravity", "codex": "claude"}  # retrospective ADR-0007
AGENTS = ("antigravity", "claude", "codex")
REPORT = "docs/evidence/m6/report.json"


def rate(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d else None}


def case(name, surface, actual, expected, **fields):
    return {
        "case": name, "surface": surface, "pr": None, "revision": None,
        "stage": "post-pr", "reviewer": None, "attempt": None, "policy": "m5_two_reviewers",
        "evidence": REPORT, "disposition": "compare", "exclusions": [],
        "actual": actual, "expected": expected, **fields,
    }


def compare_head(findings, head, done, first):
    """Only two completed reviews on the same head give comparable exposure."""
    common = len(done) == 2
    if not common:
        return {"common": False, "overlap": None, "union": None, "first_count": None, "additional": None}
    fixed = {f["same_as"] or f["id"] for f in findings
             if f["stage"] == "self-review" and f["resolution"] == "fixed"}
    credit = defaultdict(set)
    for f in findings:
        group = f["same_as"] or f["id"]
        if (f["stage"] == "post-pr" and f["reviewed_sha"] and head.startswith(f["reviewed_sha"])
                and f["verdict_by"] == "owner" and f["verdict"] == "real code bug"
                and group not in fixed):
            credit[f["reviewer"]].add(group)
    left, right = (credit[r] for r in done)
    return {
        "common": True,
        "union": len(left | right),
        "overlap": len(left & right),
        "first_count": len(credit[first]) if first in done else None,
        "additional": len((left | right) - credit[first]) if first in done else None,
    }


def historical(root):
    native = json.loads((root / REPORT).read_text())
    sample = next(c for c in native["cohorts"] if c["cohort_id"] == "m5_production_sample")
    cases = [case("merge-order", "selection", sample["pull_requests"], SAMPLE)]
    directions = {f"{a}->{b}": Counter(assigned=0, completed=0) for a, b in permutations(AGENTS, 2)}
    statuses = Counter()
    code = set()
    comparisons = []
    missing = []
    for pr in SAMPLE:
        path = f"docs/reviews/m5/pr-{pr}"
        findings = [json.loads(line) for line in (root / (path + ".jsonl")).read_text().splitlines()]
        if not any(f["stage"] == "self-review" for f in findings):
            missing.append(pr)
        # Pending and terminal are one attempt, even if the rows arrived out of order.
        events = read_jsonl((root / (path + ".attempts.jsonl")).read_text())
        attempts = {e["attempt_id"]: e for e in sorted(events, key=event_order)}
        by_head = defaultdict(list)
        for event in attempts.values():
            statuses[event["status"]] += 1
            by_head[event["head_sha"]].append(event)
        for head, rows in by_head.items():
            author = rows[0]["primary_author"]
            done = {e["reviewer"] for e in rows if e["status"] == "completed"}
            for reviewer in set(AGENTS) - {author}:
                directions[f"{author}->{reviewer}"].update(assigned=1, completed=int(reviewer in done))
            first = FIRST.get(author)
            comparisons.append({
                "pr": pr, "head": head, "author": author, "first": first,
                "completed": sorted(done), "attempts": [
                    [r["reviewer"], r["attempt_number"], r["status"], r["attempt_id"]] for r in rows
                ],
                **compare_head(findings, head, done, first),
                "automation_readiness_seconds": None,
            })
        for f in findings:
            if f["stage"] != "self-review" or f["verdict"] != "real code bug":
                continue
            group = f["same_as"] or f["id"]
            code.add(group)
            cases.append(case(
                f["id"], "self-review", f["reviewer"], {
                    "pr313-13": "ponytail-review", "pr313-12": "ponytail-review",
                    "pr313-1": "mattpocock-skills:code-review",
                    "pr313-2": "mattpocock-skills:code-review",
                    "pr310-17": "ponytail-review",
                }.get(f["id"], "failure-path-check"),
                pr=pr, stage="self-review", reviewer=f["reviewer"], revision=f["reviewed_sha"],
                evidence=path + ".jsonl", attempt=f["round"], disposition=f["resolution"],
                group=group, exclusions=["agent verdict", "no independent miss inferred"],
            ))
    confirmed = sum(row["union"] or 0 for row in comparisons)
    cases.extend([
        case("step4-groups", "self-review", sample["findings"]["historical_buckets"]["real_code_bug"],
             len(code), stage="self-review"),
        case("step6-union", "independent", sample["distinct_confirmed_defects"]["post_pr_only"],
             confirmed),
        case("attempts", "independent",
             [sample["attempts"][k] for k in ("started", "completed", "timed_out")],
             [statuses.total(), statuses["completed"], statuses["timed_out"]]),
    ])
    summary = {
        "sample": SAMPLE, "attempts": statuses.total(), "timed_out": statuses["timed_out"],
        "step4_code_groups": len(code), "common_heads": sum(r["common"] for r in comparisons),
        "heads": comparisons, "directions": directions,
        "blinded_pairs": {f"{a}+{b}": "deferred" for a, b in combinations(AGENTS, 2)},
        "precision": rate(0, 0), "recall": rate(0, 0), "false_positive_rate": rate(0, 0),
        "cost_per_confirmed_defect": None, "missing_self_review_prs": missing,
        "self_review_completeness": rate(len(SAMPLE) - len(missing), len(SAMPLE)),
    }
    tools = advisory(root)
    cases.extend(tools)
    negatives = [c for c in tools if c["surface"] == "groma"
                 and not c["expected"]["missing_test_warning"]]
    summary["groma"] = {"false_positive_rate": rate(
        sum(c["actual"]["missing_test_warning"] for c in negatives), len(negatives)
    )}
    checks = defect_replay(root)
    cases.extend(checks)
    positive = [r for r in checks if r["expected"] == "defective"]
    negative = [r for r in checks if r["expected"] == "fixed"]
    summary["checks"] = {
        "recall": rate(sum(r["actual"] == "defective" for r in positive), len(positive)),
        "false_positive_rate": rate(sum(r["actual"] == "defective" for r in negative), len(negative)),
    }
    return cases, controls(cases), summary


def recount(diff, xml):
    """The demonstration saved full-context diffs. Count additions, skipping context."""
    hits = read_hits(xml)
    measured = []
    number = None
    for line in diff.decode().split("\n"):
        if line.startswith("diff --git "):
            number = None
        elif line.startswith("+++ b/") and number is None:
            path = line[6:]
        elif line.startswith("@@ "):
            number = int(line.split()[2].split(",")[0])
        elif number is not None and line.startswith(("+", " ")):
            if line.startswith("+"):
                if path not in hits:
                    raise Unusable("unavailable", f"the report has no data for {path}")
                if number in hits[path]:
                    measured.append(hits[path][number])
            number += 1
    return [sum(n > 0 for n in measured), len(measured)]


def missing_test(paths):
    return "exact-app/app.contract" in paths and "exact-app/app.test.contract" not in paths


def advisory(root):
    source = "docs/evidence/m5/pr-analysis.md"
    text = (root / source).read_text()
    example = root / "tools/evidence/examples/diff-cover"
    # Only the published historical XML and diff are real. Ignore simulated reviews.
    records = json.loads((example / "cohort.json").read_text())["pull_requests"]
    results = []
    for pr, digest in (
        (156, "41b33649fd1eb24352ac2917f790650c12626eb8a026fc427e0c0ff67ae47b4b"),
        (307, "49b63c170fff3d35c8b127f27ac3bad792ac1e0fa61358d4d271de7dd8521e4a"),
    ):
        cov = next(r["coverage"] for r in records if r["pull_request"] == pr)
        base, tested = re.search(rf"PR {pr}(?:, live)? \| `(\w+)` \| `(\w+)`", text).groups()
        covered, total = re.search(rf"PR {pr}(?:, live)? \| (\d+) of (\d+)", text).groups()
        diff, packed = ((example / f"pr-{pr}.{kind}.gz").read_bytes() for kind in ("diff", "xml"))
        diff_sha = sha256(diff).hexdigest()
        disposition, exclusions = "compare", []
        report_sha, counts = None, [None, None]
        try:
            xml = gzip.decompress(packed)
            if not xml:  # gzip reads an empty file as empty content
                raise EOFError
            report_sha = sha256(xml).hexdigest()
            # A damaged diff can still parse and give a wrong count, so trust only the pinned one.
            if diff_sha != digest:
                raise Unusable("unavailable", f"pr-{pr}.diff.gz doesn't match its pinned digest")
            counts = recount(gzip.decompress(diff), xml)
        except Unusable as error:
            disposition, reason = error.args
            exclusions.append(reason)
        except (EOFError, gzip.BadGzipFile, zlib.error) as error:
            disposition = "unavailable"
            exclusions.append(f"unreadable pr-{pr}.xml.gz: {type(error).__name__}")
        results.append(case(
            f"coverage-{pr}", "diff-cover",
            [base, tested, diff_sha, cov["coverage_sha256"], int(covered), int(total)],
            [cov["base"], cov["tested"], digest, report_sha, *counts],
            pr=pr, revision=tested, policy="advisory", evidence=source, stage="ci",
            disposition=disposition, exclusions=exclusions,
        ))
    # The warning is an output. The path labels are independent of Groma.
    pull = next(p for p in map(json.loads, (root / "docs/evidence/m6/pulls.jsonl").read_text().splitlines())
                if p["pull_request"] == 103)
    warnings = [line for line in text.splitlines() if line.startswith("| `7095dd7` |")]
    if len(warnings) != 1:
        raise ValueError("missing or ambiguous #305 warning for 7095dd7")
    results.append(case("groma-103", "groma", {"missing_test_warning": True},
                        {"missing_test_warning": missing_test(pull["files"])},
                        pr=103, revision=pull["merge_commit"], evidence=source,
                        disposition="false alarm, advisory", stage="ci", policy="advisory"))
    return results


def check_result(status, defective, required=False):
    if status in ("execution error", "skip", "missing"):
        return status
    if status == "pass":
        return "missed failure" if defective else "true negative"
    if status != "fail":
        raise ValueError(f"unknown check result: {status}")
    if defective:
        return "caught"
    return "unnecessary block" if required else "false alarm"


def defect_replay(root):
    source = "docs/evidence/m5/defect-replay.md"
    text = (root / source).read_text()
    results = []
    # Regression-test labels from #290, revealed only to this offline comparison.
    for pr, revision, label in (
        (147, "496d71a", "defective"), (147, "ae2e46a", "defective"), (147, "d31df04", "fixed"),
        (166, "87b21ae", "defective"), (166, "cb93be1", "fixed"),
    ):
        row = next(line for line in text.splitlines() if line.startswith(f"| `{revision}` |"))
        old, new = row.split("|")[3:5]
        if not all(re.fullmatch(r"\d+ passed", result.strip()) for result in (old, new)):
            raise ValueError(f"#290 {revision}: unknown outcome, recheck both suites")
        results.append(case(f"checks-{revision}", "checks", "fixed", label, pr=pr,
                            revision=revision, evidence=source, stage="ci", policy="defect replay",
                            disposition=check_result("pass", label == "defective"),
                            exclusions=["unrelated Omarchy execution error"]))
    return results


def controls(cases):
    """Deliberately corrupt one field of each known answer. Never enter observed totals."""
    fixtures = []
    def pair(surface, name, correct, wrong, *, key=None):
        for passed, value in ((True, correct), (False, wrong)):
            fixtures.append(case(f"{name}-{'valid' if passed else 'invalid'}", surface,
                                 value, correct if key is None else key, policy="control", should_pass=passed,
                                 exclusions=["control"], evidence="tools/evidence/pilot_history.py"))

    # Take the published side. The recount has gaps when an input is damaged.
    coverage = next(c["actual"] for c in cases if c["case"] == "coverage-307")
    for i, field in enumerate(("base", "tested", "diff", "xml", "covered", "measurable")):
        changed = coverage.copy()
        changed[i] = 0 if i >= 4 else "0" * len(changed[i])
        pair("diff-cover", field, coverage, changed)
    pair("diff-cover", "skipped", None, 100)
    pair("groma", "mixed", missing_test(["exact-app/app.contract", "exact-app/app.test.contract"]),
         missing_test(["exact-app/app.contract"]), key=False)
    skill = next(r for r in cases if r["case"] == "pr313-1")
    for name, reviewer in (("skipped-skill", "skipped"), ("unknown-skill", None)):
        pair("self-review", name, skill["actual"], reviewer, key=skill["expected"])

    # Same behavior on one head. Change one fact at a time in the saved submission.
    head = skill["revision"]
    finding = {"stage": "post-pr", "id": "agent-1", "reviewer": "codex", "same_as": None,
               "reviewed_sha": head, "verdict_by": "owner", "verdict": "real code bug"}
    shared = finding | {"reviewer": "claude", "id": "agent-2", "same_as": "agent-1"}
    fixed = finding | {"stage": "self-review", "resolution": "fixed"}
    done = {"codex", "claude"}
    def union(rows, completed=done):
        return compare_head(rows, head, completed, "codex")["union"]
    pair("self-review", "fixed-before-pr", union([fixed, shared]), union([shared]), key=0)
    pair("independent", "same-head-union", union([finding, shared]),
         union([finding, shared | {"same_as": None}]), key=1)
    pair("independent", "unequal-heads", union([finding], {"codex"}), union([finding]))
    attempts = next(c for c in cases if c["case"] == "attempts")
    pair("independent", "failed-assignment", attempts["actual"], [12, 12, 0], key=attempts["expected"])
    pair("checks", "known-bug", check_result("pass", True), check_result("pass", False),
         key="missed failure")
    pair("checks", "unnecessary block", check_result("fail", False, required=True),
         check_result("fail", False), key="unnecessary block")
    for status in ("execution error", "skip", "missing"):
        pair("checks", status, check_result(status, False), check_result("fail", False), key=status)
    pair("checks", "advisory-block", check_result("fail", False),
         check_result("fail", False, required=True), key="false alarm")
    return fixtures
