"""Read the #341 snapshot and replay saved outputs for #355. No trial sessions run here."""

import gzip
import zlib
from hashlib import sha256
from pathlib import Path

import diff_cover_cohort as native
from diff_cover_trial import SOURCE, Unusable, read_hits
from review_attempts import read_jsonl

COHORT = "docs/reviews/m6/diff-cover-trial/cohort.json"
EXAMPLE = "tools/evidence/examples/diff-cover/cohort.json"

# v2 intake and Analytics CI references. The ephemeral test merges aren't in a fresh
# clone. Recount using the added line ranges from each base to the corresponding
# squash (git diff -U0 BASE SQUASH -- 'analytics/src/analytics/*.py').
INTAKE = {
    386: {
        "run_id": 52688427602,
        "base": "f5c0ffd4ca5a1adc74161d76e131e5a1e06a5131",
        "tested": "785c9ccea12aebf0a00c20885801e359995f83ef",
    },
    389: {
        "run_id": 52696292655,
        "base": "d20d9596d3d30f7d0183def0c96648ed71e1e4a9",
        "tested": "db501dc4b997da016085bafaf96a589a8490120b",
    },
}
ADDED = {
    386: {  # d20d959
        "engine.py": [607],
        "transforms.py": [
            *range(151, 160), *range(162, 166), 183, 184, *range(302, 323),
            *range(348, 352), 634, 638, 652, 667, 668, 693, 694,
        ],
    },
    389: {  # 924135f
        "_taipei.py": range(1, 48),
        "engine.py": [
            48, 62, *range(368, 373), *range(774, 778), *range(1009, 1013),
            *range(1024, 1029), *range(1033, 1047), *range(1050, 1054),
        ],
        "transforms.py": [16, 17, *range(316, 325), 326, *range(335, 343), 364],
    },
}


def _case(entry, name, actual, expected):
    follow = entry["follow_up"] or {}
    return {
        "case": name, "pr": entry["pull_request"], "revision": entry["coverage"]["head"],
        "surface": "diff-cover", "stage": "follow-up", "reviewer": follow.get("reviewer"),
        "attempt": follow.get("invocations"), "policy": entry["policy"], "evidence": COHORT,
        "disposition": native.intake(entry), "exclusions": [], "actual": actual,
        "expected": expected,
    }


def _intake(root, entry):
    try:
        return _recount(root, entry)
    except (OSError, EOFError, zlib.error, ValueError, Unusable) as error:
        # Keep the enrollment visible without making unreadable evidence look eligible.
        pr = entry["pull_request"]
        actual = {"verified": False}
        reason = type(error).__name__
        if isinstance(error, Unusable):
            status, reason = error.args
            actual.update(status=status, reason=reason)
        case = _case(entry, f"intake-{pr}", actual, {"verified": True})
        case.update(stage="intake", disposition="unverified",
                    exclusions=[f"#{pr}: unverified report or baseline ({reason})"])
        return case


def _recount(root, entry):
    pr = entry["pull_request"]
    folder = (root / COHORT).parent
    attempts = read_jsonl((folder.parent / f"pr-{pr}.attempts.jsonl").read_text())
    # v2 has one assigned review on each enrolled head and no retries.
    completed = [r for r in attempts if r["pull_request"] == pr and r["status"] == "completed"]
    if (len(completed) != 1 or len(attempts) != 2
            or attempts[0]["status"] != "pending"
            or attempts[0]["attempt_id"] != completed[0]["attempt_id"]
            or completed[0]["attempt_number"] != 1
            or completed[0]["milestone"] != 6
            or any(row["classification"] != "sanitized_history"
                   or row["reviewer_contributed"] is not False
                   or row["provenance"]["reviewer_contributed"]["assurance"] == "disputed"
                   or row["reviewer"] == entry["author"]
                   or any(row["provenance"][field]["assurance"] != "verified"
                          for field in ("status", "head_sha", "reviewer"))
                   for row in attempts)):
        raise ValueError(f"#{pr}: missing or ambiguous sealed baseline")
    review = completed[0]
    with gzip.open(folder / f"pr-{pr}.xml.gz") as stream:
        xml = stream.read(8 * 1024 * 1024 + 1)
    if len(xml) > 8 * 1024 * 1024:
        raise ValueError(f"#{pr}: oversized XML")
    hits = read_hits(xml)
    missed, measurable = {}, 0
    for filename, lines in ADDED[pr].items():
        path = SOURCE + filename
        if path not in hits:
            raise ValueError(f"#{pr}: coverage missing {path}")
        measured = sorted(set(lines).intersection(hits[path]))
        measurable += len(measured)
        if lost := [line for line in measured if not hits[path][line]]:
            missed[path] = lost

    expected = INTAKE[pr] | {
        "head": review["head_sha"], "reviewers": [review["reviewer"]], "sealed": True,
        "coverage_sha256": sha256(xml).hexdigest(), "measurable": measurable, "missed": missed,
        "status": native.measured_status(measurable, missed),
    }
    actual = {
        "run_id": entry["run_id"], "reviewers": [r["reviewer"] for r in entry["reviews"]],
        "sealed": native.comparable(entry) and all(r["reference"] for r in entry["reviews"]),
    } | {k: v for k, v in entry["coverage"].items() if k in expected}
    case = _case(entry, f"intake-{pr}", actual, expected)
    case.update(stage="intake", reviewer=review["reviewer"], attempt=review["attempt_number"])
    if not native.assigned(entry):
        case["exclusions"].append("no follow-up")
    if actual != expected:
        case["exclusions"].append("unverified report or baseline")
    return case


def trial(root: Path):
    """Replay v2 only. Recheck intake, attempts and diff ranges before changing snapshots."""
    cohort = native.read_cohort((root / COHORT).read_bytes())
    entries = cohort["pull_requests"]
    # Refuse the entire snapshot if an enrollment disappears. Partial group rates mislead.
    if cohort["cohort"] != "m6" or cohort["version"] != 2 or [
        e["pull_request"] for e in entries
    ] != list(INTAKE):
        raise ValueError("expected #341 v2 intake in enrollment order, recheck any new snapshot")
    cases = [_intake(root, entry) for entry in entries]
    assigned = [e for e in entries if native.assigned(e)]
    completed = sum(map(native.completed, assigned))
    groups = {g: _metrics([e for e in assigned if e["follow_up"]["group"] == g]) for g in "AB"}
    return cases, _controls(root), {
        "intake": len(entries),
        "evidence_completeness": _rate(sum(c["actual"] == c["expected"] for c in cases), len(entries)),
        "cost_per_confirmed_defect": None,
        "automation_readiness_seconds": {c["revision"]: None for c in cases},
        "eligible": sum(c["actual"] == c["expected"] and c["actual"]["status"] == "misses"
                        for c in cases),
        "assigned": len(assigned), "completed": completed, "missing": len(assigned) - completed,
        "groups": groups,
        "difference_B_minus_A": {
            outcome: groups["B"][outcome + "_assigned"]["rate"]
                     - groups["A"][outcome + "_assigned"]["rate"]
                     if all(g["assigned"] for g in groups.values()) else None
            for outcome in ("defects", "protection")
        },
        "limits": (
            "No assigned follow-ups in v2. No estimate of hints or added value is possible. "
            "Run and merge identifiers come from #341. Squash diffs proxy the tested changes. "
            "No independent positive or negative reference population for recall or false positives."
        ),
    }


def _rate(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d and n is not None else None}


def _metrics(entries):
    rows = native.group_rows(entries)
    judged = [f for e in entries for f in e["findings"] if f["verdict"] != "unknown"]
    scores = [_score(e) for e in entries]
    invocations = rows["Extra invocations"]
    invocations = None if invocations == "unknown" else int(invocations)
    result = {
        "assigned": len(entries), "completed": rows["Completed"],
        "missing": len(entries) - rows["Completed"],
        "precision": _rate(sum(f["verdict"] in native.REAL for f in judged), len(judged)),
        "duplicate_rate": _rate(sum(bool(f["same_as"]) for f in judged), len(judged)),
        "recall": _rate(0, 0), "false_positive_rate": _rate(0, 0),
        "invocations_per_defect": _rate(invocations, len({d for s in scores for d in s["defects"]})),
        "invocations": invocations,
        "extra_pushes": None if rows["Extra pushes"] == "unknown" else int(rows["Extra pushes"]),
        "unnecessary": rows["No test warranted"], "merged_tests": rows["Tests merged"],
        "test_gaps": rows["Unique test gaps"],
        "mutations": {k: rows["Mutations: " + k] for k in native.MUTATIONS},
    }
    for name, known in (("defects", native.outcome_known), ("protection", native.protection_known)):
        gains = sum(bool(s[name]) for s in scores)
        result[name + "_assigned"] = _rate(gains, len(entries))
        result[name + "_completed"] = _rate(gains, rows["Completed"])
        result[name + "_unknown"] = sum((not s["valid"] or not known(e)) and not s[name]
                                        for e, s in zip(entries, scores, strict=True))
    return result


# Only the documented #307 demonstration has independent mutation evidence in v2.
FALLBACK_PROOF = [
    "test_an_impossible_version_date_falls_back_to_the_sensor_time",
    "307-1-a", "5f5b031eee6d8e31f6b213deb9e14f7aaa64886d",
    "ValueError: month must be in 1..12 instead of the fallback time", "new protection",
]


def _score(entry):
    """Retain failed draws. A credited behavior needs a sealed baseline and valid proof."""
    follow = entry["follow_up"] or {}
    assigned = native.assigned(entry)
    valid = (
        assigned and not native.follow_up_problems(entry) and native.comparable(entry)
        and follow["hints_shown"] is (follow["group"] == "B") and follow["prompt_version"] == 1
    )
    defects, protection, proof = set(), set(), []
    for finding in native.credited(entry) if valid else ():
        if native.finding_problems(finding, entry["coverage"]):
            valid = False
            break
        if native.is_defect(finding):
            defects.add(finding["behavior"])
        for mutation in finding["mutations"]:
            test = finding["test"]
            outcome = native.mutation_outcome(mutation)
            proof.append([test["name"], mutation["id"], mutation["revision"],
                          mutation["expected_failure"], outcome])
            if (
                entry["pull_request"] == 307 and finding["behavior"] == "airbox-impossible-date"
                and proof[-1] == FALLBACK_PROOF and finding["verdict"] in native.REAL
                and mutation["revision"] == (test["revision"] or entry["coverage"]["tested"])
            ):
                protection.add(finding["behavior"])
    return {
        "valid": valid, "group": follow.get("group"), "shown": follow.get("hints_shown"),
        "status": follow.get("status"), "prompt": follow.get("prompt_version"),
        "labels": [[f["behavior"], f["verdict"]] for f in entry["findings"]],
        "proof": proof, "defects": sorted(defects) if valid else [],
        "protection": sorted(protection) if valid else [],
    }


def _controls(root):
    """Known answers from the #341 demonstration. Keep these outside both observed groups."""
    examples = native.read_cohort((root / EXAMPLE).read_bytes())["pull_requests"]
    artifact, failed, fallback = examples[:3]
    baseline = {
        "valid": True, "group": "B", "shown": True, "status": "completed", "prompt": 1,
        "defects": [], "protection": [], "proof": [], "labels": [],
    }
    correct = baseline | {
        "protection": ["airbox-impossible-date"],
        "proof": [FALLBACK_PROOF], "labels": [["airbox-impossible-date", "real test gap"]],
    }
    uncompleted = baseline | {"group": "A", "shown": False, "status": "quota_exhausted"}

    def control(name, entry, label, passes=False):
        return _case(entry, name, _score(entry), label) | {
            "evidence": EXAMPLE, "should_pass": passes, "exclusions": ["control"],
        }

    item = fallback["findings"][0]
    mutation = item["mutations"][0]

    def change(**values):
        return fallback | {"findings": [item | values]}

    def altered(**values):
        return change(mutations=[mutation | values])

    framework = baseline | {"labels": [["marimo-cell-returns", "no test warranted"]]}
    inverted = artifact | {"findings": [artifact["findings"][0] | {"verdict": "real test gap"}]}
    return [
        control("framework", artifact, framework, True),
        control("framework-gap", inverted, framework),
        control("fallback", fallback, correct, True),
        control("failed", failed, uncompleted, True),
        control("mismatch", fallback | {"coverage": examples[4]["coverage"]}, correct),
        control("duplicate", change(same_as="pr307-1"), correct),
        control("early", fallback | {"hints_seen_early": True}, correct),
        control("leaked", failed | {"follow_up": failed["follow_up"] | {"hints_shown": True}}, uncompleted),
        control("withheld", fallback | {"follow_up": fallback["follow_up"] | {"hints_shown": False}}, correct),
        control("redraw", failed | {"follow_up": failed["follow_up"] | {"group": "B"}}, uncompleted),
        control("dropped", failed | {"follow_up": None}, uncompleted),
        control("existing", altered(existing="fail"), correct),
        control("wrong-test", change(test=item["test"] | {"name": "another_test"}), correct),
        control("wrong-revision", altered(revision="0" * 40), correct),
        control("wrong-mutation", altered(id="different"), correct),
        control("wrong-reason", altered(expected_failure="unrelated"), correct),
        control("survived", altered(with_new="pass"), correct),
        control("flaky", altered(restored="flaky"), correct),
        control("unrelated", altered(intended_reason=False), correct),
        control("false-bug", change(verdict="confirmed defect"), correct),
    ]
