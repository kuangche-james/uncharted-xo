# M6 Review & Delivery Report

Generated from one Polars calculation (`analytics.review_report`) over the frozen M1–M5 evidence (#256).

## Metadata

| Field | Value |
| --- | --- |
| schema_version | 1 |
| calculation_version | 1.0.0 |
| quantile_method | linear |
| manifest_version | 1 |
| manifest_file_count | 69 |
| manifest_last_pull_request | 352 |
| manifest_main_at | a550580 |
| merged_to_main | 112 |
| unresolved_milestones | 0 |
| excluded_not_merged_to_main | 22,23,24,148 |

## Milestones

| Milestone | Merged | Carried over | Median (s) | Median (min) | P90 (s) | P90 (min) | Finding completeness | Historical real | Confirmed | Missing findings | Empty findings | Attempt completeness | Started | Completed (final) | Timed out | Made stale |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- | --- | --- | ---: | ---: | ---: | ---: |
| M1 | 10 | 0 | 3135.0 | 52.25 | 20850.7 | 347.51 | null | null | null | none | none | null | null | null | null | null |
| M2 | 20 | 4 | 1471.0 | 24.52 | 9531.0 | 158.85 | null | null | null | none | none | null | null | null | null | null |
| M3 | 13 | 1 | 1989.0 | 33.15 | 11820.4 | 197.01 | null | null | null | none | none | null | null | null | null | null |
| M4 | 31 | 0 | 5950.0 | 99.17 | 53594.0 | 893.23 | 27/27 (1.0000) | 344 | 1 | none | none | null | null | null | null | null |
| M5 | 38 | 2 | 1346.0 | 22.43 | 6200.6 | 103.34 | 24/26 (0.9231) | 246 | 0 | 334,337 | 202 | 11/12 (0.9167) | 33 | 24 | 4 | 5 |

## M4 Reference Cohorts

| Cohort | Count | Median (s) | Median (min) | Published (min) | CodeRabbit exclusive bugs |
| --- | ---: | ---: | ---: | ---: | ---: |
| published_17_code_prs | 17 | 5998.0 | 99.97 | 100 | 50 |
| standardized_18_code_prs | 18 | 5974.0 | 99.57 | null | null |

| Metric | Value |
| --- | --- |
| retro_files | 27 |
| retro_rows | 687 |
| retro_groups | 598 |
| retro_distinct_real | 330 |
| retro_real_code_bugs | 159 |
| retro_real_doc_errors | 136 |
| retro_real_test_gaps | 35 |
| retro_shared_real | 30 |
| retro_conflicts | 6 |
| retro_confirmed_defects | 1 |
| retro_raw_real_total | 397 |
| retro_raw_real_agent | 396 |
| retro_raw_real_owner | 1 |

## Findings per Review

| Scope | Reviewer | Distinct real | Unique real | Shared real | Unique code | Unique doc | Unique test |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| M4_retro_27 | mattpocock-skills:code-review | 120 | 102 | 18 | 31 | 65 | 6 |
| M4_retro_27 | coderabbit | 68 | 65 | 3 | 50 | 13 | 2 |
| M4_retro_27 | ponytail-review | 73 | 57 | 16 | 19 | 26 | 12 |
| M4_retro_27 | thermo-nuclear-review | 31 | 21 | 10 | 13 | 7 | 1 |
| M4_retro_27 | failure-path-check | 30 | 20 | 10 | 14 | 4 | 2 |
| M4_retro_27 | code-review-and-quality | 25 | 17 | 8 | 3 | 5 | 9 |
| M4_retro_27 | codex | 12 | 11 | 1 | 11 | 0 | 0 |
| M4_retro_27 | ci | 6 | 6 | 0 | 5 | 0 | 1 |
| M4_retro_27 | security-and-hardening | 4 | 1 | 3 | 1 | 0 | 0 |
| M4 | mattpocock-skills:code-review | 131 | 112 | 19 | 31 | 75 | 6 |
| M4 | coderabbit | 68 | 65 | 3 | 50 | 13 | 2 |
| M4 | ponytail-review | 77 | 60 | 17 | 19 | 29 | 12 |
| M4 | thermo-nuclear-review | 31 | 21 | 10 | 13 | 7 | 1 |
| M4 | failure-path-check | 30 | 20 | 10 | 14 | 4 | 2 |
| M4 | code-review-and-quality | 25 | 17 | 8 | 3 | 5 | 9 |
| M4 | codex | 12 | 11 | 1 | 11 | 0 | 0 |
| M4 | ci | 6 | 6 | 0 | 5 | 0 | 1 |
| M4 | security-and-hardening | 4 | 1 | 3 | 1 | 0 | 0 |
| M5 | mattpocock-skills:code-review | 103 | 99 | 4 | 23 | 72 | 4 |
| M5 | failure-path-check | 57 | 44 | 13 | 31 | 9 | 4 |
| M5 | ponytail-review | 55 | 41 | 14 | 13 | 22 | 6 |
| M5 | antigravity | 27 | 25 | 2 | 18 | 3 | 4 |
| M5 | thermo-nuclear-review | 12 | 10 | 2 | 6 | 2 | 2 |
| M5 | claude | 4 | 4 | 0 | 2 | 1 | 1 |
| M5 | ci | 2 | 2 | 0 | 2 | 0 | 0 |
| M5 | code-review-and-quality | 2 | 2 | 0 | 2 | 0 | 0 |
| M5 | codex | 2 | 1 | 1 | 1 | 0 | 0 |

## Policies (never pooled)

| Policy | Merged | Confirmed (all) | Confirmed (post-pr) | Historical (all) | Historical (post-pr) | Agent groups | Owner groups | Finding completeness | Attempt completeness |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| m1_pre_coderabbit | 2 | null | null | null | null | null | null | null | null |
| m1_coderabbit | 8 | null | null | null | null | null | null | null | null |
| m2_m3_coderabbit_cubic | 33 | null | null | null | null | null | null | null | null |
| m4_coderabbit_only | 6 | 0 | 0 | 28 | 14 | 28 | 0 | 4/4 (1.0000) | null |
| m4_coderabbit_codex | 25 | 1 | 1 | 316 | 81 | 315 | 1 | 23/23 (1.0000) | null |
| m5_pre_bootstrap | 11 | 0 | 0 | 135 | 28 | 135 | 0 | 11/11 (1.0000) | null |
| m5_two_reviewers | 27 | 0 | 0 | 111 | 4 | 111 | 0 | 13/15 (0.8667) | 11/12 (0.9167) |

## M5 Cohorts (#241)

| Cohort | Policy | PRs | Confirmed (all) | Historical (all) | Finding completeness | Started | Completed (final) | Timed out | Made stale |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| m5_production_sample | m5_two_reviewers | 307,308,313,310,314 | 0 | 15 | 5/5 (1.0000) | 14 | 10 | 2 | 2 |
| m5_later_eligible | m5_two_reviewers | 316,328,330,331,339 | 0 | 58 | 5/5 (1.0000) | 15 | 10 | 2 | 3 |
| m5_other_reviewed | m5_two_reviewers | 324,335 | 0 | 16 | 2/2 (1.0000) | 4 | 4 | 0 | 0 |

## M5 Attempts by Reviewer

| Reviewer | Started | Retries | Completed | Completed (final) | Timed out | Made stale | Superseded |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| antigravity | 16 | 3 | 12 | 11 | 4 | 1 | 0 |
| claude | 4 | 0 | 4 | 3 | 0 | 1 | 0 |
| codex | 13 | 0 | 12 | 10 | 0 | 3 | 1 |

## Pending Cohorts

| Cohort | Status | Coverage | Confirmed defects |
| --- | --- | --- | --- |
| m6_one_reviewer_adr_0007 | pending | unavailable | null |
| m6_diff_cover_pilot_341 | pending | unavailable | null |
| m6_promptfoo_pilot_355 | pending | unavailable | null |

## Worked Trace

- m4_published_17_code_median: count=17, median_seconds=5998.0, median_pr=166, source=docs/evidence/m6/pulls.jsonl
- m4_owner_confirmed_defects: count=1
- m5_attempts_made_stale: count=5

| PR | Reviewer | Attempt ID | Stale kind | Source |
| ---: | --- | --- | --- | --- |
| 310 | claude | 2c04c448-1831-4848-882f-dd9284e66251 | invalidated_after_completion | docs/reviews/m5/pr-310.attempts.jsonl |
| 310 | codex | 696aa12e-6e21-4922-83ed-afab62dd42c1 | invalidated_after_completion | docs/reviews/m5/pr-310.attempts.jsonl |
| 316 | antigravity | aee50efb-1214-433b-9097-aa9dc4a7c0fe | invalidated_after_completion | docs/reviews/m5/pr-316.attempts.jsonl |
| 316 | codex | 5e06652b-ec95-4444-8a41-3f4e14432097 | invalidated_after_completion | docs/reviews/m5/pr-316.attempts.jsonl |
| 316 | codex | 5efdfd37-7a92-49c1-adc5-69b347756020 | superseded | docs/reviews/m5/pr-316.attempts.jsonl |
