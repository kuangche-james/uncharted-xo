# M5 · Production sample register

[Issue #241](https://github.com/kuangche-james/uncharted-xo/issues/241) · [Rules, use and limits](../../../tools/evidence/README.md#production-sample)

**State on 2026-12-27: the sample is complete.** With PR 304 as the bootstrap, the rules select PRs 307, 308, 313, 310 and 314, in merge order. The three planned fixes are first, second and fourth. PRs 316, 328, 330, 331 and 339 are eligible after them. [#260](https://github.com/kuangche-james/uncharted-xo/issues/260) publishes the results in M6.

**State on 2026-12-26: the sample was empty.** The bootstrap PR ([#150](https://github.com/kuangche-james/uncharted-xo/issues/150)) and the first fix ([#183](https://github.com/kuangche-james/uncharted-xo/issues/183)) were both still open, so the rules were fixed before any production review. The owner approves them by merging the PR that adds this page.

## Excluded so far

Every M5 merge to `main` up to 2026-12-26 07:31 UTC, in merge order. All seven merged before the bootstrap PR, so all are `setup`, whatever they changed.

| PR | Merged (UTC) | What it did |
| --- | --- | --- |
| [#291](https://github.com/kuangche-james/uncharted-xo/pull/291) | 2026-12-26 05:54:55 | Cloud session check |
| [#295](https://github.com/kuangche-james/uncharted-xo/pull/295) | 2026-12-26 06:20:15 | Codex requests left to the owner |
| [#293](https://github.com/kuangche-james/uncharted-xo/pull/293) | 2026-12-26 06:22:38 | First-capture demonstration |
| [#294](https://github.com/kuangche-james/uncharted-xo/pull/294) | 2026-12-26 06:28:38 | Owner-triggered Claude review |
| [#296](https://github.com/kuangche-james/uncharted-xo/pull/296) | 2026-12-26 07:22:11 | Advisory coverage and churn summaries |
| [#297](https://github.com/kuangche-james/uncharted-xo/pull/297) | 2026-12-26 07:25:11 | Session repair |
| [#298](https://github.com/kuangche-james/uncharted-xo/pull/298) | 2026-12-26 07:30:05 | Review-attempt record |

Any later merge before the bootstrap PR, this page's own PR included, is `setup` too. No M5 PR has been closed without a merge.

## Check against past merges

On 2026-12-26 Claude Code ran the rules over all 82 PRs merged to `main` since the project began, with the first one standing in for the bootstrap PR. 59 were eligible, 20 `docs_only` and 2 `dependency_only`. Claude Code compared each result with the PR's title, and looked at the files where the two seemed to disagree. #7, #8, #72, #112, #141, #146 and #188 read like docs or vendoring but also changed CI, code or tool settings, so they count as mixed work. #202 reads like docs but also edited `exact-app/exact.pin`, so it is `dependency_only`.

## Repeat

From the repository root in Bash on Linux, with `gh` signed in, `jq` and Python 3.12 or later. It lists every merge from #291 on. After the bootstrap PR merges, set `bootstrap` to its number. `first=1` with `bootstrap=6` repeats the check against past merges, plus any merged since.

```bash
set -euo pipefail
first=291
bootstrap=None
repo=kuangche-james/uncharted-xo
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
count=100
for ((page = 1; count == 100; page++)); do
  timeout 60 gh api "repos/$repo/pulls?state=closed&base=main&per_page=100&page=$page" > "$work/page.json"
  count=$(jq length "$work/page.json")
  jq -r --argjson first "$first" '.[] | select(.merged_at and .number >= $first)
    | "\(.number) \(.merged_at)"' "$work/page.json" >> "$work/merged"
done
while read -r number merged_at; do
  : > "$work/files"
  count=100
  for ((page = 1; count == 100; page++)); do
    timeout 60 gh api "repos/$repo/pulls/$number/files?per_page=100&page=$page" > "$work/page.json"
    count=$(jq length "$work/page.json")
    jq '.[] | .filename, (.previous_filename // empty)' "$work/page.json" >> "$work/files"
  done
  jq -sc --argjson number "$number" --arg merged_at "$merged_at" \
    '{pull_request: $number, merged_at: $merged_at, files: .}' "$work/files" >> "$work/merges.jsonl"
done < "$work/merged"
PYTHONPATH=tools/evidence python3 -B - "$work/merges.jsonl" "$bootstrap" <<'PY'
import ast, json, sys
from production_sample import select_sample
with open(sys.argv[1], encoding="utf-8") as lines:
    merges = [json.loads(line) for line in lines]
print(json.dumps(select_sample(merges, ast.literal_eval(sys.argv[2]))))
PY
```

The rules themselves are tested offline: `python3 -B -m unittest discover -s tools/evidence -v`.
