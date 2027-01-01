# Coding standards

Read when writing a script, a test that runs Git, or any code that saves a result, measures time or reads a batch of records (`docs/agents/sdlc.md` step 2), and when reviewing one (step 4: the Standards axis of `mattpocock-skills:code-review` reads this file). The shell rules came from [M3](docs/retros/m3-reviewers.md), crash safety and elapsed time from [M4](docs/retros/m4.md), record isolation and Git test safety from [M5](docs/retros/m5.md), and review release counting and revision credit from [M6](docs/retros/m6.md). Cite the rule by its heading.

`tools/shell/shell-lint` checks the parts a script can tell, in CI and locally, and its errors name the fix. What it can't tell is yours to judge:

| Rule | Enforced by | Judgement call, review only |
| --- | --- | --- |
| [A failed probe is a failure](#a-failed-probe-is-a-failure) | Lint: no `[ -z "$(command)" ]` or `[ -n "$(command)" ]`, where a failed command looks like an empty answer | Every other way to trust a probe that failed; PASS only after a positive observation; a FAIL line means a non-zero exit |
| [A cancelled run puts back what it changed](#a-cancelled-run-puts-back-what-it-changed) | Helper: `cleanup_on_exit` in `tools/shell/cleanup.sh`, tested with INT, TERM, HUP and a closed output pipe. Lint: no signal traps of a script's own | Whether a script changes shared state, and whether its cleanup undoes all of it; one HUP test per script that uses the helper |
| [Every wait has a deadline](#every-wait-has-a-deadline) | Lint: no `curl` without `--max-time` or `timeout`, and no loop that sleeps between tries without reading the clock | Other network calls (`gcloud`, `git fetch`, `pacman`); that the loop really stops at its deadline and says what it saw last |
| [A saved result survives a power cut](#a-saved-result-survives-a-power-cut) | Nothing yet ([#198](https://github.com/kuangche-james/uncharted-xo/issues/198)) | All of it |
| [Elapsed time comes from a clock that can't be set](#elapsed-time-comes-from-a-clock-that-cant-be-set) | Offline clock-jump tests for the review receipt wait and Parking metadata cache (#430) | Other waits and caches, whether suspend counts, and which deadlines span jobs. Shell checks remain in [#199](https://github.com/kuangche-james/uncharted-xo/issues/199). |
| [A bad record costs only itself](#a-bad-record-costs-only-itself) | Feed and Surface Log tests in `analytics/tests/`, assignment and receipt tests in `tools/review-checks/` | Which records are independent, how much usable data is enough, and when a partial result would mislead |
| [Credit requires matching revisions](#credit-requires-matching-revisions) | `test_revision_credit_for_late_completion_after_timeout` in [analytics](analytics/tests/test_review_report.py) and `test_revision_credit_for_mutation_protection` in [evidence](tools/evidence/test_diff_cover_trial.py) run locally and in CI | Which revision is authoritative for a new measure |
| [Tests never touch the caller's Git setup](#tests-never-touch-the-callers-git-setup) | Fast checks: `tools/fast-checks/run.py` runs every suite with `GIT_DIR` and `GIT_INDEX_FILE` set to a throwaway repository, and fails one that changes it | Git's other variables; Git calls that only read; a test that clears the variables and then works in this repository; the Arch checks, which the fast checks leave out; the `git -c` settings |
| [Count released reviews once](#count-released-reviews-once) | Offline publisher, batch CLI, audit and report tests in `tools/review-checks/` and `tools/evidence/` | Whether a new publication route proves release and ties each receipt to the right attempt |

A line that is right as it stands ends in `# shell-lint: allowed, REASON`; without a reason it still fails.

## Shell scripts (`omarchy/`, `infra/gcp/`, `exact-app/scripts/` and `tools/cloud/`, but not `omarchy/vendor/` or `test/` folders)

### A failed probe is a failure

Every command whose output decides a result (`hyprctl`, `git status`, `findmnt`, `df`, `grim`, `journalctl`, `curl`, `tee`) has its exit status checked. If it fails, the result is FAIL, or the script stops, and the reason is printed. An empty answer counts as "nothing found" only when the command succeeded. A check prints PASS only after a positive observation, never because no error showed up. A script that prints a FAIL line exits non-zero.

M3 examples: `hyprctl`'s status trusted (96), a failing `git status` read as clean (98), a failed `grim` or an unreadable journal read as PASS (100), a refused POST read as a pass (100), a failed `findmnt` read as "nothing mounted" (101), an unwritable `~/gate.md` exiting 0 (105).

### A cancelled run puts back what it changed

A script that changes shared state only for the length of its run (the Writer's Surface State during a smoke test, HUD units it starts for a check, mounts, staging folders) undoes those temporary changes on every way out: normal exit, failure, INT, TERM and HUP, and PIPE, sent when the script writes after the reader of its output has gone (Ctrl-C stops the `tee` in `script | tee log` too). What the script exists to leave behind, such as `setup.sh`'s enabled and restarted units, stays. A dropped SSH session sends HUP, so the owner's scripts over IAP need that covered too. Each signal exits with its own status (130, 143, 129, 141). The cleanup's own messages may have no reader, so no step in it may depend on one being written.

Use `cleanup_on_exit` from `tools/shell/cleanup.sh`, which handles all of this, and send the script one real HUP in its bats suite. A plain `trap … EXIT` is enough for cleanup that is the same after success and failure, such as removing a temporary file: bash runs it on a signal too, but `$?` is then the last command's status, often 0, so it can't tell a cancelled run from a finished one.

M3 examples: staging folders left on early exit (97), HUD units left running after a cancel (100), the Writer's Surface State left as the smoke test set it after Ctrl-C or a hang-up, in the gate report and in `hud-window-check` (105).

### Every wait has a deadline

A network call or poll loop is bounded in seconds: `curl --max-time`, `timeout`, or a deadline compared with a clock ([which one](#elapsed-time-comes-from-a-clock-that-cant-be-set)). A count of attempts is not a deadline. When the deadline passes, the script reports what it was waiting for and what it saw last.

M3 examples: `curl` without `--max-time` outlasting the Writer timeout, and a wait that counted requests, not seconds (97).

## All code

### A saved result survives a power cut

The VM is a Spot VM and can stop at any moment. Save a file that a later run or reader trusts (`last-run.json`, the evidence folder) in this order: write it under a temporary name, sync the file, rename it into place, sync its folder. If the folder is new, sync its parent too. After deleting an old result, sync the folder, or the old one can come back. Sync a file that only grows, such as the Surface Log, after each whole line, and its folder once per process, not only when it creates the file; a line may go unsynced where losing it is harmless and the code says why. Where an older copy is good enough (a Pulse Snapshot, the Surface State), skip the folder sync but not the file sync: without it, the new name can point at an empty file. Build output needs neither.

M4 examples: the Surface Log's folder never synced (147), the evidence folder never synced, so an earlier run's manifest could come back (166), a `READY` record of a failed run brought back (177).

### Elapsed time comes from a clock that can't be set

The VM corrects its wall clock shortly after boot, so the clock can jump either way. Take a duration or a deadline from a clock that only runs forward: `/proc/uptime` in shell on Linux, `time.monotonic()` or `time.perf_counter()` in Python. `date`, and bash's `SECONDS`, `EPOCHSECONDS` and `EPOCHREALTIME`, follow the wall clock. Keep the wall clock for when something happened, and before comparing two such times from around a boot, check that the clock wasn't set between them.

Until #199 lands, `shell-lint` knows only the wall clock: a waiting loop that reads `/proc/uptime` needs `# shell-lint: allowed, REASON` at the end of its first line, as in `m4-bench`, and the error message's `SECONDS` example breaks this rule. #199 also covers the older scripts that still use `date` or `SECONDS`, and those that run on macOS too, which has no `/proc/uptime`: until then, leave them as they are, and use `SECONDS` in a new script that must run on macOS.

M4 examples, all in `m4-bench` (172): a clock set back during a sample gave negative CPU use, and an acknowledgement from an earlier boot was taken for this boot's first.

For Python, keep event timestamps and deadlines shared across jobs on civil time. The receipt job has its own 17-minute polling budget. Parking metadata ages for one hour including suspend. Both clocks can return seconds, so checking names or types alone cannot establish which time a caller measures.

Run the offline cases from the repository root after analytics setup. The review-checks and analytics CI suites discover them automatically. The tests simulate clock changes with a fake GitHub and loopback Feeds. They do not suspend a VM or measure live network latency.

```sh
python3 -B -m unittest discover -s tools/review-checks -p test_command_line.py -k submission_that_never_appears
(cd analytics && uv run --offline --no-sync pytest tests/test_sources.py -k parking_metadata_ages_through)
```

To reproduce #406 and #417 with local history, run the same tests against the old code in Bash. Expect both commands to fail assertions. On `979cfa5`, a 16-minute forward jump ends the wait after one simulated second. An eight-hour backward jump leaves the cache stale at 3,600 seconds, and a forward jump refreshes it early.

```bash
(
set +e  # Run both historical checks even when the first fails as expected.
set -o pipefail
old=$(mktemp -d) || exit 1
[[ "$old" = /* ]] || old="$PWD/$old"  # Keep a relative TMPDIR valid after cd analytics.
trap 'rm -rf -- "$old"' EXIT
git archive 979cfa5 analytics/src tools/review-checks tools/evidence | tar -x -C "$old" || exit 1
cp tools/review-checks/test_command_line.py "$old/tools/review-checks/" || exit 1
python3 -B -m unittest discover -s "$old/tools/review-checks" -p test_command_line.py -k submission_that_never_appears
(cd analytics && PYTHONPATH="$old/analytics/src" uv run --offline --no-sync pytest tests/test_sources.py -k parking_metadata_ages_through)
)
```

### A bad record costs only itself

Code that reads a batch (a Feed's payload, the rows of a JSONL file, a list of PRs) handles each record on its own. A record that has the wrong type, lacks a field or holds an unusable value is dropped, or loses only that value, and the others are still used. The batch as a whole fails only when it can't be read at all or too little of it is usable. A tool that checks or counts records also names each one it couldn't read, so a gap never looks like a clean result. Where a partial batch would mislead, such as a submitted review with an invalid finding, refuse all of it and say why in the code.

Prove it with a test that puts one bad record among good ones and finds the good ones in the result. Cover each way a record can be bad: not an object, a missing field, a wrong type, and `NaN` or a huge number where a number is expected.

M5 examples: one malformed record rejected the whole AirBox payload (308), a list in `sarea` made all of YouBike fall back (310), one failed GitHub call or hand-edited row stopped the whole audit (328).

Run the same offline suites as Analytics CI and Review checks CI from the repository root after analytics setup.

```bash
(cd analytics && uv run pytest)
python3 -B -m unittest discover -s tools/review-checks -v
```

The [#412](https://github.com/kuangche-james/uncharted-xo/issues/412) checks exercise three boundaries.

- **Feeds.** The transform, AirBox and Parking tests check the surviving IDs and readings. Live YouBike and AirBox require a strict majority of usable records among eligible ones. Unusable bike counts and unusable reported PM2.5 readings count against that majority. Optional fields do not.
- **Surface Log.** `test_surface_log.py` checks that `read_lines` warns and reads past an undecodable line without rewriting the file.
- **Reviews.** `test_assign.py` and `test_receipts.py` check which owner commands and submissions survive and which comment positions the tool reports. A single invalid finding invalidates the entire submission because counting a subset could hide a defect.

On `979cfa5` a 4,301-digit integer stopped Feed decoding (#401), a deeply nested line stopped the log reader (#410), and malformed comments hid commands or submissions (#404). The same cases passed with `bcdaa2c`, `0da6f90` and `e8a73d1`, respectively. A Feed that exceeds the decoder's nesting limit before it yields any rows remains tracked in [#443](https://github.com/kuangche-james/uncharted-xo/issues/443).

### Credit requires matching revisions

For a new measure, decide which revision the result describes and which source can establish that revision independently of the result's arrival time.

Run the paired checks from the repository root after analytics setup.

```sh
(cd analytics && uv run pytest tests/test_review_report.py -k revision_credit)
python3 -B -m unittest discover -s tools/evidence -p test_diff_cover_trial.py -k revision_credit
```

### Tests never touch the caller's Git setup

Git can set `GIT_DIR` and similar variables for its hooks, and they override the folder a command runs in, `git -C` included. A test that runs Git, or runs code that does, first clears every variable whose name starts with `GIT_`: `unset "${!GIT_@}"` in a bats `setup`, or in Python an `env` without them for every child process. It works only in a temporary repository, and passes its own `user.name`, `user.email` and `commit.gpgsign=false` with `git -c` when it commits.

M5 examples: with `GIT_DIR` set, the tests committed their fixtures to the caller's repository (291, 316).

### Count released reviews once

Keep every attempt, including the original when a review is replaced or retried. Count a round on release, even for a clean review. A seal alone cannot advance the round in a finding's source ID. Check decisions against those IDs before renumbering. Flag public findings left unsealed for reconciliation. For tied timestamps, use the attempt sequence and put pending before terminal events. Keep ambiguous evidence visible.

Run the offline suites from the repository root as in `review-checks-ci.yml`.

```bash
python3 -B -m unittest discover -s tools/evidence -v
python3 -B -m unittest discover -s tools/review-checks -v
```

Run this comparison in Bash from the repository root with local history for #431. It copies tests into a temporary snapshot and adapts the fake milestone lookup and output path to the old M6 interface. CI needs only the current checkout.

```bash
(
set -eo pipefail
old=$(mktemp -d)
trap 'rm -rf -- "$old"' EXIT
git archive 979cfa5 tools docs | tar -x -C "$old"
cp tools/evidence/test_{production_report,pilot,pilot_trial}.py "$old/tools/evidence/"
cp tools/review-checks/test_publisher.py "$old/tools/review-checks/"
sed -e 's/def end(self, milestone):/def end(self, milestone=6):/' \
    -e 's/"REVIEWS", self.folder/"FOLDER", self.folder \/ "m6"/' \
    tools/review-checks/test_archive_batch.py > "$old/tools/review-checks/test_archive_batch.py"
for tree in "$old" "$PWD"; do
    echo "Testing $tree"
    (cd "$tree/tools/review-checks" && python3 -B -m unittest test_archive_batch \
        -k only_releases_advance -k one_comment_replacement -k push_before_sealing -k cli_reconciles) || [[ "$tree" == "$old" ]]
    (cd "$tree/tools/evidence" && python3 -B -m unittest test_production_report test_pilot test_pilot_trial \
        -k tied_completion -k same_second) || [[ "$tree" == "$old" ]]
done
)
```

All eight cases failed on `979cfa5`. The batch requested round 3 instead of 2 (#418), rejected the replaced submission (#419) and missed public review 81 in collection and CLI output (#438). The readers lost completions or timeouts when the pending row came last (#421). The second run should pass all eight tests on the corrected code.
