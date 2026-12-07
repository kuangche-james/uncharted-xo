# Milestone 1: CodeRabbit evaluation

The baseline for comparing automated reviewers in M2 (CodeRabbit and cubic). Written 2026-12-07 from every CodeRabbit inline comment and review body on #10, #11, #12, #14, #19 and #20 (it was installed after #6–#9). Each finding is classified by what happened next: fixed, filed, answered or duplicated.

## Buckets

| Bucket | Inline (26) | Review body (20) |
| :--- | :--- | :--- |
| Real code bug (logic, state, contract) | 13 | 6 |
| Real doc error | 10 | 0 |
| Valid design note, accepted risk | 0 | 3 |
| Linter-level nit | 3 | 0 |
| Duplicate of another finding | 0 | 6 |
| Speculative or low value | 0 | 5 |
| Hallucinated | 0 | 0 |

- **Precision:** 23 of 26 inline findings were real (88%); 6 of 20 review-body findings were unique and actionable (30%); 29 of 46 overall (63%).
- **Best catches:** demo backfill overwriting stored snapshots (Major, #12); `--interval 0` polling in a tight loop (#12); a HUD readout mixing two Parquet versions (#11); two engines on one data folder (#11, which became #15); the sparkline counting fallback snapshots (#12, which became #13).
- **Nits:** two "use streaming reads in tests" comments (#11) and one wording point (#20).

## Missed bugs

These were present in diffs CodeRabbit reviewed and were found later.

| Miss | PR | Kind | Found by |
| :--- | :--- | :--- | :--- |
| Bike Fill not clamped to 0..1 | #11 | Logic | M1 sign-off |
| Humidity missing from District Pulse (story 11) | #12 | Spec | M1 sign-off |
| Per-Layer origins neither stored nor shown (story 4) | #12 | Spec | M1 sign-off, #17 |
| Whole Parquet file read before every query; 100–125 ms at live scale | #11, #14 | Performance | M1 sign-off, #16 |
| M2 gate check impossible once `origins` had three keys | #12 | Doc/code drift | M1 sign-off |
| Workbench imports from `transforms` (design doc §4) | #14 | Boundary | M1 sign-off, #18 |
| One writer process per data folder | #11, #12 | Architecture | Flagged as Trivial/Minor; raised as a blocker by an outside review |

CodeRabbit is strong on local state and edge cases. It misses what needs the issue, the plan or the system shape: acceptance criteria, doc and code contracts, behaviour at scale, and process topology.

Two of its suggestions caused later problems: "readout can mix versions" led to the whole-file read behind #16, and "theme after restart" led to bumping `theme_version` on every open, the root of #15. On #14, an implemented Trivial suggestion produced the next Minor.

## Signal-to-noise

- Each push brought 4–6 notifications: two or three edits of the summary comment, a review, and replies carrying "Learnings used" blocks.
- Every summary repeats a walkthrough table, sequence diagram, related issues and PRs, suggested reviewers, an effort estimate, pre-merge checks and merge risk.
- After the first review of a PR, later rounds produced almost only review-body notes: #12 had 3 rounds and 8 such notes, 2 worth acting on.

## Replay: cubic and CodeRabbit on M1 code

On 2026-12-07, #22, #23 and #24 reopened #11, #12 and #14 as draft PRs at the head CodeRabbit first reviewed in M1. Both reviewers were started by comment at the same time. The PRs were closed unmerged after one round of review.

Caveats:
- CodeRabbit read the M1-era `.coderabbit.yaml` from each head, and it still carries account-level Learnings from M1, which some findings cite. cubic started with no history.
- cubic ran on its trial's paid tier; the free Starter plan is slower.

| | cubic | CodeRabbit |
| :--- | :--- | :--- |
| Time to review | 2.5–3.8 min | 11.6–16.7 min |
| Findings | 9; 7 real | 13 inline, 11 real; 8 review-body notes, 2 unique and actionable |
| Hallucinated | 0 | 0 |
| Out of scope or low value | 2: fixtures path in an installed wheel, unbounded `Content-Length` on a loopback-only port | 2, both rated Major: Layer fallback and the Altair theme, which slice 1 left to slices 2 and 3 |
| Severity labels | All P2 | Majors went to the out-of-scope items; the backfill overwrite (Major in M1) came back Minor |
| M1 catches found again (13 present at the replayed heads: 12 inline, 1 review-body note) | 3 | 7 |
| The 7 M1 misses | None (one writer: a partial symptom) | One writer per data folder (review-body note on #23) |

- **CodeRabbit varies from run to run.** It found again only 7 of its own 13 M1 catches. cubic found 2 of the 6 it dropped (`--interval 0` and invalid colour strings), so together they cover 9 of 13. A third dropped catch, the review-body note that two engines on one data folder erase each other's writes, cubic touched only as a symptom: one engine reading stale state.
- **Neither covers CodeRabbit's blind spots:** spec gaps (humidity, per-Layer origins), behaviour at scale (CodeRabbit suggested the eager read behind #16 again), docs against code, and module boundaries. These stay with the self-review and the path instructions.
- **Four new real bugs still on `main`,** filed as #25: a brush covering no entities shows every entity, and one Parking Lot missing a count drops the whole live Parking Layer (both CodeRabbit); the trend chart ignores the brush its subtitle promises, and capture `polars_ms` leaves out parsing (both cubic).

## Changes made for M2

- `.coderabbit.yaml`: path instructions for the Workbench boundary, the engine (single writer, 0..1 ratios, query budget) and docs-vs-code claims; eager Parquet reads allowed in tests; summary decoration switched off; `tone_instructions` asking for diff-reachable findings with a concrete failing scenario; `assess_linked_issues` on.
- `docs/agents/sdlc.md` step 6: one stopping rule for every automated reviewer; M2 PRs record per-reviewer counts.
- cubic added alongside CodeRabbit from M2, non-blocking, judged at the M2 retro on unique real findings in these buckets.
