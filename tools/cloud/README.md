# tools/cloud

`check.sh` tells you, before you start an issue, whether this session can run the checks that issue needs, and where the project skills are ([#231](https://github.com/kuangche-james/uncharted-xo/issues/231)). It changes nothing.

## Check a session

From the repo root, name the areas your issue touches. With no area it checks them all. The two Arch areas need more than a usual sandbox has, so expect them to be missing.

```bash
tools/cloud/check.sh skills workflow analytics
```

| Area | What it stands for (commands: `AGENTS.md`) | CI check that covers it |
| --- | --- | --- |
| `skills` | The vendored skills in `.agents/skills/` | none |
| `workflow` | `git` and `gh`, to pick up an issue and open a PR | none |
| `analytics` | `analytics/` Setup, Lint and Test | `analytics` |
| `shell-standards` | `tools/shell/` and this folder | `shell-standards` |
| `infra` | `infra/gcp/` Lint and offline Test | `infra` |
| `omarchy` | `omarchy/` Lint and offline Test; run `analytics` Setup first | `omarchy` |
| `exact-app` | `exact-app/` Lint and offline Test | `exact-app` |
| `arch-setup` | `omarchy/test/container.sh`, in Docker | `setup-container` |
| `arch-exact` | `exact-app/scripts/check.sh`, in the Arch root `sandbox-root.sh` makes | `exact-app` |

- **`OK`** (exit 0 when every area asked for is OK): the tools are there and run. Start the issue with the baseline in `docs/agents/sdlc.md` step 1.
- **`MISSING`** (exit 1): the lines under it name the tool, its repair on Debian or Ubuntu, and the CI check. Repair it if you can, then run `check.sh` again. If the platform doesn't allow the repair, leave the area to that CI check, as `docs/agents/sdlc.md` step 3 says.
- **Exit 2**: the area name is wrong.

`skills` and `workflow` have no CI check. If they can't be repaired, use another session.

## Each platform

`check.sh` is the same everywhere. What differs is how the agent finds a skill and where a repair has to go to outlast the session.

| | Claude Code Cloud | Codex Cloud | Antigravity Remote Agent |
| --- | --- | --- | --- |
| Finds the skills | Doesn't discover `.agents/skills/`: read `.agents/skills/<name>/SKILL.md` by path, or use the `mattpocock-skills` plugin where installed | Discovers `.agents/skills/` | Discovers `.agents/skills/` |
| Repair that lasts | The cloud environment's setup script | The environment's setup script | Unknown |
| `check.sh` run there | 2026-12-26, a fresh session: all but the two Arch areas OK | Not yet | No full result recorded yet |
| Known gaps | Docker is installed, but its daemon isn't running. `zstd` is missing. Hosts outside the environment's allowlist are blocked. | OpenAI's public [base image](https://github.com/openai/codex-universal/blob/main/Dockerfile) (read 2026-12-26) installs `git`, `jq` and `uv`, but doesn't name `gh`, `bats`, `qemu-utils`, Docker or `zstd`. The owner's setup may add them. | `python3` is a `pyenv` shim, so apt's `python3-yaml` doesn't reach it: use `python3 -m pip install pyyaml` (reported by an Antigravity session, 2026-12-26). The rest is unknown. |

"Unknown" means nobody has checked. The first session on a platform to run `check.sh` updates its column.

## What an OK doesn't prove

- **Network:** `check.sh` doesn't use it. `uv sync`, the pinned shellcheck and both Arch areas download, so a blocked host shows only when they run.
- **Access:** it doesn't test `gh`'s sign-in, or whether the session may push.
- **The checks themselves:** an OK means they can start, not that they pass.

## Test

`tools/cloud/test/run.sh` (bats and git) runs `check.sh` with fake tools and takes away each tool an area needs, one at a time. A new area, or a new tool in a suite, needs a line in that test's table. The `shell-standards` CI job runs it.
