# Second look at PR #{pull_request}

Look for changed behavior that the existing tests would not catch if it broke. Report only: change no file, and post nothing.

- **Code:** kuangche-james/uncharted-xo at `{tested}`. Read the change with `git diff {base} {tested}`.
- **Sources:** this checkout and nothing else. Don't open the pull request, its comments, checks or CI reports, other reviews, or `docs/reviews/`.
- **Effort:** one session, one pass and one answer, with at most five gaps.

Check the changed behavior against existing assertions. Look for failures in recovery or cleanup, incorrect data, boundary cases and invalid state transitions. Consider subprocess execution and framework-generated code: a line can run in another process, or be one that the framework never calls.

For each meaningful gap, give:

1. the location, as `path:line`
2. the input or failure
3. the observable result at risk
4. the smallest assertion that would catch a regression
5. whether you think the code is wrong today, and how to show it

Where a change needs no test, say so and explain why. "No test is warranted" is a complete answer.
