# Diff-cover trial snapshots

Start the [M7 handoff](https://github.com/kuangche-james/uncharted-xo/issues/341) from [cohort-v3.json](cohort-v3.json). It retains #386 and #389 and adds #392, #396 and #398 in first-ready order. Keep #392 in the denominator even though its initial head had no coverage report. Five of 20 PRs enrolled. Three qualify and none has an assigned follow-up.

From the repository root, check the archived intake with

```sh
python3 -B tools/evidence/diff_cover_trial.py report docs/reviews/m6/diff-cover-trial/cohort-v3.json
```

Keep [cohort.json](cohort.json) unchanged. It is the two-PR version 2 input pinned by the [offline pilot](../../../evidence/m6/promptfoo.md). [#411](https://github.com/kuangche-james/uncharted-xo/issues/411) tracks the guide, test and checkout changes.
