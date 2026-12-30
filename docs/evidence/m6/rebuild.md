# Verify both M6 reports from a clean clone

[Issue #266](https://github.com/kuangche-james/uncharted-xo/issues/266) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/516acd66e93b2f65276838de37da96456c77d9d3) · [Command](../../../tools/evidence/rebuild.py) · [Failure cases](../../../analytics/tests/test_rebuild.py)

On 2026-12-30 a fresh clone reproduced all four files byte for byte. The [delivery and review report](report.md) counted 112 merges. The [production sample](production-sample.md) counted 10 completed reviews in 10 required slots across five merges. All four reference files kept their original SHA-256 digests and the working tree stayed clean.

## Repeat

Use a clean Linux checkout with Python 3.12, uv and the system library `libseccomp.so.2`. To repeat the recorded run, check out the tested revision. Install the dependencies once from the repository root with `uv sync --project analytics --locked`. This step may need network access. With a populated uv cache, add `--offline`, as in the recorded run.

Run one command from the repository root.

```sh
analytics/.venv/bin/python -B tools/evidence/rebuild.py
```

The command denies new sockets, connections and io_uring setup before loading Polars. It checks IPv4 and IPv6 socket creation and stops if it cannot enforce the restriction. The filter also applies to subsequent worker threads. No GitHub token, Node installation, private archive or live feed is needed.

1. The [#258 check](report-verification.md) validates [manifest v1](manifest.json) and all 69 files before calculating metrics. It rebuilds [report.json](report.json) and [report.md](report.md) in memory and checks agreement between them.
2. The [#260 calculation](production-verification.md) checks the pinned manifest and rebuilds [production-sample.json](production-sample.json) and [production-sample.md](production-sample.md) from the review records.

Require exit 0 and both `OK` lines. The first pair can match even if the second fails. The eight warnings in this snapshot describe known M4 and M5 evidence gaps and pending M6 cohorts. A mismatch exits nonzero and names the file. Investigate it before changing any reference. The command never updates the reports.

## Comparison and limits

Counts, cohort membership, exclusions and rendered decimals must match exactly (absolute tolerance 0 for the saved files). Within the #258 report, calculation 1.0.0 uses absolute tolerances of 0.000001 for JSON floats, 0.1 seconds, 0.01 minutes and 0.0001 for Markdown rates. Even a formatting change within those bounds fails the file comparison.

The [calculation](../../../analytics/src/analytics/review_report.py) also checks 112 merge rows, 1,124 findings, 66 events and 33 reduced attempts for the pinned manifest. Calculation 1.0.0 compares each table with its [reference digest](normalized.sha256), captured from the original calculation at [9ab1f0f](https://github.com/kuangche-james/uncharted-xo/commit/9ab1f0f0607efc452d006b2b6c52e3c7b3f643ff). Serialize each row with Python's `json.dumps` using sorted keys, ISO timestamps and no non-finite numbers. Sort those strings, keeping duplicates, join with LF without a trailing LF, encode as UTF-8 and take SHA-256.

To see why the row check matters, in a disposable clone add one second to the `elapsed_seconds` calculation only for PR #333 and rerun the command. In the experiment this changed 109 to 110 seconds without affecting any published aggregate. The command reported `normalized merges differ` and all four files kept their digests.

The check used Debian 13 x86-64, Git 2.56.1, uv 0.13.9, CPython 3.12.14, Polars 2.2.0 and libseccomp 2.6.0. A second run under `strace -f -e trace=seccomp,network` showed both IP probes returning `EPERM` and no connection attempts.

The success case uses the checkout directly. The failure cases use copies. They change a normalized reference digest, then separately change and remove `docs/reviews/m4/pr-147.jsonl` while a report is also missing. Both failures name the ledger first. Changing 112 to 111 or 10 required slots to 11 in each report format fails and preserves the edited file. Repeat with `analytics/.venv/bin/python -B -m pytest -q analytics/tests/test_rebuild.py`.

Use a trusted, stable checkout. The filter covers the rebuild process after startup. It does not isolate installation or protect against concurrent edits. This verifies the committed evidence and saved pilot receipts on one platform. It cannot recover missing history or authenticate the original GitHub events.
