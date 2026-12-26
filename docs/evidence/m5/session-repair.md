# M5 · Session repair verification

[Issue #232](https://github.com/kuangche-james/uncharted-xo/issues/232) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/0ac368e46a4478549c298ccdc4b80490ae97a635) · [Instructions and limits](../../../tools/cloud/README.md#repair-a-session)

Run on 2026-12-26 in one Claude Code Cloud session (Ubuntu 24.04, 4 vCPU, root), by Claude Code.

## A missing tool, repaired

`uv` and `uvx` were moved off `PATH` and `zstd` was removed. The session had already lacked `zstd` when it started.

| Step | Result |
| --- | --- |
| `tools/cloud/check.sh` | Exit 1. `skills` and `workflow` OK, the other seven areas missing. |
| The repair it printed for `uv`, run as printed | Exit 0. `pipx` installed uv 0.14.0. |
| The repair it printed for `zstd`, run as printed | Exit 0. |
| `tools/cloud/check.sh` again, in the same shell | `uv`'s areas and `arch-exact` OK. Only `arch-setup` still missing: Docker's daemon wasn't running. |
| `sudo dockerd` in the background, then `tools/cloud/check.sh` | Exit 0, all nine areas OK. |
| `uv sync --locked` and `uv run ruff check .` in `analytics/` | Both pass. `uv` kept the existing environment and downloaded nothing. |
| `tools/cloud/test/run.sh` | 18 of 18 tests pass, as root. As another user, one failed at this revision because its fake `sudo` didn't accept `-n`; a later commit in the same pull request fixes the test. |

The first version of the `uv` repair failed when run as printed, because it ended in prose. The tested revision fixes it.

## The Arch checks, in the session

These ran earlier in the same session on [48c7ad6](https://github.com/kuangche-james/uncharted-xo/commit/48c7ad6270c2c57330f9a7ea839294230e8e8714). The tested revision changes nothing under `omarchy/`, `exact-app/` or `analytics/`.

| Area | Repair | Check | Result |
| --- | --- | --- | --- |
| `arch-setup` | `sudo dockerd` in the background | `omarchy/test/container.sh`, with the command in [Behind a proxy](../../../tools/cloud/README.md#behind-a-proxy) | Passed in 1 minute |
| `arch-exact` | `zstd` | `exact-app/scripts/check.sh` in `sandbox-root.sh`'s Arch root | 13 of 13 tests passed, in 14 min 46 s with nothing cached |

## Not tested

- Codex Cloud and Antigravity Remote Agent.
- The repairs for the other tools, on a real system. The offline tests run every `apt-get` repair for a missing tool as printed, against a fake `apt-get`.
- A platform that forbids the repair. The offline tests cover what `check.sh` prints there.

## Repeat

Use a throwaway session where root may mount, from the repo root in Bash. For `uv`, first move `uv` and `uvx` to a folder that isn't on `PATH`, then use `analytics` in place of `arch-exact`.

```bash
tools/cloud/test/run.sh                  # offline, with fake tools
sudo apt-get remove -y zstd              # the controlled case
tools/cloud/check.sh arch-exact          # exit 1; run the repair it prints
tools/cloud/check.sh arch-exact          # exit 0
```
