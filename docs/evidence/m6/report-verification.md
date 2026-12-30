# M6 · One Polars calculation and report: verification

[Issue #258](https://github.com/kuangche-james/uncharted-xo/issues/258) · [Report (Markdown)](report.md) · [Report (JSON)](report.json) · [Frozen M1–M5 evidence (#256)](frozen-evidence.md)

Generated offline on 2026-12-30 from [`docs/evidence/m6/manifest.json`](manifest.json) (version 1, 69 files, `main` at `a550580`, up to PR `#352`) using `analytics.review_report` (schema v1, calculation `1.0.0`, Polars `2.2.0`, linear quantiles).

Tested revision: `feat/m6-review-report` (updated before opening the PR; base `origin/main` at `5be987e`).

## Acceptance checks

| Criterion | Verified result |
| --- | --- |
| Per-milestone delivery time (median & p90), findings per review, and attempts | All five milestones M1–M5 emitted in both forms; M1–M3 findings and M1–M4 attempts marked `null` (`unavailable`). M4 retro 27-ledger regression targets match: `687` rows, `598` groups, `330` historically real (`159` code, `136` doc, `35` test), `30` shared, `6` conflicting groups, `397` raw real rows (`396` agent / `1` owner), CodeRabbit `50` exclusive code bugs. M4 17-PR median `5998.0 s` (`99.97 min`, published `100 min`) kept separate from 18-PR median `5974.0 s` (`99.57 min`). M5 attempts: `33` started, `3` retries, `28` completed (`24` on final heads), `4` timed out, `5` made stale (`1` superseded, `4` invalidated after completion). |
| Policies kept apart & `#284` confirmed defects | 7 exact policy regimes partition all `112` merged PRs (`2 + 8 + 33 + 6 + 25 + 11 + 27 = 112`), with `#241` cohorts inside `m5_two_reviewers` and pending placeholders for ADR-0007 M6, `#341`, and `#355`. Strict owner-confirmed defects: `1` in `m4_coderabbit_codex` (`pr147-37`), `0` in `m5_pre_bootstrap` and `m5_two_reviewers` (so `#284` divides by zero → `null`). |
| Population, exclusions, missing vs empty vs retry, `null` unknowns | Every rate stores `numerator`, `denominator`, and `rate` (`null` when undefined). Delivery time emits `all_merged` (`excluded_count: 0`) and `non_docs_non_bot` (honest `bot`/`docs_only` exclusions). Missing finding PRs (`#334, #337`), empty finding file (`pr-202.jsonl` in `docs/reviews/m4/`), missing attempt PR (`#350`), extra exempt files (`#196` findings, `#324` attempts), and retries (`#307`, `#316`) are tested distinctly. |
| Single run, dual-form agreement, worked trace | `write_reports` computes once, parses `report.json` and `report.md` independently via `verify_report_agreement`, and writes both atomically (`fsync` + `os.replace` + directory `fsync`). Drift tests prove changed integers, denominators, `null`→`0`, floats past tolerance, and dropped rows each fail verification. |
| No owner time | No owner-time fields are collected, inferred, or emitted; enforced by recursive key assertion in `analytics/tests/test_review_report.py`. |

## Worked trace back to source records

1. **M4 published 17-code-PR median (`5998.0 s`, `99.97 min` → `100 min`):** sorted elapsed UTC seconds from `docs/evidence/m6/pulls.jsonl` give 17 PRs (`#181` at `823.0 s` through `#172` at `29249.0 s`). The middle (9th) entry is **PR `#166`** at **`5998.0 s`**.
2. **M4 owner-confirmed defect count (`1`):** canonical group **`pr147-37`** in `docs/reviews/m4/pr-147.jsonl` (contributing rows `pr147-37`, `pr147-44`, `pr147-45`, `pr147-46`, `pr147-50`, `pr147-52`; reviewers `coderabbit` and `codex`; owner verdict row **`pr147-44`**, `real code bug`, counted once).
3. **M5 attempts made stale (`5`):**
   - `2c04c448-1831-4848-882f-dd9284e66251` — PR `#310`, `claude`, `invalidated_after_completion` (`docs/reviews/m5/pr-310.attempts.jsonl`)
   - `696aa12e-6e21-4922-83ed-afab62dd42c1` — PR `#310`, `codex`, `invalidated_after_completion` (`docs/reviews/m5/pr-310.attempts.jsonl`)
   - `aee50efb-1214-433b-9097-aa9dc4a7c0fe` — PR `#316`, `antigravity`, `invalidated_after_completion` (`docs/reviews/m5/pr-316.attempts.jsonl`)
   - `5e06652b-ec95-4444-8a41-3f4e14432097` — PR `#316`, `codex`, `invalidated_after_completion` (`docs/reviews/m5/pr-316.attempts.jsonl`)
   - `5efdfd37-7a92-49c1-adc5-69b347756020` — PR `#316`, `codex`, `superseded` (`docs/reviews/m5/pr-316.attempts.jsonl`)

## Repeat offline

From the repository root (no network required after `uv sync --locked`):

```sh
cd analytics && uv run --offline --no-sync python -m analytics.review_report --check
cd analytics && uv run pytest tests/test_review_report.py -v
```

Versioned float tolerances in `report.json`: `json_float_abs: 1e-6`, `markdown_seconds_abs: 0.1`, `markdown_minutes_abs: 0.01`, `markdown_rate_abs: 0.0001`.

## Limitations

- **M1–M3 have no JSONL review records**; only delivery times from `pulls.jsonl` are computed there.
- **M1–M4 have no attempt records** (attempt logging began after `#304`).
- **Missing records in M5:** finding records for `#334` and `#337` (docs-only, never reviewed) and attempt record for `#350` (no review started). Self-review rows for `#307` and `#314` were never posted before archive.
- **PR `#202` folder mismatch & empty file:** `docs/reviews/m4/pr-202.jsonl` is 0 bytes and stored under `m4/` while PR `#202` is attributed to M5 (`m5_pre_bootstrap`) by an agent decision recorded in `pulls.jsonl`.
- **Mostly agent-judged historical verdicts:** only `1` real defect group in M4 (`pr147-37`) and `0` in M5 have `verdict_by == "owner"`. Unaudited agent judgments remain separate from `distinct_confirmed_defects`.
- **Pending cohorts:** ADR-0007 M6 (`m6_one_reviewer_adr_0007`), the diff-cover pilot (`#341`), and the offline Promptfoo pilot (`#355`) are not yet frozen and are reported as `pending` / `unavailable`, never pooled with M1–M5.
- **No owner time:** owner effort/review duration is intentionally excluded.
