# Issue tracker: GitHub (mirrored to Linear)

Issues and specs for this repo live as GitHub issues. Use `gh api` (the REST API) for all operations: Claude Code cloud sessions block GitHub's GraphQL API, so `gh issue …` and `gh pr …` fail there with HTTP 403. Run the commands from the clone: `gh api` fills in `{owner}/{repo}` from its git remote.

## Conventions

- **Create an issue**: `gh api repos/{owner}/{repo}/issues -f title='...' -F body=@/tmp/body.md` (write the body to a file outside the clone with a heredoc first). Add `-F milestone=<number>` and `-f 'labels[]=<label>'` as needed.
- **Read an issue**: `gh api repos/{owner}/{repo}/issues/<number>` (body, labels, state), then `gh api 'repos/{owner}/{repo}/issues/<number>/comments?per_page=100'`.
- **List issues**: `gh api 'repos/{owner}/{repo}/issues?state=open&per_page=100' --jq '[.[] | select(.pull_request | not) | {number, title, labels: [.labels[].name]}]'`. This endpoint also returns PRs, which the `select` drops. Add `&labels=<label>` to the URL to filter by label; read comments per issue as above.
- **Comment on an issue**: `gh api repos/{owner}/{repo}/issues/<number>/comments -F body=@/tmp/comment.md`
- **Apply / remove labels**: `gh api repos/{owner}/{repo}/issues/<number>/labels -f 'labels[]=<label>'` / `gh api -X DELETE repos/{owner}/{repo}/issues/<number>/labels/<label>` (URL-encode a label with spaces here and in a `labels=` query)
- **Assign**: `gh api repos/{owner}/{repo}/issues/<number>/assignees -f "assignees[]=<login>"` (yourself: `$(gh api user --jq .login)`; REST takes a login, not `@me`)
- **Close**: comment as above, then `gh api -X PATCH repos/{owner}/{repo}/issues/<number> -f state=closed`
- **Database id** (what the sub-issue and dependency endpoints take): `gh api repos/{owner}/{repo}/issues/<number> --jq .id`, _not_ the `#number` or `node_id`

## Linear mirror

GitHub Issues are the source of truth for code work. Linear mirrors them for planning: team **Builder** (`BUI`), project **uncharted-xo**, one milestone per plan milestone. Builder's GitHub links are one-way, so an issue created in Linear never opens a GitHub issue.

- **Code work starts as a GitHub issue.** Create it in GitHub; the sync creates its Linear issue.
- **Non-code work may live only in Linear:** design, Figma, research and similar. Create these in Linear or with `@Linear` in `#p-uncharted-xo`, in project `uncharted-xo`.
- **When a Linear-only issue turns into code work,** create a GitHub issue for the code. Its synced Linear issue is new, so mark the two as related in Linear.
- **When you pick up an issue,** after assigning it in GitHub, set its synced Linear issue's project to `uncharted-xo` and its milestone to the current one. The Builder team also holds another project, so nothing files these automatically. Use the Linear MCP tools if you have them; otherwise ask the user.
- **Link GitHub issues by full URL in Linear text.** Linear can resolve a bare `#n` to an issue in another repo.

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `pulls` endpoints:

- **Read a PR**: `gh api repos/{owner}/{repo}/pulls/<number>`, its comments as for an issue plus `gh api repos/{owner}/{repo}/pulls/<number>/reviews` and `gh api repos/{owner}/{repo}/pulls/<number>/comments` (review comments), and `gh api repos/{owner}/{repo}/pulls/<number> -H 'Accept: application/vnd.github.diff'` for the diff.
- **List external PRs for triage**: `gh api 'repos/{owner}/{repo}/pulls?state=open&per_page=100'`, then keep only `author_association` of `CONTRIBUTOR`, `FIRST_TIME_CONTRIBUTOR`, or `NONE` (drop `OWNER`/`MEMBER`/`COLLABORATOR`).
- **Comment / label / close**: the issue forms above work on a PR's number; close with `gh api -X PATCH repos/{owner}/{repo}/pulls/<number> -f state=closed`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: `gh api repos/{owner}/{repo}/issues/42` answers for both, and its `pull_request` field is set only on a PR.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read the issue and its comments (§ Conventions).

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body. Create it as in § Conventions with `-f 'labels[]=wayfinder:map'`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (`gh api repos/{owner}/{repo}/issues/<map>/sub_issues -F sub_issue_id=<child-db-id>`, with the child's database id from § Conventions). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket is assigned to the driving dev.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api repos/{owner}/{repo}/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's **database id** (§ Conventions). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh api 'repos/{owner}/{repo}/issues/<map>/sub_issues?per_page=100'` keeping `state == "open"`, or the map's task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or an assignee; first in map order wins.
- **Claim**: assign the ticket to the driving dev (§ Conventions), the session's first write.
- **Resolve**: comment the answer, then close the ticket (§ Conventions), then append a context pointer (gist + link) to the map's Decisions-so-far.

Map rules from the M2 retro (`docs/retros/m2.md`):

- **Workstation first:** the map's first grilling ticket confirms where the owner runs each human step (laptop OS, Cloud Shell, phone) and records it in the map's Notes. Wizards and gate checks are designed for that place.
- **Gate-critical research runs something:** a research ticket whose answer a gate check depends on ends with a run (an Arch container or QEMU spike) or, at minimum, a reading of the upstream source at the pinned version. Its resolution comment says which.
- **Grilling form:** one question per message, always with a recommendation. A purely mechanical question (process, formatting, where a file lives) gets one line of background, the options and the recommendation. A design question keeps the full form: background with how sure each fact is, why it matters for the milestone goal, options and a recommendation.
- **Issue size at the split ticket:** split a build issue that adds more than one long-running unit, or more than about 300 lines of non-test code. Tests don't count.
