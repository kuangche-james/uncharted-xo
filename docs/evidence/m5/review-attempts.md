# M5 · Review-attempt record verification

[Issue #235](https://github.com/kuangche-james/uncharted-xo/issues/235) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/460be749aad43f71786fa38634d9c149ccb1c5aa) · [Fields, rules and limits](../../../tools/evidence/README.md#review-attempt-records)

On 2026-12-26, Claude Code ran the standard-library suite on Linux, from a clean export of the tested revision each time. With Python 3.12.3, 3.13.18 and 3.14.6, **50 of 50 tests** passed: 34 for this record and 16 for the first-capture demonstration. No run left a new file behind.

| Acceptance criterion | Observed result |
| --- | --- |
| IDs, timestamps and revision | Malformed or re-spelled IDs, impossible or non-UTC times, a short SHA, a deadline past 30 days and an end before the start were refused. |
| Assignments | An unknown reviewer was refused, and so was the primary author as reviewer. Records that disagree about one assignment, attempt or retry were refused. |
| Provenance | A declaration that claims to be verified was refused. A dispute kept both the declared value and the evidence. |
| Explicit missing values | Each left-out field was refused by name. `null` was accepted only where unknown is allowed. |
| Round trip | [The version 1 example](../../../tools/evidence/examples/review-attempts.v1.jsonl), a timed-out attempt and its retry, came back byte for byte. IDs and UTC times were unchanged, and unknown (`null`) stayed apart from zero (`0`). |
| Damaged files | Empty, cut-off and non-JSON text, and repeated keys, were refused whole. Error messages held no input. |

## Repeat on the tested commit

Run from the repository root in Bash on Linux, with Python 3.12 or later. A shallow clone or a squash merge can leave the tested commit out of local history, and then the commands use `HEAD`. The checksums confirm the files are the tested ones. If one differs, stop and retrieve the tested revision.

```bash
set -euo pipefail
revision=460be749aad43f71786fa38634d9c149ccb1c5aa
if ! git cat-file -e "$revision^{commit}" 2>/dev/null; then
  revision=HEAD
fi
snapshot=$(mktemp -d)
git archive "$revision" tools/evidence | tar -x -C "$snapshot"
cd "$snapshot"
sha256sum --check <<'SUMS'
73c403ce755906c1855a4c15dc1b1b50ace90e425ec6e475ff512b4e525bd27b  tools/evidence/review_attempts.py
fecf03c499c9b9093e4a20cad7695730546f6f504e873b511bcfaa69e50ef999  tools/evidence/test_review_attempts.py
f5b26e2c3eaaaa02f0475b98eea0a2ae304429e408ba03a38adad488537eb2b8  tools/evidence/examples/review-attempts.v1.jsonl
SUMS
python3 -B -m unittest discover -s tools/evidence -v
```

All inputs are fabricated. This result says nothing about real reviews, GitHub lookups, storage or expiry, and no CI job runs these tests yet.
