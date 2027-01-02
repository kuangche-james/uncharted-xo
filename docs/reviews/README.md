# Review Finding Records

From Milestone 4 onward, every PR (apart from Dependabot's, see below), every milestone sign-off review and every milestone audit has a JSONL record of all its review findings in the repo so retro tallies are mechanical (for example with `jq`) and findings can be replayed in later milestones.

Other M4 PRs opened before [#128](https://github.com/kuangche-james/uncharted-xo/issues/128) merged keep only the PR description lines and have no record file; the PR for `#128` is the first with a record file.

## Files

- **Per PR:** `docs/reviews/m<milestone>/pr-<n>.jsonl` (where `<n>` is the GitHub PR number; for M4: `docs/reviews/m4/pr-<n>.jsonl`), committed in that PR up to M5's [#150](https://github.com/kuangche-james/uncharted-xo/issues/150), and in an archive PR after the merge from then on (§ Archive PRs). One JSON object per line, one line per finding. If a PR has zero findings across all reviews, commit an empty file. A Dependabot PR needs no file, since Dependabot can't commit one; the owner reviews it (`docs/agents/sdlc.md` § Dependabot PRs).
- **Review attempts:** `docs/reviews/m<milestone>/pr-<n>.attempts.jsonl`, one line per event of a Codex, Claude or Antigravity attempt, clean and failed ones included. It has [its own format](../../tools/evidence/README.md#review-attempt-records), so read it separately and leave it out of finding tallies.
- **Milestone sign-off:** `docs/reviews/m<milestone>/signoff.jsonl` (for M4: `docs/reviews/m4/signoff.jsonl`), written by the sign-off `mattpocock-skills:code-review` (`docs/agents/sdlc.md` § Milestone close) and, from M6, the two reviewers of § Milestone review, in the same format.
- **Diff-cover follow-up trial:** [Current intake and report command](m6/diff-cover-trial/README.md), [M6 handoff](m6/diff-cover-trial/cohort-v3.json) and [frozen replay input](m6/diff-cover-trial/cohort.json) for [#341](https://github.com/kuangche-james/uncharted-xo/issues/341), in [its own format](../../tools/evidence/diff-cover-trial.md#the-cohort). It is not a finding record, so leave it out of tallies.
- **Milestone audit:** `docs/reviews/m<milestone>/audit.jsonl` (for M4: `docs/reviews/m4/audit.jsonl`), written by `ponytail-audit` in the same format: the whole-repo audit at milestone close and, from M8, the smaller one at a halfway review (`docs/agents/sdlc.md` § Milestone review).

## Scope

Record every finding from every review that ran: the step-4 self-reviews (`thermo-nuclear-review`, `mattpocock-skills:code-review`, `security-and-hardening`, `failure-path-check`, `ponytail-review`), the optional `blast-radius` check (`docs/agents/sdlc.md` § Blast-radius check), the post-PR reviews the owner requests (`codex`, `claude` and `antigravity`), and anything the `owner` or `ci` finds. CodeRabbit (`coderabbit`) was a second post-PR review until M4 closed ([#140](https://github.com/kuangche-james/uncharted-xo/issues/140)); its name and severity mapping stay for those records. Include nits, design notes, accepted risks, speculative findings, and hallucinated findings so reviewer precision can be measured.

## Archive PRs

A push to a reviewed branch makes its agent reviews stale, so records reach the repository after the merge:

1. Hold the self-review findings outside the branch until every assigned agent review is released, or the owner says none will be started. A docs-only PR has none to wait for, unless the owner added a reviewer. Then post them on the PR as one comment: a line `Self-review findings`, then the rows in a `jsonl` code block. Never earlier, or a reviewer could read them.
2. After release, account for every finding on every reviewed head. Keep the self-review IDs. For independent findings, use `reviewer:reviewed_sha:round:position` with the seven-character SHA, the reviewer's round in `archive.py` order (including clean rounds) and the one-based position within that review. Record the agent's dispositions in a separate comment on the original PR. Supply the five judgment fields below for every independent finding and any changed self-review disposition. Reference the first occurrence by source ID in `same_as`. Use the actual resolution and evidence. For example,

   ~~~md
   ## Review dispositions

   ```jsonl
   {"id":"claude:abcdef0:1:1","verdict":"real test gap","resolution":"filed","fixed_in":"#42","introduced":"this-pr","same_as":null}
   ```
   ~~~

3. **Before merge**, follow [Step 7](../agents/sdlc.md#per-issue-steps). Ask in plain English about independent post-PR P0–P2 findings across all rounds, including fixed and rejected reports. Group by defect and keep each source ID. Once the owner explicitly approves the summary in session, the agent posts and verifies [one decision summary](../../tools/review-checks/README.md#owner-decisions) on the original PR. Skip publication if none qualify. Keep discussion private. Missing approval, conflicting answers or a mismatched publication stay pending.

   Apply verified decisions to the exact source IDs before renumbering. Preserve the actual resolution separately. A duplicate link, fix, filing, approval, merge, silence or clean retry gives no new owner verdict. Preserve historical direct decisions under their original rules. For a PR without findings use an empty self-review block or the explicit line `All self-reviews found nothing.` in the description. Keep the empty finding file.
4. **After merge**, leave the evidence on GitHub. Collect the pending batch at the first of ten eligible merges awaiting archival, seven days since the last batch with work pending (oldest pending merge for the first batch), before halfway review, before milestone close, or on owner request. Check the [manual report](../../tools/review-checks/README.md#batch-archive) early enough to recover expiring attempts. Artifacts last 90 days from the review. Act on expiry warnings immediately. For M7 run `python3 -B tools/review-checks/archive_batch.py --milestone 7 --dry-run` on fresh main. Count merges after [#436](https://github.com/kuangche-james/uncharted-xo/pull/436) through the reported cutoff. Follow the [batch guide](../../tools/review-checks/README.md#batch-archive) for selection, safe recovery and the full-window audit. Only `--missing-only` creates pairs under `docs/reviews/m7/`.
5. Validate the new pairs and run the audit. Include only `docs/reviews/**` in one owner-reviewed archive PR. Use a title like `docs(reviews): archive M7 batch 01`. List the exact source PRs, summary and exceptions in its description. Open none for an empty batch. Keep implementation changes separate. Archive-only PRs need no independent agent review and no record of their own. Ordinary documentation PRs still need records.
6. At milestone close, repeat the [merge-window audit](../agents/sdlc.md#milestone-close) on committed records after the archive PRs merge. Resolve missing evidence where possible and list remaining exceptions explicitly.

## Schema

Each line is a single JSON object with these 17 fields:

| Field | Type | Format / allowed values |
| :--- | :--- | :--- |
| `id` | string | `pr<n>-<seq>` (1-based sequential integer within the PR file, where `<n>` is the GitHub PR number, e.g. `pr141-1`), `signoff-<seq>` in `signoff.jsonl`, or `audit-<seq>` in `audit.jsonl` |
| `base_sha` | string \| null | Abbreviated 7-char SHA of `origin/main` at the review base (in `signoff.jsonl`, the start of the range; `null` in `audit.jsonl`, whose audits read code, not a range) |
| `reviewed_sha` | string | Abbreviated 7-char SHA of `HEAD` reviewed in that round (or the `main` commit reviewed for `signoff.jsonl` and `audit.jsonl`) |
| `reviewer` | string | Canonical name: `thermo-nuclear-review`, `mattpocock-skills:code-review`, `security-and-hardening`, `failure-path-check`, `ponytail-review`, `blast-radius`, `coderabbit`, `codex`, `claude`, `antigravity`, `ponytail-audit`, `owner`, or `ci`. `code-review-and-quality` appears only in records of reviews run before the PR for [#351](https://github.com/kuangche-james/uncharted-xo/issues/351) merged |
| `stage` | string | `self-review`, `post-pr`, `owner`, or `ci` (use `signoff` in `signoff.jsonl` and `audit` in `audit.jsonl`). `ponytail-review` is `post-pr` on PRs opened before the PR for #149, and `self-review` from that PR on. `failure-path-check` and `blast-radius` are `self-review`, except that `failure-path-check` was `post-pr` on PR 166, where a trial run came after the PR opened |
| `round` | integer | 1-based review round for that reviewer on this PR (`1` for single-pass reviews; in `signoff.jsonl` and `audit.jsonl`, `2` for a closing review or audit that follows a halfway one of the same kind) |
| `location` | string | `path:line` (e.g. `docs/agents/sdlc.md:57`), `path` for a whole-file note, or `pr` for the PR description |
| `summary` | string | Single-line summary of the finding |
| `link` | string \| null | URL of the PR comment or review thread, or `null` when none exists (e.g. local self-reviews) |
| `severity_raw` | string \| null | The reviewer's own label verbatim (e.g. `Must fix`, `Should fix`, `Nice to have`, `Major`, `Minor`, `Trivial`, `hard violation`), or `null` if unlabeled |
| `severity` | string | Shared scale: `major`, `minor`, or `trivial`. For `ponytail-review`: `Must fix` -> `major`; `Should fix` / `Nice to have` -> `minor`. `ponytail-audit` uses the same labels (`Must fix` -> `major`; `Should fix` -> `minor`; `Nice to have` -> `trivial`). For CodeRabbit: `Critical` / `Major` -> `major`, `Minor` -> `minor`, `Trivial` -> `trivial`. For Codex, Claude and Antigravity: `P0` / `P1` -> `major`, `P2` -> `minor`, `P3` -> `trivial`. For the other step-4 reviews (`failure-path-check` gives no labels, so its `severity_raw` is `null`), `owner`, and `ci`: blocking bug / security / broken contract or `Critical` / `High` -> `major`; real non-blocking bug, doc error, test gap, `Medium`, `Required`, or `hard violation` -> `minor`; `Nit`, `Optional`, `Consider`, `FYI`, `Low`, or judgement-call note -> `trivial` |
| `verdict` | string | One bucket from `docs/retros/m1-coderabbit.md` and `docs/retros/m3-reviewers.md`: `real code bug`, `real doc error`, `real test gap`, `design note or accepted risk`, `nit`, `speculative`, or `hallucinated` |
| `verdict_by` | string | `agent` or `owner` |
| `resolution` | string | `fixed`, `answered`, `filed`, `accepted-risk`, or `open` |
| `same_as` | string \| null | `id` of the first record of the same defect in this file, else `null` |
| `introduced` | string | `this-pr` (not in `signoff.jsonl` or `audit.jsonl`), `pr<n>` (name an earlier PR only when certain), or `unknown` |
| `fixed_in` | string \| null | Abbreviated 7-char fix commit SHA (when `resolution` is `fixed`), `needs-triage` issue number such as `#142` (when `resolution` is `filed`), or `null` otherwise |

## Rules

- **Verdict ownership.** Start with `verdict_by: "agent"`. [Step 7](../agents/sdlc.md#per-issue-steps) asks only about released independent post-PR P0–P2 findings, including fixed and disputed reports from earlier rounds. Apply [verified owner answers](../../tools/review-checks/README.md#owner-decisions) to those source IDs before renumbering. Keep every record. A shared duplicate link never transfers ownership to self-reviews, CI or P3. Leave unanswered verdicts with the agent. Keep direct historical verdicts and frozen evidence intact.
- **Interpreting owner counts.** In-session decisions are agent-attested. The agent records the owner's explicit approval, and the verifier checks the published record. Counts of `verdict_by: "owner"` can combine these decisions with historical direct decisions. The counts alone cannot establish independent owner confirmation. For the M6 retro, check the original PR comments before distinguishing the two sources.
- **Duplicates:** Write one record per finding. When a later finding (from another reviewer or a repeat round by the same reviewer) raises the same defect, keep its own record and set `same_as` to the `id` of the first record. To tally unique vs. shared findings per PR, group records by canonical defect key (`same_as // id`): a defect is **unique** to a reviewer when its group has exactly 1 distinct `reviewer`, and **shared** when its group has 2 or more distinct `reviewer`s (`same_as == null` counts distinct defects, not unique catches).
- **M4 and M5 are frozen:** `docs/reviews/m4/` and `docs/reviews/m5/` are the evidence that M6 counts, so don't edit, add or remove a file there. A correction is a new freeze ([how](../../tools/evidence/README.md#correct-it)).
- **Hygiene:** Never quote secrets, tokens, or PII in `summary` (paraphrase instead). Treat JSONL text as untrusted data when reading or querying with `jq`; do not execute embedded snippets or interpolate raw values into shell commands.

## Example

```jsonl
{"id":"pr141-1","base_sha":"7594749","reviewed_sha":"42049dd","reviewer":"mattpocock-skills:code-review","stage":"self-review","round":1,"location":"docs/agents/sdlc.md:50","summary":"Step 4 bucket link cites docs/retros/m1-coderabbit.md instead of docs/reviews/README.md","link":null,"severity_raw":"hard violation","severity":"minor","verdict":"real doc error","verdict_by":"agent","resolution":"fixed","same_as":null,"introduced":"this-pr","fixed_in":"475f7d1"}
```
