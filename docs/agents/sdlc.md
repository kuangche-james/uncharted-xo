# SDLC: Issue to Merge

How one unit of work moves from a GitHub issue to `main`. Agents do the work and run the step-4 self-review; the human owner invokes `tdd` in step 2 and merges (step 7).

## Systems and their roles

| System | Role | Blocks merge? |
| --- | --- | --- |
| **GitHub Issues** | Source of truth for code work. Specs and slices live here. | |
| **Linear** (project `uncharted-xo`) | Planning mirror, plus Linear-only issues for non-code work. Rules: `docs/agents/issue-tracker.md` § Linear mirror. | |
| **GitHub ruleset** on `main` | Requires a pull request and a passing `analytics` check; blocks force-push and deletion. Nobody can bypass it. | Yes |
| **Analytics CI** (`analytics` check) | Runs the `AGENTS.md` Setup, Lint and Test commands on every PR. | Yes |
| **PR analysis** (`pr-analysis` job in Analytics CI, [#292](https://github.com/kuangche-james/uncharted-xo/issues/292)) | Shows two reports in the run's Summary: changed Python lines that no test ran (diff-cover), and the size of the change (Groma, until [#348](https://github.com/kuangche-james/uncharted-xo/issues/348) removes it). Details: `tools/pr-analysis/README.md`. | No |
| **Fast checks** (`fast-checks` check, [#289](https://github.com/kuangche-james/uncharted-xo/issues/289)) | Runs `tools/fast-checks/run.py`, the same command as in step 3, on every PR. It picks the suites from the changed paths, actionlint for workflow files included, and lists each suite it skipped and why. | No |
| **Infra CI** (`infra` check) | Runs the `AGENTS.md` Shell Lint and Test commands for `infra/gcp/` on PRs that change `infra/**` or `tools/shell/**`, then `infra/gcp/check-pin.sh`, which only warns. Also runs weekly (Mondays) to warn when the arch-boxes pin ages out. | No |
| **Omarchy CI** (`omarchy` and `setup-container` checks) | Runs the `AGENTS.md` Shell Lint and Test commands for `omarchy/` and, as a separate job, `omarchy/setup.sh` twice in an `archlinux:latest` container, on PRs that change `omarchy/**`, `tools/shell/**` or `analytics/**`. | No |
| **Exact app CI** (`exact-app` check, [#91](https://github.com/kuangche-james/uncharted-xo/issues/91)) | Runs the `AGENTS.md` Exact HUD Lint and Test commands, then its check in an `archlinux:latest` container, and uploads the smoke test's screenshots (one per Layer), on PRs and pushes to `main` that change `exact-app/**`, `analytics/**` or its workflow, and on Mondays to catch Arch drift. | No |
| **Shell standards CI** (`shell-standards` check, [#113](https://github.com/kuangche-james/uncharted-xo/issues/113)) | Runs the `AGENTS.md` § Shell "Lint and Test, standards" and "session check" commands on PRs that change `omarchy/**`, `infra/**`, `exact-app/scripts/**`, `tools/shell/**` or `tools/cloud/**`. | No |
| **Review checks** (`Review: Codex`, `Review: Claude`, `Review: Antigravity`; [#150](https://github.com/kuangche-james/uncharted-xo/issues/150)) | One advisory check on every ready code PR, for the agent that [ADR-0007](../adr/0007-one-reviewer-per-code-pr.md) picks by author, and one for each reviewer the owner adds. A PR it doesn't cover shows a failing `Review assignment` until the owner names a reviewer. They wait until the owner starts each review, then show its result for the current head. A docs-only PR gets none. Assignment, commands and outcomes: `tools/review-checks/README.md`. | No |
| **Review checks CI** (`review-checks` check) | Runs the `AGENTS.md` § Review checks and evidence tests on PRs that change those tools or the review workflows. | No |
| **Codex** (ChatGPT Codex connector) | PR review when the owner asks (`@codex review this PR`), from a different model family than the agents that write most PRs. Follows `AGENTS.md` § Review guidelines. Added mid-M4 ([#149](https://github.com/kuangche-james/uncharted-xo/issues/149)). | No |
| **Claude** (`.github/workflows/claude.yml`) | Reviews an open PR it is assigned to when the owner comments `@claude review this PR`, on the owner's Claude subscription. Read-only, follows `AGENTS.md` § Review guidelines. A separate trusted job publishes the result as the check `Review: Claude`, once every assigned review is in; a fork's head first needs the owner's authorization (`tools/review-checks/README.md`). | No |
| **CodeQL** (default setup) | Static analysis of Python and Actions on PRs, pushes to `main`, and weekly. | No |
| **Secret scanning + push protection** | Rejects pushes containing recognised secrets. | At push |
| **Dependabot** | Alerts on `analytics/uv.lock` and opens security-update PRs. | No |
| **Skills** (`mattpocock-skills:<name>`) | The owner invokes `tdd` (step 2); the agent runs the step-4 reviews itself. They are also vendored; see the next row. | |
| **Vendored skills** (`.agents/skills/<name>/`) | Skills copied unchanged from upstream, so any agent can follow them by reading the file: two from Addy Osmani (`code-review-and-quality`, `security-and-hardening`); three from `cursor/plugins` (`thermo-nuclear-review`, `make-pr-easy-to-review`, `correct`); two from Ponytail (`ponytail-review`, `ponytail-audit`); and 14 `mattpocock/skills` workflow skills (the 10 in the `AGENTS.md` workflow list plus `implement`, `to-spec`, `to-tickets`, `wayfinder`). The `cursor/plugins` and Ponytail ones were an M4 trial, and stay ([M4 retro](../retros/m4.md)). Three more, `doubt-driven-development`, `blast-radius` and `pr`, are an M5 trial (§ Risk-assessment trial (M5)). | No |
| **Slack** `#p-uncharted-xo` | Linear project updates, GitHub PR/CI events if subscribed, and `@Linear` for Linear-only issues. | |

## Per-issue steps

These steps are for issue-driven repo work, which always has a GitHub issue. Linear-only issues follow the owner's own flow.

1. **Pick up**
   - **Session check:** Pre-PR work (steps 1–4) runs in a **remote Linux agent / cloud session** for every issue touching anything outside Markdown (`*.md`) or `docs/reviews/**` — so `pytest` (`fcntl`), `shellcheck`, `bats`, `qemu-utils`, and `exact-app/scripts/sandbox-root.sh` all run natively instead of deferring to CI. In a local Windows session, stop before claiming or editing a non-docs issue and ask the owner to run it in a remote Linux/cloud session. **Docs-only Windows exception:** issues touching only `*.md` or `docs/reviews/**` may run locally on Windows (run `cd analytics && uv run --offline --no-sync ruff check .` when `analytics/.venv` is present; `analytics` CI runs Linux `pytest`). `tools/evidence/docs_only.py` is this definition for every tool.
   - In a fresh or repaired cloud session, run `tools/cloud/check.sh` with the areas the issue touches, and repair what it reports (`tools/cloud/README.md`).
   - Run the `AGENTS.md` Setup, Lint and Test commands on fresh `main`, each from the repo root; all green (or the docs-only check above).
   - Re-read the live issue and its comments. Assign it in GitHub.
   - File its Linear issue (`docs/agents/issue-tracker.md` § Linear mirror).
   - Work on a branch from `main`.
2. **Build** (owner invokes `tdd`)
   - Red-green-refactor until every acceptance criterion in the issue has a passing test.
   - Follow `CODING_STANDARDS.md` for shell scripts and for any code that saves a result or measures time, `docs/architecture/analytics-design.md` for names and signatures, the issue for scope, and `CONTEXT.md` for domain terms.
   - Use only the locked dependencies.
   - Test every time budget in an acceptance criterion or exit gate at live-like scale (about 20× the fixture rows) as well as at fixture scale.
3. **Verify locally:** `python3 -B tools/fast-checks/run.py` exits 0 (`AGENTS.md` § Fast checks), or the docs-only check in step 1. If the change touches what an Arch container check covers (`setup.sh`, the HUD build), run that too. Where the platform can't run a check, even after the repair `tools/cloud/check.sh` names, leave it to the CI check it names. Say so in the PR description, and count it only once it passes on the PR's latest commit.
4. **Self-review before the PR** (the agent runs it without waiting for the owner)
   - Run `git fetch origin +main:refs/remotes/origin/main` first and give every review the range `origin/main...HEAD`. A fresh clone has no local `main`, its `origin/main` can be stale, and a single-branch clone's plain `git fetch origin main` updates only `FETCH_HEAD`; any of these makes a review read merged code instead of this branch.
   - Run these reviews in this order:
     - `thermo-nuclear-review` (bugs, breakage the diff causes elsewhere, security, devex). It replaces the built-in `/code-review` from M4 (owner, 2026-12-16), so the review doesn't depend on one agent. No PR exists yet, so skip its check of PR comments;
     - `mattpocock-skills:code-review` (Standards + Spec, against the issue and the design doc). Standards also checks the diff against `CODING_STANDARDS.md`, `docs/poc-plan.md`, `docs/architecture/analytics-design.md` and `CONTEXT.md`; fix any drift in the same PR;
     - `code-review-and-quality` (five axes);
     - `security-and-hardening` (threat model, OWASP Top 10, dependencies), only on a PR that touches outside input (a feed, a request, a file another program writes), permissions or network access, secrets, CI workflows, or dependencies and pins (owner, 2026-12-23). When in doubt, run it. When it is skipped, its line in the PR description says so;
     - the failure-path check (`docs/agents/failure-path-check.md`) on every PR that isn't docs-only under step 1 (owner, 2026-12-22; permanent since the M4 retro). Run it once, in its own fresh sub-agent, started together with `ponytail-review`'s first round;
     - `ponytail-review`, once the fixes from the reviews before the failure-path check are committed, in a fresh sub-agent that has not seen this session. It runs before the PR (owner, 2026-12-21) so its fixes land in the first commit instead of costing another push. It applies `.agents/skills/ponytail-review/SKILL.md` to the same range and changes no code.
   - Once `ponytail-review` and the failure-path check have started, change no file until each has reported, so neither reads a moving branch. Verify each of their findings against the code: fix every `real code bug` or `real test gap` (`docs/reviews/README.md`) the failure-path check finds in the diff, every real Must fix, and every real Should fix or Nice to have in this issue's scope; answer the rest in the held record. If the fixes changed files, commit them, fetch `main` again and run `ponytail-review` once more; no more than two rounds. If the agent can't start a sub-agent, run a fresh headless session instead, and if neither is possible, say in the PR description that the review was not independent.
   - Where no installed plugin provides a skill, or its frontmatter sets `disable-model-invocation: true`, run it by reading `.agents/skills/<name>/SKILL.md` and following it. `code-review-and-quality` and `security-and-hardening` are Addy Osmani's, from `addyosmani/agent-skills` at the full SHA in their `SOURCE`. The others come from `cursor/plugins`, `DietrichGebert/ponytail`, `mattpocock/skills` and, for `doubt-driven-development`, `addyosmani/agent-skills`, and each `SOURCE` holds the upstream skill folder's URL at the pinned commit. To update one, copy its whole upstream skill folder from a new commit, nested files included (such as `scripts/`, `agents/` and `references/`), with the `LICENSE` of its plugin folder (`cursor/plugins`) or repo root (the other three), and update `SOURCE`.
   - Every finding fixed or answered; re-run step 3 and push.
   - Hold every finding from all the self-reviews in `docs/reviews/README.md` format, outside the working tree so the sub-agents can't read them, until every agent review of step 6 is released.
   - A real bug outside the diff, found by any review, gets its own `needs-triage` issue in the current milestone in the same session. The PR description links it once every agent review is released.
   - In the PR description, name the self-reviews that ran and leave their findings out: the agent reviewers must not see them (step 6).
5. **Open the PR** with `.github/PULL_REQUEST_TEMPLATE.md`:
   - `Closes #<n>` and `Fixes BUI-<n>` in the Summary. Linear links a PR only through its `BUI-` id, then moves the issue to In Progress, In Review and Done from the PR.
   - Tick the Verification boxes you actually ran.
   - Fill `## AI Disclosure`. They decide who reviews: the primary author never does, and a contributor who does is flagged. Use only the names in `tools/review-checks/README.md` § Authorship. Name every agent and model, and say what was verified by hand.
   - Set the PR's milestone to its issue's. The review records take it from there, and a PR without one is recorded as unknown.
   - Within a few minutes a code PR has one waiting `Review:` check, from Antigravity for Claude Code's PRs and from Claude for Codex's. If it has a failing `Review assignment` instead, that check says what is missing: a corrected disclosure, or a reviewer that the owner names with `/add-reviewer`. A docs-only PR gets a skipped `Review assignment` and no agent review.
6. **Respond to the agent reviews**
   - One reviewer is enough. Only the owner adds a second one, usually Codex, with `/add-reviewer codex`. Good reasons are that the assigned one can't finish, that its result looks doubtful, or that the change touches CI or the review tools. An agent can point that out in the ready message, and never comments the command.
   - Only the owner starts or retries a review, with the comments in `tools/review-checks/README.md` § Commands; agents leave those to the owner. A PR whose reviews the owner didn't start doesn't wait for them. A review is done when its check on the current head is completed. An incomplete one gives its cause, and the owner decides whether to try again. The reviewers label findings `P0`–`P3`; `docs/reviews/README.md` (`severity`) maps them to the next bullet's Major, Minor and Trivial. They skip the paths on the Skip list in `AGENTS.md` § Review guidelines; the owner reviews those diffs, in mixed PRs too.
   - Wait until every started review is released, so that one push answers them all: each push makes every review stale. Verify each finding against the code. Push a fix for a Major finding you can reproduce with a failing test (for a race, force the interleaving, e.g. with a barrier; for memory or time, test a bound at scale; for a doc change, show it contradicts the code or an agreed rule), or for an inline Minor that is a real bug in this PR's scope. If a Major does not reproduce, answer with what you traced and leave the thread open for the owner. Answer every other finding once on the PR (architecture notes, Trivial findings, out-of-scope Minors, and Minors raised only in the review body), and if the point is a real bug, file a `needs-triage` issue in the current milestone and link it in the reply; these alone never start a push. Leave security findings open for the owner.
   - Fix red CI or CodeQL at the root cause, keeping every test enabled. Run any step-6 fix touching paths outside step 1's docs-only allowlist in a remote Linux/cloud session so its local tests run; comment replies, PR description updates, and edits within that allowlist may run locally on Windows.
   - Keep every record off the PR's branch. Once every assigned review is released, or when the owner says none will be started, or at once on a docs-only PR to which the owner added no reviewer, post the held step-4 findings on the PR as `docs/reviews/README.md` § Archive PRs says.
   - Then give one line per review in the PR description, self-reviews included: the real findings it caught, and which of them no other review caught. Buckets are in `docs/reviews/README.md`. Rewrite the lines after each review round so they cover the latest push. No per-push tables.
   - Last, apply the Reviewer Guidance section of `.agents/skills/make-pr-easy-to-review/SKILL.md` to the PR description, so its summary, reviewer lines and test notes match the latest push. Skip its History Cleanup section: the commit layout stays as steps 4 and 6 set it.
   - Done when CI is green, every review the owner started is released (or the owner says not to wait for one that can't be), every thread is fixed or answered, the held findings are posted, and the description matches the latest push.
7. **Merge (owner only):** squash with a conventional-commit title ending in `(#<n>)`. The message that tells the owner the PR is ready lists each defect recorded as `major` with a `real …` verdict, one line each (records linked by `same_as` count once), for the owner to agree or disagree with (owner, 2026-12-23). Set every `major` row of a defect they answer to `verdict_by: "owner"`, with their `verdict` where they disagree: in the archive PR. A row they don't answer stays `agent`.
8. **After merge**
   - Confirm the GitHub issue closed and its Linear issue reached Done. If Linear has not moved it within 10 minutes, move it by hand.
   - Archive the PR's reviews within 90 days (`docs/reviews/README.md` § Archive PRs).
   - Bring the working branch up to date with `main`.
   - Wait for the owner before starting the next issue.

## Risk-assessment trial (M5)

[#321](https://github.com/kuangche-james/uncharted-xo/issues/321) tests whether three vendored skills can tell which PRs need a second independent reviewer. Use them only on the plans and PRs it covers, until the owner decides the policy in [#244](https://github.com/kuangche-james/uncharted-xo/issues/244). No PR waits for them. **The trial is over:** the owner decided on 2026-12-27 ([ADR-0007](../adr/0007-one-reviewer-per-code-pr.md)), so don't run them under these rules. [#351](https://github.com/kuangche-james/uncharted-xo/issues/351) removes this section and two of the skills, and keeps `blast-radius` as an optional check.

| Skill | When | What to record |
| --- | --- | --- |
| `doubt-driven-development` | Wayfinder and ticket planning, on the assumptions the plan depends on | What could fail, the consequence, and the evidence that would settle it |
| `blast-radius` | After the step-4 fixes are committed, before step 5, on `origin/main...HEAD` | What the change could break elsewhere, the one fact its safety depends on, and its proof or `unproven` |
| `pr`, its Merge Danger section only | While preparing step 5 | Door (one-way or two-way) and Blast Radius, each with its reason |

- **Hide the results from the reviewers.** Give them to the owner in the session, with the time and the head SHA (for planning, the issue number), and keep them and any proof script outside the working tree. Once both agent reviews of the PR are released, or the owner says none will be started, post them as a comment on #321; a planning result waits for the last PR of its plan. Until then, leave them out of commits, PRs and issues. On the plan's ticket, note only that a planning result exists and the owner holds it, so that the last PR's agent asks for it. If a result is lost, say so on #321 instead of redoing it.
- **Act on what they find.** Handle a real bug found by `blast-radius` as a step-4 finding, with `blast-radius` as its reviewer. If you fix it in this PR, re-run step 3 and assess the new head once more. A plan that needs correcting is corrected in its ticket, without the assessment.
- **Change nothing else.** Both reviews, their assignment, publication and merge rules stay as steps 5 to 7 set them.
- **Use the vendored copies,** read by path, so every agent works from the pinned version. The `mattpocock-skills` plugin has its own `pr`, which can change.
- **Use one agent.** `doubt-driven-development` may start one fresh sub-agent of the agent already at work per cycle. Where it says to offer another model, record "cross-model skipped: M5 trial" instead. Skip `blast-radius`'s `arena` step.
- **Companions that aren't vendored:**
  - `blast-radius`: for `how` and `why`, read the code, its history and its issue; for `unslop`, write plainly.
  - `doubt-driven-development`: for `test-driven-development` use `tdd`, for `debugging-and-error-recovery` use `diagnosing-bugs`, for `source-driven-development` check the official docs, for `/review` the step-4 reviews, and for a persona in `agents/` use a plain sub-agent with the skill's own prompt.

The pinned versions, their comparison with upstream and the discovery check per agent are in [the evidence](../evidence/m5/risk-skills.md).

## Dependabot PRs

Security-update PRs go through the same CI and ruleset, and the owner merges them. They have no AI Disclosure, so their review assignment stays held and no agent reviews them. The owner reviews the linked advisory and the lock diff before merging.

## Milestone review

Each code PR has only one reviewer, so two reviewers go over the whole milestone before it closes, split by area (owner, 2026-12-27). A long milestone gets one more such review halfway: the owner says when. It has no PR, so the review checks and their commands don't apply.

1. **Prepare.** After `git fetch origin +main:refs/remotes/origin/main`, an agent gives the owner the range and the split. The range starts at the fixed point of § Milestone close, or at the commit of the halfway review, and ends at `origin/main`. The two areas are `analytics/` with `exact-app/`, and everything else (`omarchy/`, `infra/`, `tools/`, `.github/` and the docs that describe them). Move a folder to the other area if one side has most of the changes.
2. **Assign.** The owner picks two different agents. Give each the area where it wrote the least.
3. **Start.** Only the owner starts them, on included subscriptions: one fresh session per reviewer, with a read-only checkout of the end commit, its area and `AGENTS.md` § Review guidelines. Neither sees the other's findings, or the milestone's review records, until both are done.
4. **Record.** An agent writes every finding to `docs/reviews/m<milestone>/signoff.jsonl`, with the agent's name as `reviewer`, `signoff` as `stage`, the start of the range as `base_sha` and its end as `reviewed_sha`. The halfway review goes in the same file as `round` 1, and the closing one is then `round` 2. The summary comment on the spec issue names both reviewers, their areas and the range, also when a review found nothing or couldn't finish.
5. **Act.** File each real bug as a `needs-triage` issue. A confirmed Major that a PR's single reviewer missed is named in the retro, because ADR-0007 makes it a reason to go back to two reviewers per PR.

## Milestone close

- Check the exit gate: in `docs/poc-plan.md` up to M4, and in the acceptance criteria of the milestone's spec issues from M5 on.
- Run the closing § Milestone review.
- Run `mattpocock-skills:code-review` against the milestone's spec issue, over the whole milestone:
  - After `git fetch origin +main:refs/remotes/origin/main`, check out `origin/main`. The fixed point is the first parent of the milestone's first merged PR (`<merge commit>^1`): `a17c4c1` for M4, from [#112](https://github.com/kuangche-james/uncharted-xo/pull/112).
  - Write every finding to `docs/reviews/m<milestone>/signoff.jsonl` (schema in `docs/reviews/README.md`), so the retro tally counts it.
- Close the spec issue with a summary comment, then the GitHub milestone. Set the spec's Linear issue to Done by hand: closing a GitHub issue does not reach Linear, while title and body edits do, so mirror nothing else.
- Before the retro, run `.agents/skills/ponytail-audit/SKILL.md` on the whole repo and write every finding to `docs/reviews/m<milestone>/audit.jsonl` (schema in `docs/reviews/README.md`). File each real bug it finds as a `needs-triage` issue in the next milestone, and link the issues from the retro.
- Write a short retro as `docs/retros/m<n>.md`: what went well, what did not, and the changes agreed with the owner. Tally each review's unique and shared real findings from `docs/reviews/m<milestone>/*.jsonl` without the `*.attempts.jsonl` files (for example with `jq`) — plus, for M4, PR descriptions and review threads of earlier M4 PRs opened before `#128` merged — rather than hand-counting all PR descriptions. Owner active time is not recorded in M4 (owner, 2026-12-16).
- For each mistake class the retro finds twice or more, and the owner agrees to, file a `needs-triage` issue in the next milestone. Build it through the per-issue steps, following `.agents/skills/correct/SKILL.md`: make the class fail a check (lint, test or CI step) where it can, and prove the check on a real past bug. Keep its rule table in `CODING_STANDARDS.md`, not `AGENTS.md`; only judgement calls stay there as text.
