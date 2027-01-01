# GitHub issues and Linear ownership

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

## Linear and GitHub

Use GitHub for engineering issues, acceptance criteria, dependencies, PRs, CI and reviews. Coordinate selection, ownership, progress and handoffs in Linear, team **Builder** (`BUI`), project **uncharted-xo**. Creating a Linear issue doesn't open a GitHub issue.

- **Code work starts as a GitHub issue.** Create it in GitHub; the sync creates its Linear issue.
- **Non-code work may live only in Linear:** design, Figma, research and similar. Create these in Linear or with `@Linear` in `#p-uncharted-xo`, in project `uncharted-xo`.
- **When a Linear-only issue turns into code work,** create a GitHub issue for the code. Its synced Linear issue is new, so mark the two as related in Linear.
- **Link GitHub issues by full URL in Linear text.** Linear can resolve a bare `#n` to an issue in another repo.

## Claim implementation work

Humans and agents follow the same steps. Keep unprioritized work in **Backlog**. The owner selects work in Linear and can move an available item to **Todo** or direct you to do so.

1. **Check both trackers.** Read the live GitHub issue and comments, open blockers (§ Wayfinding operations), linked branches and PRs. For new work require an open, unblocked issue with no competing work. Match its synced Builder item by full GitHub URL. Read the assignee, labels, full comment history and linked PRs. Respect any existing claim, even if idle. A free Todo has no outstanding claim, ownership label or unexplained activity. Require the owner's selection and a free Todo for new work. File it under `uncharted-xo` and the corresponding GitHub milestone if unset.
2. **Confirm accountability.** Retain the accountable human or assign them on GitHub if missing. Verify the Linear assignee. Use Builder's single-select `agent` group for the implementer. The choices are `agent:codex`, `agent:claude`, `agent:antigravity` and `agent:human` (shown as e.g. `agent › codex`). Reviewers stay separate. Leave labels untouched until the claim check in step 3. Sync can copy the child name (`codex`) to GitHub. Leave that copy to sync. GitHub triage and PR authorship remain independent.
3. **Claim and verify.** Add a top-level Linear comment with a unique public-safe reference per session, e.g. `Claim · agent:codex · docs/123-checks-a72b`. Use a fresh branch name or add a suffix when sharing a branch. Reload the item and full history. Require Todo, your sole outstanding claim and no ownership label or competing activity. Add only the matching label, preserve all other labels and set **In Progress**. Before editing, on resume and before each push or publication, reload both trackers. Verify your exact reference, sole owner label, assignee, expected state and branch or PR against the live work.

**A readback cannot lock an issue.** At every check count all claim references without a matching release, including two sessions using the same label. If claims compete or records disagree, stop affected edits and publication, preserve both branches and local changes, and ask the owner to resolve the conflict. Record the owner's choice and close only the superseded references explicitly. Recheck before proceeding.

For a missing, delayed or ambiguous mirror, pause and ask the owner to reconcile the sync. Wait for one matching item. Avoid creating a duplicate. If you lack access, have the owner perform and confirm each Linear check and write for you before proceeding.

After a failed or interrupted write, reload before retrying. If the outcome is uncertain, apply the same stop rule. Have the owner reconcile the history with both parties, record any release by reference, restore the chosen claim and state or confirm availability. Verify the result.

### Track progress

- **In Review** requires a linked open PR. Verify the link and state after opening. Keep the claim through review. If the PR closes unmerged, return to **In Progress** for continued work or release it. On reopening, recheck the claim and head.
- Builder can move work on start, review or merge. An early state grants no claim. Check GitHub and reconcile unexpected transitions with the owner. Correct a lagging state after verifying the event. Treat early **Done** as provisional. Keep the claim until [step 8](sdlc.md#per-issue-steps) verifies merge and issue closure. Only then finish as **Done**. For a reopened issue, repeat the owner selection and checks. Return available work to **Todo**.
- **Existing work** at rollout or a reopened PR with a released claim may already have a branch or open PR. Pause for the owner to confirm the implementer, branch and head. After resolving old references, record a fresh claim in place using the same checks, allowing the confirmed work and its state instead of requiring an empty Todo. Verify **In Review** with the linked open PR or **In Progress** otherwise before resuming.

### Release or hand off

Stop work. Recheck the exact claim before changing it. Append a Linear comment naming the reference, progress, branch or PR, head SHA and next action. Keep the [handoff evidence](../../tools/cloud/README.md#hand-off-an-issue) with the issue or PR.

- **Release** only with no open PR. If the PR stays open, retain or transfer the claim. Otherwise record `Release · <ref>`, reload to check for competing activity, remove only that claim's label and verify no outstanding claim or owner label remains. Use **Todo** for available work without an open PR and **Done** for verified completion.
- **Transfer** with the owner's agreement. Record `Release · <old> → Claim · <new agent> · <fresh ref>` in one comment. Verify the transfer is the sole pending change. Switch the group selection to the recipient, retaining **In Review** for a linked open PR or **In Progress** otherwise. Only the recipient may continue, after verifying the new claim and matching head. Preserve original authorship and check reviewer eligibility again.

### Worked examples

| Event | Expected Linear state and who may proceed |
| --- | --- |
| Owner selects a Backlog item | Free Todo → In Progress after Codex verifies claim A → In Review with linked PR. A retains the claim through an early Done. After verified merge and closure, Done with no claim. |
| Codex A and Claude B, or Codex A and Codex B, both claim | Even if In Progress shows one label, both pause. Only the owner's choice continues after the other reference is released and the survivor verified. |
| Human B takes over A's PR | In Review throughout. A stops. B verifies `agent:human`, reference B and the PR head before continuing. |
| A times out after posting a claim | Todo with an outstanding reference is unavailable. Nobody proceeds until reconciled to verified A in In Progress or released to free Todo. |
| GitHub issue arrives before its mirror | No Linear state yet. Nobody starts until sync, selection and verification. |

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
- **Frontier query**: list the map's open children (`gh api 'repos/{owner}/{repo}/issues/<map>/sub_issues?per_page=100'` keeping `state == "open"`, or the map's task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line). For planning tickets, skip assigned issues and take the first remaining in map order. For implementation, the owner selects available work in Linear. Retain the accountable assignee on release to Todo.
- **Claim**: for planning tickets, assign the driving dev (§ Conventions) as the session's first write. For implementation, use [the Linear claim procedure](#claim-implementation-work) even when GitHub already shows an assignee.
- **Resolve**: comment the answer, then close the ticket (§ Conventions), then append a context pointer (gist + link) to the map's Decisions-so-far.

Map rules from the M2 retro (`docs/retros/m2.md`):

- **Workstation first:** the map's first grilling ticket confirms where the owner runs each human step (laptop OS, Cloud Shell, phone) and records it in the map's Notes. Wizards and gate checks are designed for that place.
- **Gate-critical research runs something:** a research ticket whose answer a gate check depends on ends with a run (an Arch container or QEMU spike) or, at minimum, a reading of the upstream source at the pinned version. Its resolution comment says which.
- **Grilling form:** one question per message, always with a recommendation. A purely mechanical question (process, formatting, where a file lives) gets one line of background, the options and the recommendation. A design question keeps the full form: background with how sure each fact is, why it matters for the milestone goal, options and a recommendation.
- **Issue size at the split ticket:** split a build issue that adds more than one long-running unit, or more than about 300 lines of non-test code. Tests don't count.
