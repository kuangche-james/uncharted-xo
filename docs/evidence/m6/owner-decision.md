# Owner Decision walkthroughs

Dry runs for [#374](https://github.com/kuangche-james/uncharted-xo/issues/374) using [SDLC steps 5–8](../../agents/sdlc.md#per-issue-steps). PRs, IDs, results and conversations below are fictional. Each text block shows the complete expected squash message.

## Code PR 9001

**Draft.** Codex opens `fix(analytics): bound slow feed downloads` with the references and first three disclosure fields below. Credit only Codex for implementation, report no human verification yet and mark CI pending. Reviews lists the self-reviews by name only. Drafts get no assignment. Marking this Python change ready assigns Claude. The owner starts the review.

**Reconcile.** At `aaaaaaa`, CI passes but Claude's review is sealed. Keep the self-review findings private. After release, a body-only P3 naming nit (`pr9001-4`) still needs a reply and the self-review comment is missing. Reply to the P1 with the timeout test and leave it open for the owner. Answer the P3 once, post the held rows in the [archive format](../../reviews/README.md#archive-prs), then check both on GitHub. Refresh the review lines and disclosure with reviews and manual checks as they occur. A released P1 can make the advisory review check red even when CI is green.

**First card.** Show the PR link, head, results, remaining risk and current preview. Two defects need decisions.

> **Was the missing deadline a real bug?** `pr9001-1` and `pr9001-2` cover the same Major. Both self-reviews found a stalled feed could delay all captures. The test hung before the fix and now reaches fallback. The deadline was fixed before opening the PR. I recommend agreeing with **real code bug**. A slow but healthy feed can now use older data.
>
> Agree · Disagree · Request more evidence · Request changes · Discuss · Defer

The owner agrees. The next card covers Claude’s P1, `pr9001-3`. The agent rejected it as speculative because a timeout test retained the last snapshot. The owner defers, then selects **Hold** on the final card. No merge.

**Private handoff.** PR 9001 at `aaaaaaa`. IDs 1 and 2 agreed real code bug, fixed, deadline test. ID 3 deferred, speculative, timeout test and Claude’s review. Keep the preview with the note. Next, revisit ID 3.

**Resume and discuss.** A description edit added a test result. Refresh the preview even though the SHA is unchanged. Keep the answer for IDs 1 and 2. If that part of the note is missing and no explicit answer survives, leave those verdicts with the agent and ask again.

> **Do you agree with keeping ID 3 speculative?** I recommend that verdict for now. The test preserved the snapshot, but it only exercised a connection timeout. A read timeout might behave differently. Testing that path costs another run and would settle the risk of losing data.
>
> Agree · Disagree · Request more evidence · Request changes · Discuss · Defer

The owner chooses **Discuss**, asks about a partial response, then requests evidence. The agent reproduces a read timeout after one chunk and shows the empty cache. The agent recommends **real code bug** instead. The owner explicitly agrees with the revised verdict and requests a fix.

**Follow through.** Preserve the cache, rerun the regression test, verification and applicable self-reviews, push `bbbbbbb` and update the PR. The previous review is stale. Flag it to the owner and withhold readiness. The owner starts Claude again. After release, check CI, replies, review summaries and the new preview. Only ID 3 has changed evidence. Show the new passing test and reconfirm that decision.

```text
fix(analytics): bound slow feed downloads (#9001)

## Summary

Bound each download and retain the last snapshot on a read timeout.
Other feeds can finish while a slow feed serves older data.

Closes #9000
Fixes BUI-9000

## Verification

Fast checks and analytics CI passed, including partial-response recovery.
Arch checks skipped locally because the HUD and setup did not change.

## Reviews

- thermo-nuclear-review found the missing deadline, shared with code-review.
- code-review also found the deadline bug, with no unique finding.
- security-and-hardening found no issues.
- failure-path-check found no issues.
- ponytail-review found no issues.
- Claude alone found the cache loss in round 1.
- Claude found no new issues in round 2.

## AI Disclosure

- **Primary author:** codex
- **Contributors:** none
- **Execution environment:** cloud_session
- **AI-assisted:** Codex (GPT-6) implemented the change. Claude (Opus 4.6) reviewed it.
- **Human review & verification:** Owner inspected the timeout test results.
```

**Final card.** “PR 9001 at `bbbbbbb` passed CI and Claude’s review. Both bugs are fixed and agreed. Slow feeds can still serve older data. No decisions remain. Are you ready to merge the preview above?” Offer **Ready for me to merge / Request changes / Hold / Discuss**. The owner merges.

**Step 8.** Archive IDs 1–3 as `real code bug`, `verdict_by: "owner"`, `resolution: "fixed"`. ID 2 points to ID 1 via `same_as`. Keep ID 4 as `nit`, `verdict_by: "agent"`, `resolution: "answered"`. Had the owner left ID 3 unanswered, its verdict would stay with the agent even after a readiness answer.

## Docs-only archive PR 9002

**Draft to ready.** Use the title below without the number. Only `docs/reviews/m6/pr-9001.jsonl` and its attempts file change. The archive closes no issue, so omit closing references. Replace pending verification with results. With no added reviewer, assignment is skipped. The owner reviews these records. An archive PR gets no review record of its own.

```text
docs(reviews): archive the timeout reviews (#9002)

## Summary

Record the two timeout defects and the review attempts for PR 9001.
The duplicate deadline reports count as one defect.

## Verification

Archive audit and CI passed. Fast checks selected no suites for these paths.

## Reviews

Owner checked three owner verdicts, one agent verdict and the duplicate link.

## AI Disclosure

- **Primary author:** codex
- **Contributors:** none
- **Execution environment:** cloud_session
- **AI-assisted:** Codex (GPT-6) prepared the archive.
- **Human review & verification:** Owner compared all four rows with the review comments.
```

**Chat fallback.** Show the PR link and preview. With no Majors or other judgment calls, ask just the final question in chat and wait for a reply.

> PR 9002 at `ccccccc` passed CI. Review assignment was skipped. No outstanding decisions or known remaining risks. Are you ready to merge?
>
> Ready for me to merge · Request changes · Hold · Discuss · Reply in your own words

## Verification scope

The walkthroughs simulate the choices and state changes. I checked both bodies with `authorship` and the ready PRs with `assign` in [assign.py](../../../tools/review-checks/assign.py) using the offline GitHub fixture. Both parsed as Codex with no contributors. Code got a waiting Claude check and the archive got a skipped assignment. Native card rendering, cross-session storage, client overrides and a live merge are outside these dry runs.
