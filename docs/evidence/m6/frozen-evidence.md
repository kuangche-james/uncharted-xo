# M6 · Frozen M1–M5 evidence: verification

[Issue #256](https://github.com/kuangche-james/uncharted-xo/issues/256) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/8ede3cefb79af88c798d16b1fd03790372dee4f0) · [Inventory](inventory.md) · [What is frozen, rules and corrections](../../../tools/evidence/README.md#frozen-m1m5-evidence)

On 2026-12-27, Claude Code ran the check on Linux with Python 3.12 and 3.13, without the network. It exited 0 and printed the committed inventory byte for byte.

| Acceptance criterion | Observed result |
| --- | --- |
| Every merged PR once, by milestone | 112 of 112 have one: M1 10, M2 20, M3 13, M4 31, M5 38. None is unresolved. Three have sources that disagree (#20, #202, #352), seven were carried over, and four closed PRs never reached `main`. |
| Manifest | 69 files with path, size and SHA-256: 31 in `docs/reviews/m4/`, 37 in `docs/reviews/m5/`, and the GitHub data. The records are unchanged. |
| Missing files and fields | Listed in the inventory. PRs 334 and 337 have no finding record. PR 350 has no attempt record because no review of it was started. |
| M4's published numbers | All nine come out again. The 27 files, which the inventory names, give 687 rows, 598 groups and 330 real findings. The GitHub data gives a median of 100 minutes (5,998 seconds) over 17 code PRs. |
| Historical and owner's judgments apart | Of the 397 rows marked real, an agent judged 396 and the owner 1. |
| Sanitized | The GitHub data holds no descriptions, comments, logins or email addresses. The review records were already public. |

The PR list was also compared with Git once: each of the 112 merge commits is on `main`'s first-parent history up to `a550580`, and the other commits there are the initial one and the merges of M6.

## For the owner

**PR 202 counts under M5, and an agent chose that.** It keeps the Exact pin through M5 and merged 9 minutes after M4 closed. The [metrics decision](https://github.com/kuangche-james/uncharted-xo/issues/210#issuecomment-8019795187) names it as M4 work with M5 as the likely delivery. Its empty record is in `docs/reviews/m4/`. Counted under M4 instead, M4 would have 32 PRs and M5 37. M4's published numbers don't depend on it.

## Repeat it

From the repository root, offline, with Python 3.12 or later:

```sh
python3 -B tools/evidence/frozen.py | diff docs/evidence/m6/inventory.md - && echo same
python3 -B -m unittest discover -s tools/evidence -p test_frozen.py
```

## Limits

- **Descriptions, titles and linked issues are today's.** GitHub shows a PR's current text, so a link added after the merge counts too. Milestones are the ones that stood at the merge, from each PR's and issue's history.
- **Two PRs have only their date** (#26 and #72). Their confidence is low.
- **Some facts were entered by hand:** five `named_in`, six `carried_from`, the two `about` links (#334 and #337) and the decision on PR 202. The check can't tell if one is wrong.
- **An empty field is not always a gap.** `same_as`, `fixed_in` and `link` are empty where there is nothing to name. In the attempt records, most empty fields are values that the reviewers' services don't give.
- **Self-review findings of PRs 307 and 314 are missing.** They were never posted ([#352](https://github.com/kuangche-james/uncharted-xo/pull/352)), so their files hold only the agent reviews.
- **M1 to M3 have no record files,** only the tallies in their retros. PRs 112 and 129 opened before M4's records began, and Dependabot's PR 162 needs none.
- **Not saved here:** CI runs, review comments and later issues. [#258](https://github.com/kuangche-james/uncharted-xo/issues/258) has to save what it needs of them.
