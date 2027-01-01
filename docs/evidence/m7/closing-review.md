# M7 closing review

**Closing evidence for [#226](https://github.com/kuangche-james/uncharted-xo/issues/226).** See the [retro](../../retros/m7.md) for the decisions and the tally.

## Review boundary

M7 covers [`0d82099..c671aa2`](https://github.com/kuangche-james/uncharted-xo/compare/0d82099785ab5dbef47a5a8572f420899d2d763a...c671aa20f2d31993c9298c506db77eefb26641c4). It starts at the parent of the first M7 merge, #414, and ends after #497. The later #498 only archives reviews.

| Round | Reviewer | Area | Findings |
| --- | --- | --- | --- |
| 1, to `361c667` | Antigravity | Analytics, Exact and `tools/review-checks` | 2 Major, 2 Minor, 1 Trivial |
| 1, to `361c667` | Claude | Everything else | 3 Minor, 4 Trivial |
| 2, `361c667` to `c671aa2` | Claude | `trace_replay.py`, `trace_rebuild.py` and their tests | 1 P2, 7 P3 |
| 2, `361c667` to `c671aa2` | Antigravity | Everything else | 1 P1, 3 P2, 1 P3 |
| 2, all of M7 | Code review against #226 | Standards and spec | 2 Major, 12 Minor, 5 Trivial |

The [halfway comment](https://github.com/kuangche-james/uncharted-xo/issues/226#issuecomment-8279714530) describes round 1. All findings are in [signoff.jsonl](../../reviews/m7/signoff.jsonl), with one issue for each group of confirmed bugs.

### Limits of the two agent reviews

- **Claude** ran in a project thread, so the project's memory index loaded by itself. It holds one-line M7 notes. The reviewer said that no finding came from it, and that it opened no memory file, review record or comment. It used Python 3.13, not 3.12.
- **Antigravity** opened no review record or comment. The commit messages it read for #462, #471, #473, #474 and #493 do hold short review summaries. Two of its 405 review-check tests couldn't run without PyYAML.
- Neither started a Jaeger host or a browser.

An agent reproduced all 13 findings offline at `c671aa2`. Five of them repeat a finding of the code review.

## Confirmed bugs

| Issue | What is wrong | Highest severity |
| --- | --- | --- |
| [#499](https://github.com/kuangche-james/uncharted-xo/issues/499) | A Codex review without a commit ID completes the review | Major |
| [#506](https://github.com/kuangche-james/uncharted-xo/issues/506) | A delivery that was lost completely is never retried | Major |
| [#510](https://github.com/kuangche-james/uncharted-xo/issues/510) | Fault tests and measurements that #226 asks for are missing | Major |
| [#500](https://github.com/kuangche-james/uncharted-xo/issues/500) | One review without a user hides every Codex receipt | Minor |
| [#501](https://github.com/kuangche-james/uncharted-xo/issues/501) | A stop signal is lost when the host check fails | Minor |
| [#503](https://github.com/kuangche-james/uncharted-xo/issues/503) | A clock change during capture leaves a bundle behind | Minor |
| [#504](https://github.com/kuangche-james/uncharted-xo/issues/504) | The teardown check misses some demo processes | Minor |
| [#505](https://github.com/kuangche-james/uncharted-xo/issues/505) | Replay can report the wrong state | Minor |
| [#507](https://github.com/kuangche-james/uncharted-xo/issues/507) | Replay can verify a withdrawn bundle | Minor |
| [#508](https://github.com/kuangche-james/uncharted-xo/issues/508) | One folder that can't be deleted keeps the others | Minor |
| [#502](https://github.com/kuangche-james/uncharted-xo/issues/502) | The host check ignores duration drift and attributes | Trivial |
| [#509](https://github.com/kuangche-james/uncharted-xo/issues/509) | Six replay and rebuild rules have no test | Trivial |

Severities are the highest that a reviewer gave. Claude rated #506 P3, because only a synthetic demo uses that path.

**#499 in detail.** The live review check accepts a native Codex review with `commit_id: null` when its text names the head. [#476](https://github.com/kuangche-james/uncharted-xo/issues/476) had asked never to do that. Its fix, [#492](https://github.com/kuangche-james/uncharted-xo/pull/492), changed the later collection and audit only. The live rule dates from `71a676a` in #304, before M7. The finding itself is kept, and no live case is known.

## Acceptance of #226

| Work | Evidence | Result |
| --- | --- | --- |
| #270 Capability record per platform | [trace-capabilities.md](trace-capabilities.md) | Met. Native provider telemetry stays unknown on all three. |
| #271 Disconnected capture | [disconnected-traces.md](disconnected-traces.md) | Met |
| #272 Host and authenticated view | [telemetry-host.md](telemetry-host.md) | Met |
| #273 Readback on three platforms | [trace-replay.md](trace-replay.md#recorded-results) | Met, except that an early read can miss a late second copy (#505) |
| #274 Recovery walkthrough | [trace-replay.md](trace-replay.md#recover-interrupted-delivery) | Met for a partial loss. Total loss isn't retried (#506). |
| #275 Expiry and rebuild | [trace-replay.md](trace-replay.md#rebuild-after-expiry) | Met |
| #276 Shutdown and residual cost | [telemetry-teardown.md](telemetry-teardown.md) | Met. Session costs stay unknown until [#228](https://github.com/kuangche-james/uncharted-xo/issues/228). |

Not met from the spec's own test list: a Collector or host restart during delivery, exhausted resources, live overlap, and the throughput, queue, drop and database growth figures ([#510](https://github.com/kuangche-james/uncharted-xo/issues/510)). The storage for expiring bundles is undecided. M7 used synthetic data and kept no bundle, so that decision is due before the first one is kept.

## Record audit through #497

**The audit has four exceptions.** It ran on `main` at [`8c99cc6`](https://github.com/kuangche-james/uncharted-xo/commit/8c99cc6) after the last archive batch, for every merge after [#436](https://github.com/kuangche-james/uncharted-xo/pull/436). #459, #472 and #498 are archive PRs and left out.

```sh
python3 -B tools/review-checks/archive_batch.py --milestone 7 --audit --trigger close
```

The command needs the two exports in the [batch guide](../../../tools/review-checks/README.md#batch-archive), and it exits 1 because of the exceptions. Of 34 eligible PRs, 30 pass. In the other four Antigravity never completed its review. It timed out on [#444](https://github.com/kuangche-james/uncharted-xo/pull/444), [#448](https://github.com/kuangche-james/uncharted-xo/pull/448) and [#453](https://github.com/kuangche-james/uncharted-xo/pull/453), and the owner stopped it on [#497](https://github.com/kuangche-james/uncharted-xo/pull/497) for quota. Codex completed each of these with no findings.

`audit.py` reports the same four gaps. A comparison of the self-review comments with the saved rows found no difference, and #446 states that there were none. The records hold 39 attempts and 329 findings, 59 of them Major. The owner gave one verdict, on `pr414-7`, and none on a Major.

## Evidence for the reviewer decision

Three confirmed Majors reached `main` in M7 past Claude as the only reviewer. A fourth is older, and two reviewers missed it first.

| Major | Came in with | PR reviewers | Found by |
| --- | --- | --- | --- |
| #476 | [#457](https://github.com/kuangche-james/uncharted-xo/pull/457), review tools | Claude | Antigravity, halfway |
| #477 | [#439](https://github.com/kuangche-james/uncharted-xo/pull/439), review tools | Claude | Antigravity, halfway |
| #506 | [#494](https://github.com/kuangche-james/uncharted-xo/pull/494), trace replay | Claude | Code review as Major, Claude as P3, both at the close |
| #499 | [#304](https://github.com/kuangche-james/uncharted-xo/pull/304), review tools | Codex and Antigravity. Claude then missed it on #457, which rewrote the line, and on #492. | Antigravity, at the close |

#510 is also Major, but it is a gap in the whole milestone and came from no single PR.

PR reviews in M7:

| Reviewer on PRs | Started | Completed | Findings | Real |
| --- | ---: | ---: | ---: | ---: |
| Claude | 31 | 31 | 5 | 1 |
| Codex | 4 | 4 | 0 | 0 |
| Antigravity | 4 | 0 | 0 | 0 |

[ADR-0007](../../adr/0007-one-reviewer-per-code-pr.md) calls for two reviewers per code PR in this case. The closing agent recommended a second one only for the review tools and CI. The owner chose to keep one everywhere on 1 January 2027. The question named #476, #477 and #499 as missed by Claude alone. It left out #506 and the two earlier reviewers of #499. The ADR's condition stays as written.

## Whole-repository audit

`ponytail-audit` read the repository at `c671aa2` and confirmed two Minor bugs, both older than M7 ([audit.jsonl](../../reviews/m7/audit.jsonl)).

- [#511](https://github.com/kuangche-james/uncharted-xo/issues/511): a capture with the clock ahead deletes the 24-hour history.
- [#512](https://github.com/kuangche-james/uncharted-xo/issues/512): an unreadable `surface_state.json` stops the Writer at start.

It didn't read in full the end of `gate-report.sh`, `review_report.py`, `scale.py`, `theme.py`, the M6 evidence tools, the HUD's own source and `build-image.sh`. Four Dependabot alerts for `glob` in `tools/evidence/promptfoo` are open, three medium and one low.

## Tests at `c671aa2`

The offline suites passed: 324 for `tools/evidence`, 458 for `tools/review-checks` and 658 for `analytics`. No VM, HUD or live Feed was part of this close.
