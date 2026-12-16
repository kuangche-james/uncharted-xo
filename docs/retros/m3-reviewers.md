# Milestone 3: self-review skills and automated reviewers

Written 2026-12-16 from the self-review and reviewer sections of the 11 M3 PRs (#96–#106), their review threads and their fix commits, bucketed as in `docs/retros/m1-coderabbit.md`. Counts are tallied by hand, so treat ±2 as noise. "Unique" means no other skill or reviewer raised it on that PR.

## Self-review skills (`sdlc.md` step 4)

Every PR ran all four before it opened. Their real findings in scope were fixed before the PR opened, or put to the owner as a question (PR 102's trend gate). The out-of-diff ones became #107 and #108.

| | Built-in `/code-review` | `mattpocock-skills:code-review` | Addy `code-review-and-quality` | Addy `security-and-hardening` |
| :--- | :--- | :--- | :--- | :--- |
| Unique real findings | ~19 | ~25 | 9 | 2 |
| Kind of unique real | code bugs (~16): races, exit codes, edge states | doc drift (~17), spec and code bugs (~8) | test gaps, all from its mutation step | hardening |
| Shared real (with another skill) | ~6 | ~4 | 1 | 0 |
| Design notes, nits | ~12 | ~85 | ~4 FYIs | 2 accepted risks |
| Speculative or hallucinated | 6 | 3 | 0 | 0 |
| PRs with no unique real | 99, 104, 106 | 99, 104 | 96, 99, 101, 102, 104, 106 | all but 100, 101 |

Per PR (unique real):

| PR | `/code-review` | Matt `code-review` | Addy quality | Addy security |
| :--- | :--- | :--- | :--- | :--- |
| 96 docs | 2 doc | 2 doc | 0 | 0 |
| 97 HUD skeleton | 4 code, 1 doc | 1 code, 1 doc | 1 test | 0 (tarball signature: accepted risk) |
| 98 exact step | 1 code | 3 code | 1 test | 0 |
| 99 idle lock | 0 (1 shared) | 0 (1 shared) | 0 | 0 (lock mode 644: design note) |
| 100 window check | 3 code | 3 (1 doc, 2 code) | 4 test | 1 (Lua interpolation) |
| 101 exact-app CI | 2 code | 3 doc | 0 (1 shared) | 1 (`persist-credentials`) |
| 102 live count, origins | 3 code | ~4 (2 code, 2 doc) | 0 | 0 |
| 103 Zone 2 | 1 code | 1 doc | 1 test | 0 |
| 104 top-8 tie-break | 0 | 0 | 0 | 0 |
| 105 gate report | 2 code | 3 doc | 2 test | 0 |
| 106 gate results | 0 | 4 doc | 0 | 0 |

### What each is good at

- **Built-in `/code-review`: runtime bugs.** A Hyprland restart stopping `exact-app` through `BindsTo` (98), `curl` with no `--max-time` beating the Writer timeout (97), PID reuse passing as Hyprland (100), `df -BG` rounding 4.1 GiB up past the 5 GiB floor (105). It is also the noisiest: 6 speculative or hallucinated findings (a 560 px bar track the run measured at 540, on 103). Twice it reviewed the wrong range: on 104 the clone had no local `main`, and on 106 `origin/main` was stale, so it reviewed merged code.
- **`mattpocock-skills:code-review`: drift between the diff and the docs, and the issue.** Standards found most of M3's doc errors before the PR opened: README and plan claims the code didn't back (100, 101, 105, 106), glossary terms (96), `sdlc.md` rows (97, 103). Spec found missing behaviour: no Writer log on a failed smoke test (97), a failed build skipping the restart and free-space line (98), seeded points from a fallback capture hidden (102). Its cost is volume: about 85 nits and design notes across 11 PRs, and two sub-agents per run.
- **Addy's `code-review-and-quality`: test gaps.** All 9 of its unique findings came from its "review the tests first" mutation step (invert a condition, run the suite). The other four axes found nothing the other skills missed. It never produced a wrong finding. By PR 98 the mutation probe was also showing up in each PR's own Verification list.
- **Addy's `security-and-hardening`: quiet, and right when it spoke.** A window address interpolated into Lua source (100) and checkout credentials left where `bun install` scripts could read them (101). Its two accepted risks (the unsigned bootstrap tarball on 97, the 644 lock on 99) were raised again later by cubic and CodeRabbit, so nothing security-related reached a reviewer that it had not already named. On 7 of 11 PRs it found nothing, and said why in a short threat model.

### Against M2

In M2 the one self-review (`mattpocock-skills:code-review`) caught none of the reviewers' findings on PRs 61–63 (`m2.md`, "What did not" 5). In M3 the four skills found about 55 unique real issues before any PR opened, and the automated reviewers still found about 47 more after them (below).

## Automated reviewers (`sdlc.md` step 6)

| | cubic | CodeRabbit |
| :--- | :--- | :--- |
| Time to first review | 1.2–5.9 min, usually 2–5 | 4.5–19 min, usually 6–15 |
| Real findings only it caught | ~16 (7 code, 3 test, 6 doc) | ~22 (18 code, 1 test, 3 doc) |
| Real findings both caught | ~9 | ~9 |
| Design notes | ~3 (plus 18 on 96 about spike files merged as written) | ~21 |
| Hallucinated | 1 (103: "warming doesn't show under 3 points", contradicted by `hud_readout`) | 0 |
| PRs with no unique real finding | 101 (no review), 104, 105, 106 | 96, 99, 101, 103, 104 |

Per PR (unique real; shared means both reviewers raised it):

| PR | cubic | CodeRabbit | Shared |
| :--- | :--- | :--- | :--- |
| 96 | 1 doc | 0 | 1 |
| 97 | 3 code | 5 code | 4 |
| 98 | 1 code, 2 test, 1 doc | 6 code | 0 |
| 99 | 1 doc | 0 | 0 |
| 100 | 1 code, 1 test, 1 doc | 4 code | 2 |
| 101 | no review (skipped after a force-push) | 0 | 0 |
| 102 | 1 code, 1 doc | 1 doc | 0 |
| 103 | 1 code, 1 doc | 0 | 1 |
| 104 | 0 | 0 | 0 |
| 105 | 0 | 3 code, 1 test | 1 |
| 106 | 0 | 2 doc | 0 |

- **CodeRabbit kept its M2 edge on systems bugs**: a dirty or linked Exact worktree (98), a failing `git status` read as clean (98), inherited session variables trusted (100), and every cancel and hang-up cleanup on 100 and 105.
- **cubic kept its M2 edge on docs against code and on tests**: README claims (98, 100), `poc-plan.md`'s idle definition (99), fakes that never fail (100), and two wrong HUD lines (102, 103). Its share fell: about 38 of M2's ~87 real findings, about 16 of M3's ~47.
- **Two PR descriptions went stale.** 103 has no reviewer line, and 105 says cubic found nothing, though its SIGHUP P1 on the second push became 55232b8. This table counts from the threads and fix commits, not those lines.

## Recurring classes

Three kinds of bug came up again and again, across all reviewers:

- **A failed probe read as a pass or as "nothing found"** (about 9, on 96, 98, 100, 101, 105): `hyprctl`'s exit status trusted, a failing `git status` as clean, a failed `grim` or an unreadable journal as PASS, a refused POST as a pass, a failed `findmnt` as "nothing mounted", an unwritable `~/gate.md` exiting 0.
- **A cancelled or hung-up run left shared state behind** (about 6, on 97, 100, 105): staging folders, HUD units, and the Writer's Surface State after INT, TERM or HUP.
- **An unbounded wait** (about 3, on 97): `curl` without `--max-time`, and a deadline that counted requests, not seconds.

## Decision

M2's retro read cubic's pricing as free for public repos, but its free trial on this repo ended on 2026-12-16 (it still reviewed PR 106 that day). The owner chose not to pay: cubic is dropped from M4, and CodeRabbit stays as the one automated reviewer. Without cubic, about 16 of M3's 47 reviewer-found real issues (7 code bugs, 3 test gaps, 6 doc errors) would have reached `main`. M4 relies on the self-reviews to catch more of them before the PR opens: Matt's Standards review for doc errors, Addy's mutation step for test gaps, and `CODING_STANDARDS.md` for the recurring code bugs.
