# Advisory PR analysis (#292)

Open **Analytics CI → Summary** on a new, reopened or updated PR. The
`pr-analysis` job is optional. It can still show Groma when `analytics`
fails. It makes no review, label or comment requests. Set the Actions
repository variable `DISABLE_PR_ANALYSIS` to `true` to skip the job and
coverage collection on subsequent runs. Delete the variable to resume.

The required job still tests GitHub's PR merge commit (`github.sha`).
Both tools use the range from `git merge-base <base-sha> <github.sha>`
to `github.sha`. The base tip is the merge commit's first parent.
This excludes unrelated changes that landed on the base branch and keeps
line numbers aligned with the tested tree. Groma 0.8.0 accepts both
commit IDs in `dry-run --base … --head …`. Its label plans are previews.
Any production churn without classified test changes triggers a warning.
Paths and syntax are heuristics, especially for Bats, Exact contracts
and generated files. A test change alone says nothing about assertions.

Changes under `analytics/src/analytics/` ending in `.py` enable coverage.py
via an optional plugin for the single pytest invocation. Failed preparation
falls back to ordinary pytest. A test failure stays red. Successful XML is shared for one day.
Diff-cover reads only the committed Python patch and the XML for this
run. No source changes, no measurable lines, unavailable XML, missing Git
history and tool errors have separate messages. There is no coverage gate.
If checkout fails, only the fallback summary runs. For tool failures, open
**Summarize the tested revision** for the error type, exit status or XML
location. Raw tool stderr can contain untrusted input and is suppressed.

## Local verification on Linux x86-64

From the repository root with uv, Git and actionlint installed, put the
checksum-verified Groma binary from the workflow's install step on PATH.
Run the tests outside the analytics environment. CI installs only the listed
wheels. When updating a pin, verify the SHA-256 hashes against PyPI for
Linux x86-64 CPython 3.12–3.14 and universal wheels. Run `uv pip check`
before adding the test dependencies so a missing transitive pin is visible.

```bash
uv venv --python 3.12 /tmp/pr-analysis
source /tmp/pr-analysis/bin/activate
uv pip install --no-deps --require-hashes --only-binary :all: \
  -r tools/pr-analysis/requirements.txt -r tools/pr-analysis/coverage.lock
uv pip check
uv pip install pytest==9.2.0 PyYAML==6.0.3
python -m unittest discover tools/pr-analysis
actionlint .github/workflows/analytics-ci.yml
```

A local replay of the workflow commands on a one-test merge fixture
measured 0.29 s for preparation, 1.73 s for pytest with XML versus
1.48 s plain, 1.29 s for Groma setup, 4.10 s for diff-cover setup and
0.95 s for both reports. That adds about 6.9 s with cached Python
wheels. Hosted runner startup, checkout, artifact transfer and full-suite
overhead are outside this estimate. Check the step durations in Actions
for actual CI time. The fixture produced +4 production and +3 test lines,
75% coverage (3 of 4) and a miss on line 4. A docs-only run skips both
coverage and diff-cover installation.
