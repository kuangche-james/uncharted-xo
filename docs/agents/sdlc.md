# SDLC: Issue to Merge

How one unit of work moves from a GitHub issue to `main`. Agents do the work and run the step-4 self-review; the human owner invokes `tdd` in step 2 and merges (step 7).

## Systems and their roles

| System | Role | Blocks merge? |
| --- | --- | --- |
| **GitHub Issues** | Source of truth for code work. Specs and slices live here. | |
| **Linear** (project `uncharted-xo`) | Planning mirror, plus Linear-only issues for non-code work. Rules: `docs/agents/issue-tracker.md` § Linear mirror. | |
| **GitHub ruleset** on `main` | Requires a pull request and a passing `analytics` check; blocks force-push and deletion. Nobody can bypass it. | Yes |
| **Analytics CI** (`analytics` check) | Runs the `AGENTS.md` Setup, Lint and Test commands on every PR. | Yes |
| **Infra CI** (`infra` check) | Runs the `AGENTS.md` Shell Lint and Test commands for `infra/gcp/` on PRs that change `infra/**`, then `infra/gcp/check-pin.sh`, which only warns. Also runs weekly (Mondays) to warn when the arch-boxes pin ages out. | No |
| **Omarchy CI** (`omarchy` and `setup-container` checks) | Runs the `AGENTS.md` Shell Lint and Test commands for `omarchy/` and, as a separate job, `omarchy/setup.sh` twice in an `archlinux:latest` container, on PRs that change `omarchy/**`. | No |
| **Exact app CI** (`exact-app` check, [#91](https://github.com/kuangche-james/uncharted-xo/issues/91)) | Runs the `AGENTS.md` Exact HUD Lint and Test commands, then its check in an `archlinux:latest` container, and uploads the smoke test's screenshots (one per Layer), on PRs and pushes to `main` that change `exact-app/**`, `analytics/**` or its workflow, and on Mondays to catch Arch drift. | No |
| **CodeRabbit** (`.coderabbit.yaml`) | Automatic PR review and a warning-mode "AI Disclosure" pre-merge check. The one automated reviewer from M4 (`docs/retros/m3-reviewers.md`). | No |
| **CodeQL** (default setup) | Static analysis of Python and Actions on PRs, pushes to `main`, and weekly. | No |
| **Secret scanning + push protection** | Rejects pushes containing recognised secrets. | At push |
| **Dependabot** | Alerts on `analytics/uv.lock` and opens security-update PRs. | No |
| **Skills** (`mattpocock-skills:<name>`) | The owner invokes `tdd` (step 2); the agent runs the step-4 reviews itself. See `AGENTS.md` § Workflow. | |
| **Slack** `#p-uncharted-xo` | Linear project updates, GitHub PR/CI events if subscribed, and `@Linear` for Linear-only issues. | |

## Per-issue steps

These steps are for code work, which always has a GitHub issue. Linear-only issues follow the owner's own flow.

1. **Pick up**
   - Run the `AGENTS.md` Setup, Lint and Test commands on fresh `main`, each from the repo root; all green.
   - Re-read the live issue and its comments. Assign it in GitHub.
   - File its Linear issue (`docs/agents/issue-tracker.md` § Linear mirror).
   - Work on a branch from `main`.
2. **Build** (owner invokes `tdd`)
   - Red-green-refactor until every acceptance criterion in the issue has a passing test.
   - Follow `CODING_STANDARDS.md` for shell scripts, `docs/architecture/analytics-design.md` for names and signatures, the issue for scope, and `CONTEXT.md` for domain terms.
   - Use only the locked dependencies.
   - Test every time budget in an acceptance criterion or exit gate at live-like scale (about 20× the fixture rows) as well as at fixture scale.
3. **Verify locally:** Setup, Lint (zero errors) and Test all green.
4. **Self-review before the PR** (the agent runs it without waiting for the owner)
   - Run `git fetch origin +main:refs/remotes/origin/main` first and give every review the range `origin/main...HEAD`. A fresh clone has no local `main`, its `origin/main` can be stale, and a single-branch clone's plain `git fetch origin main` updates only `FETCH_HEAD`; any of these makes a review read merged code instead of this branch.
   - Run four reviews:
     - the built-in `/code-review` (correctness bugs);
     - `mattpocock-skills:code-review` (Standards + Spec, against the issue and the design doc). Standards also checks the diff against `CODING_STANDARDS.md`, `docs/poc-plan.md`, `docs/architecture/analytics-design.md` and `CONTEXT.md`; fix any drift in the same PR;
     - `code-review-and-quality` (five axes);
     - `security-and-hardening` (threat model, OWASP Top 10, dependencies).
   - The last two are Addy Osmani's skills from `addyosmani/agent-skills`, vendored unchanged under `.claude/skills/<name>/` from the commit in each `SOURCE` (the full SHA). To update one, copy its upstream `skills/<name>/` files and the repo's `LICENSE` from a new commit and write its SHA to `SOURCE`. If the session lacks a skill, tell the owner before opening the PR.
   - Every finding fixed or answered; re-run step 3 and push.
   - A real bug outside the diff, found by any review, gets its own `needs-triage` issue in the current milestone in the same session, and the PR description links it.
   - In the PR description, give one line per skill: the real findings only it caught (buckets in `docs/retros/m1-coderabbit.md`).
5. **Open the PR** with `.github/PULL_REQUEST_TEMPLATE.md`:
   - `Closes #<n>` and `Fixes BUI-<n>` in the Summary. Linear links a PR only through its `BUI-` id, then moves the issue to In Progress, In Review and Done from the PR.
   - Tick the Verification boxes you actually ran.
   - Fill `## AI Disclosure`: name every agent and model, and say what was verified by hand. CodeRabbit flags a missing or placeholder section.
6. **Respond to automated review**
   - CodeRabbit reviews on PR open and on later pushes; no comment is needed to start it. It pauses automatic reviews after several reviewed commits (5 by default; `.coderabbit.yaml` does not change this). If its summary says reviews are paused, or no review appears for the latest push, post `@coderabbitai review` as its own comment. It never reviews excluded paths (`analytics/uv.lock`, `analytics/fixtures/**`, `omarchy/vendor/**`, `.claude/skills/code-review-and-quality/**`, `.claude/skills/security-and-hardening/**`) and skips PRs that change only those; the owner reviews those diffs, in mixed PRs too.
   - Verify each CodeRabbit finding against the code. Push a fix for a Major finding you can reproduce with a failing test (for a race, force the interleaving, e.g. with a barrier; for memory or time, test a bound at scale; for a doc change, show it contradicts the code or an agreed rule), or for an inline Minor that is a real bug in this PR's scope. If a Major does not reproduce, answer with what you traced and leave the thread open for the owner. Answer every other finding once on the PR (architecture notes, Trivial findings, out-of-scope Minors, and Minors raised only in the review body), and if the point is a real bug, file a `needs-triage` issue in the current milestone and link it in the reply; these alone never start a push. Leave security findings open for the owner.
   - Fix red CI or CodeQL at the root cause, keeping every test enabled.
   - In the PR description, give one line for CodeRabbit: the real findings it caught (buckets in `docs/retros/m1-coderabbit.md`). Rewrite the line after each review round, so it covers the latest push. No per-push tables.
   - Done when CI is green, CodeRabbit has finished reviewing the latest push (or skipped it as above), every thread is fixed or answered, and the CodeRabbit line covers the latest push.
7. **Merge (owner only):** squash with a conventional-commit title ending in `(#<n>)`.
8. **After merge**
   - Confirm the GitHub issue closed and its Linear issue reached Done. If Linear has not moved it within 10 minutes, move it by hand.
   - Bring the working branch up to date with `main`.
   - Wait for the owner before starting the next issue.

## Dependabot PRs

Security-update PRs go through the same CI and ruleset, and the owner merges them. A lock-only PR gets no CodeRabbit review (step 6), so the owner reviews the linked advisory and the lock diff before merging.

## Milestone close

- Check the exit gate in `docs/poc-plan.md`.
- Close the spec issue with a summary comment, then the GitHub milestone. Set the spec's Linear issue to Done by hand: closing a GitHub issue does not reach Linear, while title and body edits do, so mirror nothing else.
- Write a short retro as `docs/retros/m<n>.md`: what went well, what did not, and the changes agreed with the owner.

## Not enforced yet

These run but do not block merging. Change them only on the owner's decision.

- CodeRabbit "AI Disclosure" check is `warning` mode. Setting `mode: "error"` alone may not block a merge: the `CodeRabbit` status check may only report that a review finished, and `request_changes_workflow` is off. Before relying on it, confirm the required CodeRabbit and ruleset settings in CodeRabbit's docs and prove the block with a deliberately failing disclosure.
- CodeRabbit's PR security review needs the Advanced plan (trial ends around 2026-12-20). Treat CodeQL and secret scanning as the lasting controls.
