# Review evidence · M5

Two offline parts, both Python 3.12 and the standard library:

- [Review-attempt records](#review-attempt-records) (#235): the JSONL contract for one review of one PR revision.
- [First capture](#first-capture) (#234): a demonstration of what may leave an agent.

Run the tests of both from the repository root:

```sh
python3 -B -m unittest discover -s tools/evidence -v
```

## Review-attempt records

[Issue #235](https://github.com/kuangche-james/uncharted-xo/issues/235) makes one review attempt traceable from a GitHub revision to a record that later ingestion can replay. [Recorded results and tested revision](../../docs/evidence/m5/review-attempts.md)

[review_attempts.py](review_attempts.py) has two functions. `write_jsonl(records)` returns text and `read_jsonl(text)` returns records. Both check everything below and raise `InvalidRecord` for the whole batch if one line is wrong. For a bad line, the message gives its number, and the field when it is one of the contract's own. It never repeats the rejected value or an unknown name.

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
| `repository`, `milestone`, `pull_request` | `kuangche-james/uncharted-xo`, a number, a number |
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
| `subscription_basis` | `included` or `not_included`, or null |
| `started_at`, `ended_at` | A time, or null. The end can't be before the start, and a pending attempt has no end. |
| `status` | `pending`, `completed`, `timed_out`, `quota_exhausted`, `unavailable` (an outage), `failed`, `ambiguous` or `superseded` |
| `major_findings`, `minor_findings`, `trivial_findings` | A count, or null |
| `input_tokens`, `cached_tokens`, `output_tokens`, `requests` | A count, or null |
| `quota_resets_at` | When the subscription allows another try, or null |
| `provenance` | See below |

Counts and numbers stay below 2^63. Times are UTC, such as `2030-01-01T12:15:01.250Z`, and are kept as written. `completed` says the review finished, not that it was clean: a completed review can have Majors, and one with unknown counts is not clean.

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

- The check covers form and consistency. It can't tell whether the evidence behind `verified` is real, so the trusted publisher ([#150](https://github.com/kuangche-james/uncharted-xo/issues/150)) has to look it up. A reader must not treat `disputed` values as authoritative.
- It can't detect data disguised as an identifier, a count or a model name. The producer of the record is trusted for that.
- It has no clock. The caller refuses expired records and future capture times. Times from different machines aren't compared, because their clocks can differ.
- It counts findings and doesn't describe them. Their text stays in the finding records.
- It accepts two attempts with the same number in one assignment, and a corrected author, issue or milestone in a later event. [#239](https://github.com/kuangche-james/uncharted-xo/issues/239) decides which one counts.
- `operational_metadata` expires, so a record meant for the archive has to be published as `sanitized_history` from the start. The check doesn't stop someone relabelling an expiring record as `sanitized_history`. That needs the separate sanitizing step of [#224](https://github.com/kuangche-james/uncharted-xo/issues/224).
- A file cut in the middle of a line is refused. One cut exactly between two lines looks complete, so publish it whole with a checksum (#224).
- A receipt that fits no known attempt keeps its null number. Record the owner's ruling as a new attempt that cites the same `execution_ref`.
- A repeated `event_id` is refused, not merged. Drop exact repeats before writing.
- To change a field or its values, use a new `schema_version` and keep reading version 1, so old records are imported unchanged.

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

Keep live wiring in [#150](https://github.com/kuangche-james/uncharted-xo/issues/150). [#235](https://github.com/kuangche-james/uncharted-xo/issues/235) defines the shared JSONL contract above; this demonstration keeps its own smaller record, which was never stored. [#224](https://github.com/kuangche-james/uncharted-xo/issues/224) covers broader submission, consent, retention and recovery checks. A local pass gives no assurance about those systems or other providers.
