# Coding standards

Read when writing a script (`docs/agents/sdlc.md` step 2) and when reviewing one (step 4: the Standards axis of `mattpocock-skills:code-review` reads this file). Each rule covers a kind of real bug that the M3 reviewers found again and again (`docs/retros/m3-reviewers.md` § Recurring classes). Cite the rule by its heading.

`tools/shell/shell-lint` checks the parts a script can tell, in CI and locally, and its errors name the fix. What it can't tell is yours to judge:

| Rule | Enforced by | Judgement call, review only |
| --- | --- | --- |
| [A failed probe is a failure](#a-failed-probe-is-a-failure) | Lint: no `[ -z "$(command)" ]` or `[ -n "$(command)" ]`, where a failed command looks like an empty answer | Every other way to trust a probe that failed; PASS only after a positive observation; a FAIL line means a non-zero exit |
| [A cancelled run puts back what it changed](#a-cancelled-run-puts-back-what-it-changed) | Helper: `cleanup_on_exit` in `tools/shell/cleanup.sh`, tested with INT, TERM, HUP and a closed output pipe. Lint: no signal traps of a script's own | Whether a script changes shared state, and whether its cleanup undoes all of it; one HUP test per script that uses the helper |
| [Every wait has a deadline](#every-wait-has-a-deadline) | Lint: no `curl` without `--max-time` or `timeout`, and no loop that sleeps between tries without reading the clock | Other network calls (`gcloud`, `git fetch`, `pacman`); that the loop really stops at its deadline and says what it saw last |

A line that is right as it stands ends in `# shell-lint: allowed, REASON`; without a reason it still fails.

## Shell scripts (`omarchy/`, `infra/gcp/` and `exact-app/scripts/`, but not `omarchy/vendor/` or `test/` folders)

### A failed probe is a failure

Every command whose output decides a result (`hyprctl`, `git status`, `findmnt`, `df`, `grim`, `journalctl`, `curl`, `tee`) has its exit status checked. If it fails, the result is FAIL, or the script stops, and the reason is printed. An empty answer counts as "nothing found" only when the command succeeded. A check prints PASS only after a positive observation, never because no error showed up. A script that prints a FAIL line exits non-zero.

M3 examples: `hyprctl`'s status trusted (96), a failing `git status` read as clean (98), a failed `grim` or an unreadable journal read as PASS (100), a refused POST read as a pass (100), a failed `findmnt` read as "nothing mounted" (101), an unwritable `~/gate.md` exiting 0 (105).

### A cancelled run puts back what it changed

A script that changes shared state only for the length of its run (the Writer's Surface State during a smoke test, HUD units it starts for a check, mounts, staging folders) undoes those temporary changes on every way out: normal exit, failure, INT, TERM and HUP, and PIPE, sent when the script writes after the reader of its output has gone (Ctrl-C stops the `tee` in `script | tee log` too). What the script exists to leave behind, such as `setup.sh`'s enabled and restarted units, stays. A dropped SSH session sends HUP, so the owner's scripts over IAP need that covered too. Each signal exits with its own status (130, 143, 129, 141). The cleanup's own messages may have no reader, so no step in it may depend on one being written.

Use `cleanup_on_exit` from `tools/shell/cleanup.sh`, which handles all of this, and send the script one real HUP in its bats suite. A plain `trap … EXIT` is enough for cleanup that is the same after success and failure, such as removing a temporary file: bash runs it on a signal too, but `$?` is then the last command's status, often 0, so it can't tell a cancelled run from a finished one.

M3 examples: staging folders left on early exit (97), HUD units left running after a cancel (100), the Writer's Surface State left as the smoke test set it after Ctrl-C or a hang-up, in the gate report and in `hud-window-check` (105).

### Every wait has a deadline

A network call or poll loop is bounded in wall-clock seconds: `curl --max-time`, `timeout`, or a deadline compared with the clock. A count of attempts is not a deadline. When the deadline passes, the script reports what it was waiting for and what it saw last.

M3 examples: `curl` without `--max-time` outlasting the Writer timeout, and a wait that counted requests, not seconds (97).
