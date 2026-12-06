# SDLC: Issue to Merge

How one unit of work moves from a GitHub issue to `main`. Agents do the work; the human owner invokes the skills in steps 2 and 4 and merges (step 7).

## Systems and their roles

| System | Role |
| --- | --- |
| **GitHub Issues** | Source of truth for code work. Specs and slices live here. |
| **Linear** (team Builder, project `uncharted-xo`) | Planning mirror of GitHub issues, plus Linear-only issues for non-code work (design, Figma, research). One milestone per plan milestone (M1–M4). One-way sync GitHub → Linear for creation; edits sync both ways. See `docs/agents/issue-tracker.md`. |
| **GitHub ruleset** on `main` | Requires a pull request and a passing `analytics` check; blocks force-push and deletion. Nobody can bypass it. |
| **Analytics CI** (`.github/workflows/analytics-ci.yml`) | `uv sync --locked`, `ruff check`, offline `pytest`. Runs on every PR. Required. |
| **CodeRabbit** (`.coderabbit.yaml`) | Automatic PR review (`chill` profile, `analytics/` path instructions) and an "AI Disclosure" pre-merge check. Not required. |
| **CodeQL** (default setup) | Static analysis of Python and Actions on PRs, pushes to `main`, and weekly. Not required. |
| **Secret scanning + push protection** | Rejects pushes containing recognised secrets. |
| **Dependabot** | Alerts on `analytics/uv.lock` and opens security-update PRs. |
| **Matt Pocock skills** (plugin *Skills For Real Engineers*) | `tdd`, `code-review` and the other skills named in `AGENTS.md`. Enable the plugin on your Claude account. Its `code-review` (Standards + Spec) is not Claude Code's built-in `/code-review`. |
| **Slack** `#p-uncharted-xo` | Linear project updates, GitHub PR/CI events if the GitHub app is subscribed, and `@Linear` to create Linear-only issues for non-code work. |

## Per-issue steps

These steps are for code work, which always has a GitHub issue. Linear-only issues follow the owner's own flow.

1. **Pick up**
   - Run the baseline on fresh `main`: `cd analytics && uv sync --locked && uv run ruff check . && uv run pytest`.
   - Re-read the live issue and its comments. Assign it in GitHub.
   - Set the synced Linear issue's project to `uncharted-xo` and its milestone to the current one. Nothing files it automatically.
   - Work on a branch from `main`.
2. **Build** (owner invokes `tdd`)
   - Red-green-refactor. Tests run offline against `analytics/fixtures/` and `tmp_path` only.
   - Follow `docs/architecture/analytics-design.md` for names and signatures, the issue for scope, and `CONTEXT.md` for domain terms.
   - Add no dependency beyond the locked set.
3. **Verify locally:** sync, `ruff` (zero errors) and `pytest` all pass.
4. **Self-review before the PR** (owner invokes `code-review`)
   - Standards + Spec review of the branch against `main`, the issue and the design doc.
   - Fix what it finds, re-run step 3, and push. Note the result in the PR description.
5. **Open the PR** with `.github/PULL_REQUEST_TEMPLATE.md`:
   - `Closes #<n>` in the Summary.
   - Tick the Verification boxes you actually ran.
   - Fill `## AI Disclosure`: name every agent and model, and say what was verified by hand. CodeRabbit flags a missing or placeholder section.
6. **Respond to automated review**
   - CodeRabbit reviews on PR open and on later pushes; no comment is needed to start it. It pauses automatic reviews after several reviewed commits (5 by default; `.coderabbit.yaml` does not change this). If its summary says reviews are paused, comment `@coderabbitai resume` or `@coderabbitai review`.
   - Verify each CodeRabbit finding against the code. Fix real issues; reply to dismiss nitpicks. Leave security findings open for the owner.
   - Fix red CI or CodeQL at the root cause. Never skip or disable a test.
7. **Merge (owner only):** squash with a conventional-commit title ending in `(#<n>)`.
8. **After merge**
   - Confirm the GitHub issue closed; its Linear issue follows through the sync.
   - Bring the working branch up to date with `main`.
   - Wait for the owner before starting the next issue.

## Dependabot PRs

Security-update PRs go through the same CI and ruleset, and the owner merges them. CodeRabbit skips a PR that only changes `analytics/uv.lock`, because `.coderabbit.yaml` excludes that file. For those, the owner reviews the linked advisory and the lock diff before merging.

## Milestone close

- Check the exit gate in `docs/poc-plan.md`.
- Close the spec issue with a summary comment, then the GitHub milestone. Linear milestone progress follows the synced issues.

## Not enforced yet

These run but do not block merging. Change them only on the owner's decision.

- CodeRabbit "AI Disclosure" check is `warning` mode. Setting `mode: "error"` alone may not block a merge: the `CodeRabbit` status check may only report that a review finished, and `request_changes_workflow` is off. Before relying on it, confirm the required CodeRabbit and ruleset settings in CodeRabbit's docs and prove the block with a deliberately failing disclosure.
- CodeQL results are not a required check.
- CodeRabbit's PR security review needs the Advanced plan (trial ends around 2026-12-20). Do not rely on it; CodeQL and secret scanning are the lasting controls.
