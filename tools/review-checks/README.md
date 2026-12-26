# Review checks

Selects the two agents that review a pull request and shows each one as an advisory check that waits for the owner ([#236](https://github.com/kuangche-james/uncharted-xo/issues/236), part of [#150](https://github.com/kuangche-james/uncharted-xo/issues/150)). It never starts a review and never contacts a provider. Python 3.12 and the standard library.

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

## Limits

- Commit addresses can be forged, and the owner's address also signs Codex's commits. So Codex, Antigravity and a human are usually **declared only**.
- Agents work through the owner's GitHub login, so GitHub can't show whether the owner or an agent corrected a description.
- Holding a PR leaves checks that are already on that commit in place. Whatever publishes a result has to check authorship again.
- GitHub marks a check that waits more than 14 days as `stale`. The next event on the PR, such as an edit, replaces it.
- A Dependabot PR has no AI Disclosure, so it is held. The owner reviews it as before (`docs/agents/sdlc.md` § Dependabot PRs).
- The tests use a fake GitHub. `client.py`, the real one, has no test of its own.
