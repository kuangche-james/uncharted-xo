# M5 · The six review pairings

[Issue #242](https://github.com/kuangche-james/uncharted-xo/issues/242) · [Spec #222](https://github.com/kuangche-james/uncharted-xo/issues/222) · [How to repeat the audit](../../../tools/review-checks/README.md#audit)

Each agent completed a review of each other agent's work, on the exact merge revision, with a matching check: **6 of 6**. The sample is one PR per author. It shows that the process works, not how good a reviewer is.

**Verified on 2026-12-27** by Claude Code, in a cloud session: `audit.py` at [`dc6751b`](https://github.com/kuangche-james/uncharted-xo/commit/dc6751bebdf56c5cac4cf94b1cd99e9b0917cdbb) exited 0 for these three PRs. It printed the six rows below, and the three archives match what GitHub holds.

| Author | Reviewer | PR | Merge revision | Check | Major / Minor / Trivial | Attempts on it |
| --- | --- | --- | --- | --- | --- | --- |
| Codex | Claude | [#307](https://github.com/kuangche-james/uncharted-xo/pull/307) (#183) | `5505b8dd0e21f48482bac62a19d2c0c03aafffce` | [Neutral](https://github.com/kuangche-james/uncharted-xo/runs/160900300418) | 0 / 0 / 1 | 1 |
| Codex | Antigravity | [#307](https://github.com/kuangche-james/uncharted-xo/pull/307) (#183) | `5505b8dd0e21f48482bac62a19d2c0c03aafffce` | [Success](https://github.com/kuangche-james/uncharted-xo/runs/160921589520) | 0 / 0 / 0 | 3, two timed out |
| Claude | Codex | [#308](https://github.com/kuangche-james/uncharted-xo/pull/308) (#192) | `8fd7236809f4ef77db6baebea30561e00caa8010` | [Success](https://github.com/kuangche-james/uncharted-xo/runs/160927153171) | 0 / 0 / 0 | 1 |
| Claude | Antigravity | [#308](https://github.com/kuangche-james/uncharted-xo/pull/308) (#192) | `8fd7236809f4ef77db6baebea30561e00caa8010` | [Success](https://github.com/kuangche-james/uncharted-xo/runs/160927154929) | 0 / 0 / 0 | 1 |
| Antigravity | Codex | [#310](https://github.com/kuangche-james/uncharted-xo/pull/310) (#193) | `f9e909ffb42cdc1f196af7d8617b832fe7c34e01` | [Success](https://github.com/kuangche-james/uncharted-xo/runs/160935082943) | 0 / 0 / 0 | 1 |
| Antigravity | Claude | [#310](https://github.com/kuangche-james/uncharted-xo/pull/310) (#193) | `f9e909ffb42cdc1f196af7d8617b832fe7c34e01` | [Success](https://github.com/kuangche-james/uncharted-xo/runs/160935085463) | 0 / 0 / 0 | 1 |

A zero is what the result said, not proof that nothing was there. Codex's clean receipt says only "no major issues". Antigravity's [own comment on #308](https://github.com/kuangche-james/uncharted-xo/pull/308#issuecomment-8110322782) covers P0 to P2, and its zero for P3 comes from the result the owner submitted.

## Gaps for the owner

1. **One finding has no answer.** Claude's [P3 on #307](https://github.com/kuangche-james/uncharted-xo/pull/307#issuecomment-8109887491) says the Parking time is read with the process's locale. Nobody replied, no later commit addresses it and no verification was asked for. It is unverified. No code in `analytics/` calls `setlocale`, so it is a possible future problem, not a bug today.
2. **#307's self-review findings were never posted.** Its description names the reviews that ran, but no comment holds their findings, so [the archive](../../reviews/m5/pr-307.jsonl) has only Claude's.
3. **On #310 the last round wasn't blind.** The [self-review findings](https://github.com/kuangche-james/uncharted-xo/pull/310#issuecomment-8110553141) were posted at 03:11 UTC, after the reviews of `23418dd` and before those of the merge revision at 03:23. Codex can read the PR page, so it may have seen them. The Claude job can't.
4. **On #308 only procedure kept Antigravity blind.** It started at 02:51:21, 17 seconds after Codex posted [its result](https://github.com/kuangche-james/uncharted-xo/pull/308#issuecomment-8110205716) at 02:51:04. The archive's end time for Codex, 02:51:51, is when the job sealed it.
5. **#307's Antigravity result seems to come from an earlier attempt.** Attempt 2 timed out at 02:29:11. The owner [posted a review](https://github.com/kuangche-james/uncharted-xo/pull/307#issuecomment-8109831208) 12 seconds later, too late to count, with the same result that attempt 3 submitted at 02:32:07. The revision is the same, and the evidence is the owner's word.
6. **#310's description is out of date.** It still names `23418dd` as the revision Codex and Claude reviewed.

## From assignment to outcome

Times are UTC on 2026-12-27.

| PR | What happened |
| --- | --- |
| #307 | Assigned 01:28 at its only reviewed head. Claude: started 01:56, done 01:57, sealed until 02:32. Antigravity: started 01:56 (timed out), 02:13 (timed out) and 02:30 (completed). Both released 02:32, merged 02:45. |
| #308 | Assigned 02:04 at `864e898`, never started there. Merging `main` cancelled both checks at 02:47 and made new ones. Codex: 02:49 to 02:51. Antigravity: 02:51 to 03:00. Merged 03:02. |
| #310 | Assigned 02:23 at `23418dd`. Both reviewed it, clean, by 02:27. Merging `main` made both stale, and both reviewed `f9e909f` again, clean, from 03:23 to 03:25. Merged 03:32. |

- **Attempts:** the archives hold every attempt ID, full revision, trigger and receipt: [#307](../../reviews/m5/pr-307.attempts.jsonl), [#308](../../reviews/m5/pr-308.attempts.jsonl) and [#310](../../reviews/m5/pr-310.attempts.jsonl). The older heads are `864e8989c65ab9d49033f7909adf01e8277f372e` (#308) and `23418dd6934989f31e137a9e4904ee1f3ca2605c` (#310).
- **Scope of the reviews:** the Claude job gets the whole diff each time, without `docs/reviews/`, so its second review of #310 was a full rerun. The scope of Codex's second review is unknown. Antigravity's were first reviews. No review was asked to check a single finding.
- **Notifications:** every push and start was picked up. Whether someone had to watch a PR by hand is not recorded.
- **Duplicates and missed follow-ups:** no attempt was counted twice. The one missed follow-up is gap 1.

## Counts for #244

The definitions are in [#225](https://github.com/kuangche-james/uncharted-xo/issues/225). **Policy version:** `tools/review-checks/` and `claude.yml` at [`3e027e8`](https://github.com/kuangche-james/uncharted-xo/commit/3e027e8), for all three PRs. [#314](https://github.com/kuangche-james/uncharted-xo/pull/314), which lets Antigravity submit its own result, came after them.

| Measure | #307 | #308 | #310 | Total |
| --- | --- | --- | --- | --- |
| Reviews the owner started | 4 | 2 | 4 | 10 |
| Failed starts | 0 | 0 | 0 | 0 |
| Follow-up prompts, reassignments, quota interventions, escalations on the PR | 0 | 0 | 0 | 0 |
| Session recoveries, and prompts typed inside a session | unknown | unknown | unknown | unknown |
| Results the owner handed in, one of them too late | 2 | 1 | 0 | 3 |
| Required assignments started, on the merge revision | 2 of 2 | 2 of 2 | 2 of 2 | 6 of 6 |
| Required assignments completed, on the merge revision | 2 of 2 | 2 of 2 | 2 of 2 | 6 of 6 |
| Lifecycle complete (every finding has a disposition) | 1 of 2 | 2 of 2 | 2 of 2 | 5 of 6 |
| Attempts that timed out | 2 of 4 | 0 of 2 | 0 of 4 | 2 of 10 |
| Attempts made stale by a push | 0 of 4 | 0 of 2 | 2 of 4 | 2 of 10 |
| Checks cancelled before any start | 0 | 2 | 0 | 2 |
| Results that came too late | 1 | 0 | 0 | 1 |
| Findings that needed verification: with a request / an automatic request / an outcome | 0 / 0 / 0 of 1 | none | none | 0 / 0 / 0 of 1 |

- **Interventions per PR:** at least 13 known events (10 starts and 3 hand-ins) on 3 PRs, so 4.3. What happened inside sessions is not in it.
- **Failure and recovery:** the only failures were Antigravity's two timeouts on #307. The owner recovered by starting a third attempt.
- **Quota:** no attempt ended for lack of quota. What was left is unknown, because no provider shows it on the PR. Only Claude's records state a subscription basis (`included`) and tokens:

| Claude review | Input tokens | Cached | Output |
| --- | --- | --- | --- |
| #307 at `5505b8d` | 215,668 | 170,617 | 2,009 |
| #310 at `23418dd` | 50,953 | 43,432 | 404 |
| #310 at `f9e909f` | 50,976 | 36,383 | 519 |

- **Shared and unique detections:** both reviewers read the same revision four times (#307, #308, #310 twice). They confirmed no defect, so there is nothing shared, unique or missed to compare, and every rate is undefined. Claude's P3 is unique and unconfirmed.
- **Missed Majors:** none is known. A clean result doesn't prove there was none.
- **Authorship:** GitHub's commits confirm Claude as author of #308. Codex on #307 and Antigravity on #310 are declared only.

## Provider Capability Matrix

"Documented" is what the provider says, read on 2026-12-27. "Observed" is what this repository shows. [#288](https://github.com/kuangche-james/uncharted-xo/issues/288#issuecomment-8086862731) has the first supervised reviews, and [`tools/cloud/README.md`](../../../tools/cloud/README.md#each-platform) (#231) the session checks. OpenAI's and Google's pages were read only through search extracts.

| Capability | Codex | Claude Code | Antigravity |
| --- | --- | --- | --- |
| First start | **Observed:** the owner's `@codex review` comment | **Observed:** the owner's `@claude review` comment starts a GitHub Actions job | **Observed:** the owner's `/start-review`, then a session by hand |
| GitHub App | **Observed:** posts its receipt through its own app | **Observed:** the Actions job reviews, and the publisher posts | **Observed:** [posts through its app](https://github.com/kuangche-james/uncharted-xo/pull/308#issuecomment-8110322782) in the owner's name |
| Reacts to PR events | **Documented:** [automatic reviews](https://developers.openai.com/codex/integrations/github) when a PR opens. Not used here | **Documented:** [any workflow event](https://code.claude.com/docs/en/github-actions), and [auto-fix](https://code.claude.com/docs/en/claude-code-on-the-web#auto-fix-pull-requests) in cloud sessions. Not used for reviews | Unverified: no documentation found |
| Returns to the original session | Unverified | **Documented:** [a message to an existing cloud session](https://code.claude.com/docs/en/claude-code-on-the-web). The Actions job starts fresh each time | Unverified |
| Follows up by itself | **Documented:** only on request (`@codex fix it`) | Not in the review job. **Documented:** auto-fix in cloud sessions | Unverified |
| Incremental review | Unverified: not documented | Not in the review job, which reads the whole diff | **Observed:** a [follow-up from `c613ade`](https://github.com/kuangche-james/uncharted-xo/pull/304#issuecomment-8095010150) on #304, by hand |
| Checks one finding again | Unverified | Unsupported by the review job | **Observed:** [five fixes on #291](https://github.com/kuangche-james/uncharted-xo/pull/291#issuecomment-8085900778), by hand |
| Started by a program | Unverified: a request from a bot is untested (#288) | **Documented:** workflow events and `claude --cloud`. Policy leaves the start to the owner | Unverified |
| Shows quota | **Documented:** a usage dashboard. Nothing on the PR | Tokens in the job's log. Nothing about what is left | Unverified |
| Failure and recovery | **Observed** on these PRs: no failure | **Observed** on these PRs: no failure | **Observed:** two timeouts, recovered by a new start |
| Finding levels | **Documented:** only P0 and P1 on GitHub. **Observed:** also P2, 12 times up to #316 | P0 to P3, set by the prompt | P0 to P3, set by the prompt |

A session ID in a record doesn't show that the session can be resumed.

### How independent each route is

| Route | Kept apart by technique | Kept apart by procedure only |
| --- | --- | --- |
| Claude in GitHub Actions | Yes. It gets the guidelines and the plain files of the head, no PR text, and only Read, Grep and Glob | |
| Codex on GitHub | | It can probably read the PR's comments. The owner has to start it before anything else is posted |
| Antigravity or another signed-in session | | It can open whatever the session can. The prompt tells it not to read the discussion |

## Review Skill Inventory

The version of a vendored skill is the commit in its `SOURCE` file. The self-reviews ran on the author's own model, which each PR's AI Disclosure names. The independent reviews follow `AGENTS.md` § Review guidelines from `main`, at `3e027e8`. Claude also gets the prompt in `claude.yml`, and an Antigravity session the one the owner gives it, whose version isn't recorded.

| Approach | From | Version | Kind | Scope |
| --- | --- | --- | --- | --- |
| `code-review` | Matt Pocock | `6634aff` | Self-review | Standards and spec |
| `code-review-and-quality` | Addy Osmani | `57d90c8` | Self-review | Five quality axes |
| `security-and-hardening` | Addy Osmani | `57d90c8` | Self-review | Security, on some PRs |
| `thermo-nuclear-review` | Cursor | `ddb8f8d` | Self-review | Bugs, breakage, security |
| `ponytail-review` | Ponytail | `c018488` | Self-review, in a fresh sub-agent | Correctness, safety, load, tests and needless code |
| `ponytail-audit` | Ponytail | `c018488` | Milestone audit | Whole repository |
| `docs/agents/failure-path-check.md` | This repository | Git history | Self-review, in a fresh sub-agent | Failure paths |
| Codex review on GitHub | OpenAI | Model unknown | Independent | The PR |
| Claude Code Action | Anthropic | Action `bbf0250` (v1.0.298), `claude-sonnet-5-5` | Independent | The whole diff |
| Antigravity session | Google | Model unknown | Independent | The PR |

A self-review by a fresh sub-agent is still the author's own review, because the same provider wrote the change.

## Limits

- The audit trusts the text of the checks, which only workflows from `main` write. It doesn't prove what a reviewer read.
- After 2027-03-27 the artifacts expire and the archive can no longer be compared with them.
- It reads the current PR description. A later change to the disclosure changes the author it reports.
