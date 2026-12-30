# What the offline replay caught

[Issue #355](https://github.com/kuangche-james/uncharted-xo/issues/355) · [M6 analysis](report.md) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/828fa21fed00e577490aa1b339ad8230b9cf22bf) · [Runner](../../../tools/evidence/pilot.py) · [Configuration v1](../../../tools/evidence/promptfoo/assert.mjs)

**Recommendation for [#269](https://github.com/kuangche-james/uncharted-xo/issues/269)** — Keep the native checks. Promptfoo reproduced four known discrepancies and found no additional one. The comparisons depended on the same evidence and supplied labels. Another required check would add a Node installation without an observed detection benefit.

## Historical evidence

[Historical results](promptfoo-history.json) · [M1–M5 manifest v1](manifest.json) · [Sample register](../m5/production-sample.md)

The replay checked all 69 file digests before taking 23 comparisons from the saved evidence. It covered selected cases with usable labels or independent counts. M1–M3 lack finding ledgers. M4 lacks attempt records.

| Saved output | Independent comparison | Result |
| --- | --- | --- |
| [Groma on #103](../m5/pr-analysis.md#groma) | The change included both the Contract and its tests. | The selected negative case gave 1/1 false positives. Groma counted the tests as production and warned that tests were missing. It blocked nothing. |
| [diff-cover on #156 and #307](../m5/pr-analysis.md#diff-cover) | Recount the executable additions from the [saved diffs and XML](../../../tools/evidence/examples/diff-cover/) and check the base, tested revision and digests. | Both matched, 35/39 and 59/61 lines. Only those historical artifacts are used from the demonstration. |
| [Defect replay](../m5/defect-replay.md) | The regression tests establish the state of five revisions. The old and new analytics suites passed on all five. | Both suites missed `496d71a`, `ae2e46a` and `87b21ae`. These are three revisions of two defects. Recall was 0/3 by revision and false positives were 0/2 on fixed revisions. The unrelated Omarchy execution errors earned no credit. |
| Step 4 on the five production PRs | Compare the saved skill names to the [attribution key](../../../tools/evidence/pilot_history.py) and deduplicate the code findings against the Polars totals. | Eleven records describe nine agent-assessed code findings. Self-review evidence exists for 3/5 PRs. #307 and #314 are unknown. A prior fix earns no later miss. |
| Step 6 on the same sample | Check order, attempts and owner-confirmed detections against the saved Polars report. | The ten final slots completed. All 14 attempts remain visible, including two timeouts and two earlier completions on #310. The sample stays at five. |

For common exposure, the unit is a head. Both reviewers finished on six heads including the earlier #310 head. The six author-to-reviewer directions each have 2/2 completions on those heads. Under [ADR-0007](../../adr/0007-one-reviewer-per-code-pr.md) applied retrospectively, four heads have a designated first reviewer. Both #310 heads have none. On the four, the first reviewer, overlap, additional detections and union each have zero owner-confirmed defects. This gives no estimate of effectiveness. Reviewer precision, recall and false-positive rates each have 0/0 eligible labels and are null. All three blinded pairs remain deferred.

## Prospective evidence

[M6 results](promptfoo-m6.json) · [#341 intake v2](../../reviews/m6/diff-cover-trial/cohort.json) · [Trial procedure](../../../tools/evidence/diff-cover-trial.md)

Both enrolled heads matched the archived attempts and coverage counts, 24/25 lines for #386 and 64/66 for #389. The run IDs and tested merge IDs come from the intake. The tested merges were ephemeral, so the independent line ranges use each base-to-squash diff. Both PRs were eligible and awaiting the owner. Neither had an assignment. Each group has zero assigned, completed or failed sessions. All assigned and completed gains are undefined (0/0), with no B minus A estimate or confidence interval. The added value of a second look and of hints remains unknown. Recheck intake, line ranges, baselines and evidence for a new version before changing the snapshot pin.

The historical 40 controls (20 expected rejections) and M6 19 controls (16 expected rejections) all behaved as expected. Only the observed comparisons enter the conclusions. The #307-style fallback demonstrates regression protection, the #156 example a framework artifact. Neither establishes a production defect. Recorded costs and per-head automated readiness times are null because spending and queue-to-ready intervals including retries cannot be isolated from these records. Owner activity is excluded. No replay can measure new reviewer behavior, repeatability or replacement.

## Repeat after disconnecting

Use Linux with Git, Python 3.12, libseccomp.so.2 and Node 24.22.3 (tested with npm 11.19.1). Prepare the [locked dependencies](../../../tools/evidence/promptfoo/package-lock.json) once from the repository root with network access.

```sh
npm --prefix tools/evidence/promptfoo ci --ignore-scripts --no-audit --no-fund
```

Disconnect. Run one command per snapshot from a clean checkout of the tested revision or a descendant with the same records.

```sh
python3 -B tools/evidence/pilot.py history
python3 -B tools/evidence/pilot.py m6
```

The reader takes a single cohort from Git HEAD. It denies network sockets to itself and its children with seccomp and probes both IP families before reading evidence. The Node process starts with a temporary home, telemetry and sharing disabled, no inherited credentials and no provider. Python reads sealed evidence, recomputes labels or counts where possible, and serializes each comparison as canonical JSON. Promptfoo 0.128.0 applies only its deterministic equality assertion. The answers are joined here after review, never sent to a reviewer. A false result for an observed row means the saved output differs from its key. A disagreement between the engine and local equality, a wrong control result or a failed isolation check stops the run.

Compare stdout to the linked JSON, for example with `set -o pipefail` and `python3 -B tools/evidence/pilot.py history | diff -u docs/evidence/m6/promptfoo-history.json -`. Both runs reproduced their receipts byte for byte. The existing [report command](report-verification.md#repeat-offline) reads pinned receipts without installing Node or running the pilot. A missing or changed receipt marks that result unavailable and preserves native metrics. Report a blocked replay and its untested scope at #269.
