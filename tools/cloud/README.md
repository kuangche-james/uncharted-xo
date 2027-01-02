# tools/cloud

`check.sh` tells you, before you start an issue, whether this session can run the checks that issue needs, and where the project skills are ([#231](https://github.com/kuangche-james/uncharted-xo/issues/231)). It changes nothing.

## Check a session

From the repo root, name the areas your issue touches. With no area it checks them all. In a fresh session the two Arch areas are usually missing; [Repair a session](#repair-a-session) says how to get them.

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
| `arch-setup` | `omarchy/test/container.sh` and `omarchy/test/systemd.sh`, in Docker | `setup-container`, `systemd-container` |
| `arch-exact` | `exact-app/scripts/check.sh`, in the Arch root `sandbox-root.sh` makes | `exact-app` |

- **`OK`** (exit 0 when every area asked for is OK): the tools are there and run. Start the issue with the baseline in `docs/agents/sdlc.md` step 1.
- **`MISSING`** (exit 1): the lines under it name the tool, its repair on Debian or Ubuntu, and the CI check. Follow [Repair a session](#repair-a-session).
- **Exit 2**: the area name is wrong.

## Repair a session

1. **Repair only what your issue needs.** Run the repair `check.sh` prints, for the areas you named. For a missing tool it is a command to run as printed, except for `gh`; the other lines say in words what to do. A repair adds one tool, so there is no need to rebuild the environment or reinstall what works.
2. **Run `check.sh` again** with the same areas, then the area's own command from `AGENTS.md`. Only that command shows that the check passes.
3. **If the repair fails or the platform forbids it,** leave the area to the CI check `check.sh` names (`docs/agents/sdlc.md` step 3). `skills` and `workflow` have no CI check: use another session.
4. **If a host is blocked,** ask the owner to allow it in the environment's network settings, and use the CI check meanwhile.

Two repairs need care:

- **`uv`:** the `export PATH` in its repair lasts for one shell. If your agent starts a new shell for each command, put the `export` in front of each one.
- **Docker:** `sudo dockerd` doesn't return, so start it in the background and give it a few seconds: `sudo dockerd > /tmp/dockerd.log 2>&1 &`. If `check.sh` still can't reach it, read that log. The Docker commands need root or membership of the `docker` group; without either, use the CI check. When you're done, stop only a daemon you started: `sudo kill "$(cat /var/run/docker.pid)"`.

A repair is lost with the session. To keep it, add it to the environment's setup script (the owner does this).

[The recorded run](../../docs/evidence/m5/session-repair.md) shows a missing tool, its repair and the recheck, with the tested revision.

## Hand off an issue

When agents change, leave a short note on the issue or PR. See the [browser handoff for #233](../../docs/evidence/m5/handoff.md). Include the issue, branch, full head SHA, original author and contributors. List native and delegated checks with tested SHAs and evidence links, open findings, quota limits and who does what next. Use sanitized metadata only. Omit prompts, logs, credentials and private session links.

Before continuing, compare the latest commit on the PR's **Commits** tab (or the branch before a PR opens) with the note and each check's tested SHA. Mark mismatches **STALE** and refresh the note after a push. Keep pending or unrun checks explicit. Count delegated verification only when it passes on the matching revision ([#221, Testing Decisions](https://github.com/kuangche-james/uncharted-xo/issues/221)). For a check this host cannot run, follow [SDLC step 3](../../docs/agents/sdlc.md#per-issue-steps) for the CI fallback.

## Where the Arch checks run

| Area | In the session | In CI |
| --- | --- | --- |
| `arch-setup` | Docker's daemon, then the `docker run` command and `omarchy/test/systemd.sh`, as in [`omarchy/README.md`](../../omarchy/README.md) (about 1 minute each) | `setup-container`, `systemd-container` |
| `arch-exact` | `zstd` and the right to mount, then `sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh` (about 15 minutes the first time); before you delete the Arch root, [unmount it](../../exact-app/README.md) | `exact-app` |

On a PR, each CI check starts only if certain folders change ([the list](../../docs/agents/sdlc.md#systems-and-their-roles)). For any other PR, run its workflow by hand on the branch: Actions, then **Omarchy CI** or **Exact app CI**, then **Run workflow**.

### Behind a proxy

Claude Code Cloud's proxy re-signs TLS. `sandbox-root.sh` handles that itself. The Docker check needs the proxy settings and its certificate:

```bash
docker run --rm --network host \
  -e HTTPS_PROXY -e https_proxy -e NO_PROXY -e no_proxy -e UV_SYSTEM_CERTS=1 \
  -v ~/.ccr/ca-bundle.crt:/etc/ca-certificates/trust-source/anchors/sandbox-ca.crt:ro \
  -v "$PWD:/src:ro" archlinux:latest \
  sh -c 'update-ca-trust && exec bash /src/omarchy/test/container.sh'
```

`omarchy/test/systemd.sh` passes its arguments on to `docker run` and trusts the certificate itself:

```bash
omarchy/test/systemd.sh --network host \
  -e HTTPS_PROXY -e https_proxy -e NO_PROXY -e no_proxy \
  -v ~/.ccr/ca-bundle.crt:/etc/ca-certificates/trust-source/anchors/sandbox-ca.crt:ro
```

## Each platform

`check.sh` is the same everywhere. What differs is how the agent finds a skill and where a repair has to go to outlast the session.

| | Claude Code Cloud | Codex Cloud | Antigravity Remote Agent |
| --- | --- | --- | --- |
| Finds the skills | Doesn't discover `.agents/skills/`: read `.agents/skills/<name>/SKILL.md` by path, or use the `mattpocock-skills` plugin where installed | Discovers `.agents/skills/` | Discovers `.agents/skills/` |
| Repair that lasts | The cloud environment's setup script | The environment's setup script | Unknown |
| `check.sh` run there | 2026-12-26, a fresh session: all but the two Arch areas OK. After their repairs: all OK | 2026-12-26 at [92cdddf](https://github.com/kuangche-james/uncharted-xo/commit/92cdddfc8cdea3cbd048b28d6b6ed4b74f31e50f), eight areas OK after the path adjustments below. `arch-exact` could not run without `sudo`. | No full result recorded yet |
| Known gaps | At the start, Docker's daemon isn't running and `zstd` is missing; both can be repaired. Docker Hub may refuse a download for a while (rate limit). Hosts outside the environment's allowlist are blocked. | In that session, Bats and QEMU needed `/workspace/.xo-tools/usr/bin` on `PATH` and `/workspace/.xo-tools/usr/lib/x86_64-linux-gnu` on `LD_LIBRARY_PATH`. Two idle tests needed [Omarchy CI on `ad2fd45`](https://github.com/kuangche-james/uncharted-xo/actions/runs/51917206141/job/160515790238) because `/proc/locks` hid the held setup lock. | `python3` is a `pyenv` shim, so apt's `python3-yaml` doesn't reach it: use `python3 -m pip install pyyaml` (reported by an Antigravity session, 2026-12-26). The rest is unknown. |

"Unknown" means nobody has checked. The first session on a platform to run `check.sh` updates its column.

## What an OK doesn't prove

- **Network:** `check.sh` doesn't use it. `uv sync`, the pinned shellcheck and both Arch areas download, so a blocked host shows only when they run.
- **Access:** it doesn't test `gh`'s sign-in, or whether the session may push.
- **The checks themselves:** an OK means they can start, not that they pass.

## Test

`tools/cloud/test/run.sh` (bats and git) runs `check.sh` with fake tools and takes away each tool an area needs, one at a time. It also runs the printed repairs for apt tools and `uv` against a fake `apt-get` and `pipx`, and checks the area again. A new area, or a new tool in a suite, needs a line in those tests' tables, and a new apt package one in `fake_apt`. The `shell-standards` CI job runs it.
