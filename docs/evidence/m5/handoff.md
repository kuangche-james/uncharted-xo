# M5 · Browser handoff

[Issue #233](https://github.com/kuangche-james/uncharted-xo/issues/233) · [Spec #221](https://github.com/kuangche-james/uncharted-xo/issues/221) · [Handoff guide](../../../tools/cloud/README.md#hand-off-an-issue)

**#233 stays open until the owner verifies the handoff.** In the browser, open [PR #297’s commits](https://github.com/kuangche-james/uncharted-xo/pull/297/commits) and compare the last SHA with the checks below. Record acceptance or the remaining blocker on [#233](https://github.com/kuangche-james/uncharted-xo/issues/233). Merging this advisory record does not record owner acceptance.

## Replay point · 2026-12-26 at 06:40:26 UTC

This drill uses [issue #232](https://github.com/kuangche-james/uncharted-xo/issues/232) and [PR #297](https://github.com/kuangche-james/uncharted-xo/pull/297) before the fix. The PR has since merged.

- **Original author** — Claude Code (Opus 5.6), Claude Code Cloud. Codex Cloud prepared the replay. No quota limit was reported.
- **Branch** — `claude/project-thread-gf6pc9` at [`2b12fce5bc360d3d1306b2087c363dcc6423e01a`](https://github.com/kuangche-james/uncharted-xo/commit/2b12fce5bc360d3d1306b2087c363dcc6423e01a).
- **STALE at handoff** — The [native 18/18 pass as root](session-repair.md) tested `0ac368e46a4478549c298ccdc4b80490ae97a635`. It could not establish a pass on `2b12fce` or for a non-root user.
- **Open at handoff** — The [19 self-review findings](https://github.com/kuangche-james/uncharted-xo/blob/2b12fce5bc360d3d1306b2087c363dcc6423e01a/docs/reviews/m5/pr-297.jsonl) were fixed or answered. CI found a separate failure. The test double for `sudo` rejected `-n` for a non-root user.
- **Next in the drill** — The receiving agent should reproduce the failure as a non-root user, fix the test double and verify the new head.

## What changed after the handoff

The [fix](https://github.com/kuangche-james/uncharted-xo/commit/5cb32fb98003c75ffe1c8b9234fb29bb5e2be98f) closed [finding pr297-20](https://github.com/kuangche-james/uncharted-xo/blob/3cec786b215fedc648e1c672868fdfc51f8eda8c/docs/reviews/m5/pr-297.jsonl#L20). Every result on `2b12fce` is **STALE** for the final PR head [`3cec786b215fedc648e1c672868fdfc51f8eda8c`](https://github.com/kuangche-james/uncharted-xo/commit/3cec786b215fedc648e1c672868fdfc51f8eda8c).

| GitHub check | At handoff · `2b12fce` (STALE) | Final PR head · `3cec786` |
| --- | --- | --- |
| analytics (required) | [Passed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910407580/job/160494142493) | [Passed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910560426/job/160494621374) |
| shell-standards (advisory) | [Failed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910407592/job/160494142522) | [Passed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910560425/job/160494621526) |
| omarchy | [Pending, passed at 06:49:26 UTC](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910407605/job/160494142731) | [Passed at 06:48:11 UTC](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910560461/job/160494621682) |
| setup-container | [Passed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910407605/job/160494142534) | [Passed](https://github.com/kuangche-james/uncharted-xo/actions/runs/51910560461/job/160494621960) |
| CodeQL | [Passed](https://github.com/kuangche-james/uncharted-xo/runs/160494308402) | [Passed](https://github.com/kuangche-james/uncharted-xo/runs/160494785143) |

The last Omarchy pass belongs to the **older** commit. Match the SHA even when the finish time looks newer.

Codex ran `tools/cloud/test/run.sh` as a non-root user on clean exports of `tools/cloud/` from both commits. Test 4 failed on `2b12fce` (17/18 passed). All 18 passed on `3cec786`.

A second Codex agent recovered the branch, issue, author, head, open finding and next action from the record. It identified the stale local pass. On [the expanded record at `ad2fd45`](https://github.com/kuangche-james/uncharted-xo/blob/ad2fd45cb5a2b48cf3a4b62e5c70348a867e51f1/docs/evidence/m5/handoff.md), it verified all ten job links, revisions and outcomes against GitHub, including the pending Omarchy run that finished 75 seconds after the final head’s run. Both agents used Codex Cloud.

In Chrome, Codex checked that the locally rendered record identifies the owner's next action and flags both sets of stale results. The owner's own browser check remains pending.
