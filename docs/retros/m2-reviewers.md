# Milestone 2: CodeRabbit vs cubic

Written 2026-12-12 from the reviewer-trial sections of the 17 M2 PRs (#51–#70), bucketed as in `docs/retros/m1-coderabbit.md`. The counts are tallied by hand from the PR descriptions, so treat ±2 as noise.

## Headline

| | cubic | CodeRabbit |
| :--- | :--- | :--- |
| Time to review (first push) | 1.3–6 min, usually 2–4 | 4–14 min, usually 6–13 |
| Real findings caught only by this reviewer | ~38 | ~36 |
| Real findings both caught | ~13 | ~13 |
| Of its unique real ones: doc errors | ~15 | ~4 |
| Design notes (real, accepted risk) | ~3 | ~15 |
| Duplicates of its own findings | 0 | ~7 (architecture notes repeating inline ones) |
| Speculative | ~5 | ~4 |
| Hallucinated | 0 | 0 |
| PRs where it found nothing real | 63, 67, 70 | 51, 56, 59 (vendor excluded), 66, 67 |

Overlap is low: about 13 shared out of about 87 real findings. Dropping either reviewer would have let about 40% of M2's real findings reach `main`.

## What each is good at

- **cubic: fast, quiet, strong on docs against code and on local logic.**
  - README and plan claims that overstate the code (PRs 54, 56, 58, 59, 60, 61, 66, 69).
  - Off-by-state bugs: a second stop to a `STOPPING` VM, `activating` skipping a restart, a raising readout hiding another line, concurrent websockify.
  - It marks its own threads addressed and almost never re-raises a point.
- **CodeRabbit: slower and noisier, but finds the systems and security bugs.**
  - Checked hyprctl's source to find that it has no instance fallback over SSH.
  - The `-L` bind following `GatewayPorts` (LAN exposure of VNC).
  - Builder SSH through the default VPC.
  - `start-hyprland` exiting 0 on early failure.
  - The wrong Lavapipe manifest path.
  - A trickling HTTP client holding the Writer lock.
  - `for x in $(…)` escaping `set -e`.
  - Its design notes became real follow-ups: #53, the atomic-release idea, per-row origin.
- **Neither one** caught environment truths: no `/dev/dri` on GCE (#65), the `Virtual-1` name, or Cloud Shell's limits. Those came only from running it. This is the same blind spot as M1: spec, scale, topology and the real environment.

## Friction

- **CodeRabbit:**
  - Cancels an in-progress run on each new push (PR 51).
  - Once left a check run that never completed (PR 57).
  - Pauses after about 5 reviewed commits.
  - Repeats answered architecture notes in each summary.
- **cubic** sometimes posts no new review on a push, only a passed check, so "did it look?" is ambiguous.
- **Recording per-push tables** in every PR description took real agent time and made PR bodies long.

## Cost

The repo is public, so both are free at present, within fair-use and rate limits. cubic is free for public repos under a fair-use allowance ([cubic pricing](https://cubic.dev/pricing-plans), [cubic blog](https://www.cubic.dev/blog/introducing-free-and-open-source-plans-in-cubic)). CodeRabbit gives public repos its review features at no charge, with rate limits ([CodeRabbit docs](https://docs.coderabbit.ai/about/pricing)). The CodeRabbit Advanced trial (security review) ends around 2026-12-20 per `sdlc.md`. If the repo goes private, re-check both.

## Decision

The owner chose on 2026-12-12 to keep both reviewers in M3, with cubic still non-blocking. PRs record one line per reviewer instead of per-push tables (`sdlc.md` step 6). The M3 retro judges them again on the same measure: real findings that only one reviewer caught.
