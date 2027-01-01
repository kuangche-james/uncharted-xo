# Replay disconnected review traces

[Issue 273](https://github.com/kuangche-james/uncharted-xo/issues/273) checks what survives two
submissions of the same [synthetic bundle](disconnected-traces.md) to the
[temporary host](telemetry-host.md). A successful upload alone proves no readback.

## Recorded results

A clean Codex Cloud checkout of [f00200a](https://github.com/kuangche-james/uncharted-xo/commit/f00200ac8d381593110975ad4a64e972a5d03376)
on 1 January 2027 UTC returned exactly two linked spans after each submission.
Each query reproduced the full history, including the original finding, reply,
superseded verification and cancellation. Every event ID occurred once.

| Scenario | Submissions | Events per read | Last event | Both passes (ms) |
| --- | ---: | ---: | --- | ---: |
| Completed | 2 | 10 | verified | 455.0 |
| Outage | 2 | 8 | provider_unavailable | 500.2 |
| Quota | 2 | 10 | quota_stop | 542.5 |

The last two reviews remain unresolved even though their replay was verified.
The runner checked shutdown and removed both temporary folders. Claude Code
Cloud and Antigravity Remote Agent runs are pending. Offline tests exercise
all three declarations. Only actual runs count as platform evidence.

## Repeat on each platform

Use an approved, trusted, single-user Linux x86-64 host with the
[host prerequisites and stop procedure](telemetry-host.md#repeat-on-an-approved-host).
This check uses CPython 3.12 with system bcrypt, writable memory-backed
`/dev/shm`, procps, prlimit and GNU timeout. It needs no browser or extra Python
package. Run from a clean checkout with the viewer disconnected. Set
`platform` to the actual session, one of `codex_cloud`, `claude_code_cloud` or
`antigravity_remote_agent`. Do not forward any port or retain any bundle.

```bash
(
  set -euo pipefail
  platform=codex_cloud
  revision=$(git rev-parse HEAD)
  changes=$(git status --porcelain)
  [[ -z "$changes" ]] || { echo "Use a clean checkout" >&2; exit 1; }
  python3 -B -m unittest discover -s tools/evidence -p test_trace_replay.py
  demo=$(mktemp -d /tmp/xo-replay.XXXXXXXX)
  trap 'rm -rf -- "${demo:?}"' EXIT
  curl --fail --location --max-time 120 --output "$demo/archive.tgz" \
    https://github.com/jaegertracing/jaeger/releases/download/v2.23.0/jaeger-2.23.0-linux-amd64.tar.gz
  echo "4b7bd152ed31d2205e4e73b873d289c61cd3fabaecc86443070143448d40b753  $demo/archive.tgz" | sha256sum -c -
  tar -xOf "$demo/archive.tgz" jaeger-2.23.0-linux-amd64/jaeger > "$demo/jaeger"
  chmod 700 "$demo/jaeger"
  python3 -B tools/evidence/trace_replay.py --jaeger "$demo/jaeger" \
    --platform "$platform" --revision "$revision"
)
```

Require exit zero and the final JSON object with three receipts. Share only
that object and the test outcome. No receipt after interruption means no
verified run. After a forced stop also check for leftover `xo-replay-*`
folders in `/dev/shm` before reusing the host.

## What the check proves

[replay](../../../tools/evidence/trace_replay.py) accepts the capture path,
trusted receipt and single-writer destination. It checks the generation
before each POST, including expiry, and sends only the validated bytes.
The disposable ledger binds both attempts to the destination instance,
namespace, bundle ID and digest, trace and span IDs and canonical payload
hash. Reusing a trace in a later call on the same adapter fails closed.
The ledger lives only as long as the demonstration. Interruption and
reconciliation before retry belong to [#274](https://github.com/kuangche-james/uncharted-xo/issues/274).

Jaeger 2.23.0 receives OTLP JSON at `POST /v1/traces`. A separate reader
credential queries `GET /api/v3/traces/{traceID}` after each POST, with a
five-second polling budget. The Linux runner reserves the main thread and
SIGALRM to limit each complete HTTP exchange to two seconds or the remaining
polling time, whichever is shorter. The reader returns OTLP JSON. Comparison allows
the default Jaeger service name, empty status and reordered lists. Start,
end and duration must each agree within 1 ms. Exact event timestamps, IDs,
predecessors, attributes and counts reconstruct the history by PR, head,
reviewer, assignment, attempt and finding. A partial history earns no credit.

- **verified** means both queries matched. Only one history is returned.
- **partial** means a query exposed a discrepancy such as a missing span.
- **failed** means a blocking input, submission or host error.
- **unverifiable** means the reader supplied no independent proof.

The check measures logical query results. It cannot establish physical row
counts or remote durability. No provider runs. Token and cost values remain
unknown, and replay creates no billable events. The platform and revision
are caller declarations. The fixture has no native or live overlap data.
