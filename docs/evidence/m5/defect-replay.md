# M5 · Replay of two Major M4 defects

[Issue #290](https://github.com/kuangche-james/uncharted-xo/issues/290) · [Spec #220](https://github.com/kuangche-james/uncharted-xo/issues/220) · Run on 2026-12-27 by Claude Code (Opus 5.6) in a Linux cloud session

**Result: no gain for either defect from the automated checks.** Today's fast checks miss both, as M4's checks did. Reviews by an AI agent are not part of this comparison ([Limits](#limits)).

| Defect | Old checks | New checks | Result | What would close the gap |
| --- | --- | --- | --- | --- |
| PR 147, `pr147-37` and `pr147-44`: the Commit Verdict called a Surface Commit superseded by a newer one whose own publish could still fail | Missed | Missed | **No gain** | [#322](https://github.com/kuangche-james/uncharted-xo/issues/322) |
| PR 166, `pr166-27`: the evidence folder was never synced, so a power cut could lose new files or bring back an old manifest | Missed | Missed | **No gain** | [#198](https://github.com/kuangche-james/uncharted-xo/issues/198) |

## What was compared

- **Old checks:** what the required `analytics` check ran in M4, `ruff check` and `pytest` in `analytics/`. The other automated checks on these PRs, `exact-app` and CodeQL, also passed on `496d71a` and `87b21ae`.
- **New checks:** `tools/fast-checks/run.py` and the rest of `tools/` from `main` at `9389409`. For these changes it selects the `analytics`, `exact-app` and `omarchy` suites.
- **Inputs:** both ran on the same tree of each revision, so each suite runs that revision's own tests. Python 3.13.18, and ruff 0.17.6 and pytest 9.2.0 from its own lock file.

A check counts as catching a defect only if it fails on the buggy revision because of that defect, and passes on the fixed one.

## What each revision gave

| Revision | State | Old checks | New: `analytics` | New: `exact-app` | New: `omarchy` lint | `omarchy` tests, run by themselves |
| --- | --- | --- | --- | --- | --- | --- |
| `496d71a` | PR 147, buggy (`pr147-37`) | 232 passed | 232 passed | passed | failed, unrelated | 179 passed |
| `ae2e46a` | PR 147, first fix, still buggy (`pr147-44`) | 234 passed | 234 passed | passed | failed, unrelated | 179 passed |
| `d31df04` | PR 147, both fixed | 234 passed | 234 passed | passed | failed, unrelated | 179 passed |
| `87b21ae` | PR 166, buggy | 361 passed | 361 passed | passed | failed, unrelated | 264 passed |
| `cb93be1` | PR 166, fixed | 362 passed | 362 passed | passed | failed, unrelated | 264 passed |

**The `omarchy` failure is not a catch.** It is the same on the buggy and the fixed revisions. Today's ShellCheck command names files that did not exist yet (`omarchy/capture-evidence.sh`, and `omarchy/hooks/*` for PR 147), and on the PR 147 revisions it also reports SC2337 in shell scripts the PR did not touch. The command stops there, so the `omarchy` tests were run by themselves.

**The defects are really there.** The fixed revision's own regression test fails on each buggy revision and passes on the fixed one: `test_only_a_commit_known_to_have_landed_supersedes` for PR 147, and `test_a_power_off_never_keeps_a_manifest_without_the_files_it_lists` for PR 166. The script below repeats this. Each test was written for its one defect, so neither counts as a gain.

## Would the checks catch the same mistake elsewhere?

No. The fast checks choose which existing tests and linters to run. They add no test or rule about Python code, so a new case of either mistake would pass too.

- **Trusting a step that can still fail (PR 147).** The Surface Log tests are hand-written logs, and nobody had written this case. #322 proposes a test that makes up the failures itself.
- **A saved result that a power cut can undo (PR 166).** `CODING_STANDARDS.md` has the rule, with "Nothing yet" as its enforcement. #198 would add the check.

## Limits

- Two defects say nothing about how often the fast checks help. They were built to run the right suites before a PR, and [PR 316](https://github.com/kuangche-james/uncharted-xo/pull/316) showed that part working.
- The advisory coverage and Groma reports were left out: they never fail a PR. [#305](https://github.com/kuangche-james/uncharted-xo/issues/305) evaluates them.
- The failure-path check, a review by an AI agent, was left out because its answer can change between runs. By the notes of its trial on 2026-12-22, which are not in this repository, one run on `87b21ae` did find `pr166-27`. The committed record of PR 166 doesn't show it, because it leaves out what that run found again. The session that wrote that check knew the answers, so that isn't proof of a gain. It was not tried on PR 147.

## Repeat it

Save the script outside the repository and run it with `bash FILE` from the repository root, on Linux, with the tools `tools/cloud/check.sh` looks for and GNU parallel. It needs the PR branches' commits: if one is missing, run `git fetch origin refs/pull/147/head refs/pull/166/head`. It works in a new temporary folder.

```bash
set -euo pipefail
replay() (  # NAME BASE REVISION
  tree=$work/$1
  export GIT_AUTHOR_NAME=replay GIT_AUTHOR_EMAIL=replay@localhost
  export GIT_COMMITTER_NAME=replay GIT_COMMITTER_EMAIL=replay@localhost
  git clone -q --no-checkout . "$tree"
  # Two commits, the PR's base and the revision, both with today's tools/, so that the
  # difference between them is the PR's own.
  for commit in "$2" "$3"; do
    git -C "$tree" fetch -q origin "$commit"
    git -C "$tree" read-tree -u --reset "$commit"
    rm -rf "$tree/tools"
    git -C "$tree" checkout -q "$checks" -- tools
    git -C "$tree" add -A
    git -C "$tree" commit -qm "$commit with the checks of $checks"
  done
  cd "$tree"
  old=0 new=0 omarchy=0
  (cd analytics && uv sync --locked && uv run ruff check . && uv run pytest) > "$tree.old.log" 2>&1 || old=$?
  python3 -B tools/fast-checks/run.py --base HEAD~1 > "$tree.new.log" 2>&1 || new=$?
  omarchy/test/run.sh --jobs "$(nproc)" --no-parallelize-within-files > "$tree.omarchy.log" 2>&1 || omarchy=$?
  echo "$1: old exits $old, new exits $new, omarchy tests exit $omarchy"
)

checks=93894092d01a0c664b79b957e051a81ef44aedcc
work=$(mktemp -d)
replay 147-buggy 1814027b1ee71ec062b12ef6ec2809db26d2bbd6 496d71a27ca4c704146bc928da755491c4261010
replay 147-half-fixed 1814027b1ee71ec062b12ef6ec2809db26d2bbd6 ae2e46a85fe9bf158c4923d4b612f4599affb51e
replay 147-fixed 1814027b1ee71ec062b12ef6ec2809db26d2bbd6 d31df04c8703eed6976f2977e69f6d4162e395d2
replay 166-buggy 15798668fee7f0e9dc38d10259e52eb87367a189 87b21ae42807f5e36de8efaa1f4c86ec0c896a6a
replay 166-fixed 15798668fee7f0e9dc38d10259e52eb87367a189 cb93be13b2cf1b5ac31c684912d34b880259c9fc

# Each buggy revision has its defect: these three fail, then the two fixed ones pass.
proof() {  # NAME FIXED-REVISION TEST-FILE TEST
  git show "$2:analytics/tests/$3" > "$work/$1/analytics/tests/test_proof.py"
  (cd "$work/$1/analytics" && uv run pytest -q tests/test_proof.py -k "$4") || echo "$1: failed"
}

landed=test_only_a_commit_known_to_have_landed_supersedes
power_off=test_a_power_off_never_keeps_a_manifest_without_the_files_it_lists
proof 147-buggy d31df04 test_commit_verdict.py "$landed"
proof 147-half-fixed d31df04 test_commit_verdict.py "$landed"
proof 166-buggy cb93be1 test_evidence.py "$power_off"
proof 147-fixed d31df04 test_commit_verdict.py "$landed"
proof 166-fixed cb93be1 test_evidence.py "$power_off"
echo "logs: $work"
```

Expected: `old exits 0, new exits 1, omarchy tests exit 0` five times, where every `new` log has `omarchy` as its only failed suite. Then three failed tests and two passed ones. It all takes about 15 minutes on 4 cores.
