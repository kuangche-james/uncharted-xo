# Disconnected review traces

[Issue 271](https://github.com/kuangche-james/uncharted-xo/issues/271) exercises
the [lightweight capture profile](https://github.com/kuangche-james/uncharted-xo/issues/226)
with a dated synthetic review and follow-up. No viewer, provider, SDK, credentials
or network access are needed. See the [capability inventory](trace-capabilities.md)
for the separate platform probes.

## Recorded results

The Codex Cloud run used a clean checkout of [fa9a6c9](https://github.com/kuangche-james/uncharted-xo/commit/fa9a6c9332a090b2399f8c2c5e50609f2853a528).
A Python audit hook rejected socket operations during capture and API verification.
The CLI rechecked each bundle in a new process. Its receipt matched the API result
and GNU sha256sum checked all six files. The temporary bundles were removed.

| Environment | Scenario | Captured at (UTC) | Spans | Events | SHA-256 of checksums.sha256 |
| --- | --- | --- | ---: | ---: | --- |
| Codex Cloud | completed | 2027-01-01T09:26:37.624474788Z | 2 | 10 | `1744202288f844b9ff5e9fb79415f0c236e0b501cb6b248c2626205cf1fd4aee` |
| Codex Cloud | outage | 2027-01-01T09:26:37.808958064Z | 2 | 8 | `3daa63a392afa0bc544f60f64d3edab640c6185efccdd6b97850f8512762cb47` |
| Codex Cloud | quota | 2027-01-01T09:26:37.987582638Z | 2 | 10 | `1781ece5183c3d4c840c7f5d1902edb1cedb6ccc4ba3f2e422a6a563f86f4e27` |

Claude Code Cloud and Antigravity Remote Agent runs are pending. Tests exercise
all three platform declarations. A declaration cannot attest where code ran.
The revision and platform come from the caller. A checksum detects changes
relative to a trusted receipt, but cannot establish provenance by itself.

## Repeat on each platform

Use a clean checkout in the actual environment with the viewer disconnected.
Run from the repository root on Linux with Bash and Python 3.12. Choose
`codex_cloud`, `claude_code_cloud` or `antigravity_remote_agent` for that session.
The example creates private temporary files and prints only sanitized receipts.

```bash
(
set -euo pipefail
platform=codex_cloud
revision=$(git rev-parse HEAD)
changes=$(git status --porcelain)
[[ -z "$changes" ]] || { echo "Use a clean checkout" >&2; exit 1; }
python3 -B -m unittest discover -s tools/evidence -p test_trace_bundle.py
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
for scenario in completed outage quota; do
    path="$scratch/$scenario"
    python3 -B tools/evidence/trace_bundle.py capture --platform "$platform" \
        --revision "$revision" --scenario "$scenario" --output "$path" > "$scratch/first"
    (cd "$path" && sha256sum --check --status checksums.sha256)
    python3 -B tools/evidence/trace_bundle.py check "$path" > "$scratch/second"
    cmp "$scratch/first" "$scratch/second"
    cat "$scratch/second"
done
)
```

Keep each receipt with the environment and tested revision. Each new capture
has a fresh ID and timestamp. Recheck the same bundle to compare digests.
Exit zero means the local fixture passed validation. A failure prints no receipt.
Use a new output directory under an existing trusted parent on a local filesystem
supporting hard links and directory sync. Publication reserves the directory,
then links the synced files with checksums last. After interruption or a failed
sync, check the output before use. Discard incomplete bundles and leftover
staging data. Keep raw files outside Git. Do not retain or submit bundles without
the owner's storage decision. The local check rejects future captures and expires
each bundle 30 days from capture. It does not schedule deletion.

## Version 1 contract

[trace_bundle.py](../../../tools/evidence/trace_bundle.py) exposes
`capture(path, *, platform, revision, scenario="completed")` and `verify(path)`.
From the repository root, use `from tools.evidence.trace_bundle import capture, verify`.
Both functions return the same receipt as `check`. The
[offline bundle contract](https://github.com/kuangche-james/uncharted-xo/issues/214#issuecomment-8034821980)
uses seven files.

- `manifest.json` binds the schema, bundle ID, tested revision, scenario, capture,
  expiry and unresolved requests. Submission, ingestion and replay times stay null.
- `identity.json` holds declared execution metadata. `coverage.json` separates
  synthetic coverage from unobserved instrumentation and unknown native usage.
- `events.jsonl` links a finding, reply and verification request to a push,
  invalidation and cancellation. A new request encounters a provider outage.
  The outage case ends there. A linked retry either completes or stops at quota.
  Both failure cases leave the new request unresolved. PR 300, its two heads,
  GitHub references and test outcomes are synthetic.
- `traces.otlp.jsonl` holds one OTLP JSON batch with a review root and follow-up
  child. Their span events carry the JSONL fields as namespaced string attributes.
  The synthetic clock ends at capture. Neither endpoint measures model duration.
- `replay.json` inventories trace and span IDs, parents, counts and both endpoints
  as decimal nanosecond strings.
- `checksums.sha256` covers the six finalized files. The verifier checks the exact
  file set, sizes and hashes, then regenerates the closed fixture from its manifest
  and compares bytes. Reformatting, extra fields and arbitrary OTLP inputs fail.

No live telemetry, sensitive content, remote ingestion or backend readback was
tested. [Issue 273](https://github.com/kuangche-james/uncharted-xo/issues/273)
covers independent reconciliation against stored spans.
