# M5 · Are the advisory Groma and diff-cover reports worth keeping?

[Issue #305](https://github.com/kuangche-james/uncharted-xo/issues/305) · [Spec #220](https://github.com/kuangche-james/uncharted-xo/issues/220) · Decision: [#244](https://github.com/kuangche-james/uncharted-xo/issues/244) · Run on 2026-12-27 by Claude Code (Opus 5.6) in a Linux cloud session

**Outcome (2026-12-27):** the owner kept diff-cover and removed Groma ([#348](https://github.com/kuangche-james/uncharted-xo/issues/348)). This page describes both as they were. Groma's tests and `groma.toml` are in the tree at `ee0b8d1`, so check that commit out before running the script at the end.

| Tool | Is it accurate? | Is it useful? | Added CI time | Suggestion for #244 |
| --- | --- | --- | --- | --- |
| **diff-cover** 12.0.0 | Yes. All 8 results match a separate count. | Sometimes: in 2 of 8 runs the missed lines are worth a test. | 2 to 5 s, plus a few seconds of slower tests | **Keep.** Read the missed lines, not the percentage. |
| **Groma** 0.8.0, as configured | Line totals yes, file classes partly. | No: 5 missing-test warnings in 60 merges, none useful. | About 1 s | **Adjust or remove.** Two `paths` settings remove 4 of the 5 warnings. |

The two are independent: either can go without the other. This page suggests; the owner decides in #244.

**Confirmed live.** The owner opened GitHub's own report for PR 307 on 2026-12-27. Its diff-cover section is the same as the one here ([Live runs](#live-runs)).

**One bug found and fixed here.** If the coverage file lacked a changed source file, the summary left that file out, and could say 100% for the rest. It now says `Coverage XML has no data for:` and names the file. None of the 8 runs was affected.

## diff-cover

Each row is one pull request's merge tree, tested once with the locked suite and the coverage plugin CI uses.

| Run | Covered | Missed lines | Are they worth a test? |
| --- | --- | --- | --- |
| PR 156 | 35 of 39 | `workbench.py` 186, 217, 224, 270 | **No.** Each is the `return` of a Marimo cell, which Marimo never runs as a function. |
| PR 157 | 289 of 323 | 34 in `e2e.py` | **Yes, about 30.** They are the driver's failure and cleanup paths: the agent stops answering, a commit never lands, the restore fails. The other four are two waits, one option and the `__main__` line. |
| PR 166 | 260 of 262 | `evidence.py` 346, 486 | **Barely.** One `raise` for a folder that can't be listed, and the `__main__` line. |
| PR 188 | 2 of 2 | none | |
| PR 307, live | 59 of 61 | `transforms.py` 214–215 | **Yes.** An AirBox time in the right shape but impossible, such as month 13. |
| PR 308, live | 1 of 1 | none | |
| PR 313, live | 20 of 20 | none | |
| PR 310, live | 9 of 9 | none | |

The gaps of PRs 157 and 307 are still there on `63257a2`. They are missing tests, not known bugs.

**How the numbers were checked.** A script that doesn't use diff-cover matched the added lines of `git diff` to the coverage file, and got the same counts and the same missed lines in all 8 runs. For the four merged PRs and PR 307, a second full test run recorded executed lines with Python's `sys.monitoring` instead of coverage.py. It agreed on 686 of 687 lines. The other is the opening line of a multi-line `if` in PR 156, which has no code of its own; the lines inside it did run.

**What the percentage doesn't say:**

- **Some changed code is not counted.** Coverage counts a statement at its first line. A change further down a long statement disappears from the report: 17 changed lines in PR 307, 10 in PR 313, 6 in PR 156, 3 in PR 310 and 1 in PR 188. The only change to `workbench.py` in PR 307 was such a line, so the report doesn't list that file.
- **Code that runs only in another process looks untested.** `test_writer_process.py` starts the Writer with `python -m analytics.poller`, and the plugin doesn't follow it. On `63257a2`, 42 of the 98 lines in `poller.py` count as missed. A PR that changes them would show false gaps.
- **The number can change between runs.** A repeat of PR 157 gave 290 of 323: line 134, which handles an agent that closed early, ran that time. Whether it runs depends on timing in the test.
- **A covered line isn't a checked result.** It only means a test ran it.

## Groma

Groma ran on the 60 merges from `1ad3525` to `63257a2`, which include the four PRs above. A table of what each path really is, written by hand, was the reference. The 108 file changes in vendored skills are counted apart, because none of them is this project's code.

| Kind of change | What Groma does | Right? |
| --- | --- | --- |
| Python source and tests | Splits code, tests, docstrings, comments and blank lines | Yes, apart from `tools/review-checks/fake_github.py`, a test double it calls production |
| Bats, and anything under a `test/` or `tests/` folder | Test | Yes, in all 30 Bats changes |
| Shell with a `.sh` ending | Production, comments split out | Yes, apart from `tools/pr-analysis/test.sh`, a test runner |
| Shell without an ending (`omarchy/bin/*`) | Production, but comments count as code | Partly |
| Exact Contract, `app.contract` | Production, but comments count as code | Partly |
| Exact Contract tests, `app.test.contract` | Production | **No**, in all 3 changes |
| Documentation, evidence and review records | Documentation | Yes, but they count towards the size label |
| Workflows | CI, never a missing-test warning | Yes |
| Settings, vendored licences and metadata, and two pinned requirement files | Production | **No**: 7, 68 and 2 file changes |
| `analytics/uv.lock` | Left out of every count | Yes |

Added and deleted lines matched `git diff --numstat` for all 522 text file changes that could be compared.

**Missing-test warnings: 5, none useful.**

| Merge | What changed | Why the warning is wrong |
| --- | --- | --- |
| `7095dd7` | HUD Zone 2, with 85 changed lines in `app.test.contract` | Its tests were counted as production |
| `1814027`, `2955f26` | Vendored skills and `.coderabbit.yaml` | Licences, metadata, one vendored script and a setting, not our code |
| `6f85f8c` | 2 lines of `.coderabbit.yaml` | A setting |
| `5163141` | One comment in `exact-app/exact.pin` | Not code |

**Missed warnings: none found among these merges.** No merge changed production code without any test change, so the history can't show whether Groma would catch one. Small controls can, and are kept as tests in `test_summary.py`: production-only changes to Python, shell and Contract each give the warning. But the same shell change with an unrelated Python test beside it gives none, because Groma only asks whether any test line changed. A Contract change with its own `app.test.contract` still gives the warning.

**Signals that could help choose reviews later:** whether a PR is documentation only (19 of 60 merges), and which kinds of file it touches. The size label could help only without records: PR 188 changed 10 lines of source and got the largest label, `size/XXL`, for its evidence files. The missing-test warning is not ready to steer anything.

**If the owner chooses "adjust",** these lines in `tools/pr-analysis/groma.toml` leave one warning in the same 60 merges, `5163141`. PR 188 becomes `size/L`. They were tried here and are not applied. Setting `tests` replaces Groma's own list, so the two folder patterns must stay.

```toml
[paths]
tests = ["**/tests/**", "**/test/**", "**/*.test.contract", "tools/pr-analysis/test.sh", "tools/review-checks/fake_github.py"]
tooling = [".agents/skills/**", ".claude/skills/**", ".coderabbit.yaml", ".gitignore"]
ignore_for_size = ["docs/reviews/**", "docs/evidence/**", "analytics/uv.lock"]
```

## When there is no number

Each case is a test in `tools/pr-analysis/test_summary.py`, run through the command CI uses. diff-cover never turns a skip or an error into a percentage.

| Case | What the summary says |
| --- | --- |
| No analytics source changed | `No applicable analytics source changes.` |
| Only comments changed, or a file was deleted | `No measurable changed lines.` |
| No coverage file, or one with no data | `Coverage XML unavailable` |
| The coverage file lacks a changed file (new) | `Coverage XML has no data for:` and the file |
| Broken coverage file | `diff-cover error`, with the position in the job log |
| diff-cover missing or failing (new test) | `diff-cover error`, with the cause in the job log; Groma still reports |
| Groma missing, failing or another version | `Groma error`; diff-cover still reports |
| Shallow history (new test), or an unknown revision | `PR history unavailable. Both reports skipped.` |

## Live runs

These are the four runs the issue names. Each coverage file was downloaded before it expired (2026-12-28, 01:29 to 03:12 UTC). Its SHA-256 matches the digest GitHub lists, its name is the tested merge commit, and the job's base is that commit's first parent and the merge base.

| Run | diff-cover | Groma: production, tests | Size | Missing-test warning |
| --- | --- | --- | --- | --- |
| [PR 307](https://github.com/kuangche-james/uncharted-xo/actions/runs/52038096875) | 59 of 61 | +104/−50, +134/−5 | L | none |
| [PR 308](https://github.com/kuangche-james/uncharted-xo/actions/runs/52046452170) | 1 of 1 | +1/−0, +33/−18 | S | none |
| [PR 313](https://github.com/kuangche-james/uncharted-xo/actions/runs/52048882024) | 20 of 20 | +30/−8, +127/−4 | M | none |
| [PR 310](https://github.com/kuangche-james/uncharted-xo/actions/runs/52048911205) | 9 of 9 | +17/−4, +91/−0 | M | none |

PR 307 changed the HUD and its Contract test, so 13 added and 8 deleted lines of `app.test.contract` are wrongly in its production count.

The numbers come from running the summary command here on GitHub's own coverage files.

**The live confirmation is PR 307.** GitHub shows a job's report only to signed-in users, so the owner opened it and shared a screenshot of the diff-cover section. It has the same merge base (`8e1182e`), the same `59 of 61 measurable changed lines covered`, 96%, and the same missed lines, `transforms.py` 214–215. The reports of PRs 308, 313 and 310, and the Groma section of all four, were not compared with GitHub's page.

## CI time

From GitHub's step times, which are whole seconds, for the 6 runs with coverage and 28 without, 2026-12-26 to 27:

| Part | Time |
| --- | --- |
| Groma: download and check | 0–1 s |
| diff-cover: prepare the plugin, pass the coverage file between jobs, install | 2–5 s |
| diff-cover: slower tests | Middle value 63 s with coverage, 57 s without. The ranges overlap (52–69 s and 46–63 s), so read it as "a few seconds" |
| Both: the summary step | 0–1 s |
| Shared: the whole `pr-analysis` job, start-up and checkout included | 8–13 s with coverage, 4–10 s without |

The job starts after the required `analytics` check, so what can delay a merge is the slower tests and, inside that check, up to 2 s to prepare the plugin and upload the file.

## Limits

- Eight coverage results are enough to check the arithmetic, not to say how often diff-cover finds something.
- The four merged PRs were rebuilt: M4 had no coverage step, so today's plugin and coverage 7.18.0 ran on those trees, with Python 3.13.18 and each tree's own lock file. diff-cover's own dependencies are pinned in `tools/pr-analysis/requirements.txt`.
- The hand-written table of paths is one agent's judgement. The rules: `test/` and `tests/` folders, `test_*.py`, `*.test.*`, `test.sh` and `fake_github.py` are tests; `*.md` and `docs/` are documentation; `.github/` is CI; `.agents/skills/` and `.claude/skills/` are vendored; the rest is production, apart from the settings and pins named above.
- The 28 runs without coverage are the other `pull_request` runs of `analytics-ci.yml` between 51912606243 and 52081610920.
- The script below leaves out two checks: the line counts against `git diff --numstat`, and the second recording of executed lines.
- These results are separate from #241's sample, #262's blinded replay and #290's defect replay.

## Repeat it

| Run | Base (also the merge base) | Tested commit | Tree |
| --- | --- | --- | --- |
| PR 156 | `1bf90525887e0553fc3a458b2b9996b7c507defe` | `a4b7dda9742a2a638b7c8f7e1d6476bfc21c52f8` | `c40e6fffb2562551df1a17048971ea229b34b267` |
| PR 157 | `a4b7dda9742a2a638b7c8f7e1d6476bfc21c52f8` | `bcb1c662e5901e5ab8bd3253df9e907b6ea565bc` | `1217c643f80cf4ffe5e0d61738b64485e672e3ff` |
| PR 166 | `15798668fee7f0e9dc38d10259e52eb87367a189` | `a325a983b99e834ac99a7cfd0136f149332bd2d7` | `1d78059df7447f68fc0684086edb3c8ff9228d12` |
| PR 188 | `ae7d7e1bdd25de8180080550677c14bbe1e7d4b8` | `aba9b89135b6dd597351220e6d609e7b502f5bca` | `f1e97b437a3b2f8918ac1e6a292807e905b54c60` |
| PR 307, live | `8e1182eb67ad84cc0ebe225ee195db1b8bf004c5` | `5f5b031eee6d8e31f6b213deb9e14f7aaa64886d` | `9cd24d2c4ed5cb00a5326f5e76daa7510474c946` |
| PR 308, live | `9e43504e318b3535f4335843ccb5eddf64cab96c` | `7171ec9fb45df1de622e6c70ffa71650e007c5d4` | `5520fd8ce6f2c08fa56d891a6330f52a4376b8ca` |
| PR 313, live | `360128ed7b257f0fe20271afc4537ec17f8a457d` | `4894c4d922173a210e5c85a5fafdc69e3a9bd0c1` | `29e692f1cef532a963877a2d357d7f8d2292707b` |
| PR 310, live | `18d70fdee3905615b1492dd8fb45b06acf7205fb` | `e56567de54f3d68210c4338190b87667bd21c7dd` | `ec4bc671a5a5d80e38358aedbada08974094985a` |

Save this outside the repository and run it with `bash FILE` from the repository root, on Linux x86-64 with uv, with Groma 0.8.0 on `PATH` (`tools/pr-analysis/test.sh` shows the download and its checksum). It works in a new temporary folder, tests one PR after another and takes about 6 minutes. Expect the numbers above, give or take line 134 of `e2e.py`, and the five warned merges. To rebuild a live run after its coverage file expires, first run `git fetch origin <tested commit>`, then add a `replay` line for it.

```bash
set -euo pipefail
repo=$PWD work=$(mktemp -d)
echo "logs: $work"
merges=$(git log --first-parent --format=%h -60 63257a2)
uv venv -q --python 3.12 "$work/venv"
VIRTUAL_ENV=$work/venv uv pip install -q --no-deps --require-hashes --only-binary :all: -r tools/pr-analysis/requirements.txt

cat > "$work/recount.py" <<'PY'
# Count covered changed lines from `git diff` and the coverage file alone.
import re, subprocess, sys, xml.etree.ElementTree as ET
base, head, report = sys.argv[1:]
source = "analytics/src/analytics/"
hits = {c.get("filename"): {int(l.get("number")): int(l.get("hits")) for l in c.iter("line")}
        for c in ET.parse(report).iter("class")}
diff = subprocess.check_output(
    ["git", "diff", "--no-ext-diff", "-U0", base, head, "--", source + "*.py"], text=True)
name, total, missed = None, 0, []
for line in diff.splitlines():
    if line.startswith("+++ "):
        name = line[6:].removeprefix(source)
    elif hunk := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
        first, count = int(hunk[1]), int(hunk[2] or 1)
        for number in range(first, first + count):
            if number in hits[name]:  # fails if the file is absent
                total += 1
                missed += [f"{name}:{number}"] * (not hits[name][number])
print(f"recount: {total - len(missed)} of {total}, missed: {' '.join(missed) or 'none'}")
PY

replay() (  # PR BASE TESTED
  tree=$work/$1 temp=$work/$1.tmp
  mkdir "$temp"
  git clone -q --no-checkout "$repo" "$tree"
  cd "$tree"
  git checkout -q --detach "$3"
  cd analytics
  uv sync -q --locked
  uv pip install -q --target "$temp/instrument" --only-binary :all: --no-deps --require-hashes \
    -r "$repo/tools/pr-analysis/coverage.lock"
  RUNNER_TEMP=$temp PYTHONPATH=$temp/instrument:$repo/tools/pr-analysis \
    PYTEST_ADDOPTS="-p pr_coverage" uv run pytest -q > "$temp/pytest.log"
  cd ..
  echo "PR $1: $(tail -n 1 "$temp/pytest.log")"
  PATH=$work/venv/bin:$PATH python "$repo/tools/pr-analysis/summary.py" "$2" "$3" "$temp/coverage.xml"
  python3 "$work/recount.py" "$2" "$3" "$temp/coverage.xml"
)

replay 156 1bf90525887e0553fc3a458b2b9996b7c507defe a4b7dda9742a2a638b7c8f7e1d6476bfc21c52f8
replay 157 a4b7dda9742a2a638b7c8f7e1d6476bfc21c52f8 bcb1c662e5901e5ab8bd3253df9e907b6ea565bc
replay 166 15798668fee7f0e9dc38d10259e52eb87367a189 a325a983b99e834ac99a7cfd0136f149332bd2d7
replay 188 ae7d7e1bdd25de8180080550677c14bbe1e7d4b8 aba9b89135b6dd597351220e6d609e7b502f5bca

# Groma's missing-test warnings over the 60 merges.
for merge in $merges; do
  plan=$(groma dry-run --config tools/pr-analysis/groma.toml --base "$(git rev-parse "$merge^1")" --head "$merge")
  if [[ $plan == *'WARN [missing-tests]'* ]]; then
    git log -1 --format='warned: %h' "$merge"
  fi
done
```
