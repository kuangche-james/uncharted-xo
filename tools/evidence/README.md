# First capture · M5

[Issue #234](https://github.com/kuangche-james/uncharted-xo/issues/234) asks what can leave an agent before the storage pipeline exists. This offline demonstration has one destination, an in-memory list. It uses fabricated records and a fixed clock. Run it from the repository root with Python 3.12 and the standard library.

```sh
python3 -B -m unittest discover -s tools/evidence -v
```

[Recorded results and tested revision](../../docs/evidence/m5/first-capture.md)

A successful run exits zero and reports `OK`. The tests generate a new synthetic marker on every run. Never supply a real credential, review transcript or provider response.

## What the demonstration enforces

[The owner’s privacy decision](https://github.com/kuangche-james/uncharted-xo/issues/212#issuecomment-8027613864) makes metadata the default. The example in [test_first_capture.py](test_first_capture.py) uses a deliberately small subset.

- The only event is a declared review attempt. It carries a version, generated UUID, original UTC capture time, deadline, operational classification, controlled outcome and retry count. An optional token count can be unknown or zero. Counts are unsigned 64-bit integers in this example.
- No consent is needed for this subset. When approval cannot be checked, keep generating clean metadata. This demonstration has no protected capture mode. Even a self-declared approval cannot unlock prompts, paths, code, diagnostics or credentials.
- [The capture function](first_capture.py) validates the entire batch before calling the destination once. It rejects unknown fields, nested data, unrecognized values and unsupported encodings. One bad record prevents the entire write. Rejection returns false silently. A destination failure propagates to the caller.
- A record expires at its original deadline, at most 30 days from capture. A future capture time or an unavailable clock prevents the write.

The rejection tests inspect the destination, standard output, standard error and the root logger. A control message proves that the log observer is active. Tests report only counts if unexpected output appears. The protected-value test fails if the example invokes or formats a protected source.

## Limits and handoff

Keep the source dictionaries stable during capture. The example snapshots the list membership and copies each record before checking it. It assumes a trusted producer of identifiers, timestamps and counts. Format validation cannot establish identity or detect arbitrary data disguised as legitimate metadata. Only plain in-memory records are supported. Reject unsupported containers outright. No decoder, approval service, durable storage, telemetry or production hooks run here.

Keep live wiring in [#150](https://github.com/kuangche-james/uncharted-xo/issues/150). [#235](https://github.com/kuangche-james/uncharted-xo/issues/235) defines the shared JSONL contract. [#224](https://github.com/kuangche-james/uncharted-xo/issues/224) covers broader submission, consent, retention and recovery checks. A local pass gives no assurance about those systems or other providers.
