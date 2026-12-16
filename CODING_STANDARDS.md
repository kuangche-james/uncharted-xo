# Coding standards

Read when writing a script (`docs/agents/sdlc.md` step 2) and when reviewing one (step 4: the Standards axis of `mattpocock-skills:code-review` reads this file). Each rule is a judgement call that linters can't make. Each covers a kind of real bug that the M3 reviewers found again and again (`docs/retros/m3-reviewers.md` § Recurring classes). Cite the rule by its heading.

## Shell scripts (`omarchy/`, `infra/gcp/` and `exact-app/scripts/`, but not `omarchy/vendor/`)

### A failed probe is a failure

Every command whose output decides a result (`hyprctl`, `git status`, `findmnt`, `df`, `grim`, `journalctl`, `curl`, `tee`) has its exit status checked. If it fails, the result is FAIL, or the script stops, and the reason is printed. An empty answer counts as "nothing found" only when the command succeeded. A check prints PASS only after a positive observation, never because no error showed up. A script that prints a FAIL line exits non-zero.

M3 examples: `hyprctl`'s status trusted (96), a failing `git status` read as clean (98), a failed `grim` or an unreadable journal read as PASS (100), a refused POST read as a pass (100), a failed `findmnt` read as "nothing mounted" (101), an unwritable `~/gate.md` exiting 0 (105).

### A cancelled run puts back what it changed

A script that changes shared state only for the length of its run (the Writer's Surface State during a smoke test, HUD units it starts for a check, mounts, staging folders) undoes those temporary changes on every way out: normal exit, failure, and INT, TERM and HUP. What the script exists to leave behind, such as `setup.sh`'s enabled and restarted units, stays. A dropped SSH session sends HUP, so the owner's scripts over IAP need that trap too. Each signal exits with its own status (130, 143, 129). Each cleanup path has a bats test that sends that signal.

M3 examples: staging folders left on early exit (97), HUD units left running after a cancel (100), the Writer's Surface State left as the smoke test set it after Ctrl-C or a hang-up, in the gate report and in `hud-window-check` (105).

### Every wait has a deadline

A network call or poll loop is bounded in wall-clock seconds: `curl --max-time`, `timeout`, or a deadline compared with the clock. A count of attempts is not a deadline. When the deadline passes, the script reports what it was waiting for and what it saw last.

M3 examples: `curl` without `--max-time` outlasting the Writer timeout, and a wait that counted requests, not seconds (97).
