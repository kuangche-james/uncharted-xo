# SDLC: Issue to Merge

How one unit of work moves from a GitHub issue to `main`. Agents do the work and run the step-4 self-review; the human owner invokes `tdd` in step 2 and merges (step 7).

## Systems and their roles

| System | Role | Blocks merge? |
| --- | --- | --- |
| **GitHub Issues** | Source of truth for code work. Specs and slices live here. | |
| **Linear** (project `uncharted-xo`) | Planning mirror, plus Linear-only issues for non-code work. Rules: `docs/agents/issue-tracker.md` § Linear mirror. | |
| **GitHub ruleset** on `main` | Requires a pull request and a passing `analytics` check; blocks force-push and deletion. Nobody can bypass it. | Yes |
| **Analytics CI** (`analytics` check) | Runs the `AGENTS.md` Setup, Lint and Test commands on every PR. | Yes |
| **Infra CI** (`infra` check) | Runs the `AGENTS.md` Shell Lint and Test commands for `infra/gcp/` on PRs that change `infra/**` or `tools/shell/**`, then `infra/gcp/check-pin.sh`, which only warns. Also runs weekly (Mondays) to warn when the arch-boxes pin ages out. | No |
| **Omarchy CI** (`omarchy` and `setup-container` checks) | Runs the `AGENTS.md` Shell Lint and Test commands for `omarchy/` and, as a separate job, `omarchy/setup.sh` twice in an `archlinux:latest` container, on PRs that change `omarchy/**`, `tools/shell/**` or `analytics/**`. | No |
| **Exact app CI** (`exact-app` check, [#91](https://github.com/kuangche-james/uncharted-xo/issues/91)) | Runs the `AGENTS.md` Exact HUD Lint and Test commands, then its check in an `archlinux:latest` container, and uploads the smoke test's screenshots (one per Layer), on PRs and pushes to `main` that change `exact-app/**`, `analytics/**` or its workflow, and on Mondays to catch Arch drift. | No |
| **Shell standards CI** (`shell-standards` check, [#113](https://github.com/kuangche-james/uncharted-xo/issues/113)) | Runs the `AGENTS.md` Shell Standards commands on PRs that change `omarchy/**`, `infra/**`, `exact-app/scripts/**` or `tools/shell/**`. | No |
| **CodeRabbit** (`.coderabbit.yaml`) | Automatic PR review and a warning-mode "AI Disclosure" pre-merge check. Replaced cubic in M4 (`docs/retros/m3-reviewers.md`); to be dropped in M5 ([#150](https://github.com/kuangche-james/uncharted-xo/issues/150)). | No |
| **Codex** (ChatGPT Codex connector) | PR review on request (`@codex review this PR`), from a different model family than the agents that write most PRs. Follows `AGENTS.md` § Review guidelines. Added mid-M4 ([#149](https://github.com/kuangche-james/uncharted-xo/issues/149)). | No |
| **CodeQL** (default setup) | Static analysis of Python and Actions on PRs, pushes to `main`, and weekly. | No |
| **Secret scanning + push protection** | Rejects pushes containing recognised secrets. | At push |
| **Dependabot** | Alerts on `analytics/uv.lock` and opens security-update PRs. | No |
| **Skills** (`mattpocock-skills:<name>`) | The owner invokes `tdd` (step 2); the agent runs the step-4 reviews itself. They are also vendored; see the next row. | |
| **Vendored skills** (`.agents/skills/<name>/`) | Skills copied unchanged from upstream, so any agent can follow them by reading the file: two from Addy Osmani (`code-review-and-quality`, `security-and-hardening`); three from `cursor/plugins` (`thermo-nuclear-review`, `make-pr-easy-to-review`, `correct`); two from Ponytail (`ponytail-review`, `ponytail-audit`); and 14 `mattpocock/skills` workflow skills (the 10 in `AGENTS.md` plus `implement`, `to-spec`, `to-tickets`, `wayfinder`). The `cursor/plugins` and Ponytail ones are an M4 trial, judged at the M4 retro. | No |
| **Slack** `#p-uncharted-xo` | Linear project updates, GitHub PR/CI events if subscribed, and `@Linear` for Linear-only issues. | |

## Per-issue steps

These steps are for issue-driven repo work, which always has a GitHub issue. Linear-only issues follow the owner's own flow.

1. **Pick up**
   - **Session check:** Pre-PR work (steps 1–4) runs in a **remote Linux agent / cloud session** for every issue touching anything outside Markdown (`*.md`), `docs/reviews/**`, or `.coderabbit.yaml` — so `pytest` (`fcntl`), `shellcheck`, `bats`, `qemu-utils`, and `exact-app/scripts/sandbox-root.sh` all run natively instead of deferring to CI. In a local Windows session, stop before claiming or editing a non-docs issue and ask the owner to run it in a remote Linux/cloud session. **Docs-only Windows exception:** issues touching only `*.md`, `docs/reviews/**`, or `.coderabbit.yaml` may run locally on Windows (run `cd analytics && uv run --offline --no-sync ruff check .` when `analytics/.venv` is present; `analytics` CI runs Linux `pytest`).
   - Run the `AGENTS.md` Setup, Lint and Test commands on fresh `main`, each from the repo root; all green (or the docs-only check above).
   - Re-read the live issue and its comments. Assign it in GitHub.
   - File its Linear issue (`docs/agents/issue-tracker.md` § Linear mirror).
   - Work on a branch from `main`.
2. **Build** (owner invokes `tdd`)
   - Red-green-refactor until every acceptance criterion in the issue has a passing test.
   - Follow `CODING_STANDARDS.md` for shell scripts, `docs/architecture/analytics-design.md` for names and signatures, the issue for scope, and `CONTEXT.md` for domain terms.
   - Use only the locked dependencies.
   - Test every time budget in an acceptance criterion or exit gate at live-like scale (about 20× the fixture rows) as well as at fixture scale.
3. **Verify locally:** Setup, Lint (zero errors) and Test all green (or the docs-only check in step 1).
4. **Self-review before the PR** (the agent runs it without waiting for the owner)
   - Run `git fetch origin +main:refs/remotes/origin/main` first and give every review the range `origin/main...HEAD`. A fresh clone has no local `main`, its `origin/main` can be stale, and a single-branch clone's plain `git fetch origin main` updates only `FETCH_HEAD`; any of these makes a review read merged code instead of this branch.
   - Run six reviews (five for a docs-only PR), in this order:
     - `thermo-nuclear-review` (bugs, breakage the diff causes elsewhere, security, devex). It replaces the built-in `/code-review` from M4 (owner, 2026-12-16), so the review doesn't depend on one agent. No PR exists yet, so skip its check of PR comments;
     - `mattpocock-skills:code-review` (Standards + Spec, against the issue and the design doc). Standards also checks the diff against `CODING_STANDARDS.md`, `docs/poc-plan.md`, `docs/architecture/analytics-design.md` and `CONTEXT.md`; fix any drift in the same PR;
     - `code-review-and-quality` (five axes);
     - `security-and-hardening` (threat model, OWASP Top 10, dependencies);
     - the failure-path check (`docs/agents/failure-path-check.md`) on every PR that isn't docs-only under step 1 (owner, 2026-12-22; a trial, judged at the M4 retro). Run it once, in its own fresh sub-agent, started together with `ponytail-review`'s first round;
     - `ponytail-review`, once the four reviews' fixes are committed, in a fresh sub-agent that has not seen this session. It runs before the PR (owner, 2026-12-21) so its fixes land in the first commit instead of costing a push and another round of reviewer requests. It applies `.agents/skills/ponytail-review/SKILL.md` to the same range and changes no code.
   - Once `ponytail-review` and the failure-path check have started, change no file until each has reported, so neither reads a moving branch. Verify each of their findings against the code: fix every `real code bug` or `real test gap` (`docs/reviews/README.md`) the failure-path check finds in the diff, every real Must fix, and every real Should fix or Nice to have in this issue's scope; answer the rest in the PR description. If the fixes changed files, commit them, fetch `main` again and run `ponytail-review` once more; no more than two rounds. If the agent can't start a sub-agent, run a fresh headless session instead, and if neither is possible, say in the PR description that the review was not independent.
   - Where no installed plugin provides a skill, or its frontmatter sets `disable-model-invocation: true`, run it by reading `.agents/skills/<name>/SKILL.md` and following it. `code-review-and-quality` and `security-and-hardening` are Addy Osmani's, from `addyosmani/agent-skills` at the full SHA in their `SOURCE`. The others come from `cursor/plugins`, `DietrichGebert/ponytail`, and `mattpocock/skills`, and each `SOURCE` holds the upstream skill folder's URL at the pinned commit. To update one, copy its whole upstream skill folder from a new commit, nested files included (such as `scripts/`, `agents/` and `references/`), with the `LICENSE` of its plugin folder (`cursor/plugins`) or repo root (Ponytail, `mattpocock/skills`), and update `SOURCE`.
   - Every finding fixed or answered; re-run step 3 and push.
   - Hold every finding from all the self-reviews in `docs/reviews/README.md` format, outside the working tree so the sub-agents can't read them, until step 5 assigns the PR number `<n>`, then commit `docs/reviews/m<milestone>/pr-<n>.jsonl` in step 6.
   - A real bug outside the diff, found by any review, gets its own `needs-triage` issue in the current milestone in the same session, and the PR description links it.
   - In the PR description, give one line per self-review: the real findings only it caught (buckets in `docs/reviews/README.md`), agreeing with the record file.
5. **Open the PR** with `.github/PULL_REQUEST_TEMPLATE.md`:
   - `Closes #<n>` and `Fixes BUI-<n>` in the Summary. Linear links a PR only through its `BUI-` id, then moves the issue to In Progress, In Review and Done from the PR.
   - Tick the Verification boxes you actually ran.
   - Fill `## AI Disclosure`: name every agent and model, and say what was verified by hand. CodeRabbit flags a missing or placeholder section.
6. **Respond to automated review**
   - CodeRabbit reviews on PR open. Since its trial ended (2026-12-20), it skips later pushes until asked, and the plan allows about one review per hour: batch fixes into one push, then post `@coderabbitai review` as its own comment after each push that changes non-excluded paths. Its review of a push is done when its summary reads "up to `<sha>`" for that push. It never reviews excluded paths (`analytics/uv.lock`, `analytics/fixtures/**`, `omarchy/vendor/**`, `docs/reviews/**`, `docs/evidence/**`, and the vendored skill folders under `.agents/skills/` listed in `.coderabbit.yaml`) and skips PRs or pushes that change only those; the owner reviews those diffs, in mixed PRs too.
   - Codex reviews when asked: post `@codex review this PR` as its own comment right after the PR opens, if it changes a path outside the Skip list in `AGENTS.md` § Review guidelines, and after each such push (batch fixes into one push, as for CodeRabbit). Its review of a push is done when the review names that push's SHA as **Reviewed commit**. It labels findings `P0`–`P3`: handle `P0` and `P1` like a CodeRabbit Major, `P2` like an inline Minor, and `P3` like a Trivial finding, as the verify bullet below says.
   - Verify each CodeRabbit or Codex finding against the code. Push a fix for a Major finding you can reproduce with a failing test (for a race, force the interleaving, e.g. with a barrier; for memory or time, test a bound at scale; for a doc change, show it contradicts the code or an agreed rule), or for an inline Minor that is a real bug in this PR's scope. If a Major does not reproduce, answer with what you traced and leave the thread open for the owner. Answer every other finding once on the PR (architecture notes, Trivial findings, out-of-scope Minors, and Minors raised only in the review body), and if the point is a real bug, file a `needs-triage` issue in the current milestone and link it in the reply; these alone never start a push. Leave security findings open for the owner.
   - Fix red CI or CodeQL at the root cause, keeping every test enabled. Run any step-6 fix touching paths outside step 1's docs-only allowlist in a remote Linux/cloud session so its local tests run; comment replies, PR description updates, and edits within that allowlist may run locally on Windows.
   - Right after the PR opens, commit `docs/reviews/m<milestone>/pr-<n>.jsonl` with the held step-4 findings, following `docs/reviews/README.md`, and update it after each review round from CodeRabbit, Codex, the owner, or CI. Commit any code or doc fixes first, then commit the `pr-<n>.jsonl` update separately so `fixed_in` records the real fix commit SHA. Other M4 PRs opened before `#128` merged keep their existing description lines and skip the record file.
   - In the PR description, give one line for CodeRabbit: the real findings it caught. Give one line for Codex: the real findings it caught, and which of them no other review caught. Buckets are in `docs/reviews/README.md`. Rewrite the lines after each review round so they and the step-4 self-review lines match the record file and cover the latest push. No per-push tables.
   - Last, apply the Reviewer Guidance section of `.agents/skills/make-pr-easy-to-review/SKILL.md` to the PR description, so its summary, reviewer lines and test notes match the latest push. Skip its History Cleanup section: the commit layout stays as steps 4 and 6 set it.
   - Done when CI is green, CodeRabbit has finished reviewing the latest push that changed non-excluded paths (or skipped an excluded-only PR), Codex has reviewed the latest push that changed a path outside its Skip list (or none did), every thread is fixed or answered, the record file matches the latest push, and the description matches the latest push.
7. **Merge (owner only):** squash with a conventional-commit title ending in `(#<n>)`.
8. **After merge**
   - Confirm the GitHub issue closed and its Linear issue reached Done. If Linear has not moved it within 10 minutes, move it by hand.
   - Bring the working branch up to date with `main`.
   - Wait for the owner before starting the next issue.

## Dependabot PRs

Security-update PRs go through the same CI and ruleset, and the owner merges them. A lock-only PR gets no CodeRabbit or Codex review (step 6), so the owner reviews the linked advisory and the lock diff before merging.

## Milestone close

- Check the exit gate in `docs/poc-plan.md`.
- Run `mattpocock-skills:code-review` against the milestone's spec issue, over the whole milestone:
  - After `git fetch origin +main:refs/remotes/origin/main`, check out `origin/main`. The fixed point is the first parent of the milestone's first merged PR (`<merge commit>^1`): `a17c4c1` for M4, from [#112](https://github.com/kuangche-james/uncharted-xo/pull/112).
  - Write every finding to `docs/reviews/m<milestone>/signoff.jsonl` (schema in `docs/reviews/README.md`), so the retro tally counts it.
- Close the spec issue with a summary comment, then the GitHub milestone. Set the spec's Linear issue to Done by hand: closing a GitHub issue does not reach Linear, while title and body edits do, so mirror nothing else.
- Before the retro, run `.agents/skills/ponytail-audit/SKILL.md` on the whole repo and write every finding to `docs/reviews/m<milestone>/audit.jsonl` (schema in `docs/reviews/README.md`). File each real bug it finds as a `needs-triage` issue in the next milestone, and link the issues from the retro.
- Write a short retro as `docs/retros/m<n>.md`: what went well, what did not, and the changes agreed with the owner. Tally each review's unique and shared real findings from `docs/reviews/m<milestone>/*.jsonl` (for example with `jq`) — plus, for M4, PR descriptions and review threads of earlier M4 PRs opened before `#128` merged — rather than hand-counting all PR descriptions. Owner active time is not recorded in M4 (owner, 2026-12-16).
- For each mistake class the retro finds twice or more, and the owner agrees to, file a `needs-triage` issue in the next milestone. Build it through the per-issue steps, following `.agents/skills/correct/SKILL.md`: make the class fail a check (lint, test or CI step) where it can, and prove the check on a real past bug. Keep its rule table in `CODING_STANDARDS.md`, not `AGENTS.md`; only judgement calls stay there as text.

## Not enforced yet

These run but do not block merging. Change them only on the owner's decision.

- CodeRabbit "AI Disclosure" check is `warning` mode. Setting `mode: "error"` alone may not block a merge: the `CodeRabbit` status check may only report that a review finished, and `request_changes_workflow` is off. Before relying on it, confirm the required CodeRabbit and ruleset settings in CodeRabbit's docs and prove the block with a deliberately failing disclosure.
- CodeRabbit's PR security review needs the Advanced plan, whose trial ended on 2026-12-20. Treat CodeQL and secret scanning as the lasting controls.
