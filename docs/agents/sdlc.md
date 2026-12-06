# SDLC: Issue to Merge

How one unit of work moves from a GitHub issue to `main`. Agents do steps 1–5 and 7; the human owner merges (step 6).

## Systems and their roles

| System | Role |
| --- | --- |
| **GitHub Issues** | Source of truth for work. Specs and slices live here; create issues here only. |
| **Linear** (team Builder, project `uncharted-xo`) | Planning mirror: one milestone per plan milestone (M1–M4). One-way sync GitHub → Linear for creation; edits sync both ways. See `docs/agents/issue-tracker.md`. |
| **GitHub ruleset** on `main` | Requires a pull request and a passing `analytics` check; blocks force-push and deletion. Nobody can bypass it. |
| **Analytics CI** (`.github/workflows/analytics-ci.yml`) | `uv sync --locked`, `ruff check`, offline `pytest`. Runs on every PR. Required. |
| **CodeRabbit** (`.coderabbit.yaml`) | Automatic PR review (`chill` profile, `analytics/` path instructions) and an "AI Disclosure" pre-merge check. Not required. |
| **CodeQL** (default setup) | Static analysis of Python and Actions on PRs, pushes to `main`, and weekly. Not required. |
| **Secret scanning + push protection** | Rejects pushes containing recognised secrets. |
| **Dependabot** | Alerts on `analytics/uv.lock` and opens security-update PRs. |
| **Slack** `#p-uncharted-xo` | Notifications only: Linear project updates, plus GitHub PR/CI events if the GitHub app is subscribed. Never create issues here. |

## Per-issue steps

1. **Pick up**
   - Run the baseline on fresh `main`: `cd analytics && uv sync --locked && uv run ruff check . && uv run pytest`.
   - Re-read the live issue and its comments. Assign it in GitHub.
   - Set the synced Linear issue's project to `uncharted-xo` and its milestone to the current one. Nothing files it automatically.
   - Work on a branch from `main`.
2. **Build**
   - Red-green-refactor (`tdd`). Tests run offline against `analytics/fixtures/` and `tmp_path` only.
   - Follow `docs/architecture/analytics-design.md` for names and signatures, the issue for scope, and `CONTEXT.md` for domain terms.
   - Add no dependency beyond the locked set.
3. **Verify locally:** sync, `ruff` (zero errors) and `pytest` all pass.
4. **Open the PR** with `.github/PULL_REQUEST_TEMPLATE.md`:
   - `Closes #<n>` in the Summary.
   - Tick the Verification boxes you actually ran.
   - Fill `## AI Disclosure`: name every agent and model, and say what was verified by hand. CodeRabbit flags a missing or placeholder section.
5. **Respond to automated review**
   - CodeRabbit reviews on PR open and on each push; no `@coderabbitai review` comment is needed.
   - Verify each CodeRabbit finding against the code. Fix real issues; reply to dismiss nitpicks. Leave security findings open for the owner.
   - Fix red CI or CodeQL at the root cause. Never skip or disable a test.
   - Run the `code-review` skill (Standards + Spec) and report the result on the PR.
6. **Merge (owner only):** squash with a conventional-commit title ending in `(#<n>)`.
7. **After merge**
   - Confirm the GitHub issue closed; its Linear issue follows through the sync.
   - Bring the working branch up to date with `main`.
   - Wait for the owner before starting the next issue.

## Dependabot PRs

Security-update PRs go through the same CI, CodeRabbit and ruleset. The owner merges them like any other PR.

## Milestone close

- Check the exit gate in `docs/poc-plan.md`.
- Close the spec issue with a summary comment, then the GitHub milestone. Linear milestone progress follows the synced issues.

## Not enforced yet

These run but do not block merging. Change them only on the owner's decision.

- CodeRabbit "AI Disclosure" check is `warning` mode. To block: set `mode: "error"` and add the `CodeRabbit` check to the ruleset.
- CodeQL results are not a required check.
- CodeRabbit's PR security review needs the Advanced plan (trial ends around 2026-12-20). Do not rely on it; CodeQL and secret scanning are the lasting controls.
