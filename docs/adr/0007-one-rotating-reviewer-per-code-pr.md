# 0007: One Rotating Reviewer per Code PR, Two for Risky Paths and at Milestone Close

Status: accepted, not yet in force. It takes effect when the PR for [#346](https://github.com/kuangche-james/uncharted-xo/issues/346) merges. Until then every PR keeps two assigned reviewers.

Decided on [#244](https://github.com/kuangche-james/uncharted-xo/issues/244) (owner, 2026-12-27), with the evidence in the [M5 retro](../retros/m5.md).

From M6 on:

- **Code PRs** get one independent reviewer, chosen by rotation among Codex, Claude and Antigravity. The author never reviews its own PR.
- **Two reviewers** are assigned when a PR changes `.github/workflows/` or `tools/review-checks/`, and whenever the owner asks for a second one.
- **Before a milestone closes,** two reviewers go over the whole milestone, split by area. A long milestone gets one more such check halfway.
- **Docs-only PRs** (only `*.md` or `docs/reviews/**`, as in `docs/agents/sdlc.md` step 1) get no agent review.

Unchanged: only the owner starts reviews and merges, reviews never block a merge, and there is no paid use.

This is a provisional operating choice. It doesn't say that one reviewer finds as much as two, or that any agent can replace another. [#268](https://github.com/kuangche-james/uncharted-xo/issues/268) judges that in M6.

## Considered Options

- **Two reviewers on every PR (M5's rule):** misses the least, but cost the owner about 4 actions per PR. Over the 14 commits after PR 304 that both reviewers read, the second one added 1 Minor.
- **One reviewer, with no fixed trigger (the owner's first proposal):** PR 304 speaks against it. Codex alone would have missed a Major there that Antigravity found.
- **The risk rule tested in [#321](https://github.com/kuangche-james/uncharted-xo/issues/321#issuecomment-8118156769):** it chose two reviewers for all 10 PRs, so it saves nothing.

## Consequences

- The path trigger was chosen after the fact, from PR 304 alone. It would also have applied to 4 of the 11 code PRs that followed. It is a guess about where one reviewer is not enough, not a tested rule.
- A docs-only PR can hold a serious mistake that nobody but the self-reviews looks for. On PR 302, Antigravity found a Major that Claude missed.
- The closing two-reviewer review is untested. Of the 10 PRs behind #321's numbers, only PR 339 was predicted in advance.
- PRs with one reviewer add nothing to the comparison of reviewer pairs. If the frozen M5 sample needs its extension to ten PRs ([#225](https://github.com/kuangche-james/uncharted-xo/issues/225)), the missing second reviews are recorded as not assigned.
- **Call in a second reviewer** when the assigned one can't finish, or when the owner doubts a result.
- **Go back to two reviewers per code PR** if a confirmed Major reaches `main` past a single reviewer, or if the milestone review finds one that a second reviewer would likely have caught. Going back means reverting the PR for #346.
- **Look at it again** at the M6 retro, with #268's results.
