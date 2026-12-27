# 0007: One Reviewer per Code PR, Set by Who Wrote It

Status: accepted. In force since the PR for [#346](https://github.com/kuangche-james/uncharted-xo/issues/346) merged. PRs before it had two assigned reviewers.

Decided on [#244](https://github.com/kuangche-james/uncharted-xo/issues/244) (owner, 2026-12-27), with the evidence in the [M5 retro](../retros/m5.md). The owner first chose one rotating reviewer with a second one for risky paths, and replaced that the same day with the rule below.

From M6 on, Codex and Claude Code write the PRs, and each code PR gets one independent reviewer:

| Written by | Reviewed by |
| --- | --- |
| Claude Code | Antigravity |
| Codex | Claude |

- **Any other PR,** by the owner or by Antigravity, or whose usual reviewer contributed to it, is held until the owner names a reviewer (owner, 2026-12-27). Unclear authorship has to be corrected first, so that no agent reviews its own work.
- **A second reviewer,** usually Codex, is added only when the owner decides. No path or label adds one automatically for now, because of the subscriptions' rate limits (owner, 2026-12-27).
- **Before a milestone closes,** two reviewers go over the whole milestone, split by area. A long milestone gets one more such check halfway.
- **Docs-only PRs** (only `*.md` or `docs/reviews/**`, as `tools/evidence/docs_only.py` defines it for every tool) get no agent review.

Unchanged: only the owner starts reviews and merges, reviews never block a merge, and there is no paid use.

This is a provisional operating choice. It doesn't say that one reviewer finds as much as two, or that any agent can replace another. No M6 result will settle that: the blinded replay that could test it is parked for M13 ([#262](https://github.com/kuangche-james/uncharted-xo/issues/262) to [#265](https://github.com/kuangche-james/uncharted-xo/issues/265); owner, 2026-12-27). [#269](https://github.com/kuangche-james/uncharted-xo/issues/269) decides in M6 whether this rule stays.

## Considered Options

- **Two reviewers on every PR (M5's rule):** misses the least, but cost the owner about 4 actions per PR. Over the 14 commits after PR 304 that both reviewers read, the second one added at most 1 Minor.
- **One rotating reviewer, and always two for `.github/workflows/` and `tools/review-checks/` (the first choice):** the trigger came from PR 304, which Claude wrote and where Codex alone would have missed a Major. Under the table above Antigravity reviews that PR, and Antigravity is the one that found it.
- **The risk rule tested in [#321](https://github.com/kuangche-james/uncharted-xo/issues/321#issuecomment-8118156769):** it chose two reviewers for all 10 PRs, so it saves nothing.

## Consequences

- M6's evaluation still works. #225 already keeps M5's ten slots apart from later policies and counts an unassigned second slot as not assigned. The records need three readings:
  - The policy of a PR is not a field. A PR whose checks were made before #346 merged has M5's policy.
  - `started_at` is null for an Antigravity review handed in with one comment, so its turnaround is unknown.
  - `milestone` is null for a PR without one. #225 then takes it from the linked issue. Older records say `5` there, which can be a guess.
- On the M5 code PRs written by Claude or Codex from PR 304 on, the reviewer in the table would have missed 1 Minor (PR 304) on the commits both reviewers read. That was worked out afterwards, from few PRs, so it is not a test of the rule.
- Most PRs would depend on Antigravity if Claude Code writes most of them, as in M5. 4 of its 16 attempts in M5 timed out, and the owner had to hand in every result.
- A change to CI or to the review tools gets a second look only if the owner asks for one.
- A docs-only PR can hold a serious mistake that nobody but the self-reviews looks for. On PR 302, Antigravity found a Major that Claude missed.
- The closing two-reviewer review (`docs/agents/sdlc.md` § Milestone review) is untested.
- PRs with one reviewer add nothing to the comparison of reviewer pairs. If the frozen M5 sample needs its extension to ten PRs ([#225](https://github.com/kuangche-james/uncharted-xo/issues/225)), the missing second reviews are recorded as not assigned.
- **Good reasons to call in a second reviewer:** the assigned one can't finish, the result looks doubtful, or the change touches CI or the review tools.
- **Go back to two reviewers per code PR** if a confirmed Major reaches `main` past a single reviewer, or if the milestone review finds one that a second reviewer would likely have caught. Going back means reverting the PR for #346.
- **Look at it again** at the M6 retro (#269), with M6's report and the milestone review, or when the rate limits stop being the constraint.
