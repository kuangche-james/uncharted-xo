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

Run from the repository root in Bash on Linux. A shallow clone or a squash merge can leave the tested commit out of local history. In that case the commands use `HEAD`. Each run checks both Python files against the tested versions before running them in a new temporary directory. If a checksum differs, stop and retrieve the tested revision.

```bash
set -euo pipefail
revision=d7218c40ff8759a330f2d3c965a067568f8cd6dd
if ! git cat-file -e "$revision^{commit}" 2>/dev/null; then
  revision=HEAD
fi
for run in 1 2; do
  snapshot=$(mktemp -d)
  git archive "$revision" tools/evidence/{first_capture,test_first_capture}.py | tar -x -C "$snapshot"
  (
    cd "$snapshot"
    sha256sum --check <<'SUMS'
df2dfe5d5a7e712e440ac207d8c1e6a162530904a962a3c51e8cc4ccd5c22ba8  tools/evidence/first_capture.py
daf9d8eab685dee189778f241927c81fb95976ea738a41ca79ddf1c53fd5e0e4  tools/evidence/test_first_capture.py
SUMS
    python3 -B -m unittest discover -s tools/evidence -v
  )
done
```

This result covers synthetic inputs and a trusted in-memory destination. It does not establish live authorization, platform coverage, provider behavior, retention enforcement on stored copies or a production review check. No live evidence was collected.
