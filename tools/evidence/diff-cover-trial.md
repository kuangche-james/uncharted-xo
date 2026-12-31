# Diff-cover follow-up trial

[Issue #341](https://github.com/kuangche-james/uncharted-xo/issues/341) asks two things: what a second look adds to a PR's original review, and whether naming the changed lines that no test ran makes that second look better. It is advisory. It adds no check, blocks no merge and starts no session by itself. [Demonstration](../../docs/evidence/m6/diff-cover-trial.md)

[diff_cover_trial.py](diff_cover_trial.py) has three commands. All work offline, and each exits 1 without an answer when it can't give one. For the current intake, use the [snapshot index](../../docs/reviews/m6/diff-cover-trial/README.md). The report example here reproduces the five-PR M6 handoff.

```sh
python3 -B tools/evidence/diff_cover_trial.py check HEAD TESTED coverage.xml > check.json
python3 -B tools/evidence/diff_cover_trial.py draw PULL_REQUEST COMMENT_ID check.json
python3 -B tools/evidence/diff_cover_trial.py report docs/reviews/m6/diff-cover-trial/cohort-v3.json
```

## Which PRs

The trial is active once the PR that added this page has merged. `activated_at` is that merge time. Every PR that changes `analytics/src/analytics/*.py` is enrolled at its first ready head with such a change, in that order, until there are 20. Drafts wait until they are ready. A clean report, a missing one, an unfinished review and a withdrawn PR all keep their place. No PR is replaced or enrolled twice.

## Steps for one PR

The agent that drives the PR does all of this, except where the owner is named.

1. **Save the coverage report within a day.** GitHub deletes the artifact `coverage-<tested SHA>` after that. Take the head and the run from the `Analytics CI` run on the enrolled head, and the tested SHA from the artifact's name. Fetch that commit, then run `check`. Keep the XML (`gzip -9n`), `check.json` and the entry outside the branch, and show the misses to nobody before step 2 is done.
2. **Freeze the original reviews.** Wait until every assigned review of that head is released ([SDLC step 6](../../docs/agents/sdlc.md#per-issue-steps)), before any fix. An unfinished review, or a reviewer who saw the coverage early, ends the PR's trial here: record it.
3. **Ask the owner,** only if `check` says `misses`. The owner answers with one PR comment that names one of the PR's assigned reviewers, never an author: `Diff-cover follow-up: accept, reviewer antigravity` or `Diff-cover follow-up: decline`. Don't say what was missed.
4. **Draw.** Run `draw` with the ID of that first answer. Group A gets the prompt. Group B gets the same prompt and the missed lines, never the percentage. The group follows from the two numbers, so anyone can repeat the draw, and GitHub assigns the ID, so nobody can choose the group. A later comment never redraws it. Write the comment ID and the group into the entry before the session starts.
5. **The owner starts the session** with the printed prompt, in a fresh read-only checkout of the tested commit, on an included subscription, with the model and effort that reviewer used for the original review. Record them in `model`. A session that fails stays in its group.
6. **Save the answer** apart from the review receipts. Each requested test or claimed defect is a finding. An answer that no test is needed leaves `findings` empty. Don't delay the merge for it.
7. **Judge each finding** in a session that isn't told the group, against every step-4 finding and every original review of that head. The same behavior is a duplicate: put the earlier finding's ID in `same_as`. A defect counts only with a test that fails on the original revision and passes after the fix. Then fix, answer or file it as in SDLC step 6.
8. **Test the test.** For each behavior with a new test, write down one plausible regression and the failure it should cause. Then, in a throwaway offline checkout, run the four steps below and discard it.

| Run | Field | Shows new protection when |
| --- | --- | --- |
| Correct code, all tests | `correct` | `pass` |
| Changed code, without the new test | `existing` | `pass`. If it fails, the old tests already covered it. |
| Changed code, with the new test | `with_new`, `intended_reason` | `fail`, for the reason written down |
| Code restored, all tests | `restored` | `pass` |

## The cohort

Use [cohort v3](../../docs/reviews/m6/diff-cover-trial/cohort-v3.json) for the M7 handoff. The [v2 snapshot](../../docs/reviews/m6/diff-cover-trial/cohort.json) stays at its original path because the saved [Promptfoo replay](../../docs/evidence/m6/promptfoo.md) checks its digest. Keep each coverage report alongside the cohort as `pr-<n>.xml.gz`. GitHub's copy expires after a day. In the next [batch archive PR](../../docs/reviews/README.md#archive-prs), copy the current intake to `cohort-v<N>.json` with the next version number (v4 after v3). Set `version` to that number and keep all previous enrollments. In that same archive PR, update the link and report command in the snapshot index beside the files. The test runs every snapshot and checks that the index names the latest version. The M6 example above stays at v3.

[The example](examples/diff-cover/cohort.json) shows a filled one. Only the coverage of #156 and #307 and the mutation run of #307 are real, as each `note` says, and none of it counts.

Each PR has every field below. `null` means unknown or not applicable.

| Field | Value |
| --- | --- |
| `pull_request`, `enrolled_at`, `state`, `author`, `policy`, `run_id` | `state` is `open`, `merged` or `closed` (withdrawn). `policy` is the review rule in force, such as `ADR-0007`. |
| `reviews` | One per assigned original review: `reviewer`, `status`, `reference`. Its attempts are in `pr-<n>.attempts.jsonl`. |
| `hints_seen_early` | Whether an original reviewer saw the coverage first |
| `coverage` | What `check` printed. If no merge was tested, `status` is `unavailable` and `tested` is `null`. |
| `follow_up` | `null` until the owner answers. `decision` and `comment_id`, then for an accepted one `reviewer`, `group`, `model`, `prompt_version`, `hints_shown` (what the reviewer really saw), `status`, `invocations` and `reference` |
| `findings` | `behavior` names what is at risk, so two reports of it count once. `verdict` is `confirmed defect`, `real test gap`, `no test warranted`, `hallucinated` or `unknown`. `test.revision` is the commit that adds the test, and `test.merged_in` the PR that merged it. |
| `extra_pushes`, `note` | Pushes made because of the follow-up, and one line of explanation |

`report` prints no counts while anything in the file is wrong, because a dropped PR would change every rate. It names each problem it finds; the rules between fields come after an entry's own fields are right. It works out groups, credit and mutation results itself.

- One `behavior` counts once per group. If any finding about it in a PR is a duplicate, that PR gets no credit for it.
- **Of assigned** counts a failed or unjudged follow-up as no gain. **Of known outcomes** leaves it out. Read both. For protection, an open gap or a new test without a decisive mutation run is a missing outcome.
- A broken baseline keeps its assignment and earns no credit.
- A follow-up shown the wrong material stays in its group and is counted under **Not shown as assigned**.
- A mutation proves protection at most, never a defect. Its revision must match `test.revision` when recorded, otherwise `coverage.tested` (the tested merge). A mismatch counts as an invalid run and leaves protection unknown unless another run settles it.
- The owner's time is never recorded.

[#269](https://github.com/kuangche-james/uncharted-xo/issues/269) decides what to do with the result. An unfinished trial carries on after M6.

## Limits

- `check` repeats CI's count, because GitHub shows a job's summary only to signed-in users. It compares the merge's head and the statement lines of each changed file. A report of other code with the same lines would pass, so take the XML from the artifact whose name is the tested SHA.
- `check` compares with the commit that the tested merge was made on. CI's summary can start from an older one if `main` moved just then, and shows more lines.
- Coverage counts a statement at its first line, and code that runs only in another process looks untested ([M5 evaluation](../../docs/evidence/m5/pr-analysis.md)).
- Each PR is its own coin toss, so that a draw needs no other PR's record. The groups can end up uneven.
- `report` can't see a PR that was never enrolled, or whether a reference is real.
- Change neither the prompt nor `prompt_version` (now 1) during the trial.
