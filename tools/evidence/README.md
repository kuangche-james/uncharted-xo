# Review evidence

Nine offline parts, all Python 3.12 and the standard library:

- [Review-attempt records](#review-attempt-records) (#235): the JSONL contract for one review of one PR revision.
- [Production sample](#production-sample) (#241): the rules for which merges count when the reviewers are judged.
- [First capture](#first-capture) (#234): a demonstration of what may leave an agent.
- [Frozen M1–M5 evidence](#frozen-m1m5-evidence) (#256): the PR list, review records and M4 counts that M6 builds on.
- [Diff-cover follow-up trial](diff-cover-trial.md) (#341): the procedure, the commands and the cohort of M6's pilot.
- [Trace capability inventory](#trace-capability-inventory) (#270): offline capability probe, validator and Markdown renderer across the three cloud environments.
- [Disconnected review traces](../../docs/evidence/m7/disconnected-traces.md) (#271) covers synthetic OTLP capture, local verification and per-platform results.
- [Trace replay](../../docs/evidence/m7/trace-replay.md) (#273–#275) covers independent readback, interrupted delivery and [rebuilding after expiry](../../docs/evidence/m7/trace-replay.md#rebuild-after-expiry). The Jaeger runs are opt-in.
- [Telemetry teardown](../../docs/evidence/m7/telemetry-teardown.md) (#276): a read-only check for what a demo left on its host.

Run the tests of all nine from the repository root:

```sh
python3 -B -m unittest discover -s tools/evidence -v
```

## Review-attempt records

[Issue #235](https://github.com/kuangche-james/uncharted-xo/issues/235) makes one review attempt traceable from a GitHub revision to a record that later ingestion can replay. [Recorded results and tested revision](../../docs/evidence/m5/review-attempts.md)

[review_attempts.py](review_attempts.py) preserves input order when converting between records and text with `write_jsonl(records)` and `read_jsonl(text)`. Both check everything below and raise `InvalidRecord` for the whole batch if one line is wrong. For a bad line, the message gives its number, and the field when it is one of the contract's own. It never repeats the rejected value or an unknown name.

The archive, production report and pilot use `event_order` to sort by the instant in `captured_at`. At the same instant, unnumbered receipts come first, followed by attempts in number order with each `pending` start before its outcome. Only remaining ties use `event_id`. Each retry keeps its own `attempt_id`.

[The version 1 example](examples/review-attempts.v1.jsonl) is fabricated. A Claude review times out with its findings and tokens unknown (`null`), then a retry completes with zero Majors (`0`). It is not a record of a real review.

These are not the [review finding records](../../docs/reviews/README.md) in `docs/reviews/`, which hold one line per finding.

### Fields

Every field is required. Where the table says "or null", `null` means unknown. A left-out field is an error, and so is a field that isn't listed.

| Field | Value |
| --- | --- |
| `schema_version`, `event_type` | `1`, `review_attempt` |
| `event_id`, `assignment_id`, `attempt_id` | Lowercase UUID version 4, made once and never changed |
| `captured_at` | Original capture time |
| `classification`, `expires_at` | `operational_metadata` with a deadline at most 30 days after `captured_at`, or `sanitized_history` with `null` (kept long term) |
| `repository`, `pull_request` | `kuangche-james/uncharted-xo`, a number |
| `milestone` | The number of the PR's milestone on GitHub, or null when it has none. Until [#346](https://github.com/kuangche-james/uncharted-xo/issues/346) a PR without one was recorded as `5`. |
| `issue` | A number, or null |
| `head_sha` | The full 40-character SHA under review, or null while disputed |
| `reviewer` | `codex`, `claude` or `antigravity`, or null while disputed |
| `primary_author` | One of those or `human`, or null. It can equal `reviewer` only when one of the two is disputed, and then `reviewer_contributed` can't be `false`. |
| `reviewer_contributed` | Whether the reviewer also wrote part of the PR: `true`, `false` or null |
| `attempt_number`, `retry_of` | `1` with `null`, or a higher number with the `attempt_id` it retries. Both are null for a receipt that fits no known attempt, and its `status` is `ambiguous`. |
| `trigger` | `automatic` or `owner_started` |
| `execution_ref` | `workflow_run/<id>`, `check_run/<id>`, `pull_request/<number>`, `pull_request_review/<id>`, `issue_comment/<id>` or `commit/<full SHA>`, or null |
| `session_id` | The provider's own ID, unchanged: a lowercase UUID or `session_…`, or null |
| `operator_id` | UUID version 4, or null. It is a pseudonym, never a login. |
| `environment` | `github_actions`, `cloud_session` or `local`, or null |
| `model` | `claude-`, `gpt-`, `gemini-`, `codex-` or an `o3`-style name, in lowercase, with at most 40 characters after the prefix and an optional `[1m]`, or null |
| `subscription_basis` | `included` or `not_included`, or null. The owner's start declares `included`. Until [#344](https://github.com/kuangche-james/uncharted-xo/issues/344) only the Claude workflow's records said so. |
| `started_at`, `ended_at` | A time, or null. The end can't be before the start, and a pending attempt has no end. |
| `status` | `pending`, `completed`, `timed_out`, `quota_exhausted`, `unavailable` (an outage), `failed`, `ambiguous` or `superseded` |
| `major_findings`, `minor_findings`, `trivial_findings` | A count, or null, also when the review didn't assess that level. Until [#344](https://github.com/kuangche-james/uncharted-xo/issues/344) a skipped level was recorded as `0`, so an older `0` minor or trivial can mean that nobody looked. |
| `input_tokens`, `cached_tokens`, `output_tokens`, `requests` | A count, or null |
| `quota_resets_at` | When the subscription allows another try, or null |
| `provenance` | See below |

Counts and numbers stay below 2^63. Times are UTC, such as `2030-01-01T12:15:01.250Z`, and are kept as written. `completed` says the review finished, not that it was clean: a completed review can have Majors, and one whose Major count is unknown is not clean.

Within one file, an `event_id` appears once, records of one assignment agree on the PR, SHA and reviewer (a disputed SHA or reviewer is left out of this), and records of one attempt agree on its assignment, attempt number and retry link. A retry has the same assignment and the next number. An attempt can have several events, such as pending and then completed. A retry whose first attempt is in another file is accepted.

### Provenance

`provenance` has one entry each for `head_sha`, `reviewer`, `primary_author`, `reviewer_contributed`, `model`, `subscription_basis` and `status`. Each entry has `assurance`, the original `declared` value, and the evidence: `method` (`github_api`, `provider_receipt` or `owner_attestation`), `reference` (written like `execution_ref`) and `verified_at`.

| `assurance` | The field's value | `declared` | Evidence |
| --- | --- | --- | --- |
| `verified` | Known | `null`, or the same value | All three |
| `declared` | Known | The same value | None |
| `disputed` | What the evidence shows, or null | A different value | All three |
| `unknown` | `null` | `null` | None |

### Limits

- The check covers form and consistency. It can't tell whether the evidence behind `verified` is real, so the trusted publisher ([`tools/review-checks/`](../review-checks/README.md)) looks it up on GitHub, or takes the provider's receipt or the owner's word. `method` says which. A reader must not treat `disputed` values as authoritative.
- It can't detect data disguised as an identifier, a count or a model name. The producer of the record is trusted for that.
- It has no clock. The caller refuses expired records and future capture times. Times from different machines aren't compared, because their clocks can differ.
- It counts findings and doesn't describe them. Their text stays in the finding records.
- It accepts two attempts with the same number in one assignment, and a corrected author, issue or milestone in a later event. [#239](https://github.com/kuangche-james/uncharted-xo/issues/239) decides which one counts.
- `operational_metadata` expires, so a record meant for the archive has to be published as `sanitized_history` from the start. The check doesn't stop someone relabelling an expiring record as `sanitized_history`. That needs the separate sanitizing step of [#224](https://github.com/kuangche-james/uncharted-xo/issues/224).
- A file cut in the middle of a line is refused. One cut exactly between two lines looks complete, so publish it whole with a checksum (#224).
- A receipt that fits no known attempt keeps its null number. Record the owner's ruling as a new attempt that cites the same `execution_ref`.
- A repeated `event_id` is refused, not merged. Drop exact repeats before writing.
- To change a field or its values, use a new `schema_version` and keep reading version 1, so old records are imported unchanged.

## Production sample

[Issue #241](https://github.com/kuangche-james/uncharted-xo/issues/241) fixes which merges count before any production review exists, so no result can change the choice. M5 and M6 share this one sample. It never restarts. [Merges recorded so far](../../docs/evidence/m5/production-sample.md)

[production_sample.py](production_sample.py) has one function, `select_sample(merges, bootstrap)`. Each merge is a PR merged to `main`, with three fields: `pull_request`, `merged_at` as GitHub writes it, and `files`, every path the PR changed, with both names of a renamed file. `bootstrap` is the number of the PR that closed [#150](https://github.com/kuangche-james/uncharted-xo/issues/150), or `None` until it merges.

It returns `sample` (the first five eligible PRs), `later` (the eligible ones after them) and `excluded` (each other PR with its reason). PRs are in merge order, never in PR number order. Only two merges in the same second go by number.

### Which merges count

The first reason that fits is the one recorded.

| Reason | The merge |
| --- | --- |
| `bootstrap` | Is the bootstrap PR. |
| `setup` | Merged before the bootstrap PR, whatever it changed. |
| `docs_only` | Changes only `*.md` files and files under `docs/reviews/` ([docs_only.py](docs_only.py), the one definition for every tool). |
| `dependency_only` | Changes only dependency files, with or without docs. Those are `*.lock`, `*.pin`, `requirements.txt`, a `pyproject.toml` whose `uv.lock` changed too, and the vendored folders `.agents/skills/` and `omarchy/vendor/`. |

Every other merge is eligible: application, infrastructure, CI, tests and mixed work. That includes review tooling and leftover setup work merged after the bootstrap PR. #225 excludes setup work without naming a time. Here only the merge time decides (owner, 2026-12-26), so nobody picks by hand.

### How the sample is used

1. **Two assignments per merge.** Five merges make ten expected review assignments. A review counts as completed only with valid evidence on the commit that was merged, and it can report defects. A failed, timed-out, quota-stopped or missing review stays in the ten. A retry is kept as its own attempt and adds no assignment. No merge is swapped out.
2. **Planned, not reserved.** The first fixes are planned as #183, #192 and #193. The actual merge order decides, and the report flags any difference.
3. **Publish at five**, whatever the coverage. The target is all ten.
4. **Extend only for short coverage.** Coverage is enough with at least 8 of 10 reviews completed, both reviews on at least four PRs including the first two fixes, at least two completed reviews per agent, all three primary authors, and all three planned fixes. If any of these is missing, take the next PRs from `later` in order, up to ten in all. Never extend for a better score. The evaluation decision also asks that every known missed Major is investigated. That is owed at once, and more merges can't supply it.
5. **Keep the first five.** Publish an extension separately, over every expected assignment. At least 80% of them must be completed.
6. **List PRs closed without a merge separately.** They are never in the sample.

The rules come from the owner's [evaluation decision](https://github.com/kuangche-james/uncharted-xo/issues/211#issuecomment-8026965929) and [#225](https://github.com/kuangche-james/uncharted-xo/issues/225). [production_report.py](production_report.py) audits the ten slots on the frozen sample for [#260](https://github.com/kuangche-james/uncharted-xo/issues/260). [Results](../../docs/evidence/m6/production-sample.md) · [Verification, limits and repeat commands](../../docs/evidence/m6/production-verification.md)

Run `python3 -B tools/evidence/production_report.py` from the repository root for Markdown, or add `--json` for attempt IDs and all exclusions. It checks the pinned manifest and each input it reads. A bad input exits 1 with no report. A coverage shortfall prints the five, exits 1 and leaves extension to the owner.

### Limits

- It judges paths, not content. A comment-only change to a script is eligible, and so is a workflow that only moves an action's version. So is `omarchy/packages`, which names packages without versions, so a change there adds or removes one. Code kept under `docs/reviews/` counts as docs, and a tool setting changed in `pyproject.toml` together with its `uv.lock` counts as a dependency change.
- It trusts the caller for a complete list. A missing merge shifts the sample, a `bootstrap` left at `None` after #150 merges gives an empty one, and a file list cut at the first page can make a mixed PR look docs-only.
- A review result can't be passed in. Any field beyond the three is refused, and so is an unmerged PR, a repeated PR or a bootstrap PR that isn't in the list.
- Changing a rule after the bootstrap PR merges needs an owner decision recorded on #241, with the results under the old rule kept.
- That happened once. Until [#346](https://github.com/kuangche-james/uncharted-xo/issues/346) every file under `docs/` was docs. The owner [approved the change](https://github.com/kuangche-james/uncharted-xo/issues/241#issuecomment-8122092042) on 2026-12-27. Claude Code ran both rules over all 112 PRs merged so far: the sample, the eligible PRs after it and every reason since the bootstrap PR are the same. Only #96, long before it, would change.

## First capture

[Issue #234](https://github.com/kuangche-james/uncharted-xo/issues/234) asks what can leave an agent before the storage pipeline exists. This offline demonstration has one destination, an in-memory list. It uses fabricated records and a fixed clock.

[Recorded results and tested revision](../../docs/evidence/m5/first-capture.md)

A successful run exits zero and reports `OK`. The tests generate a new synthetic marker on every run. Never supply a real credential, review transcript or provider response.

### What the demonstration enforces

[The owner’s privacy decision](https://github.com/kuangche-james/uncharted-xo/issues/212#issuecomment-8027613864) makes metadata the default. The example in [test_first_capture.py](test_first_capture.py) uses a deliberately small subset.

- The only event is a declared review attempt. It carries a version, generated UUID, original UTC capture time, deadline, operational classification, controlled outcome and retry count. An optional token count can be unknown or zero. Counts are unsigned 64-bit integers in this example.
- No consent is needed for this subset. When approval cannot be checked, keep generating clean metadata. This demonstration has no protected capture mode. Even a self-declared approval cannot unlock prompts, paths, code, diagnostics or credentials.
- [The capture function](first_capture.py) validates the entire batch before calling the destination once. It rejects unknown fields, nested data, unrecognized values and unsupported encodings. One bad record prevents the entire write. Rejection returns false silently. A destination failure propagates to the caller.
- A record expires at its original deadline, at most 30 days from capture. A future capture time or an unavailable clock prevents the write.

The rejection tests inspect the destination, standard output, standard error and the root logger. A control message proves that the log observer is active. Tests report only counts if unexpected output appears. The protected-value test fails if the example invokes or formats a protected source.

### Limits and handoff

Keep the source dictionaries stable during capture. The example snapshots the list membership and copies each record before checking it. It assumes a trusted producer of identifiers, timestamps and counts. Format validation cannot establish identity or detect arbitrary data disguised as legitimate metadata. Only plain in-memory records are supported. Reject unsupported containers outright. No decoder, approval service, durable storage, telemetry or production hooks run here.

The live records are written by [`tools/review-checks/`](../review-checks/README.md) ([#150](https://github.com/kuangche-james/uncharted-xo/issues/150)). [#235](https://github.com/kuangche-james/uncharted-xo/issues/235) defines the shared JSONL contract above; this demonstration keeps its own smaller record, which was never stored. [#224](https://github.com/kuangche-james/uncharted-xo/issues/224) covers broader submission, consent, retention and recovery checks. A local pass gives no assurance about those systems or other providers.

## Frozen M1–M5 evidence

[Rebuild both M6 reports offline](../../docs/evidence/m6/rebuild.md) (#266) with `analytics/.venv/bin/python -B tools/evidence/rebuild.py` after installing the locked analytics dependencies.

[Issue #256](https://github.com/kuangche-james/uncharted-xo/issues/256) fixes what every M6 number is built on. [Recorded results and tested revision](../../docs/evidence/m6/frozen-evidence.md)

```sh
python3 -B tools/evidence/frozen.py
```

It works offline and prints [inventory.md](../../docs/evidence/m6/inventory.md): every PR merged to `main` from M1 to M5 with its milestone, the conflicts, the missing records and fields, and M4's published numbers counted again. A test fails if the committed page differs from what it prints.

It exits 1 and prints no inventory if a file changed, is missing, or isn't listed exactly once, if a record can't be read or a PR is listed twice, or if one of M4's published numbers no longer comes out. A partial inventory would look like a complete one.

### What is frozen

- **[manifest.json](../../docs/evidence/m6/manifest.json)** has the path, size and SHA-256 of each file below, the GitHub queries and when they ran, and when each milestone closed.
- **`docs/reviews/m4/` and `docs/reviews/m5/`**, every file, unchanged.
- **[pulls.jsonl](../../docs/evidence/m6/pulls.jsonl)**, one line per PR closed up to #352, the last archive PR of M5. It holds public facts only: no descriptions, comments, logins or email addresses.

| Field | Meaning |
| --- | --- |
| `pull_request`, `title`, `base`, `created_at`, `closed_at`, `merged_at`, `updated_at`, `merge_commit`, `files` | As GitHub gives them. `updated_at` is the last change up to the freeze. |
| `bot` | Whether a bot opened it. |
| `milestones` | Each time the PR's milestone was set (or taken off, `null`), and when. |
| `issues` | The issues its description closes, is part of or refers to, each with its own `milestones`. `about` marks two PRs whose descriptions name their issue in other words. |
| `named_in` | Added by hand: the retro that names the PR, where nothing else does. |
| `carried_from` | Added by hand: the earlier milestone the work comes from, and the file that says so. |
| `decision` | Added by hand: a milestone that someone chose, who (`agent` or `owner`) and why. |

### How a PR gets its milestone

The first of these that names one decides: a decision, the PR's milestone, its linked issue's milestone, a committed record (its own file, the one milestone folder it archives to, or the retro that names it), and last the first milestone that closed after the merge. This is the order of the owner's [metrics decision](https://github.com/kuangche-james/uncharted-xo/issues/210#issuecomment-8019795187). Milestones count as they stood when the PR merged. A PR is a conflict if these disagree or if it merged after M5 closed, and unresolved if none names a milestone. An unresolved PR stays in the total.

Origin is the first milestone the work belonged to. A PR is carried over if that is earlier than the one that delivered it. An issue that was found in one milestone but filed straight into the next, such as #192, is not carried over, unless a retro lists it as carried forward.

### Correct it

Don't edit a frozen file to fix a number. Say what is wrong on an issue, change the file with its size and SHA-256 in the manifest in one PR, raise the manifest's `version`, and print the inventory again, first to a temporary file, because a refused check prints nothing. Git keeps the old version.

The 27 M4 files are the exception: leave them as they are. They are what the M4 retro counted, and the check refuses if its numbers no longer come out. Record a corrected verdict where [#258](https://github.com/kuangche-james/uncharted-xo/issues/258) publishes its own calculation, next to the historical one.

## Offline Promptfoo pilot

[Run one sealed cohort and compare its results](../../docs/evidence/m6/promptfoo.md#repeat-after-disconnecting). The local pilot is advisory. The M6 report reads saved results, so CI needs no Promptfoo installation.

## Trace capability inventory

[Issue #270](https://github.com/kuangche-james/uncharted-xo/issues/270) inventories what each cloud environment (`claude_code_cloud`, `codex_cloud`, `antigravity_remote_agent`) can observe without requiring a collector or backend ([M7 spec #226](https://github.com/kuangche-james/uncharted-xo/issues/226)).

[trace_capabilities.py](trace_capabilities.py) probes the host offline, validates capability records, loads a directory with per-file fault isolation, writes JSON atomically (`tmp -> fsync -> replace -> dir fsync`), and renders a deterministic Markdown report.

### Privacy and provenance rules

- **Observation separation:** `native`, `instrumented`, and `synthetic` observations are recorded separately alongside the Level 1 `standard_evidence` fallback (`review_attempts` and `first_capture`). The `review_attempts_import_ok` key retains its version-1 name and now verifies a round-trip of the committed `examples/review-attempts.v1.jsonl` sample through `read_jsonl`/`write_jsonl`. `backend_required` is always `false`, and `duration_inferred_from_wall_clock` is always `false`.
- **Unknown stays unknown:** unsupported or unobserved native provider fields stay `null` (`unknown`). Upstream source evidence (for example [#206](https://github.com/kuangche-james/uncharted-xo/issues/206)) is linked via `upstream_reference` as non-runtime upstream context while `native.assurance` stays `unknown`; when claims are recorded directly, `declared` accepts `upstream_source` or `owner_attestation` and never `verified`, and any `upstream_source` claim (`declared` or `disputed`) requires `upstream_reference`. Field-level `declared`/`disputed` claims require a parent `evidence_method`, verified native fields require parent `native.assurance == "verified"` with `evidence_method == "runtime_probe"`, verified `supported` native status requires at least one verified available field, and verified fields cannot be marked available when `native.status == "unsupported"`.
- **Env names only and minimal child env:** presence checks inspect allowlisted OTEL and platform variable names only (`name in env`, so empty markers count as present; `JULES_SESSION_ID` is included as an allowlisted marker name for presence only). Non-`PATH` environment variable values, hostnames, usernames, home paths, and session IDs are never read or stored, and tool lookup (`shutil.which`) and subprocesses (`git`, `docker`) use only an explicit minimal environment (`LC_ALL=C` and `PATH`, which is read solely for executable lookup and child probes).
- **Fallback strategy:** `fallback.strategy` is derived from and validated against both Level 1 standard evidence and Level 2 repository instrumentation (`standard_evidence_and_repo_instrumentation`, `standard_evidence_only`, `repo_instrumentation_only`, or `none_available`).
- **No value echoes on error:** `InvalidRecord` and `InventoryError` name only the field/path and reason, never rejected values or unknown key names.
- **Fault isolation:** `load_inventory` scans via `os.scandir` (reporting unreadable directories in `errors`), opens regular files without following symlinks or blocking on FIFOs (`O_NOFOLLOW | O_NONBLOCK`, max 1 MiB per file via `MAX_RECORD_BYTES`), and drops invalid JSON files (bad UTF-8, duplicate keys, `NaN`/`Infinity`, oversized integers, deep nesting, filename/platform mismatch, schema violations) into `errors` while retaining valid platform records and reporting `missing_platforms`.

### Commands

```sh
python3 -B tools/evidence/trace_capabilities.py probe --platform <platform> --output docs/evidence/m7/trace-capabilities/<platform>.json
python3 -B tools/evidence/trace_capabilities.py render docs/evidence/m7/trace-capabilities --output docs/evidence/m7/trace-capabilities.md
python3 -B tools/evidence/trace_capabilities.py check --allow-partial docs/evidence/m7/trace-capabilities
python3 -B tools/evidence/trace_capabilities.py check docs/evidence/m7/trace-capabilities
```

`check` exits 0 only when there are no validation errors and all three platforms are present (`--allow-partial` permits 1 or 2 valid records during cross-platform collection). `render` refuses missing, unreadable, empty, or errored directories so it never overwrites `--output` with an incomplete or broken report.

