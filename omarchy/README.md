# omarchy

Omarchy-Lite: what turns `arch-base-xo` into the headless desktop. Today this holds Omarchy's theme engine and its offline test ([#45](https://github.com/kuangche-james/uncharted-xo/issues/45)); `setup.sh` comes in [#46](https://github.com/kuangche-james/uncharted-xo/issues/46). Background: [docs/research/omarchy-headless-wayland.md](../docs/research/omarchy-headless-wayland.md).

| Path | What it is |
| --- | --- |
| `vendor/` | Omarchy's theme engine, copied unchanged from the commit in `vendor/SOURCE` (the full SHA, our only file here): `bin/omarchy-theme-set`, `bin/omarchy-hook`, each theme's `colors.toml` (24 themes), and Omarchy's `LICENSE` (MIT). Nothing else from Omarchy. |
| `stand-ins` | The 28 Omarchy commands the engine calls with stderr showing, which Omarchy-Lite leaves out. `setup.sh` ([#46](https://github.com/kuangche-james/uncharted-xo/issues/46)) will link each to `/usr/bin/true` in `/usr/local/bin`, so a theme switch prints nothing on stderr. Three more calls the engine silences stay unstubbed; the file's header names them. |
| `test/` | Offline bats tests: `omarchy/test/run.sh`. |

## Why a vendored copy

The `omarchy` package hard-depends on `sddm`, Quickshell, `uwsm`, PipeWire and, on x86_64, the Limine boot stack, so Omarchy-Lite copies only the two scripts and the themes ([#31](https://github.com/kuangche-james/uncharted-xo/issues/31), decided in [#35](https://github.com/kuangche-james/uncharted-xo/issues/35)). On the VM (from #46) the scripts go in `/usr/local/bin`, the themes in `~arch/.config/omarchy/themes/<name>/colors.toml`, and `OMARCHY_PATH` stays unset. Only `colors.toml` is staged, which is all `analytics/src/analytics/theme.py` reads. Hyprland's border colors will be fixed in our own Hyprland config (#46), not themed.

## Engine rules

Anything that calls `omarchy-theme-set` (scripts, systemd units, `setup.sh`) must follow these:

- **Never set `OMARCHY_THEME_HEADLESS=1`.** It skips the `theme-set` hook, so the Surfaces never reload. `OMARCHY_THEME_OFFLINE=1` does the same and is banned too.
- **Set `OMARCHY_THEME_WAIT=1` for non-terminal callers.** Without a terminal, the engine runs the hook in the background and returns first, and a systemd unit may kill the hook when it ends.
- **The hook path is exactly `~/.config/omarchy/hooks/theme-set` or a file in `~/.config/omarchy/hooks/theme-set.d/` (except `*.sample`).** A `theme-set*` glob does not work: `theme-set-foo` never runs.

The test enforces the first rule by refusing either variable anywhere under `omarchy/` outside `omarchy/vendor/`, `omarchy/test/` and Markdown.

## Testing (offline)

```bash
omarchy/test/run.sh   # needs bats-core
```

Each test gets a throwaway `$HOME` laid out like the VM's `arch` user, with the stand-ins on `PATH` and `OMARCHY_THEME_WAIT=1`. It checks that a switch writes `current/theme/colors.toml` and `theme.name`, that the hook at the exact path runs, that stderr has no `command not found`, and that every vendored theme switches with nothing on stderr. The `omarchy` CI workflow runs it, with `shellcheck`, on every change under `omarchy/`.

## Moving to a new Omarchy commit

1. Copy `bin/omarchy-theme-set`, `bin/omarchy-hook`, `LICENSE` and every `themes/*/colors.toml` from the new commit into `vendor/`, and write its full SHA to `vendor/SOURCE`.
2. Run `omarchy/test/run.sh`. A `command not found` failure names a command the new engine calls: add it to `stand-ins`. The test cannot see calls whose stderr the engine silences, so also diff the `omarchy-*` commands `omarchy-theme-set` calls against `stand-ins` and its header.
3. Re-check the three rules above against the new `omarchy-theme-set` (`OMARCHY_THEME_HEADLESS`, `OMARCHY_THEME_WAIT`, and how `omarchy-hook` finds hooks).
