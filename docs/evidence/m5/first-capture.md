# M5 · First capture verification

[Issue #234](https://github.com/kuangche-james/uncharted-xo/issues/234) · [Tested revision](https://github.com/kuangche-james/uncharted-xo/commit/d7218c40ff8759a330f2d3c965a067568f8cd6dd) · [Instructions and limits](../../../tools/evidence/README.md)

On 2026-12-26, Codex ran the standard-library suite on Linux with Python 3.12.14. Two clean exports of the same revision passed **16 of 16 tests each**, with identical case outcomes. Each export contained only the original three files after the run. Ruff lint and format checks passed.

| Check | Observed result |
| --- | --- |
| [Default collection](../../../tools/evidence/test_first_capture.py) | One clean metadata batch reached memory. Missing and zero usage remained distinct. No protected source was called or formatted. |
| First unsafe input and mixed batches | No destination writes, console output or additional log records. The log control was observed. This included generated markers in unknown keys, allowed fields, nested values and compressed data encoded as text. |
| Consent unavailable | The demonstration rejected approval claims in the input. A fresh metadata-only record still succeeded. |
| Integrity and time | Invalid types, unsupported provenance, missing fields, future records and expired or extended deadlines were rejected. Destination errors propagated. |

## Repeat on the tested commit

Run from the repository root in Bash. The commands create a new temporary directory for each run and leave the checkout unchanged.

```bash
set -euo pipefail
revision=d7218c40ff8759a330f2d3c965a067568f8cd6dd
for run in 1 2; do
  snapshot=$(mktemp -d)
  git archive "$revision" tools/evidence | tar -x -C "$snapshot"
  (cd "$snapshot" && python3 -B -m unittest discover -s tools/evidence -v)
done
```

This result covers synthetic inputs and a trusted in-memory destination. It does not establish live authorization, platform coverage, provider behavior, retention enforcement on stored copies or a production review check. No live evidence was collected.
