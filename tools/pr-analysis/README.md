# Advisory PR analysis (#292)

How accurate and useful the two reports are, and what they cost in CI:
[the evaluation for #305](../../docs/evidence/m5/pr-analysis.md).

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
run. No source changes, no measurable lines, unavailable XML, a changed file
missing from the XML, missing Git history and tool errors have separate
messages. There is no coverage gate.
If checkout fails, only the fallback summary runs. For tool failures, open
**Summarize the tested revision** for the error type, exit status or XML
location. Raw tool stderr can contain untrusted input and is suppressed.

## Local verification on Linux x86-64

Run `tools/pr-analysis/test.sh`. It needs uv, Git and curl, downloads the
checksum-verified Groma binary, and runs the tests outside the analytics
environment. CI's `pr-analysis` job installs only the listed wheels, so
`test.sh` runs `uv pip check` before it adds the test dependencies: a missing
transitive pin is visible. When updating a pin, verify the SHA-256 hashes
against PyPI for Linux x86-64 CPython 3.12–3.14 and universal wheels.

A local replay of the workflow commands on a one-test merge fixture
measured 0.29 s for preparation, 1.73 s for pytest with XML versus
1.48 s plain, 1.29 s for Groma setup, 4.10 s for diff-cover setup and
0.95 s for both reports. That adds about 6.9 s with cached Python
wheels. Hosted runner startup, checkout, artifact transfer and full-suite
overhead are outside this estimate. The evaluation has the hosted times.
The fixture produced +4 production and +3 test lines, 75% coverage (3 of 4)
and a miss on line 4. A docs-only run skips both coverage and diff-cover
installation.
