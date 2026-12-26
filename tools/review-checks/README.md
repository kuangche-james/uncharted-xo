# Review checks

Selects the two agents that review a pull request and shows each one as an advisory check that waits for the owner ([#236](https://github.com/kuangche-james/uncharted-xo/issues/236), part of [#150](https://github.com/kuangche-james/uncharted-xo/issues/150)). Selecting never starts a review and never contacts a provider. A separate trusted publisher then shows each owner-started review ([#237](https://github.com/kuangche-james/uncharted-xo/issues/237)). Python 3.12 and the standard library.

Run the tests from the repository root (offline):

```sh
python3 -B -m unittest discover -s tools/review-checks -v
```

`.github/workflows/review-checks.yml` runs `assign.py <PR number>` from `main` when a PR is opened, reopened, marked ready, edited or pushed to.

## Who reviews

| Primary author | Reviewers |
| --- | --- |
| Codex | Claude and Antigravity |
| Claude | Codex and Antigravity |
| Antigravity | Codex and Claude |
| Human, PR number modulo 3 is 0 | Codex and Claude |
| Human, modulo 3 is 1 | Claude and Antigravity |
| Human, modulo 3 is 2 | Antigravity and Codex |

An agent that only contributed can still review, and its check says so under **Overlap**. A human PR with agent contributors uses the rotation too.

Drafts and closed PRs get nothing. A PR that changes only `docs/reviews/` gets no reviewers.

## Authorship

The rules read two lines of the PR's `## AI Disclosure`, using only the names `codex`, `claude`, `antigravity` and `human`:

```markdown
- **Primary author:** claude
- **Contributors:** codex, human
```

Write `none` when nobody else contributed. The lines are compared with the PR's commits: an agent whose address signed a commit, as author or in a `Co-Authored-By` line, is **verified in the commits**. Everyone else is **declared only**. The PR is held for the owner when:

- a line is missing, repeated or has another name;
- an agent signed a commit but isn't in the disclosure;
- one agent authored every commit but isn't the primary author;
- GitHub didn't list every commit (it stops at 250).

The owner settles it by correcting the description, or the commits. That runs the selection again.

## Checks

| Name | When | State |
| --- | --- | --- |
| `Review: Codex`, `Review: Claude`, `Review: Antigravity` | One for each assigned reviewer | `queued` until the owner starts the review; `cancelled` if a corrected author changes the assignment |
| `Review assignment` | The PR is held | `failure` with the reason, then `success` once settled |
| `Review assignment` | Only `docs/reviews/` changed | `skipped` with the reason |

Each check has the `external_id` `review-checks/v1/<codex, claude, antigravity or assignment>/<UUID>`. The UUID is made once per check. Running again on the same commit keeps the checks and their results, and creates only what is missing.

## Publishing a review

A review and its publication are separate ([#237](https://github.com/kuangche-james/uncharted-xo/issues/237)). The reviewer reads the PR and can write nothing. `publisher.py` runs only from `main`, treats the result as untrusted text, and is the only part that writes checks and comments. In `.github/workflows/claude.yml` these are the jobs `start`, `review` and `publish`.

1. **Start.** `publisher.py start <reviewer>` opens an attempt when the owner comments `@<reviewer> review …` on an open, ready PR to which that reviewer is assigned. The check becomes `in_progress` and shows the revision and the attempt ID. A comment that an app posted in the owner's name doesn't count, so an agent can't start a review. Asking again after a finished attempt makes a new check with the same `external_id`.
2. **Seal.** `publisher.py seal` checks that the attempt is open, that its commit is still the PR's head and that the result has the agreed form. It then shows only that a result is in, with a SHA-256 of it. A clean result and a bad one look the same. The result itself is kept as the artifact `review-<PR>-<head SHA>-<reviewer>`.
3. **Release.** `publisher.py release` does nothing until both assigned reviewers are sealed. Then it posts each review as a comment and completes its check: `failure` with a P0 or P1, `neutral` with only P2 or P3, `success` with no findings. Running it again posts nothing twice.

A result is one JSON object, `{"findings": [...]}`. Each finding has exactly `priority` (`P0` to `P3`), `path`, `line` (or null), `title` and `body`. Anything else ends the attempt as `failure`, never as clean. The reviewer's words are posted inside a code block with mentions broken, so they can't call a provider or another person.

### Forks

The owner has to allow every head commit of a fork, for all three reviewers, by typing this as a PR comment with the full SHA:

```text
/authorize-review <40-character head SHA>
```

It is checked before the review, before sealing and before publishing. A push changes the SHA and so ends the authorization, and deleting the comment withdraws it. An edited comment doesn't count.

### How each route stays independent

| Route | What the reviewer can see | What the owner does |
| --- | --- | --- |
| Claude in GitHub Actions | The guidelines from `main`, plus the diff and files of the exact head as plain files. No PR description, comments or `docs/reviews/`. Its only tools are Read, Grep and Glob. | Comments `@claude review this PR` |
| Claude Code, Codex or Antigravity session | Whatever the session can open | Starts a new session with a read-only checkout of the head. Gives it neither the PR page nor another review. Doesn't post its result on the PR while the other review is open. |
| Codex on GitHub | The PR page, probably with its comments. It posts its own review at once, so nothing can hold it back. | Requests it before any other review or self-review finding is on the PR. The Claude job can't see it. |

Self-review findings stay off the PR, its description and its branch until both reviews are released.

## Limits

- Commit addresses can be forged, and the owner's address also signs Codex's commits. So Codex, Antigravity and a human are usually **declared only**.
- Agents work through the owner's GitHub login, so GitHub can't show whether the owner or an agent corrected a description.
- Holding a PR leaves checks that are already on that commit in place. Whatever publishes a result has to check authorship again.
- GitHub marks a check that waits more than 14 days as `stale`. The next event on the PR, such as an edit, replaces it.
- A Dependabot PR has no AI Disclosure, so it is held. The owner reviews it as before (`docs/agents/sdlc.md` § Dependabot PRs).
- The repository is public, so someone signed in to GitHub can download a sealed result before its release. Sealing keeps it from the reviewers, not from the public.
- The Claude action needs the owner's subscription token and a read-only GitHub token in its own process. Claude has no tool that runs a command or uses the network, and can't read `/proc`.
- If one review never finishes, the other stays sealed. The owner can start the missing one again.
- Only the Claude workflow calls `publisher.py` so far. [#239](https://github.com/kuangche-james/uncharted-xo/issues/239) brings in Codex receipts and signed-in sessions.
- GitHub runs comment workflows from `main`, so `claude.yml` can only be tried for real after it is merged. Until then the tests read the file and run its file-layout step.
- The tests use a fake GitHub. `client.py`, the real one, has no test of its own.
