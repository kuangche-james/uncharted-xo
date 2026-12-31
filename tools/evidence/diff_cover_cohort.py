"""The saved cohort of the diff-cover follow-up trial (#341): its fields, rules and counts.

One bad entry refuses the whole cohort, because a dropped pull request would change every rate.
"""

import hashlib
import json
import re

from production_sample import _is_time
from review_attempts import AGENTS, _unique_keys
from review_attempts import _count as is_count
from review_attempts import _nullable as maybe
from review_attempts import _one_of as one_of
from review_attempts import _positive as is_number

LIMIT = 20
RUNS = ("pass", "fail", "flaky", "blocked", "not_run")
REAL = ("confirmed defect", "real test gap")
DECIDED = ("new protection", "existing protection", "survived", "unrelated failure")
MUTATIONS = (*DECIDED, "reason unknown", "equivalent", "invalid", "flaky", "blocked", "not run")


def group_of(pull_request: int, comment_id: int) -> str:
    """The owner's comment gets its ID from GitHub, so nobody can pick the group."""
    key = f"diff-cover-trial-1:{pull_request}:{comment_id}"
    return "AB"[hashlib.sha256(key.encode()).digest()[0] % 2]


# What a field may hold. A cohort is public, so free text is one short line.


def record(shape):
    """Like any check, but it gives the problems inside the record, so that each has a name."""
    return lambda value: problems(value, shape)


def list_of(shape):
    def check(value):
        if type(value) is not list:
            return False
        return [f"{i}: {what}" for i, item in enumerate(value, 1) for what in problems(item, shape)]

    return check


def plain_list(value) -> bool:
    """Its items are checked one by one later, so that each problem has a name."""
    return type(value) is list


def boolean(value) -> bool:
    return type(value) is bool


def text(value) -> bool:
    return type(value) is str and 0 < len(value) <= 300 and value.isprintable()


def hexadecimal(length):
    return lambda value: type(value) is str and bool(re.fullmatch(f"[0-9a-f]{{{length}}}", value))


def lines(value) -> bool:
    return type(value) is dict and all(
        text(name) and type(missed) is list and missed and all(map(is_number, missed))
        for name, missed in value.items()
    )


sha = hexadecimal(40)
STATUSES = ("completed", "failed", "timed_out", "quota_exhausted", "unavailable", "not_started")
COVERAGE = {
    "status": one_of("misses", "no_misses", "not_measurable", "stale", "unavailable"),
    "reason": maybe(text), "base": maybe(sha), "head": sha, "tested": maybe(sha),
    "coverage_sha256": maybe(hexadecimal(64)),
    "covered": maybe(is_count), "measurable": maybe(is_count), "missed": maybe(lines),
}  # fmt: skip
REVIEW = {"reviewer": one_of(*AGENTS), "status": one_of(*STATUSES), "reference": maybe(text)}
FOLLOW_UP = {
    "decision": one_of("accepted", "declined"), "comment_id": is_number,
    "reviewer": maybe(one_of(*AGENTS)), "group": maybe(one_of("A", "B")),
    "model": maybe(text), "prompt_version": maybe(is_number), "hints_shown": maybe(boolean),
    "status": maybe(one_of(*STATUSES)), "invocations": maybe(is_count), "reference": maybe(text),
}  # fmt: skip
REPRODUCER = {
    "command": text, "before_sha": sha, "before": one_of(*RUNS), "after_sha": sha,
    "after": one_of(*RUNS),
}  # fmt: skip
TEST = {"name": text, "command": text, "revision": maybe(sha), "merged_in": maybe(is_number)}
MUTATION = {
    "id": text, "description": text, "expected_failure": text, "revision": sha,
    "correct": one_of(*RUNS), "existing": one_of(*RUNS), "with_new": one_of(*RUNS),
    "intended_reason": maybe(boolean), "restored": one_of(*RUNS), "equivalent": boolean,
}  # fmt: skip
FINDING = {
    "id": text, "behavior": text, "summary": text, "same_as": maybe(text),
    "verdict": one_of(*REAL, "no test warranted", "hallucinated", "unknown"),
    "verdict_by": one_of("agent", "owner"),
    "resolution": one_of("fixed", "answered", "filed", "accepted-risk", "open"),
    "reproducer": maybe(record(REPRODUCER)), "test": maybe(record(TEST)),
    "mutations": list_of(MUTATION),
}  # fmt: skip
PULL_REQUEST = {
    "pull_request": is_number, "enrolled_at": _is_time, "state": one_of("open", "merged", "closed"),
    "author": one_of(*AGENTS, "human"), "policy": text, "run_id": maybe(is_number),
    "reviews": list_of(REVIEW), "hints_seen_early": maybe(boolean), "coverage": lambda value: check_problems(value),
    "follow_up": maybe(record(FOLLOW_UP)), "findings": list_of(FINDING), "extra_pushes": maybe(is_count),
    "note": maybe(text),
}  # fmt: skip
COHORT = {
    "schema_version": lambda value: type(value) is int and value == 1, "cohort": text,
    "version": is_number, "activated_at": maybe(_is_time), "pull_requests": plain_list,
}  # fmt: skip


def problems(value, shape) -> list[str]:
    if type(value) is not dict:
        return ["not an object"]
    if value.keys() != shape.keys():
        return [f"its fields must be {', '.join(shape)}"]
    found = []
    for field, valid in shape.items():
        result = valid(value[field])
        if type(result) is list:
            found += (f"{field}: {what}" for what in result)
        elif not result:
            found.append(f"invalid {field}")
    return found


# Rules between fields.


def measured_status(measurable: int, missed: dict) -> str:
    return "misses" if missed else "no_misses" if measurable else "not_measurable"


def check_problems(coverage) -> list[str]:
    """What is wrong with a saved answer of `check`."""
    return problems(coverage, COVERAGE) or list(filter(None, [coverage_problem(coverage)]))


def coverage_problem(coverage: dict) -> str | None:
    counted = [coverage[name] for name in ("covered", "measurable", "missed")]
    if coverage["status"] in ("stale", "unavailable"):
        return None if counted == [None] * 3 else "coverage has counts for an unusable report"
    if None in (*counted, coverage["base"], coverage["tested"], coverage["coverage_sha256"]):
        return "coverage lacks a count or its evidence"
    covered, measurable, missed = counted
    if (
        measurable != covered + sum(map(len, missed.values()))
        or measured_status(measurable, missed) != coverage["status"]
    ):
        return "coverage counts and status don't agree"
    return None


def follow_up_problems(entry: dict) -> list[str]:
    follow_up, found = entry["follow_up"], []
    if follow_up is None:
        return ["a finding without a follow-up"] if entry["findings"] else []
    if entry["coverage"]["status"] != "misses":
        found.append("a follow-up without verified misses in its coverage")
    if entry["findings"] and follow_up["status"] != "completed":
        found.append("a finding of a follow-up that did not complete")
    if follow_up["decision"] == "declined":
        rest = follow_up.keys() - {"decision", "comment_id", "reference"}
        if any(follow_up[field] is not None for field in rest):
            found.append("a declined follow-up was assigned or run")
        return found
    if None in (follow_up["group"], follow_up["reviewer"], follow_up["prompt_version"]):
        found.append("an accepted follow-up lacks its group, reviewer or prompt_version")
    if follow_up["group"] != group_of(entry["pull_request"], follow_up["comment_id"]):
        found.append("its group is not the one that draw gives")
    if follow_up["reviewer"] == entry["author"]:
        found.append("the author can't be the follow-up reviewer")
    elif follow_up["reviewer"] not in {review["reviewer"] for review in entry["reviews"]}:
        found.append("the follow-up reviewer is not one of the assigned reviewers")
    return found


def finding_problems(finding, coverage: dict) -> list[str]:
    found, proof = [], finding["reproducer"]
    if finding["verdict"] == "confirmed defect" and (
        proof is None or (proof["before"], proof["after"]) != ("fail", "pass")
    ):
        found.append("a confirmed defect needs a reproducer that fails before and passes after")
    if proof and (
        proof["before_sha"] not in (coverage["head"], coverage["tested"])
        or proof["after_sha"] == proof["before_sha"]
    ):
        found.append("a reproducer runs on the enrolled revision, then on another one with the fix")
    if finding["mutations"] and finding["test"] is None:
        found.append("a mutation run without its new test")
    return found


def cohort_problems(cohort) -> list[str]:
    if found := problems(cohort, COHORT):
        return found
    entries, activated = cohort["pull_requests"], cohort["activated_at"]
    if entries and activated is None:
        found.append("pull requests were enrolled, but activated_at is null")
    if len(entries) > LIMIT:
        found.append(f"more than {LIMIT} pull requests")
    seen, last, names = set(), activated or "", set()
    for place, entry in enumerate(entries, 1):
        name = f"entry {place}"
        if type(entry) is dict and is_number(entry.get("pull_request")):
            name = f"#{entry['pull_request']}"
        wrong = problems(entry, PULL_REQUEST)
        if not wrong:
            if entry["pull_request"] in seen:
                wrong.append("enrolled twice")
            if entry["enrolled_at"] < last:
                before = "the trial was activated" if last == activated else "the one above it"
                wrong.append(f"out of order: enrolled before {before}")
            seen.add(entry["pull_request"])
            last = max(last, entry["enrolled_at"])
            wrong += follow_up_problems(entry)
            for position, finding in enumerate(entry["findings"], 1):
                wrong += (f"finding {position}: {what}" for what in finding_problems(finding, entry["coverage"]))
                if finding["id"] in names:
                    wrong.append(f"finding {position}: its id is used twice")
                names.add(finding["id"])
        found += (f"{name}: {what}" for what in wrong)
    return found


def read_cohort(content: bytes) -> dict:
    """The cohort, or ValueError with every problem on its own line."""

    def refuse(constant):
        raise ValueError(f"{constant} is not JSON")

    try:
        cohort = json.loads(content, object_pairs_hook=_unique_keys, parse_constant=refuse)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"not a readable JSON file: {error}") from None
    if found := cohort_problems(cohort):
        raise ValueError("\n".join(found))
    return cohort


# What the records add up to. Nothing below trusts a saved conclusion that it can work out.


def mutation_outcome(mutation: dict, test: dict, coverage: dict) -> str:
    if mutation["revision"] != (test["revision"] or coverage["tested"]):
        return "invalid"
    runs = [mutation[run] for run in ("correct", "existing", "with_new", "restored")]
    if mutation["equivalent"]:
        return "equivalent"
    for state in ("flaky", "blocked"):
        if state in runs:
            return state
    if mutation["correct"] == "fail" or mutation["restored"] == "fail":
        return "invalid"
    if mutation["existing"] == "fail" and mutation["correct"] == "pass":
        return "existing protection"
    if "not_run" in runs:
        return "not run"
    if mutation["with_new"] == "pass":
        return "survived"
    if mutation["intended_reason"] is None:
        return "reason unknown"
    return "new protection" if mutation["intended_reason"] else "unrelated failure"


def comparable(entry: dict) -> bool:
    """Whether the original reviews all finished before anyone saw the coverage."""
    reviews = entry["reviews"]
    finished = bool(reviews) and all(review["status"] == "completed" for review in reviews)
    return finished and entry["hints_seen_early"] is False


def assigned(entry: dict) -> bool:
    return entry["follow_up"] is not None and entry["follow_up"]["decision"] == "accepted"


def completed(entry: dict) -> bool:
    return entry["follow_up"]["status"] == "completed"


def outcome_known(entry: dict) -> bool:
    unknown = any(finding["verdict"] == "unknown" for finding in entry["findings"])
    return completed(entry) and comparable(entry) and not unknown


def credited(entry: dict) -> list[dict]:
    """The findings that add to the original reviews."""
    if not comparable(entry):
        return []
    known = {finding["behavior"] for finding in entry["findings"] if finding["same_as"]}
    return [finding for finding in entry["findings"] if finding["behavior"] not in known]


def behaviors(entries: list[dict], wanted) -> int:
    return len({f["behavior"] for entry in entries for f in credited(entry) if wanted(f)})


def is_defect(finding: dict) -> bool:
    return finding["verdict"] == "confirmed defect"


def mutation_outcomes(entry: dict, finding: dict) -> list[str]:
    return [mutation_outcome(m, finding["test"], entry["coverage"]) for m in finding["mutations"]]


def has_protection(entry: dict) -> bool:
    return any(
        finding["verdict"] in REAL and "new protection" in mutation_outcomes(entry, finding)
        for finding in credited(entry)
    )


def protection_known(entry: dict) -> bool:
    """A new test proves nothing, for or against it, until a mutation run gave an answer."""
    return outcome_known(entry) and all(
        any(outcome in DECIDED for outcome in mutation_outcomes(entry, finding))
        for finding in credited(entry)
        if finding["verdict"] in REAL and (finding["test"] or finding["resolution"] == "open")
    )


def intake(entry: dict) -> str:
    if entry["follow_up"]:
        return "assigned" if assigned(entry) else "declined"
    if entry["state"] == "closed":
        return "withdrawn"
    status = entry["coverage"]["status"]
    if status != "misses":
        return {"no_misses": "no missed lines", "not_measurable": "nothing to measure"}.get(status, status)
    return "waiting for the owner" if comparable(entry) else "incomplete baseline"


def total(values) -> str:
    values = list(values)
    return "unknown" if None in values else str(sum(values))


def group_rows(entries: list[dict]) -> dict[str, str]:
    findings = [finding for entry in entries for finding in entry["findings"]]
    judged = [finding for finding in findings if finding["verdict"] != "unknown"]
    outcomes = [
        outcome for entry in entries for finding in entry["findings"]
        for outcome in mutation_outcomes(entry, finding)
    ]

    exposed = [
        None if (shown := entry["follow_up"]["hints_shown"]) is None
        else shown == (entry["follow_up"]["group"] == "B")
        for entry in entries
    ]  # fmt: skip

    def has_defect(entry):
        return any(map(is_defect, credited(entry)))

    def share(wanted, population):
        hit = sum(map(wanted, population))
        return f"{hit} of {len(population)}" if population else "unknown"

    rows = {
        "Assigned": len(entries),
        "Completed": sum(map(completed, entries)),
        "Not shown as assigned": exposed.count(False),
        "Exposure unknown": exposed.count(None),
    }
    for label, wanted, is_known in (
        ("an additional confirmed defect", has_defect, outcome_known),
        ("newly verified protection", has_protection, protection_known),
    ):
        known = [entry for entry in entries if wanted(entry) or is_known(entry)]
        rows[f"PRs with {label}, of assigned"] = share(wanted, entries)
        rows[f"PRs with {label}, of known outcomes"] = share(wanted, known)
        rows[f"PRs with {label}, missing outcomes"] = len(entries) - len(known)
    rows |= {
        "Unique confirmed defects": behaviors(entries, is_defect),
        "Unique test gaps": behaviors(entries, lambda f: f["verdict"] == "real test gap"),
        "Tests merged": behaviors(entries, lambda f: f["test"] and f["test"]["merged_in"]),
        "Real findings, of adjudicated": f"{sum(finding['verdict'] in REAL for finding in judged)}"
        f" of {len(judged)}" if judged else "unknown",
        "Duplicates of earlier findings": sum(finding["same_as"] is not None for finding in findings),
        "No test warranted": sum(f["verdict"] == "no test warranted" for f in findings),
        "Extra invocations": total(entry["follow_up"]["invocations"] for entry in entries),
        "Extra pushes": total(entry["extra_pushes"] for entry in entries),
    }  # fmt: skip
    return rows | {f"Mutations: {outcome}": outcomes.count(outcome) for outcome in MUTATIONS}


def table(*rows) -> str:
    head, *body = ("| " + " | ".join(map(str, row)) + " |" for row in rows)
    return "\n".join([head, "|" + " --- |" * len(rows[0]), *body])


def render(cohort: dict, digest: str) -> str:
    entries = cohort["pull_requests"]
    misses = [entry for entry in entries if entry["coverage"]["status"] == "misses"]
    a, b = (
        group_rows([e for e in entries if assigned(e) and e["follow_up"]["group"] == group])
        for group in "AB"
    )
    listed = [
        (
            f"#{entry['pull_request']}",
            intake(entry),
            *((entry["follow_up"]["group"], entry["follow_up"]["status"] or "unknown")
              if assigned(entry) else ("", "")),
        )
        for entry in entries
    ]  # fmt: skip
    return "\n\n".join((
        f"# Diff-cover follow-up trial: cohort `{cohort['cohort']}`, version {cohort['version']}",
        f"File SHA-256 `{digest}`. Activated: {cohort['activated_at'] or 'not yet'}.",
        table(
            ("Intake", "PRs"),
            ("Enrolled", f"{len(entries)} of {LIMIT}"),
            ("Complete baseline", sum(map(comparable, entries))),
            ("Verified misses", len(misses)),
            ("Qualifying", sum(map(comparable, misses))),
        ),
        table(("Follow-up", "A · code only", "B · with missed lines"), *((k, a[k], b[k]) for k in a)),
        table(("PR", "Intake", "Group", "Follow-up"), *listed),
        "Few cases, so read the counts and not a trend. A missing outcome is not a zero.",
    )) + "\n"  # fmt: skip
