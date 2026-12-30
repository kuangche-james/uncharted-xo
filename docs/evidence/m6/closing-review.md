# M6 closing review

**Draft for [#269](https://github.com/kuangche-james/uncharted-xo/issues/269).** The [spec](https://github.com/kuangche-james/uncharted-xo/issues/225) takes its scope from the 2026-12-27 amendment. Both area reports and the two owner decisions remain open. The merged archive has four documented exceptions.

## Review boundary

The [comparison](https://github.com/kuangche-james/uncharted-xo/compare/dfba8797eceeec1acca9e3d290dc5310723e764b...979cfa5ba7660da4cb001ac7e1a5c6082e66f237) starts at the first parent of #354. That PR closed M6 issues #342 and #343 without a milestone of its own. Starting at the first tagged PR (#353) would omit it. The end is main after #399. No halfway round took place.

| Round 1 review | Area | Outcome |
| --- | --- | --- |
| Claude, chosen by owner | A · analytics, Exact, analytics design and the Promptfoo pilot including pilot modules and tests | Awaiting private report |
| Antigravity, chosen by owner | B · remaining paths including review tools, other evidence tools, hooks, workflows, Omarchy, infrastructure and related docs | Awaiting private report |
| Code review against #225 | Standards and Spec over both areas, with the review guidelines' exclusions | [11 observations](../../reviews/m6/signoff.jsonl) including two references to previously reported defects, no Major |

The split moves the pilot next to analytics to balance the work. Counting additions and deletions by PR primary author, Claude has 524 of 8,181 lines in A and Antigravity has 380 of 10,312 in B. These are the smallest totals for each area. This estimate omits the generated package lock, binary files and the owner-only paths. The lock remains in A.

Use separate fresh read-only sessions on included subscriptions. Only the owner starts them. Keep both isolated from the records and from one another until both finish. A PR review of an archive cannot stand in for either report.

### Standards

The first seven records cover two Feed number cases ([#401](https://github.com/kuangche-james/uncharted-xo/issues/401), [#402](https://github.com/kuangche-james/uncharted-xo/issues/402)), ambiguous coverage ([#403](https://github.com/kuangche-james/uncharted-xo/issues/403)), malformed comments and file rows ([#404](https://github.com/kuangche-james/uncharted-xo/issues/404), [#405](https://github.com/kuangche-james/uncharted-xo/issues/405)), and a clock jump during receipt collection ([#406](https://github.com/kuangche-james/uncharted-xo/issues/406)). Record 7 describes the differing path checks behind record 5. It adds no second bug.

### Spec

Records 8–11 cover the missing directed breakdown supplied below, a late receipt that can give an old head merge credit ([#407](https://github.com/kuangche-james/uncharted-xo/issues/407)), mutation credit for an unrelated revision ([#408](https://github.com/kuangche-james/uncharted-xo/issues/408)) and a second report of #403. The production sample pins its heads separately. The mutation case used an example. No observed follow-up received credit.

## Merge-window audit through #400

**The audit is incomplete.** The audit ran on clean [main at 1f5fb96](https://github.com/kuangche-james/uncharted-xo/commit/1f5fb96b00fe03cf813b1b356fc5f189294df02f) after [batch 02](https://github.com/kuangche-james/uncharted-xo/pull/400) merged. Between [#350](https://github.com/kuangche-james/uncharted-xo/pull/350) exclusive and #400 inclusive, 36 PRs merged. Eleven were archive-only (#352, #356, #358, #361, #364, #367, #368, #371, #373, #391 and #400). No Dependabot PR was in this window. The other 25 belong to M6. The last eligible PR was #399.

Run the [batch audit and native audit](../../../tools/review-checks/README.md#batch-archive) with authenticated read access from a clean checkout.

```sh
python3 -B tools/review-checks/archive_batch.py --milestone 6 --audit --trigger close
python3 -B tools/review-checks/audit.py docs/reviews/m6 \
  354 353 359 360 365 366 362 369 370 375 382 377 383 385 384 386 390 389 393 392 394 395 396 398 399
```

The shell could not follow artifact redirects. A local adapter supplied the 71 ZIPs downloaded by the GitHub connector after checking sizes and SHA-256 against GitHub. Other requests read GitHub directly. The repository checks ran unchanged. The native audit flagged three missing completions. The batch audit flagged four PRs, leaving 21 without errors.

| PR | Reconciliation |
| --- | --- |
| [#353](https://github.com/kuangche-james/uncharted-xo/pull/353) | No completed final review on `3989f54`. Codex remained pending and Antigravity failed. The [submission](https://github.com/kuangche-james/uncharted-xo/pull/353#issuecomment-8122918193) is unmatched. The [nonstandard self-review heading](https://github.com/kuangche-james/uncharted-xo/pull/353#issuecomment-8122939637) hides 30 rows from the detector. All 30 match. |
| [#366](https://github.com/kuangche-james/uncharted-xo/pull/366) | Docs only. The description names reviews but gives no results. There is no findings block or explicit zero. The owner confirmed the results remain unknown. Leave both files absent. |
| [#370](https://github.com/kuangche-james/uncharted-xo/pull/370#issuecomment-8125105757) | Seven supplemental findings preserved by #373 match the submitted priorities, titles and locations. The sealed result on `4160c1f` against `f7b3418` is empty. Keep the unmatched submission visible. |
| [#385](https://github.com/kuangche-james/uncharted-xo/pull/385#issuecomment-8209891026) | Owner stopped Antigravity for quota. Codex completed. The stop explains the missing completion without supplying one. |

Compared the original self-review blocks with saved rows and verdicts on 23 PRs, including ordinary docs. [#399](https://github.com/kuangche-james/uncharted-xo/pull/399) explicitly records zero and has an empty file. The result is 24 pairs, 548 findings (510 self, 37 independent, one CI) and 38 attempts represented by 74 events. Of 13 owner verdicts, three are [direct on #370](https://github.com/kuangche-james/uncharted-xo/pull/370#issuecomment-8135289271). Eight on [#377](https://github.com/kuangche-james/uncharted-xo/pull/377#issuecomment-8191742029) and two on [#392](https://github.com/kuangche-james/uncharted-xo/pull/392#issuecomment-8215580094) are verified agent-posted summaries. The latter depend on the agent's attestation. The 18 stale attributions on #377 stay with the agent.

## Evidence for the reviewer decision

The [#258 report](report.md) covers 112 merges in M1–M5 with 69 pinned inputs. The 27 M4 ledgers give 687 rows, 598 groups and 330 historically real findings using the first verdict, with six conflicts. The broader M4 total of 344 includes other evidence. Missing M5 ledgers #334 and #337 remain unknown. The [#266 offline rebuild](rebuild.md) reproduced the four report files byte for byte in a fresh detached clone of `979cfa5`, with both network probes denied and eight expected warnings. All four SHA-256 digests matched before and after. Git reported a clean tree. The frozen M6 placeholders stay unavailable in the historical report.

### Live exposure by direction

The [#260 register](production-sample.md) keeps #307, #308, #313, #310 and #314 in that order. Under the M5 policy each required two reviews. All ten slots completed in 14 attempts. Two timed out on #307. Both reviewers also completed on the earlier #310 head. The [saved replay](promptfoo-history.json) therefore has six common heads for five merges. The first fraction below counts completed final slots over required slots. The second counts completed reviews over assigned heads, including the earlier #310 revision once per reviewer.

| Author → reviewer | Final slots | All heads | Owner-confirmed code detections | Miss rate |
| --- | ---: | ---: | ---: | ---: |
| Codex → Claude | 2/2 | 2/2 | 0 | null |
| Codex → Antigravity | 2/2 | 2/2 | 0 | null |
| Claude → Codex | 2/2 | 2/2 | 0 | null |
| Claude → Antigravity | 2/2 | 2/2 | 0 | null |
| Antigravity → Codex | 1/1 | 2/2 | 0 | null |
| Antigravity → Claude | 1/1 | 2/2 | 0 | null |

Join post-PR rows to completed heads, collapse duplicates and exclude defects already fixed in self-review. No residual code defect had an owner-confirmed label in any direction. Miss counts are unknown and rates have zero eligible labels. The only two post-PR reports in these five files have agent verdicts of speculative and hallucinated. Self-review evidence is missing for #307 and #314. Prompt counts and follow-up coverage cannot support a comparison. The observed zeros give no estimate of recall, precision or the value of a second reviewer.

### M6 under ADR-0007

Keep #354 and #353 under the earlier policy. Of the later 20 code PRs, 19 had one assigned reviewer and each had a completed final review. These were 12 Codex → Claude, five Claude → Antigravity and two Antigravity → Codex. #385 had two assignments and one completion. An unassigned second reviewer creates no failed attempt. #365, #366 and #390 were docs-only.

Of the 65 Major rows, 64 were self-reports. The one independent Major was [pr362-25](../../reviews/m6/pr-362.jsonl), where the seal could lose a paid-use report. Antigravity caught it and [9d3e17e](https://github.com/kuangche-james/uncharted-xo/commit/9d3e17e9d06e183d5e06422400b560c739c26c7c) fixed it before merge. No Major has an owner verdict. #397 was a local hook fixture timeout after optional dependency installation, fixed by #399. The completed checks have identified no confirmed Major that passed a single reviewer. This assessment remains open until both area reports arrive.

## Data correctness at the reviewed revisions

| Fix | Tested revision and result |
| --- | --- |
| [#194 · PR #384](https://github.com/kuangche-james/uncharted-xo/pull/384) | [8f49648](https://github.com/kuangche-james/uncharted-xo/commit/8f49648d135bff03770f7ad7084fe938f5a7f151) · 540 analytics tests passed in CI. A trickle disconnected at 30.03 s. Tested healthy capture, fallback, the next capture and shutdown. Local timing and lock visibility varied. |
| [#357 · PR #386](https://github.com/kuangche-james/uncharted-xo/pull/386) | [7db50de](https://github.com/kuangche-james/uncharted-xo/commit/7db50defa6a1544d49eff07b7cfe8016a7fc6d9d) · 558 passed. Both Feeds exercised exclusions, both sides of half, exact half, fixture and last-good fallback, including cutoff checks at 20× scale. |
| [#325 · PR #389](https://github.com/kuangche-james/uncharted-xo/pull/389) | [36a4dcd](https://github.com/kuangche-james/uncharted-xo/commit/36a4dcd99aa108b17c96138759db558f3a932e94) · 564 passed. Both outside sensors were excluded. A Taipei control and boundary points remained inside. |

At `979cfa5`, 181 tests passed across the [shared surfaces](../../../analytics/tests/test_surfaces_agree.py), sources, engine, AirBox and poller suites. The HUD's serialized GET /kpi and rendered Marimo map and table read the same temporary Writer snapshot at each step. AirBox showed 24 sensors and mean PM2.5 of 47/24. 萬華區 had no reading or trend. 南港區 had a measured zero.

The wider local run on the documentation branch passed 613 of 618 tests. Two fixture-scale Feed timing tests passed on rerun. The live-scale HUD, Workbench and brushed Workbench reads exceeded 100 ms in both the wider run and a separate run against unchanged main. The latter ran on the same shared host. No timing limit changed. The original CI results above are specific to the linked revisions.

An additional offline run used four eligible records per Layer and injected a timeout only into the tested Layer. Both displays agreed on each value and on fallback tags. Other Layers stayed live.

| Layer and measure | First fallback | Three usable | Two usable | Timeout after success |
| --- | --- | --- | --- | --- |
| YouBike bikes | Timeout → fixture 936 | Live 10 | Last good 10 | Last good 10 |
| AirBox mean PM2.5 | Two usable → fixture 47/24 | Live 3 | Last good 3 | Last good 3 |

## Advisory pilots and handoff

- **[#341](https://github.com/kuangche-james/uncharted-xo/issues/341) remains inconclusive.** [Cohort v3](../../reviews/m6/diff-cover-trial/cohort-v3.json) supersedes the earlier four-PR handoff for intake. Five enrolled, four complete baselines, three qualifying, no assigned or completed follow-ups. #392 lacked a usable first baseline. #396 did not qualify. Carry #386, #389 and #398 for owner decisions and 15 further enrollments into M7. Gains in both groups and their difference are undefined. Neither enrollment nor replay delays M6.
- **[#355](promptfoo.md) adds no observed detection.** Keep the native checks and stop short of adopting Promptfoo as a recurring check. Historical replay reproduced four known discrepancies in 23 comparisons. The 40 historical and 20 M6 controls are separate. Both receipts matched byte for byte on the same Git tree as `979cfa5`. The M6 receipt pins [v2](../../reviews/m6/diff-cover-trial/cohort.json). Verify a new pin and repeat when follow-up results exist. See the [index](../../reviews/m6/diff-cover-trial/README.md) for current intake and [#411](https://github.com/kuangche-james/uncharted-xo/issues/411) for the guide and checkout fixes. Reproduce the M6 intake from the repository root.

```sh
python3 -B tools/evidence/diff_cover_trial.py report docs/reviews/m6/diff-cover-trial/cohort-v3.json
```

**M7** needs the shared calculation for actual incremental spend, subscriptions and estimates under [#228](https://github.com/kuangche-james/uncharted-xo/issues/228). Decide where expiring telemetry bundles are retained and how to verify recovery under [#226](https://github.com/kuangche-james/uncharted-xo/issues/226). Keep the blinded replay in M13.

## Whole-repository audit

**What this repo does** — Taipei Pulse publishes local snapshots from three public Feeds to a HUD and a Workbench. The repository also builds the desktop and tracks delivery and review evidence. This audit assumed one Writer, local readers and normal fixture and live-scale captures.

**Should fix**

1. [#409](https://github.com/kuangche-james/uncharted-xo/issues/409) · The Surface Log command waits for a verdict. With a future pending commit, 0.1 seconds exited 3, but nan and inf both needed an external stop after 1.5 seconds. Reject non-finite timeouts so a caller cannot wait indefinitely.
2. [#410](https://github.com/kuangche-james/uncharted-xo/issues/410) · The log reader should skip unreadable lines. A 10,000-level array between valid objects raised RecursionError and hid later entries. Handle that decoder failure per line so subsequent verdicts remain readable.

**Verdict** — Bound the wait and isolate unreadable lines. Both paths predate M6 in #130. See the [audit records](../../reviews/m6/audit.jsonl).

**Scope and limits** — Traced startup, deployment and cleanup scripts, network boundaries, desktop services, Exact inputs, Writer storage, capture, shutdown, evidence tools and workflows. Reproduced the two cases in disposable folders. No live GCP deployment, physical HUD, remote desktop or live Feed run was performed. This was a review of execution paths, without a line-by-line reread of generated data and vendored dependencies.
