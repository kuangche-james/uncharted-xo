# Research Note: Microsoft AGT for the M5 PR check

Answers [#208](https://github.com/kuangche-james/uncharted-xo/issues/208) for [#175](https://github.com/kuangche-james/uncharted-xo/issues/175). Source review only. **AGT returns one decision per context. XO must verify policy loading and diff completeness and retain every match.**

## Action contract

Use `microsoft/agent-governance-toolkit/action@0de71ca6c95cf8b9b975ac96f48eaa7826bbe258` (v4.1.0) as a candidate with `toolkit-version: "4.1.0"`. The [composite action][setup] pins setup-python, defaults to Python 3.12 and installs the exact toolkit with pip. Its [full extra][pypi] permits a range of core versions. Constrain and test the resolved dependencies before rollout. The [newer action][new] calls `agt.policies.AgtRuntime` with an ACS manifest and intervention point, while its [package][package] moved evaluation to `agent_control_specification`. Avoid assuming compatibility.

- Explicitly set `command: policy-evaluate` (default `governance-verify`), `policy-path` and inline `context-json` (blank becomes `{}`). This [branch][action] ignores `manifest-path`, `output-format` and `fail-on-warning`. It neither reads GitHub data nor loops over files.
- **Pass a directory.** The [loader][load] scans only direct children, sorted `*.yaml` then sorted `*.yml`. An empty argument fails early. A nonempty missing path, filename or empty directory can load zero documents and [default to allow][default]. Validate the expected files, rule IDs, priorities, actions and defaults before invoking AGT.
- Each [condition][schema] reads a [literal top-level key][match]. Missing/null never matches. `contains` tests membership (exact element for a list), `in` reverses the operands, and `matches` regex-searches the stringified value. A paths array gets no per-path regex evaluation. [First match wins][first] in descending priority. Allow and audit pass, deny and block fail. Unmatched input uses the [first document's default][default].
- The [policy step][action] prints JSON with `allowed`, `action`, `reason` and one `matched_rule`. It merges stderr into `output`. [Status and exit][exit] are pass/0 or fail/1. `violations` is a binary indicator, including 1 for Python exceptions. Setup or early failures can omit outputs. [Internal errors][default] can return deny without a matched rule.

## Recommended trusted wrapper for [M5](https://github.com/kuangche-james/uncharted-xo/issues/175)

1. Run only trusted base-SHA code and rules with read-only access. Build versioned JSON with PR number, base and head SHAs, expected count and file records. [Paginate all files][files] (3,000 maximum), validate stable revisions and unique record count before expanding paths. Reject truncation, inconsistent counts, unsupported statuses and missing rename sources. Include additions, edits and deletions by `filename`, renames by both `previous_filename` and `filename`. Discard patches.
2. From trusted path definitions, collect every (rule, path, reason) for XO-01 workflows, XO-02 policy and evaluator assets including tests, and XO-03 GCP. A workflow renamed to docs plus a deleted GCP file must yield XO-01 and XO-03. Pass compact facts such as `{"version":1,"areas":["workflows","gcp"]}` to AGT. Use three deny rules with distinct priorities and `contains` on `areas`. Add a lower-priority explicit clean allow for an empty list and default deny. This makes a missing policy detectable via absent `matched_rule`. [Matching semantics][match] and [ordering][first] explain why the wrapper keeps all paths.
3. Always summarize head SHA, run ID, policy revision, outcome and escaped findings. Require a successful explicit clean decision to pass. Only an expected named XO denial with consistent failed step, status, violations and JSON means **Owner review**. Missing, malformed, unexpected or inconsistent results mean **Evaluation error**. Fail the job for both outcomes and keep it advisory through branch settings. Verify the pinned action on clean, mixed and error fixtures before rollout, including whether [failed steps expose usable output][exit].

[setup]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/action/action.yml#L8-L86
[pypi]: https://pypi.org/pypi/agent-governance-toolkit/4.1.0/json
[new]: https://github.com/microsoft/agent-governance-toolkit/blob/fff735d1c5ca1b9e8d6b954ff909466e76980f53/action/action.yml#L155-L181
[package]: https://github.com/microsoft/agent-governance-toolkit/blob/fff735d1c5ca1b9e8d6b954ff909466e76980f53/agent-governance-python/agt-policies/src/agt/__init__.py#L3-L11
[action]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/action/action.yml#L137-L172
[exit]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/action/action.yml#L226-L245
[load]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/agent-governance-python/agent-os/src/agent_os/policies/evaluator.py#L54-L69
[schema]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/agent-governance-python/agent-os/src/agent_os/policies/schema.py#L20-L75
[match]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/agent-governance-python/agent-os/src/agent_os/policies/evaluator.py#L359-L389
[first]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/agent-governance-python/agent-os/src/agent_os/policies/evaluator.py#L203-L228
[default]: https://github.com/microsoft/agent-governance-toolkit/blob/0de71ca6c95cf8b9b975ac96f48eaa7826bbe258/agent-governance-python/agent-os/src/agent_os/policies/evaluator.py#L263-L297
[files]: https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files
