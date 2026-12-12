# Issue tracker: GitHub (mirrored to Linear)

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --comments`, filtering comments by `jq` and also fetching labels.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: `gh issue close <number> --comment "..."`

## Linear mirror

GitHub Issues are the source of truth for code work. Linear mirrors them for planning: team **Builder** (`BUI`), project **uncharted-xo**, one milestone per plan milestone (M1–M4). Builder's GitHub links are one-way, so an issue created in Linear never opens a GitHub issue.

- **Code work starts as a GitHub issue.** Create it in GitHub; the sync creates its Linear issue.
- **Non-code work may live only in Linear:** design, Figma, research and similar. Create these in Linear or with `@Linear` in `#p-uncharted-xo`, in project `uncharted-xo`.
- **When a Linear-only issue turns into code work,** create a GitHub issue for the code. Its synced Linear issue is new, so mark the two as related in Linear.
- **When you pick up an issue,** after assigning it in GitHub, set its synced Linear issue's project to `uncharted-xo` and its milestone to the current one. The Builder team also holds another project, so nothing files these automatically. Use the Linear MCP tools if you have them; otherwise ask the user.
- **Link GitHub issues by full URL in Linear text.** Linear can resolve a bare `#n` to an issue in another repo.

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments` and `gh pr diff <number>` for the diff.
- **List external PRs for triage**: `gh pr list --state open --json number,title,body,labels,author,authorAssociation,comments` then keep only `authorAssociation` of `CONTRIBUTOR`, `FIRST_TIME_CONTRIBUTOR`, or `NONE` (drop `OWNER`/`MEMBER`/`COLLABORATOR`).
- **Comment / label / close**: `gh pr comment`, `gh pr edit --add-label`/`--remove-label`, `gh pr close`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: resolve with `gh pr view 42` and fall back to `gh issue view 42`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Run `gh issue view <number> --comments`.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body. `gh issue create --label wayfinder:map`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (`gh api` on the sub-issues endpoint). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket is assigned to the driving dev.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh issue list --state open`, scoped to the map's sub-issues / task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or an assignee; first in map order wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, the session's first write.
- **Resolve**: `gh issue comment <n> --body "<answer>"`, then `gh issue close <n>`, then append a context pointer (gist + link) to the map's Decisions-so-far.

Map rules from the M2 retro (`docs/retros/m2.md`):

- **Workstation first:** the map's first grilling ticket confirms where the owner runs each human step (laptop OS, Cloud Shell, phone) and records it in the map's Notes. Wizards and gate checks are designed for that place.
- **Gate-critical research runs something:** a research ticket whose answer a gate check depends on ends with a run (an Arch container or QEMU spike) or, at minimum, a reading of the upstream source at the pinned version. Its resolution comment says which.
- **Grilling form:** one question per message, always with a recommendation. A purely mechanical question (process, formatting, where a file lives) gets one line of background, the options and the recommendation. A design question keeps the full form: background with how sure each fact is, why it matters for the milestone goal, options and a recommendation.
- **Issue size at the split ticket:** split a build issue that adds more than one long-running unit, or more than about 300 lines of non-test code. Tests don't count.
