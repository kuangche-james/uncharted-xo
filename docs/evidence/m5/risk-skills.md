# M5 · Risk-assessment skills

[Issue #323](https://github.com/kuangche-james/uncharted-xo/issues/323), for the evaluation in [#321](https://github.com/kuangche-james/uncharted-xo/issues/321) · [How to use them](../../agents/sdlc.md#risk-assessment-trial-m5)

Checked on 2026-12-27 in one Claude Code Cloud session, by Claude Code.

## Pinned versions

| Skill | Upstream commit |
| --- | --- |
| `doubt-driven-development` | [addyosmani/agent-skills@702dac3](https://github.com/addyosmani/agent-skills/tree/702dac3bb2282d8c88c003acb15070e21331cd08/skills/doubt-driven-development) |
| `blast-radius` | [cursor/plugins@3f7f415](https://github.com/cursor/plugins/tree/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/blast-radius) |
| `pr` | [mattpocock/skills@688f28b](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills/engineering/pr) |

## Comparison with upstream

Each file was downloaded again from `raw.githubusercontent.com` at the commit in `SOURCE` and compared byte for byte. The file list was compared with the upstream folder's. Nothing is missing, and only `SOURCE` and `LICENSE` are added. `LICENSE` is the upstream repo's, or `pstack`'s for `blast-radius`.

| File | SHA-256 (first 16) | Result |
| --- | --- | --- |
| `doubt-driven-development/SKILL.md` | `f2f381941259630d` | same |
| `doubt-driven-development/references/shared/orchestration-patterns.md` | `61e543d86f19f86b` | same |
| `doubt-driven-development/LICENSE` | `6f202f8bd568cd73` | same |
| `blast-radius/SKILL.md` | `4248d03e22365207` | same |
| `blast-radius/LICENSE` | `bc957ca6bee02792` | same |
| `pr/SKILL.md` | `ab63f1cf78647389` | same |
| `pr/CREDITS.md` | `a7a087127665d729` | same |
| `pr/agents/openai.yaml` | `2295b586624db4ef` | same |
| `pr/LICENSE` | `0e7ac423bf2c6e22` | same |

## Discovery

| Agent | Check | Result |
| --- | --- | --- |
| Codex | Codex CLI 0.180.0, not signed in: `codex debug prompt-input hi` | All three are in the prompt's skill list. It showed names and paths without descriptions, for the older skills too, so `AGENTS.md` has to say when to use each one. It also listed `blast-radius`, whose `disable-model-invocation: true` it doesn't apply. |
| Antigravity | [Its docs](https://antigravity.google/docs/skills/), read 2026-12-27, and Gemini CLI 0.74.1 as a stand-in: `gemini skills list` with `GEMINI_CLI_TRUST_WORKSPACE=true` | The docs say the app and the CLI load `<workspace-root>/.agents/skills/<skill-folder>/`, and scan it one level deep, which is this repo's layout. Gemini CLI, a different Google tool, lists all three as enabled, and none in a folder it doesn't trust. The real Antigravity CLI 1.6.4 was installed too, but it lists no skills before a Google sign-in, which this session doesn't have. A listing from a signed-in Antigravity is still to be recorded. |
| Claude Code | This session's skill list, then reading `.agents/skills/<name>/SKILL.md` | None of the three vendored copies is in the list, as expected. All three can be read by path. The installed `mattpocock-skills` plugin offers its own `pr`, so the trial names the vendored copy. |

`tools/cloud/check.sh skills` counts 21 skills before this change and 24 after.
