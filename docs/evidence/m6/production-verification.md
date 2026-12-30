# M6 · Production sample verification

[Issue #260](https://github.com/kuangche-james/uncharted-xo/issues/260) · [Ten review slots](production-sample.md) · [Attempt IDs and exclusions](production-sample.json) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/f54d18164e5e90e23c7a5ddc281a38e3d96ebb50)

**All ten required reviews completed on the final PR heads. The sample stops at five.** This audit supplies the slot detail behind the [Polars report](report.json) cohort `m5_production_sample`. Both agree on the PRs, 14 attempts, two timeouts, two stale completions and ten completions on final heads.

## How to repeat the audit

From the repository root, offline with Bash and Python 3.12 or later, run these commands. The tests also check the committed JSON and Markdown against the rebuilt results.

```bash
(
set -eo pipefail
python3 -B tools/evidence/frozen.py | diff docs/evidence/m6/inventory.md -
python3 -B tools/evidence/production_report.py | diff docs/evidence/m6/production-sample.md -
python3 -B tools/evidence/production_report.py --json | diff docs/evidence/m6/production-sample.json -
python3 -B -m unittest discover -s tools/evidence -p test_production_report.py
)
```

On 2026-12-30, the [selector](../../../tools/evidence/production_sample.py) received the merge times and recorded paths from [the freeze](manifest.json). Of 116 closed PRs, #22, #23, #24 and #148 never merged to main. Of the 112 merges, 84 were setup and #304 was bootstrap. Before the fifth eligible merge, only #306 and #312 were excluded after bootstrap, both for documentation. PR #313 fixed a malformed AirBox record before #310 merged. The planned fixes #183, #192 and #193 landed first, second and fourth with the planned authors.

For an online cross-check, repeat [the GitHub selection](../m5/production-sample.md#repeat) through #352. The merge times and paths of all 28 frozen merges from #304 on matched GitHub REST on 2026-12-30, including `previous_filename` when present. For each selected PR, the head returned by GitHub also matched the second parent of the merge commit in [pulls.jsonl](pulls.jsonl). The [audit](../../../tools/evidence/production_report.py) pins these heads for shallow checkouts. The checks ran on those revisions before GitHub created the merge commits.

```sh
(
set -eu
for pr in 307 308 313 310 314; do
  remote=$(timeout 60 gh api "repos/{owner}/{repo}/pulls/$pr" --jq '.head.sha')
  merge=$(jq -r --argjson pr "$pr" 'select(.pull_request==$pr).merge_commit' docs/evidence/m6/pulls.jsonl)
  parent=$(git rev-parse --verify "$merge^2")
  saved=$(jq -r --argjson pr "$pr" '.cases[] | select(.pr==$pr).head' docs/evidence/m6/production-sample.json)
  if [ "$remote" != "$parent" ] || [ "$remote" != "$saved" ]; then
    echo "PR $pr has inconsistent head revisions" >&2
    exit 1
  fi
  echo "PR $pr matches $saved"
done
)
```

### Both paths of every rename

The freeze lacks 27 old paths on two setup PRs. GitHub’s `previous_filename` supplied one for #11 and 26 for #146. No path is missing from bootstrap onwards. A second run using both names on **all 112 merges** returned exactly the same five, later merges and exclusion reasons. The freeze stays unchanged.

Repeat this cross-check in a full clone. Disabling rename detection lists the old and new paths separately.

```sh
PYTHONPATH=tools/evidence python3 -B - <<'PY'
import json
import subprocess
from pathlib import Path
from production_sample import select_sample

folder = Path("docs/evidence/m6")
merges = []
for p in map(json.loads, (folder / "pulls.jsonl").read_text().splitlines()):
    if p["merged_at"] and p["base"] == "main":
        sha = p["merge_commit"]
        files = subprocess.check_output(
            ["git", "diff", "--no-renames", "--name-only", sha+"^", sha], text=True
        ).splitlines()
        merges.append(dict(pull_request=p["pull_request"], merged_at=p["merged_at"], files=files))
result = select_sample(merges, 304)
saved = json.loads((folder / "production-sample.json").read_text())
if result != {
    "sample": [case["pr"] for case in saved["cases"]],
    "later": saved["later"],
    "excluded": {int(pr): reason for pr, reason in saved["excluded"].items()},
}:
    raise SystemExit("Selection or exclusions changed")
print("All choices match")
PY
```

## What counted

[The M5 rule](../../../tools/evidence/README.md#production-sample) required both non-authors on each PR, including #314. Its change to Antigravity submission took effect after its own review. All ten GitHub checks showed completed, including the two neutral results. The links below show the six author → reviewer directions separately.

| Author → reviewer | Completed / expected | Final checks | Confirmed detections | Known confirmed misses |
| --- | ---: | --- | ---: | ---: |
| Codex → Antigravity | 2/2 | [307](https://github.com/kuangche-james/uncharted-xo/runs/160921589520), [314](https://github.com/kuangche-james/uncharted-xo/runs/160935495952) | 0 | 0 |
| Codex → Claude | 2/2 | [307](https://github.com/kuangche-james/uncharted-xo/runs/160900300418), [314](https://github.com/kuangche-james/uncharted-xo/runs/160935493747) | 0 | 0 |
| Claude → Antigravity | 2/2 | [308](https://github.com/kuangche-james/uncharted-xo/runs/160927154929), [313](https://github.com/kuangche-james/uncharted-xo/runs/160935003047) | 0 | 0 |
| Claude → Codex | 2/2 | [308](https://github.com/kuangche-james/uncharted-xo/runs/160927153171), [313](https://github.com/kuangche-james/uncharted-xo/runs/160935000844) | 0 | 0 |
| Antigravity → Claude | 1/1 | [310](https://github.com/kuangche-james/uncharted-xo/runs/160935085463) | 0 | 0 |
| Antigravity → Codex | 1/1 | [310](https://github.com/kuangche-james/uncharted-xo/runs/160935082943) | 0 | 0 |

Each attempt ID counts once, even with multiple events. Antigravity timed out twice on #307 before completing. Two checks on #308 were cancelled before start. On #310 both reviewers completed twice on different heads. Only their final reviews count. No required slot failed or lacked evidence. No slot was deliberately unassigned. Under [ADR-0007](../../adr/0007-one-reviewer-per-code-pr.md), such a slot would remain in the ten and contribute neither a completion nor a provider failure. It would be excluded from the policy-required denominator.

The minimum was 8/10, both reviews on at least four PRs including #183 and #192, at least two completions per reviewer, all three primary authors and all three planned cases. All passed. The observed 10/10 has a descriptive 95% Wilson interval of 72.2–100%, assuming independent slots. Reviews share PRs and agents, so this interval is illustrative. The point estimate governs coverage.

Only a shortfall warrants asking the owner about extension, in order through #316, #328, #330, #331 and #339 at most. Keep the five and publish cumulative coverage separately over every expected slot, with an 80% minimum. Never extend to improve a score.

## Limits

- The [M5 retro](../../retros/m5.md) records no known missed Major after #304. Any later confirmation needs immediate investigation regardless of coverage. The two P3s on #307 and #314 had no reply on the PRs and neither became a confirmed defect. Their self-review findings are missing. The archive now includes [#314's attempts](../../reviews/m5/pr-314.attempts.jsonl).
- [The original audit](../m5/review-pairings.md) describes possible early exposure, a late submission and unknown prompts inside sessions. The frozen evidence has no owner-confirmed defect for these five, so recall is undefined. Follow-up prompts and misses cannot be compared reliably. These results cannot rank reviewers or establish equivalence. The blinded replay is deferred to M13.
- The live check statuses were verified through GitHub REST. This environment could not fetch the Actions artifact downloads to rerun the complete archive audit. The offline audit verifies the frozen bytes and recorded outcomes, without reauthenticating receipts or calling providers.
