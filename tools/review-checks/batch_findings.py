"""Reconcile published findings with explicit PR comments, before assigning archive IDs."""

import json
import re
from collections import Counter
from datetime import datetime

import owner_decisions
from audit import VERDICTS
from publisher import SEVERITY
from receipts import SUBMISSION, _owner_account, unedited_from_owner, unique_keys

SELF = "Self-review findings"
JUDGMENTS = "## Review dispositions"
OWNER = "## Owner Decision"
DECISION_CHANGE = "2026-12-29T12:33:28Z"  # #382 merged
FIELDS = {
    "id",
    "base_sha",
    "reviewed_sha",
    "reviewer",
    "stage",
    "round",
    "location",
    "summary",
    "link",
    "severity_raw",
    "severity",
    "verdict",
    "verdict_by",
    "resolution",
    "same_as",
    "introduced",
    "fixed_in",
}
JUDGED = {"verdict", "resolution", "fixed_in", "same_as", "introduced"}
SELF_REVIEWS = {
    "thermo-nuclear-review",
    "mattpocock-skills:code-review",
    "security-and-hardening",
    "failure-path-check",
    "ponytail-review",
    "blast-radius",
    "code-review-and-quality",
}
SHA = r"[0-9a-f]{7}"


class Gap(ValueError):
    """A safe diagnostic. Never echo arbitrary GitHub text into the report."""

    def __init__(self, message, state="pending reconciliation"):
        super().__init__(message)
        self.state = state


def rows(text):
    return [json.loads(line, object_pairs_hook=unique_keys) for line in text.splitlines()]


def validate(number, findings):
    seen, ids = set(), set()
    for index, row in enumerate(findings, 1):
        expected = f"pr{number}-{index}"
        if not isinstance(row, dict) or row.keys() != FIELDS:
            raise Gap(f"{expected}: malformed finding")
        if row["id"] in ids:
            raise Gap(f"{expected}: duplicate finding ID")
        identity = tuple(
            row[k] for k in ("reviewer", "reviewed_sha", "round", "location", "summary")
        )
        if identity in seen:
            raise Gap(f"{expected}: duplicate finding")
        seen.add(identity)
        target = {"fixed": SHA, "filed": r"#[1-9][0-9]*"}.get(row["resolution"])
        if not (
            row["id"] == expected
            and type(row["round"]) is int
            and 0 < row["round"] < 2**63
            and all(re.fullmatch(SHA, row[key]) for key in ("base_sha", "reviewed_sha"))
            and all(
                isinstance(row[k], str) and row[k].strip() and len(row[k].splitlines()) == 1
                for k in ("location", "summary")
            )
            and (row["link"] is None or re.fullmatch(r"https://\S+", row["link"]))
            and (row["severity_raw"] is None or isinstance(row["severity_raw"], str))
            and row["severity"] in ("major", "minor", "trivial")
            and row["reviewer"]
            in {
                "self-review": SELF_REVIEWS,
                "post-pr": {"codex", "claude", "antigravity"},
                "ci": {"ci"},
                "owner": {"owner"},
            }.get(row["stage"], ())
            and row["verdict"] in VERDICTS
            and row["verdict_by"] in ("agent", "owner")
            and row["resolution"] in ("fixed", "filed", "answered", "accepted-risk", "open")
            and (re.fullmatch(target, row["fixed_in"] or "") if target else row["fixed_in"] is None)
            and re.fullmatch(r"this-pr|unknown|pr[1-9][0-9]*", row["introduced"])
            and (row["same_as"] is None or row["same_as"] in ids)
        ):
            raise Gap(f"{expected}: invalid fields, verdict, resolution or duplicate reference")
        priority = row["severity_raw"]
        if row["reviewer"] == "ponytail-review" and priority is not None:
            severity = {"Must fix": "major", "Should fix": "minor", "Nice to have": "minor"}.get(
                priority
            )
        elif row["stage"] == "post-pr" and priority in SEVERITY:
            severity = SEVERITY.get(priority)
        elif priority in ("Critical", "High", "Major"):
            severity = "major"
        elif priority in ("Medium", "Required", "hard violation", "Minor"):
            severity = "minor"
        elif priority in ("Nit", "Optional", "Consider", "FYI", "Low", "Trivial"):
            severity = "trivial"
        else:
            severity = row["severity"]
        if severity != row["severity"]:
            raise Gap(f"{expected}: inconsistent severity")
        if row["same_as"] is None:
            ids.add(expected)


# Accept the narrow historical form on #370 only with corroborating dispositions.
FILED = re.compile(
    r"I agree with the three findings from (Claude|Codex|Antigravity)'s review "
    r"of ([a-f0-9]{7}) documented in (#[1-9][0-9]*)\.\s+Please record these three findings"
    r'(?: in the review archive)? with verdict_by: "owner" and resolution: "filed"\.'
)


def _filed(match, keyed, source, number):
    reviewer, sha, issue = match.groups()
    ids = [
        key
        for key, row in keyed.items()
        if row["stage"] == "post-pr"
        and row["reviewer"] == reviewer.lower()
        and row["reviewed_sha"] == sha
        and row["resolution"] == "filed"
        and row["fixed_in"] == issue
    ]
    # #372 documents these three reproduced code bugs. Never generalize a prose
    # agreement to a different issue, reviewer, revision or agent verdict.
    if not (
        number == 370
        and source == "comment 8135289271"
        and (reviewer, sha, issue) == ("Antigravity", "f22574d", "#372")
        and ids == [f"antigravity:f22574d:2:{i}" for i in (1, 2, 3)]
        and all(
            keyed[k]["round"] == 2
            and keyed[k]["verdict"] == "real code bug"
            and keyed[k]["link"]
            == "https://github.com/kuangche-james/uncharted-xo/pull/370#issuecomment-8125359965"
            for k in ids
        )
    ):
        raise Gap(f"{source}: ambiguous filed group for {sha} and {issue}")
    return [{"ids": [key], "verdict": keyed[key]["verdict"]} for key in ids]


def direct_owner(comment):
    return "performed_via_github_app" in comment and unedited_from_owner(comment)


def review_comments(comments, warnings):
    """Discard unrelated imitations without losing publisher release markers."""
    for comment in comments:
        text = comment["body"].strip()
        if (
            text.partition("\n")[0].strip() in (SELF, JUDGMENTS, OWNER)
            or SUBMISSION.fullmatch(text)
        ):
            user = comment.get("user")
            if (
                not isinstance(user, dict)
                or user.get("type") not in ("User", "Bot", "Organization", "Mannequin")
                or comment.get("author_association") not in (
                    "OWNER", "COLLABORATOR", "CONTRIBUTOR", "FIRST_TIMER",
                    "FIRST_TIME_CONTRIBUTOR", "MANNEQUIN", "MEMBER", "NONE",
                )
            ):
                raise Gap(f"comment {int(comment['id'])}: unverifiable author")
            if not _owner_account(comment):
                warnings.append(f"ignored unrelated review comment {int(comment['id'])}")
                continue
        yield comment


def _source(comments, pull):
    """Only accept the record blocks. Private discussion isn't archive evidence."""
    found = {SELF: [], JUDGMENTS: [], OWNER: []}
    for comment in comments:
        head, _, body = comment["body"].strip().partition("\n")
        if head.strip() not in found:
            continue
        head = head.strip()
        source = f"comment {int(comment['id'])}"
        if not _owner_account(comment):
            raise Gap(f"{source}: unauthorized record")
        updated = comment["updated_at"]
        if not re.fullmatch(r"[0-9-]{10}T[0-9:]{8}Z", updated):
            raise Gap(f"{source}: invalid timestamp")
        datetime.fromisoformat(updated)
        if head == OWNER and (
            not direct_owner(comment)
            or datetime.fromisoformat(comment["created_at"])
            >= datetime.fromisoformat(pull["merged_at"])
        ):
            raise Gap(f"{source}: owner decision must be direct, unedited and before merge")
        if head == SELF and found[SELF]:
            raise Gap(f"{source}: duplicate self-review publication")
        footer = "_Generated by [Claude Code](https://claude.ai/code)_"
        if head in (SELF, JUDGMENTS) and body.rstrip().endswith(footer):
            body = body.strip().removesuffix(footer).rstrip().removesuffix("---")
        block = re.fullmatch(r"```jsonl\s*\n(.*?)```", body.strip(), re.DOTALL)
        if head == OWNER and (filed := FILED.fullmatch(body.strip())):
            found[head].append((source, filed, updated))
            continue
        if not block:
            raise Gap(f"{source}: ambiguous {head}, map the finding IDs explicitly")
        try:
            found[head].append((source, rows(block[1]), updated))
        except (TypeError, ValueError, RecursionError):
            raise Gap(f"{source}: malformed {head}") from None
    if not found[SELF] and not re.search(
        r"(?im)^(?:all |every )?self-reviews? found (?:nothing|no (?:issues|findings))\.?$",
        (pull["body"] or "").replace("\r\n", "\n"),
    ):
        raise Gap("missing Self-review findings comment or explicit zero", "missing evidence")
    return found


def reconcile(pull, comments, published, saved=None, *, warnings=None):
    """Self IDs and reviewer:revision:round:ordinal identify different source records."""
    number = pull["number"]
    try:
        data = _source(comments, pull)
    except Gap as error:
        if error.state == "missing evidence":
            raise
        # The decision itself may be unreadable. Give the operator the candidate IDs.
        available = [
            f"pr{number}-{n}"
            for n in sorted(
                {
                    int(i)
                    for c in comments
                    for i in re.findall(rf'"id"\s*:\s*"pr{number}-([0-9]{{1,10}})"', c["body"])
                }
            )
        ]
        available += [r["id"] + " (post)" for r in published]
        raise Gap(f"{error}. Check " + (", ".join(available) or "original PR comments")) from None
    self_rows = data[SELF][0][1] if data[SELF] else []
    validate(number, self_rows)
    if any(r["stage"] not in ("self-review", "owner", "ci") for r in self_rows):
        raise Gap("unexpected self-review stage")
    keyed = {r["id"]: r for r in self_rows}
    evidence = {key: data[SELF][0][2] for key in keyed}
    counts = Counter()
    for row in published:
        prefix = f"{row['reviewer']}:{row['reviewed_sha']}:{row['round']}"
        counts[prefix] += 1
        key = f"{prefix}:{counts[prefix]}"
        # Step 7 fingerprints the complete disposition, including its source ID.
        keyed[key] = dict(row, id=key)
    judged = set()
    for source, items, updated in data[JUDGMENTS]:
        for item in items:
            key = item["id"]
            if key not in keyed or key in judged or item.keys() != JUDGED | {"id"}:
                raise Gap(f"{source}: duplicate or unmatched disposition")
            if item["verdict"] not in VERDICTS:
                raise Gap(f"{source}: invalid verdict for {key}")
            keyed[key].update({k: item[k] for k in JUDGED})
            judged.add(key)
            evidence[key] = max(updated, evidence.get(key, ""))
    # Legacy PRs have their post-review dispositions in the committed archive only.
    # Match immutable facts first. Never take owner attribution from the archive.
    if saved is not None and len(saved) != len(keyed):
        raise Gap("archive differs in finding count", "audit failure")
    if saved is not None and pull["merged_at"] <= "2026-12-28T02:51:21Z":  # through #375
        refs = {r["id"]: key for key, r in zip(keyed, saved)}
        for key, old in zip(keyed, saved):
            if key not in judged and keyed[key]["stage"] == "post-pr":
                keyed[key].update({k: old[k] for k in JUDGED})
                if old["same_as"]:
                    keyed[key]["same_as"] = refs[old["same_as"]]
    missing = [key for key, row in keyed.items() if row["verdict"] is None]
    if missing:
        raise Gap("missing dispositions for " + ", ".join(missing))

    decisions = _decisions(pull, comments, keyed, evidence, data[OWNER], warnings)
    ids = {key: f"pr{number}-{i}" for i, key in enumerate(keyed, 1)}
    for key, row in keyed.items():
        if key in decisions:
            row.update(verdict=decisions[key], verdict_by="owner")
        elif row["verdict_by"] != "agent":
            raise Gap(f"{key}: missing explicit owner verdict")
        row["id"] = ids[key]
        if row["same_as"] is not None:
            if row["same_as"] not in ids:
                raise Gap(f"{key}: unknown duplicate reference")
            row["same_as"] = ids[row["same_as"]]
    result = list(keyed.values())
    validate(number, result)
    if saved is not None and saved != result:
        differences = [r["id"] for r, old in zip(result, saved) if r != old]
        raise Gap("source mismatch for " + ", ".join(differences), "audit failure")
    return result


def _decisions(pull, comments, keyed, evidence, direct, warnings):
    """Check the original source IDs and timestamps before any archive renumbering."""
    modern = pull["merged_at"] > DECISION_CHANGE
    try:
        delegated = owner_decisions.verify(pull, keyed, comments, evidence=evidence)
        if modern and not delegated:
            required = [key for card in owner_decisions.groups(keyed) for key in card]
            if required:
                raise Gap("missing verified owner decision for " + ", ".join(required))
    except Gap:
        raise
    except (ValueError, KeyError, TypeError, RecursionError, AttributeError) as error:
        # A malformed authorization may conceal a conflicting answer. Preserve
        # the verifier's positions without echoing arbitrary GitHub input.
        reason = "unverified or stale delegated owner decision"
        if re.fullmatch(r"unreadable comments at positions [0-9, ]+", str(error)):
            reason = str(error)
        ids = [key for key, row in keyed.items() if row["stage"] == "post-pr"]
        roots = {keyed[k]["same_as"] for k in ids}
        ids.extend(key for key in keyed if key in roots and key not in ids)
        raise Gap(reason + " for " + (", ".join(ids) or "original PR")) from error

    decisions, unconfirmed, confirmed = {}, {}, set()
    for source, items, updated in direct:
        if updated >= DECISION_CHANGE:
            raise Gap(f"{source}: new decisions require verified agent publication")
        if isinstance(items, re.Match):
            items = _filed(items, keyed, source, pull["number"])
        if not items:
            raise Gap(f"{source}: empty decision")
        for item in items:
            if (
                item.keys() != {"ids", "verdict"}
                or not isinstance(item["ids"], list)
                or not item["ids"]
                or item["verdict"] not in VERDICTS
            ):
                raise Gap(f"{source}: ambiguous verdict")
            for key in item["ids"]:
                if not isinstance(key, str) or key not in keyed:
                    raise Gap(f"{source}: unknown finding ID. Check " + ", ".join(keyed))
                root = keyed[key]["same_as"] or key
                for other, row in keyed.items():
                    matches = other == key or (
                        row["severity"] == "major" and (row["same_as"] or other) == root
                    )
                    if not matches:
                        continue
                    if decisions.setdefault(other, item["verdict"]) != item["verdict"]:
                        raise Gap(f"{source}: conflicting verdicts for {other}")
                    # Both ends of a duplicate link must predate the confirmation.
                    if updated > max(evidence.get(k, "") for k in (key, other, root)):
                        confirmed.add(other)
                    else:
                        unconfirmed[other] = source
    for key, verdict in delegated.items():
        if decisions.setdefault(key, verdict) != verdict:
            raise Gap(f"conflicting verdicts for {key}")
        confirmed.add(key)
    stale = unconfirmed.keys() - confirmed
    # On a PR spanning #382 all eligible reports have now been verified.
    # Stale historical answers outside today's scope need no new cards.
    if stale and modern:
        for key in sorted(stale):
            if warnings is not None:
                warnings.append(f"{unconfirmed[key]}: stale historical verdict for {key}, kept agent")
            del decisions[key]
        return decisions
    if stale:
        raise Gap(
            "source evidence changed at or after owner decision for "
            + ", ".join(f"{k} ({unconfirmed[k]})" for k in sorted(stale))
        )
    return decisions
